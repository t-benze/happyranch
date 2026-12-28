"""Private worker-level cases for the schema shell's ordinary_return selector."""
from __future__ import annotations

import asyncio
import base64
from contextlib import closing, contextmanager, ExitStack
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import threading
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
from runtime.infrastructure.db.authority_v2_admission import authenticated_omitted_result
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


TERMINAL_RETURNS = ('nested', 'recovered-child', 'refused-child')
RECOVERY_CASES = ('resume', 'pause', 'landed', 'unlaunched')
FAILED_CHILDREN = ('refused-child', 'blocked-child', 'executor-child', 'retry-child', 'capped-child')
QUESTION = 'Does a separate authorization exist for the proposed out-of-scope work?'


def run_cases(shell: dict, *, usage: bool = False, volume: bool = False, opportunity: str = '') -> None:
    if '_return_phase' in shell:
        if shell['_return_phase'][0] == 'serial':
            _serial_capacity(shell)
            return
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
    groups = [(name,) for name in (*RECOVERY_CASES, 'linked')] if usage else [('ordinary', 'reopen')]
    if opportunity:
        groups = []
        if opportunity == 'ordinary_validation':
            for order, loss in (('early', 'drop'), ('late', 'fault'), ('invalid', 'drop'), ('exhaust', 'fault')):
                phases = ['lose', 'boot']
                if order in ('early', 'late'):
                    phases.append('reopen')
                groups.append(tuple(f'{name}:{loss}:escalate:{order}' for name in phases))
        elif opportunity == 'ordinary_failures':
            groups.append(('periodic:drop:done:legacy', 'reopen:drop:done:legacy'))
            for case in TERMINAL_RETURNS:
                ending = 'done' if case == 'nested' else 'escalate'
                for phases, loss in ((('intact',), 'none'), (('periodic',), 'drop'), (('lose', 'boot'), 'drop')):
                    groups.append(tuple(f'{name}:{loss}:{ending}:{case}' for name in (*phases, 'reopen')))
            for case in ('manager-capacity', 'manager-prepared'):
                groups.append((f'intact:none:done:{case}', f'reopen:none:done:{case}'))
            for failure in ('blocked-child', 'executor-child'):
                for phases, loss in ((('intact',), 'none'), (('periodic',), 'drop'), (('lose', 'boot'), 'fault')):
                    groups.append(tuple(f'{name}:{loss}:escalate:{failure}' for name in (*phases, 'reopen')))
            for failure in ('retry-child', 'capped-child', 'lineage-child', 'spent', 'later',
                            'manager-tail', 'child-tail'):
                groups.append(tuple(f'{name}:drop:escalate:{failure}' for name in ('periodic', 'reopen')))
        elif opportunity == 'ordinary_scale':
            for n in (0, 4, 12, 61):
                for route in ('ordinary', 'intact', 'periodic', 'lose'):
                    for loss in (('none',) if route in ('ordinary', 'intact') else ('drop', 'fault')):
                        end = 'done' if route == 'ordinary' else 'escalate'
                        phases = (route, 'boot') if route == 'lose' else (route,)
                        # Isolate wall-clock samples from SQL and lock observers.
                        for sample in ('scale', 'time'):
                            groups.append(tuple(f'{name}:{loss}:{end}:{sample}-{n}' for name in (*phases, 'reopen')))
        elif opportunity == 'ordinary_mail':
            for origin in ('original', 'repair'):
                groups.append(tuple(f'{name}:{origin}:escalate:mail' for name in ('mail', 'reopen')))
        elif opportunity == 'ordinary_contention':
            for cut in ('ordered8', 'eligibility', 'prepared', 'writer', 'busy', 'drift'):
                route, loss = ('periodic', cut) if cut in ('busy', 'drift') else ('intact', 'none')
                groups.append(tuple(f'{name}:{loss}:escalate:{cut}' for name in (route, 'reopen')))
        elif opportunity == 'ordinary_collisions':
            for origin in ('original', 'repair'):
                for scenario in ('pending', 'prepared', 'live', 'late', 'next-taken', 'next-pending', 'resume'):
                    for end in ('done', 'escalate'):
                        groups.append(tuple(f'{name}:{origin}:{end}:{scenario}' for name in ('collision', 'reopen')))
        else:
            assert opportunity == 'ordinary_pages'
            for publisher in ('source', 'control'):
                for loss in ('drop', 'fault'):
                    groups.append(tuple(f'{name}:{loss}:escalate:{publisher}' for name in ('periodic', 'reopen')))
            for loss in ('drop', 'fault'):
                groups.append(tuple(f'{name}:{loss}:escalate:tail' for name in ('lose', 'boot', 'reopen')))
    elif volume:
        groups = [('volume:none:done', 'reopen:none:done'), ('volume:drop:done', 'reopen:drop:done')]
        for loss, size in (('none', 'growth'), ('none', 'large'), ('drop', 'combined')):
            groups.append((f'volume:{loss}:done:{size}', f'reopen:{loss}:done:{size}'))
    elif not usage:
        for route in ('intact', 'periodic', 'lose'):
            for loss in (('none',) if route == 'intact' else ('drop', 'fault')):
                for end in ('done', 'escalate'):
                    phases = [route, 'boot'] if route == 'lose' else [route]
                    groups.append(tuple(f'{name}:{loss}:{end}' for name in [*phases, 'reopen']))
        groups.append(('serial',))
    for phases in groups:
        with tempfile.TemporaryDirectory(prefix='ordinary-return-') as scratch:
            assert Path(scratch).stat().st_mode & 0o777 == 0o700
            for phase in phases:
                print('BEGIN ordinary return', phase, sys.executable, sys.version, sqlite3.sqlite_version,
                      'classic', shell['pr2_classic'], flush=True)
                # Pass no inherited provider, proxy, CLI or daemon credentials.
                env = dict(HOME=scratch, PATH=os.defpath, TMPDIR=scratch, TMP=scratch, TEMP=scratch,
                           PYTHONDONTWRITEBYTECODE='1', LC_ALL='C.UTF-8')
                result = subprocess.run([sys.executable, '-c', child, phase, scratch,
                    *flags, '--sequential=' + opportunity if opportunity else '--sequential=ordinary_volume' if volume else
                    '--sequential=ordinary_usage' if usage else '--sequential=ordinary_return'],
                    input=shell['schema_source'], text=True, env=env)
                print('EXIT ordinary return', phase, result.returncode, flush=True)
                if result.returncode:
                    failures.append((phase, result.returncode))
                    break
        assert not os.path.lexists(scratch)
        print('REMOVED private home', phases, flush=True)
        # Keep every failure. Independent phases can still report their
        # observations, even when a positive control prevents a verdict.
    assert not failures, failures


def _layout(shell: dict, db: Any, stage: str) -> None:
    with db.coherent_read_view() as conn:
        layout = shell['validate_workflow_schema'](conn, expected_org_slug='scratch')
        budget = _ReadBudget()
        with _sql_budget(conn, budget):
            _, indexed = session_mode(conn, budget)
        structures = {row[0] for row in conn.execute("SELECT name FROM sqlite_schema "
            "WHERE name IN ('workflow_seq_pending','workflow_seq_live_children')")}
        assert layout == 'J' and len(structures) == 2 * int(indexed) and indexed != shell['pr2_classic']
        print('LAYOUT', stage, layout, 'indexed', indexed, flush=True)


def _serial_capacity(shell: dict) -> None:
    """Size background history only. These native observations cannot prove a manager launch."""
    from scripts.workflow_run_baseline import _batch, _finish as finish_run, _source
    from runtime.workflows.sequential_history import read_sequential_history

    with shell['s5fixture'](admitted=False, source_root=True) as f:
        _layout(shell, f.db, 'serial')
        target = f.source.id
        for count in range(62):
            # One source precedes the measurement series. Insert 32 smaller
            # keys, then 29 larger keys, always draining before the next Start.
            if count:
                _source(f, ('a' if count <= 32 else 'z') + f'-settled-{count:02}')
            stage = 'start'
            try:
                _batch(shell, f, f'serial-{count:02}')
                stage = 'finish'
                finish_run(shell, f)
                assert not f.conn.execute("SELECT 1 FROM workflow_seq_runs WHERE state!='finished'").fetchone()
                stage = 'consume'
                sid = f'serial-return-{count:02}'
                shell['s5newsession'](f, sid)
                notice, = shell['s5page'](f, sid, write=True)['notifications']
                assert notice['run_id'] == f.ids.run_id
                shell['s5consume'](f, sid, dict(action='workflow_wait',
                    consume_notifications=[notice['notification_id']]), lambda: dict(wait=True))
                f.db.update_task(f.source.id, status='completed', block_kind=None,
                                 completed_at=datetime.now(timezone.utc).isoformat())
                if count in (0, 4, 12, 32, 61):
                    stage = 'reopen'
                    with shell['s5reopen'](f) as reader:
                        keys = [r[0] for r in reader.execute(
                            'SELECT source_task_id FROM workflow_seq_source_wait_sets ORDER BY source_task_id')]
                        assert len(keys) == count + 1 and keys.index(target) == min(32, count)
                        consumed, = reader.execute(
                            'SELECT count(*) FROM workflow_seq_consumed_notifications').fetchone()
                        assert consumed == len(keys)
                        started = time.monotonic_ns()
                        history = read_sequential_history(reader, expected_org_slug='scratch')
                        assert len(history.run_ids) == len(keys)
                        print('SERIAL distinct finished', count, 'additional, rank', keys.index(target) + 1,
                              'complete read ns', time.monotonic_ns() - started, flush=True)
            except Exception as error:
                cause = error.__cause__
                meter = getattr(cause, 'allowance', None)
                print('SERIAL failure', count, stage, type(error).__name__, getattr(cause, 'dimension', None),
                      [getattr(meter, key, None) for key in ('accepted_rows', 'traversed', 'consumed', 'sql_steps')],
                      flush=True)
                raise


def _background_settings(shell: dict) -> SimpleNamespace:
    """Use only S5's private definition and settings, never its work or mail."""
    with shell['s5fixture'](admitted=False, source_root=True) as sample:
        rows = {}
        with sample.db._lock:
            for table, key in (('definitions', 's3-definition'), ('settings', 's3-settings'),
                               ('settings_operations', 's3-operation')):
                row, = sample.conn.execute(f'SELECT * FROM workflow_seq_{table} WHERE id=?', (key,))
                rows[table] = tuple(row)
        return SimpleNamespace(rows=rows, compiled=sample.compiled, command=sample.command,
                               remaining=sample.remaining)


def _initialize(shell: dict, home: Path, mode: str) -> None:
    runtime = RuntimeDir.init(home / 'runtime')
    runtimes.register(runtime.root)
    root = runtime.orgs_dir / 'scratch'
    shell['_seed_skeleton'](root, from_example=None)
    cap = 'max_revise_rounds: 1\n' if mode.endswith(':capped-child') else ''
    (root / 'org/config.yaml').write_text('reviewer_agents: []\n' + cap)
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
        _layout(shell, db, 'creation')
    if mode.endswith(':busy'):
        peer = runtime.orgs_dir / 'peer'
        shell['_seed_skeleton'](peer, from_example=None)
        paths = shell['OrgPaths'](peer)
        with closing(shell['initialize_fresh_org_database'](paths.db_path, expected_org_slug='peer')) as db:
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
    if f.scenario == 'spent':
        f.db.create_task_attribute_definition(type='string', key='label', name='Label')
    if f.scenario != 'legacy':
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
    elif task_id == getattr(f, 'outer', None):
        assert task.parent_task_id is None and agent == MANAGER and task.block_kind is None
        body['manager_self_evaluation'] = _assessment(binding, task_id, sid)
        if task.orchestration_step_count == 1:
            action = 'fanout'
            body['decision'] = dict(action='fanout', width_cap_ack=2, children=[
                dict(agent='s3_alt', prompt='First sibling'), dict(agent=MANAGER, prompt='Nested manager')])
        else:
            action = 'join'
            assert task.orchestration_step_count == 2 and task.active_fanout is None
            assert f.db.get_task(f.parent).status == 'completed'
            joins = [e['payload'] for e in f.db.get_audit_logs(task_id) if e['action'] == 'fanout_join']
            assert len(joins) == 1 and joins[0]['children_ids'] == [f.sibling, f.parent]
            assert f.sibling in prompt and f.parent in prompt
            body['decision'] = dict(action='done', summary='Joined both children')
    elif task_id == getattr(f, 'sibling', None):
        action = 'sibling'
        assert agent == 's3_alt' and task.parent_task_id == f.outer
    elif task_id == f.parent:
        assert task.team == 'engineering' and agent == MANAGER and task.block_kind is None
        if f.scenario == 'legacy':
            assert binding == dict(session_id=sid, mode='legacy_static')
        else:
            body['manager_self_evaluation'] = _assessment(binding, task_id, sid)
        f.source = task
        if hasattr(f, 'commits') and task.orchestration_step_count == getattr(f, 'step', -2) + 1:
            _live_claim(f, sid, binding)
            if f.scenario == 'nested':
                _outer_waiting(f)
            if f.scenario == 'refused-child':
                assert 'launch_refused: bounded_admission' in prompt
            if f.scenario in FAILED_CHILDREN:
                _prior_steps(f, prompt)
            if f.phase == 'collision' and f.scenario == 'live':
                f.at_input.set()
                await asyncio.wait_for(f.continue_input.wait(), 12)
            if f.phase == 'periodic':
                await _periodic(f)
                assert not f.queue._queue.qsize()
        action = f.actions.pop(0)
        if ((f.scenario == 'retry-child' and action in ('invalid-link', 'retry'))
                or (f.scenario == 'lineage-child' and action == 'remote-retry')):
            _pending_input(f, task, sid, binding, prompt)
        if action == 'causal':
            assert body['manager_self_evaluation']['what_not_to_escalate']['applicability'] == 'applies'
            body['decision'] = dict(action='escalate', reason=QUESTION)
        elif action == 'mail-start':
            body['decision'] = await shell['dr_compose'](f, count=2, overrides=dict(operation_key='later-start'))
        elif action == 'mail-wait':
            body['decision'] = await _mail_wait(f, sid, prompt)
        elif action == 'start':
            body['decision'] = await shell['dr_compose'](f)
        elif action == 'wait':
            notice, = f.conn.execute('SELECT run_id,notification_id FROM workflow_seq_inbox '
                                     'WHERE initiator_task_id=?', (f.parent,))
            assert notice[1] in prompt
            body['decision'] = dict(action='workflow_wait', run_ids=[notice[0]], consume_notifications=[notice[1]])
        elif action in ('delegate', 'missing-link', 'invalid-link', 'retry', 'over-depth', 'remote-retry'):
            if f.scenario in ('spent', 'later') and f.entries[-1][0] == 'causal':
                _pending_input(f, task, sid, binding, prompt, tagged=True)
            body['decision'] = dict(action='delegate', agent=WORKER, prompt='ordinary work')
            if f.scenario == 'spent':
                body['decision']['attributes'] = {'label': 'private'}
            if f.scenario == 'legacy':
                body['output_summary'] = json.dumps(body.pop('decision'))
            if action in ('over-depth', 'remote-retry'):
                body['decision']['revisit_of_task_id'] = f.too_far if action == 'over-depth' else f.remote
            if action == 'invalid-link':
                body['decision']['revisit_of_task_id'] = f.parent
            if action == 'retry':
                body['decision']['revisit_of_task_id'] = f.failed_child
        else:
            assert action == f.ending and task.orchestration_step_count == f.step + 1
            if f.phase != 'ordinary':
                assert f.snapshots.count(sid) == 1
                assert classify_task(f.db, task_id, org_slug='scratch').kind == 'seq_source_wait_set'
                with f.db.coherent_read_view() as conn:
                    page = sequential_initiator.delivered_page(conn, task_id, agent, sid)
                assert page == dict(notifications=[], cursor=None)
                assert f.pages[sid] == page
                rendered = prompt.split('Workflow events (stored delivery for this session):\n', 1)[1]
                # The executor gets role_guidance as an indented block scalar.
                delivery = json.loads(rendered.splitlines()[0])
                assert delivery['page'] == page
                assert not delivery['ordinary_outstanding'] and not delivery['unfinished_runs']
            if action == 'escalate':
                assert f.org.orchestrator._notifier is None
                assert task.parent_task_id is task.dispatched_from_thread_id is task.revisit_of_task_id is None
                assessment = body['manager_self_evaluation']
                assessment['what_to_escalate']['applicability'] = 'applies'
                assessment['what_not_to_escalate']['applicability'] = 'does_not_apply'
                f.assessment = assessment
                body['decision'] = dict(action=action, reason=QUESTION)
            else:
                body['decision'] = dict(action='done', summary='Ordinary work complete')
    elif task_id in f.children:
        assert agent == WORKER and task.parent_task_id == f.parent
        action = 'child'
        if f.phase == 'volume' and f.scenario in ('large', 'combined'):
            body['output_summary'] = 'w' * 65536
        if task_id == getattr(f, 'failed_child', None):
            body.update(status='blocked', confidence=0, output_summary='Private child blocker')
    else:
        visit, = f.conn.execute('SELECT * FROM workflow_seq_visits WHERE task_id=?', (task_id,))
        action = visit['node_id']
        assert binding is None and 'workflow-sequential-node-brief@2' in prompt
        assert (visit['principal'], visit['session_id'], visit['state']) == (agent, sid, 'running')
        run, = f.conn.execute('SELECT * FROM workflow_seq_runs WHERE id=?', (visit['run_id'],))
        assert (run['active_visit_id'], run['progress']) == (visit['id'], 'executing')
        if task_id == getattr(f, 'last_visit', None):
            f.last_sid = sid
            f.last_taken.set()
            await asyncio.wait_for(f.release_last.wait(), 15)
        body['output_summary'] = shell['s4bytes'](dict(format='workflow-sequential-callback@2',
            outcome=OUTCOMES[action], content_base64=base64.b64encode(b'{"synthetic":true}').decode(),
            findings=[])).decode()
    probe = f.scenario in ('manager-tail', 'child-tail') and action in ('delegate', 'child')
    if probe:
        await _active_producer(f, task_id, sid, 'input')
    response = await f.client.post(API + '/' + task_id + '/completion', headers=f.auth, json=body)
    assert response.status_code == 200, (action, response.status_code)
    f.clock.append(('report', task_id, time.monotonic_ns()))
    if hasattr(f, 'views') and task_id in f.children:
        f.sampling = True
    if probe:
        await _active_producer(f, task_id, sid, 'reported')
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


def _reader(f: Any) -> sqlite3.Connection:
    return sqlite3.connect(f.db_path.as_uri() + '?mode=ro', uri=True, timeout=0)


def _stage_volume(f: Any) -> None:
    """Commit the representative volume before the unassisted worker take."""
    from runtime.models import authority_policy_v2_attempt_id

    _, parent, sid, result_id = f.entries[-2]
    assert (parent, sid) == (f.parent, f.previous)
    binding = f.db.get_authority_policy_v2_session_binding(
        root_task_id=parent, manager_agent=MANAGER, manager_session_id=sid)
    assert binding and binding.team == 'engineering'
    attempt = authority_policy_v2_attempt_id(manager_agent=MANAGER, manager_session_id=sid,
        result_id=result_id, root_task_id=parent, team=binding.team)
    action = 'authority_policy_v2_result_stage'
    # Synthetic unrelated records confined to this private database.
    # Their content has no authority. The real result and binding stay intact.
    insert = "INSERT INTO audit_log(task_id,agent,action,payload,timestamp) VALUES (?,?,?,?,?)"
    totals = ('SELECT count(*),coalesce(sum(length(CAST(payload AS BLOB))),0),'
              'coalesce(max(length(CAST(payload AS BLOB))),0) FROM audit_log WHERE action=?')
    now = datetime.now(timezone.utc).isoformat()

    def foreign(index: int, size: int, damage: str) -> tuple:
        payload = dict(stage='admitted', attempt_id=f'attempt-{index}', result_id=1000000 + index,
            binding_id=f'binding-{index}', contract_id='synthetic', contract_version='v1',
            contract_digest='a' * 64, release_id='foreign', activation_id='activation', activation_epoch=1,
            selector_id='selector', assessment_digest='b' * 64, owner_attempt_id=f'owner-{index}',
            origin_boot_id='boot', finalization_state='unfinalized')
        scope, actor = f'foreign-{index}', 'other'
        if damage == 'conflict':
            payload['result_id'] = result_id
        elif damage == 'attempt':
            payload['attempt_id'] = attempt
        elif damage == 'binding':
            payload['binding_id'] = binding.binding_id
        elif damage in ('identity', 'both-columns', 'task-column', 'agent-column', 'other-session'):
            payload['manager_session_id'] = sid if damage != 'other-session' else sid + '-other'
            if damage in ('both-columns', 'task-column', 'other-session'):
                scope = parent
            else:
                payload['root_task_id'] = parent
            if damage in ('both-columns', 'agent-column', 'other-session'):
                actor = MANAGER
            else:
                payload['manager_agent'] = MANAGER
        elif damage == 'boolean':
            payload['result_id'] = True
        elif damage == 'float':
            payload['result_id'] = 1.0
        elif damage == 'nested':
            payload['extra'] = [{'text': 'valid'}]
        elif damage == 'order':
            payload = dict(reversed(payload.items()))
        prefix = {
            'duplicate': '{"result_id":0,',
            'same': '{"stage":"admitted",',
            'escaped': r'{"st\u0061ge":"admitted",',
            'nested-duplicate': '{"extra":{"k":1,"k":2},',
            'constant': '{"extra":NaN,',
            'malformed': '{"extra":,',
        }.get(damage, '{')
        text = prefix + json.dumps(payload)[1:]
        if damage == 'root':
            text = '[]'
        elif damage == 'bom':
            text = '\ufeff' + text
        elif damage == 'utf8':
            text = b'\xff'
        if isinstance(text, str):
            missing = size - len(text.encode())
            assert missing >= 0
            if damage == 'root':
                text += ' ' * missing
            else:
                padding = ('release_id', 'activation_id', 'selector_id', 'origin_boot_id', 'owner_attempt_id')
                for offset, key in enumerate(padding):
                    payload[key] += 'x' * (missing // len(padding) + int(offset < missing % len(padding)))
                text = ('\ufeff' if damage == 'bom' else '') + prefix + json.dumps(payload)[1:]
            assert len(text.encode()) == size
        else:
            text = text.ljust(size)
        return (scope, actor, action, text, now)

    with f.db._lock:
        assert not f.conn.in_transaction
        original = tuple(f.conn.execute(totals, (action,)).fetchone())
        added, added_bytes = 6869 - original[0], 6309334 - original[1]
        width, extra = divmod(added_bytes - 1024, added - 1)
        with f.conn:
            f.conn.executemany(insert, (foreign(i, width + int(i < extra), '') for i in range(added - 1))).close()
            with closing(f.conn.execute(insert, foreign(added - 1, 1024, ''))) as cursor:
                f.last = cursor.lastrowid
        assert not f.conn.in_transaction
        f.volumes = totals, (action,)
        assert tuple(f.conn.execute(*f.volumes).fetchone()) == (6869, 6309334, 1024)
        f.volume = (6869, 6309334, 1024)
        last, size = added - 1, 1024
        if f.scenario in ('growth', 'combined'):
            # Keep a distinct committed suffix through rediscovery, selection
            # and the actual claim. Only the fault probes may roll back.
            with f.conn:
                for last in range(added, added + 400):
                    with closing(f.conn.execute(insert, foreign(last, 918, ''))) as cursor:
                        f.last = cursor.lastrowid
            size = 918
            f.volume = (7269, 6309334 + 400 * size, 1024)
        assert not f.conn.in_transaction
        f.summary = 'w' * 65536 if f.scenario in ('large', 'combined') else 'Private return'
        with closing(_reader(f)) as reader:
            assert reader.execute(*f.volumes).fetchone() == f.volume
            assert reader.execute('SELECT output_summary FROM task_results WHERE task_id=?',
                                  (f.children[0],)).fetchall() == [(f.summary,)]
        print('VOLUME durable', f.volume, 'child summary', len(f.summary), flush=True)
        if f.scenario == 'combined':
            f.suffix = [foreign(last + n, 918, '') for n in range(1, 1325)]
        f.oracle = dict(task_id=parent, agent=MANAGER, result_id=result_id)
        f.samples = {name: foreign(last, size, name) for name in (
            'clean', 'conflict', 'attempt', 'binding', 'identity', 'both-columns', 'task-column', 'agent-column',
            'duplicate', 'same', 'escaped', 'nested-duplicate', 'malformed', 'boolean', 'float',
            'constant', 'root', 'bom', 'utf8', 'other-session', 'nested', 'order', 'exhaust')}
        with closing(f.conn.execute(
                "EXPLAIN QUERY PLAN SELECT id,typeof(payload),length(CAST(payload AS BLOB)) "
                "FROM audit_log INDEXED BY idx_audit_log_action "
                "WHERE action='authority_policy_v2_result_stage' ORDER BY id")) as cursor:
            plan = [row[3] for row in cursor]
        assert any('SEARCH audit_log USING INDEX idx_audit_log_action' in line for line in plan), plan
        print('VOLUME plan', plan, flush=True)
        print('VOLUME prefix', original, 'added', added, 'count/bytes/max', (6869, 6309334, 1024), flush=True)


def _volume_samples(f: Any, owner: Any = None, entry: Any = None, manager: Any = None) -> None:
    """Compare the actual selection and final fences to a separate native read."""
    from runtime.orchestrator.task_pause import DeferredRootPause
    stage = 'writer' if owner is not None else 'selection'
    task = f.db.get_task(f.parent)
    if owner is None:
        # The savepoint below is fixture-owned. Resolve the real roster before
        # taking that lock. The unassisted take uses its own ordinary lookup.
        from runtime.orchestrator.prompt_loader import load_agent_with_revision
        manager = load_agent_with_revision(f.org.orchestrator._paths, task.assigned_agent)
        assert manager is not None
    before = _watermark(f)
    attempts = _attempts(f)
    # These mutations affect only the private transaction. In particular, a
    # perfectly matching report and step must never stand in for the child.
    child = f.children[0]
    for name, key, update, cause in (
        ('parent-note', f.parent, "note='Delegated to s3_author (child=wrong)'", 'ordinary_child_owner'),
        ('child-brief', child, "brief=brief||'changed'", 'ordinary_child_ambiguous'),
        ('child-summary', child, "output_summary='changed'", 'ordinary_report_body'),
        ('child-team', child, "team='wrong'", 'ordinary_child_ambiguous'),
        ('child-assignment', child, "assigned_agent='s3_alt'", 'ordinary_child_ambiguous'),
        ('child-timeout', child, 'session_timeout_seconds=coalesce(session_timeout_seconds,0)+1',
         'ordinary_child_ambiguous'),
        ('child-retry', child, "revisit_of_task_id=id", 'ordinary_child_ambiguous'),
        # Keep the parent preparation fingerprint intact to reach the
        # dependency proof inside the writer on both corrupt wait lists.
        ('child-missing-job', child, "blocked_on_job_ids='[\"JOB-missing\"]'", 'ordinary_wait_missing'),
        ('child-invalid-jobs', child, "blocked_on_job_ids='{}'", 'ordinary_wait_invalid'),
    ):
        with f.db._lock:
            assert f.conn.in_transaction == (owner is not None)
            target = 'task_results' if name == 'child-summary' else 'tasks'
            column = 'task_id' if name == 'child-summary' else 'id'
            read = f'SELECT * FROM {target} WHERE {column}=?'
            original = tuple(f.conn.execute(read, (key,)).fetchone())
            f.conn.execute('SAVEPOINT dispatch_damage').close()
            try:
                with closing(f.conn.execute(f'UPDATE {target} SET {update} WHERE {column}=?', (key,))) as cur:
                    assert cur.rowcount == 1
                changed = f.conn.execute(read, (key,)).fetchone()
                assert tuple(changed) != original, ('unchanged dispatch input', stage, name)
                if name == 'child-timeout':
                    prior = original[changed.keys().index('session_timeout_seconds')]
                    assert changed['session_timeout_seconds'] == (prior or 0) + 1
                    print('TIMEOUT', stage, prior, '->', changed['session_timeout_seconds'], flush=True)
                f.sample = stage, name
                reached = len(f.probes)
                if owner is None:
                    assert not eligible(f.org.orchestrator, task, manager=manager)
                else:
                    try:
                        f.business(owner, entry, manager)
                    except DeferredRootPause:
                        pass
                    else:
                        raise AssertionError(('unexpected changed dispatch admission', name))
                assert f.probes[reached:] == [(0, 0, cause)], (name, f.probes[reached:])
                print('REFUSED before stage scan', stage, name, cause, flush=True)
            finally:
                f.sample = None
                f.conn.execute('ROLLBACK TO dispatch_damage').close()
                f.conn.execute('RELEASE dispatch_damage').close()
            assert tuple(f.conn.execute(read, (key,)).fetchone()) == original
            assert f.conn.in_transaction == (owner is not None)
        assert _watermark(f) == before and _attempts(f) == attempts
    for case, (scope, actor, action, raw, stamp) in f.samples.items():
        with f.db._lock:
            assert f.conn.in_transaction == (owner is not None)
            f.conn.execute('SAVEPOINT last_stage').close()
            try:
                f.conn.execute('UPDATE audit_log SET task_id=?,agent=?,payload=? WHERE id=?',
                               (scope, actor, raw, f.last)).close()
                assert tuple(f.conn.execute(*f.volumes).fetchone()) == f.volume
                if case == 'exhaust':
                    f.conn.executemany('INSERT INTO audit_log(task_id,agent,action,payload,timestamp) '
                        'VALUES (?,?,?,?,?)', f.suffix if f.scenario == 'combined' else
                        [(scope, actor, action, raw, stamp)] * 1324).close()
                native = authenticated_omitted_result(f.db, **f.oracle)
                assert (native is not None) == (case in ('clean', 'other-session', 'nested', 'order', 'exhaust'))
                f.sample = stage, case
                reached = len(f.probes)
                if owner is not None and (native is None or case == 'exhaust'):
                    # This is the real prepared invocation, after the healthy
                    # first read. Never pass a damaged result to the claim.
                    try:
                        f.business(owner, entry, manager)
                    except DeferredRootPause:
                        allowed = False
                    else:
                        raise AssertionError(('unexpected writer admission', case))
                else:
                    allowed = eligible(f.org.orchestrator, task, manager=manager, invocation=owner)
                assert len(f.probes) == reached + 1, ('wrong guard', stage, case)
                count, size, cause = f.probes[-1]
                if case == 'exhaust':
                    assert not allowed and cause in ('rows', 'work', 'bytes'), (count, cause)
                    assert f.volume[0] <= count < 8193
                    if f.scenario == 'combined':
                        # Pin the adjacent clean records on this exact ledger.
                        # Only the independent 7,269-stage corpus is durable.
                        assert cause == 'rows'
                        for n in (count + 1, count):
                            f.conn.execute('DELETE FROM audit_log WHERE action=? AND id IN '
                                '(SELECT id FROM audit_log WHERE action=? ORDER BY id LIMIT -1 OFFSET ?)',
                                (action, action, n)).close()
                            assert f.conn.execute(*f.volumes).fetchone()[0] == n
                            assert authenticated_omitted_result(f.db, **f.oracle) is not None
                            writes = f.conn.total_changes
                            f.sample = stage, 'boundary-' + str(n)
                            assert eligible(f.org.orchestrator, task, manager=manager, invocation=owner) == (n == count)
                            assert f.probes[-1] == (count, size, None if n == count else 'rows')
                            assert writes == f.conn.total_changes and attempts == _attempts(f)
                        print('ADJACENT', stage, 'accepted', count, 'refused', count + 1, cause, flush=True)
                else:
                    assert (count, size) == f.volume[:2], (stage, case, f.probes[-1])
                    assert allowed == (native is not None) and cause not in ('rows', 'work', 'bytes', 'deadline', 'sql')
                    if case in ('conflict', 'attempt', 'binding', 'identity', 'both-columns',
                                'task-column', 'agent-column', 'boolean', 'float'):
                        assert cause == 'ordinary_stage_conflict'
                    if case in ('duplicate', 'same'):
                        assert cause == 'ordinary_stage_duplicate'
                    if native is not None:
                        assert cause is None
                print('DIFFERENTIAL', stage, case, 'native', native is not None, 'admitted', allowed, flush=True)
            finally:
                f.sample = None
                f.conn.execute('ROLLBACK TO last_stage').close()
                f.conn.execute('RELEASE last_stage').close()
            assert tuple(f.conn.execute('SELECT task_id,agent,action,payload,timestamp FROM audit_log WHERE id=?',
                                        (f.last,)).fetchone()) == f.samples['clean']
            assert f.conn.in_transaction == (owner is not None)
    assert _watermark(f) == before and _attempts(f) == attempts
    f.sized.append(stage)


def _observe_volume(stack: ExitStack, f: Any) -> None:
    from runtime.orchestrator import ordinary_return
    from runtime.orchestrator.task_pause import TaskInvocation
    from runtime.workflows._read_exhaustion import ReadExhaustion
    f.business = TaskInvocation._business_uncommitted
    f.probes, f.actual, f.discovery = [], [], []
    f.sample = None
    check, decode = ordinary_return.check_omission, ordinary_return._stage

    def business(owner: Any, entry: Any, manager: Any = None) -> Any:
        if hasattr(f, 'samples') and owner.task.id == f.parent:
            assert manager is not None and f.db._lock._is_owned() and f.conn.in_transaction
            assert f.sized == ['selection'] and f.actual == ['selection']
            try:
                _volume_samples(f, owner, entry, manager)
            except Exception as exc:
                # Retire the genuine prelaunch owner through its native defer
                # path. _advance raises this exact failure after retirement.
                from runtime.orchestrator.task_pause import DeferredRootPause
                f.errors.append(exc)
                raise DeferredRootPause('private probe failed before claim') from exc
        return f.business(owner, entry, manager)

    def measured(db: Any, task: dict, budget: _ReadBudget, **kwargs: Any) -> tuple | None:
        if not hasattr(f, 'samples') or task['id'] != f.parent:
            try:
                return check(db, task, budget, **kwargs)
            except Exception as error:
                import traceback
                print('PREFIX check failed', type(error).__name__, getattr(error, 'code', None),
                      [(frame.name, frame.lineno) for frame in traceback.extract_tb(error.__traceback__)],
                      budget.accepted_rows, budget.traversed, budget.consumed, flush=True)
                raise
        assert f.db._lock._is_owned() and f.conn.in_transaction
        selection = 'writer' if 'writer' in f.sized else 'selection'
        if kwargs.get('repair') and not kwargs.get('invocation'):
            selection = 'rediscovery'
        label = f.sample or (selection, 'actual')
        count = size = statements = 0
        cause = None

        def observed(raw: str | bytes, meter: _ReadBudget, *decoder: json.JSONDecoder) -> dict:
            nonlocal count, size
            assert meter is budget
            count += 1
            size += len(raw if type(raw) is bytes else raw.encode())
            return decode(raw, meter, *decoder)

        def query(_: str) -> None:
            nonlocal statements
            statements += 1

        started = time.monotonic_ns()
        with patch.object(ordinary_return, '_stage', observed), f.db.observe_trace(query) as trace:
            try:
                identity = check(db, task, budget, **kwargs)
                assert identity and identity[3:5] == (f.parent, MANAGER)
                assert identity[6:9] == (f.step, f.previous, f.oracle['result_id'])
                assert identity[11][0] == f.children[0]
            except Exception as error:
                failure = error.__cause__
                cause = failure.dimension if isinstance(failure, ReadExhaustion) else getattr(
                    error, 'code', type(error).__name__)
                raise
            finally:
                f.probes.append((count, size, cause))
                print('OMISSION', *label, 'raw', count, size, 'rows/work/bytes/VM/sql/ns', budget.accepted_rows,
                      budget.traversed, budget.consumed, budget.sql_steps, statements, time.monotonic_ns() - started,
                      'remaining ms', int((budget.deadline - time.monotonic()) * 1000), 'cause', cause, flush=True)
                assert not trace.failed
        if f.sample is None:
            assert (count, size) == f.volume[:2]
            if selection == 'rediscovery':
                f.discovery.append(identity)
            else:
                f.actual.append(label[0])
        return identity

    stack.enter_context(patch.object(TaskInvocation, '_business_uncommitted', business))
    stack.enter_context(patch.object(ordinary_return, 'check_omission', measured))


def _live_claim(f: Any, sid: str, binding: dict) -> None:
    """The provider is still waiting for input to return. No POST for U yet."""
    assert sid != f.previous and f.inputs.count((f.parent, MANAGER, sid)) == 1
    assert f.handles[sid].poll() is None
    assert f.org.sessions.get_by_session(sid) == (f.parent, MANAGER)
    owner, = [v for v in f.commits if v.session_id == sid]
    assert owner.admitted and owner.attempt_committed and owner.owner == 'ordinary'
    assert owner.task.id == f.parent and owner.task.current_session_id == f.previous
    assert owner.task.orchestration_step_count == f.step and owner.task.block_kind == 'delegated'
    assert f.claims.count((f.parent, 'in_progress', 'delegated', f.step + 1)) == 1
    if f.phase == 'mail' and f.step == 6:
        assert 'ordinary_return' not in owner.metadata and f.delivered == [f.first_notice, f.second_notice]
    elif f.phase != 'ordinary' and (f.phase == 'volume' or f.deliveries or f.phase in ('periodic', 'boot')):
        item = owner.metadata['ordinary_return']
        if f.phase in ('collision', 'mail'):
            assert item is f.winner
        else:
            assert item is f.deliveries[-1]
        trace = [r for r in f.org.orchestrator._workflow_continuation._return_trace if r[0] == item.started]
        phases = [('select', 'repair' if item.repair else 'original', False)]
        if f.phase == 'collision' and f.scenario == 'pending' and not item.repair:
            phases.extend([('take', 'worker', False), ('worker', 'move', False)])
        phases.extend([('take', 'worker', False), ('writer', 'claimed', True)])
        assert [(r[1], r[2], r[4]) for r in trace if r[1] != 'put'] == phases, trace
        assert len([r for r in trace if r[1] == 'put']) == 1
        print('RETURN phases', f.mode, trace, flush=True)
        assert item.identity[3:8] == (f.parent, MANAGER, 'engineering', f.step, f.previous)
        assert item.identity[11][0] == f.children[-1]
        if f.scenario in ('spent', 'later'):
            assert item.identity[-1] == (f.receipt,)
            assert f.lineage_checks == ['selection', 'writer'] * (f.step - 3)
            assert (item.identity[8] == f.spawn[0]) == (f.step == 4)
            assert (item.identity[11][0] == f.spawn[1]) == (f.step == 4)
        if f.scenario in TERMINAL_RETURNS and f.phase == 'periodic':
            assert f.lineage_checks == ['selection', 'writer']
        if f.scenario == 'lineage-child':
            assert item.identity[11][-1] == f.lineage
            assert f.lineage_checks == ['selection', 'writer']
        if f.phase in ('collision', 'mail'):
            assert item.repair == f.expect_repair
            assert sum(d is item for d in f.deliveries) == 1 + int(f.scenario == 'pending' and not item.repair)
        elif f.phase == 'periodic' or f.phase == 'volume' and f.loss == 'drop':
            assert item.repair
            rounds = 2 if (f.scenario, f.step) in (('retry-child', 6), ('later', 5)) else 1
            assert [d.repair for d in f.deliveries] == [False, True] * rounds
            assert f.deliveries[-2].identity == item.identity
        else:
            assert item.repair == (f.phase == 'boot')
            assert len(f.deliveries) == 1
    with closing(_reader(f)) as reader:
        reader.execute('BEGIN')
        if f.phase == 'volume':
            assert reader.execute(*f.volumes).fetchone() == f.volume
            assert reader.execute('SELECT output_summary FROM task_results WHERE task_id=?',
                                  (f.children[0],)).fetchall() == [(f.summary,)]
            assert f.actual == ['selection', 'writer']
            if f.loss == 'drop':
                assert f.discovery and all(key == owner.metadata['ordinary_return'].identity for key in f.discovery)
            print('VOLUME committed at executor', f.actual, 'rediscovery', len(f.discovery), flush=True)
        task, = reader.execute('SELECT assigned_agent,team,status,block_kind,current_session_id,'
            'orchestration_step_count FROM tasks WHERE id=?', (f.parent,))
        assert task == (MANAGER, 'engineering', 'in_progress', None, sid, f.step + 1)
        if f.scenario == 'legacy':
            assert not reader.execute('SELECT 1 FROM authority_policy_v2_session_bindings').fetchone()
            assert binding == dict(session_id=sid, mode='legacy_static')
            summary, carrier = reader.execute('SELECT output_summary,decision_json FROM task_results '
                'WHERE session_id=?', (f.previous,)).fetchone()
            assert carrier is None and json.loads(summary) == dict(action='delegate', agent=WORKER, prompt='ordinary work')
            print('LEGACY summary delegate, no v2 binding', f.previous, flush=True)
        else:
            row, = reader.execute('SELECT binding_id,team,selector_id FROM authority_policy_v2_session_bindings '
                'WHERE root_task_id=? AND manager_agent=? AND manager_session_id=?', (f.parent, MANAGER, sid))
            assert row == (binding['binding_id'], 'engineering', binding['selector_id'])
        starts = [json.loads(raw) for raw, in reader.execute(
            "SELECT payload FROM audit_log WHERE task_id=? AND agent=? AND action='session_start' ORDER BY id",
            (f.parent, MANAGER))]
        assert len(starts) == f.step + 1 and starts[-1]['session_id'] == sid
        assert all(start['invocation_purpose'] == 'manager_decision' for start in starts)
        assert not reader.execute('SELECT 1 FROM task_results WHERE session_id=?', (sid,)).fetchone()
        assert not reader.execute('SELECT 1 FROM workflow_seq_inbox_deliveries WHERE session_id=?', (sid,)).fetchone()
        raw, = reader.execute('SELECT admission_journal_json FROM task_pause_controls WHERE root_task_id=?',
                              (getattr(f, 'outer', f.parent),)).fetchone()
        entry, = json.loads(raw)['entries']
        assert (entry['id'], entry['session_id'], entry['owner']) == (owner.identity, sid, 'ordinary')
        assert entry['phase'] in ('possible_launch', 'action_started', 'running')
    print('LIVE claim before POST', f.mode, f.step + 1, sid, entry['phase'], flush=True)


def _scale_observers(stack: ExitStack, f: Any) -> None:
    """Clock the serial child and manager. Keep SQL probes out of timing runs."""
    from runtime.orchestrator import canonical_roster, task_pause, workflow_continuation as bridge

    now = time.monotonic_ns
    update, audit = f.db.update_task, f.db.insert_audit_log_uncommitted

    def terminal(task_id: str, **kwargs: Any) -> Any:
        result = update(task_id, **kwargs)
        if task_id in f.children and kwargs.get('status') == 'completed':
            f.clock.append(('terminal', task_id, now()))
        return result

    def inserted(task_id: str, agent: str, action: str, *args: Any, **kwargs: Any) -> int:
        result = audit(task_id, agent, action, *args, **kwargs)
        if action == 'session_start' and task_id == getattr(f, 'parent', None):
            f.clock.append(('start_audit', task_id, now()))
        return result

    stack.enter_context(patch.object(f.db, 'update_task', terminal))
    stack.enter_context(patch.object(f.db, 'insert_audit_log_uncommitted', inserted))
    store = f.db._task_pause_store
    writer = store.writer

    def measured_writer(*args: Any, **kwargs: Any) -> Any:
        owner = kwargs.get('invocation')
        done = kwargs.get('committed')
        if (owner is not None and owner.commit_entered and kwargs.get('commit_guard') is not None and done is not None
                and owner.task.id == getattr(f, 'parent', None)):
            def after_commit() -> None:
                f.clock.append(('committed', owner.task.id, now()))
                done()

            kwargs['committed'] = after_commit
            if hasattr(f, 'views'):
                kwargs['commit_guard'] = timed('terminal', kwargs['commit_guard'])
        return writer(*args, **kwargs)

    stack.enter_context(patch.object(store, 'writer', measured_writer))
    if f.scenario.startswith('time-'):
        return

    # The outer operation owns the label. In particular the writer calls
    # eligible again and must account for its own fresh dependency view.
    local = threading.local()
    f.views, f.locks, f.plans = [], [], {}
    f.sampling = f.phase == 'boot'
    orch = f.org.orchestrator

    def label(target: Any, name: str, stage: str) -> None:
        call = getattr(target, name)

        def scoped(*args: Any, **kwargs: Any) -> Any:
            if not f.sampling or getattr(local, 'stage', None):
                return call(*args, **kwargs)
            local.stage = stage
            try:
                return call(*args, **kwargs)
            finally:
                local.stage = None

        stack.enter_context(patch.object(target, name, scoped))

    label(run_step, '_enqueue_parent_if_waiting', 'original')
    label(orch._workflow_continuation, 'wake', 'discovery')
    label(task_pause.TaskInvocation, '_commit_local', 'writer')
    label(orch._workflow_continuation, 'prompt_context', 'prompt')
    label(task_pause, 'eligible', 'eligibility')
    label(run_step, '_progress_passive_chain_owner', 'passive')
    for name in ('ordinary_children', 'ready', 'delegated_entry'):
        if hasattr(bridge, name):
            label(bridge, name, 'prepared')

    # Time only outer ownership. Do not take DB here, or record a nested
    # acquisition as a new wait. Delegate to the actual contexts unchanged.
    lock = f.db._lock
    acquire, release = lock.acquire, lock.release

    def acquired(*args: Any, **kwargs: Any) -> bool:
        stage = getattr(local, 'stage', None)
        if not stage or lock._is_owned():
            return acquire(*args, **kwargs)
        start = now()
        ok = acquire(*args, **kwargs)
        if ok:
            local.db = (stage, start, now())
        return ok

    def released() -> None:
        outer = getattr(local, 'db', None)
        release()
        if outer and not lock._is_owned():
            stage, start, held = outer
            local.db = None
            f.locks.append((stage, 'db', held - start, now() - held))

    stack.enter_context(patch.object(lock, 'acquire', acquired))
    stack.enter_context(patch.object(lock, 'release', released))

    @contextmanager
    def timed(name: str, guard: Any) -> Any:
        stage = getattr(local, 'stage', None)
        if not stage or getattr(local, name, False):
            with guard as value:
                yield value
            return
        start = now()
        with guard as value:
            held = now()
            setattr(local, name, True)
            try:
                yield value
            finally:
                setattr(local, name, False)
                f.locks.append((stage, name, held - start, now() - held))

    def guard_factory(target: Any, method: str, name: str) -> None:
        guard = getattr(target, method)

        def measured(*args: Any, **kwargs: Any) -> Any:
            context = guard(*args, **kwargs)
            return timed(name, context) if getattr(local, 'stage', None) else context

        stack.enter_context(patch.object(target, method, measured))

    guard_factory(canonical_roster, 'canonical_roster', 'roster')
    guard_factory(orch._sessions, 'binding_lease', 'binding')
    guard_factory(store, 'gate', 'root')
    move = f.db._team_move_coordinator
    gate = move.gate

    class MoveGate:
        def __getattr__(self, key: str) -> Any:
            return getattr(gate, key)

        def __enter__(self) -> Any:
            scope = timed('move', gate)
            if not hasattr(local, 'gates'):
                local.gates = []
            value = scope.__enter__()
            local.gates.append(scope)
            return value

        def __exit__(self, *args: Any) -> Any:
            return local.gates.pop().__exit__(*args)

    stack.enter_context(patch.object(move, 'gate', MoveGate()))

    original = bridge._observe_in_view
    create = _ReadBudget.__init__

    def ledger(meter: _ReadBudget, *args: Any, **kwargs: Any) -> None:
        create(meter, *args, **kwargs)
        if getattr(local, 'budgets', None) is not None:
            local.budgets.append(meter)

    def view(conn: sqlite3.Connection, db: Any, key: str, **kwargs: Any) -> Any:
        stage = getattr(local, 'stage', None)
        if not stage or key != f.parent or db is not f.db:
            return original(conn, db, key, **kwargs)
        assert conn is f.conn and lock._is_owned() and conn.in_transaction
        assert getattr(local, 'budgets', None) is None
        budgets = []
        factory = conn.row_factory
        statements = rows = payload = 0
        plans = f.plans.setdefault(stage, {})

        def query(sql: str) -> None:
            nonlocal statements
            statements += 1
            if sql.lstrip().split(None, 1)[0].upper() in ('SELECT', 'WITH'):
                plans[sql] = plans.get(sql, 0) + 1

        def row(cursor: sqlite3.Cursor, values: tuple) -> Any:
            nonlocal rows, payload
            rows += 1
            payload += sum(len(v.encode()) if isinstance(v, str) else len(v)
                           for v in values if isinstance(v, (str, bytes)))
            return factory(cursor, values) if factory else values

        trace = None
        local.budgets = budgets
        start = now()
        try:
            with db.observe_trace(query) as trace:
                conn.row_factory = row
                try:
                    return original(conn, db, key, **kwargs)
                finally:
                    conn.row_factory = factory
        finally:
            local.budgets = None
            end = now()
            assert trace is not None and not trace.failed and lock._is_owned()
            charges = [(b.accepted_rows, b.traversed, b.consumed, b.sql_steps,
                        int((b.deadline - end / 1e9) * 1000)) for b in budgets]
            f.views.append((stage, key, statements, rows, payload, end - start, charges))

    stack.enter_context(patch.object(_ReadBudget, '__init__', ledger))
    stack.enter_context(patch.object(bridge, '_observe_in_view', view))


def _scale_report(f: Any) -> None:
    """Explain actual private reads after worker retirement, outside timing."""
    import hashlib
    import re
    import resource
    from collections import Counter

    if not hasattr(f, 'views'):
        return
    f.sampling = False
    assert not f.db._lock._is_owned()
    with closing(_reader(f)) as reader:
        for stage, statements in f.plans.items():
            plans = Counter()
            for sql, count in statements.items():
                with closing(reader.execute('EXPLAIN QUERY PLAN ' + sql)) as plan:
                    for _, _, _, detail in plan:
                        if detail.startswith(('SCAN ', 'SEARCH ')):
                            plans[detail.split(' (')[0]] += count
                        if detail.startswith(('SCAN e USING ', 'SCAN workflow_coding_runs ')):
                            # Identify the actual statement behind a scan label
                            # without retaining the fixture's bound values.
                            shape = ' '.join(re.sub(r"'(?:''|[^'])*'", '?', sql).split())
                            print('KEY PLAN', f.mode, stage, count, detail,
                                  hashlib.sha256(shape.encode()).hexdigest(), flush=True)
            statements.clear()
            print('PLAN', f.mode, stage, json.dumps(plans, sort_keys=True), flush=True)
    print('COST', f.mode, json.dumps(dict(views=f.views, locks=f.locks,
          maxrss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)), flush=True)
    if any(kind == 'commit' and key == f.parent for kind, key, _ in f.clock):
        labels = Counter(row[0] for row in f.views)
        assert labels['eligibility'] and labels['prepared'] and labels['writer'], labels
        assert all(row[1] == f.parent for row in f.views)
        assert {'root', 'move', 'binding', 'db', 'terminal'} <= {
            name for stage, name, *_ in f.locks if stage == 'writer'}



def _observe_return(stack: ExitStack, f: Any) -> None:
    from runtime.orchestrator.task_pause import TaskInvocation
    from runtime.orchestrator import workflow_continuation
    from runtime.workflows import recovery
    f.claims, f.commits, f.tails, f.closures = [], [], [], []
    f.stages, f.evaluations, f.refusals = [], [], []
    f.examinations, f.owned = [], []
    f.sized = []
    if f.scale is not None and f.phase != 'reopen':
        _scale_observers(stack, f)
    if f.phase == 'volume':
        _observe_volume(stack, f)
    if f.phase == 'mail':
        _observe_mail_reads(stack, f)
    if f.scenario == 'recovered-child' and f.phase not in ('boot', 'reopen'):
        # The native consumed-owner callback is synchronous under DB.
        # Require uninterrupted earlier roster ownership for its nested reads,
        # released before the real queue put.
        roster = workflow_continuation._source_roster
        f.recovery_locks = []
        local = threading.local()

        @contextmanager
        def observed(db, task_id=None):
            initial = db._lock._is_owned()
            with roster(db, task_id) as held:
                if held and task_id == getattr(f, 'parent', None) and f.consumptions:
                    assert not initial
                    local.owned = True
                    try:
                        yield held
                    finally:
                        local.owned = False
                else:
                    yield held

        delivery = workflow_continuation.WorkflowContinuation.ordinary_delivery

        def locked(bridge, task_id, **kwargs):
            if kwargs.get('child_id') in f.children and task_id == f.parent:
                assert f.db._lock._is_owned() and local.owned and kwargs.get('manager') is not None
                f.recovery_locks.append('select')
            return delivery(bridge, task_id, **kwargs)

        publish = f.queue.enqueue_if_absent

        def put(slug, task_id, **kwargs):
            if f.recovery_locks == ['select'] and task_id == f.parent:
                assert not local.owned
                f.recovery_locks.append('put')
            return publish(slug, task_id, **kwargs)

        stack.enter_context(patch.object(workflow_continuation, '_source_roster', observed))
        stack.enter_context(patch.object(workflow_continuation.WorkflowContinuation, 'ordinary_delivery', locked))
        stack.enter_context(patch.object(f.queue, 'enqueue_if_absent', put))
    if f.scenario in ('lineage-child', 'spent', 'later') or (
            f.phase == 'periodic' and f.scenario in TERMINAL_RETURNS):
        from runtime.orchestrator.task_pause import DeferredRootPause
        business = TaskInvocation._business_uncommitted
        f.lineage_checks = []

        def late_lineage(owner, entry, manager=None):
            if owner.metadata.get('ordinary_return') is not None:
                try:
                    assert f.db._lock._is_owned() and f.conn.in_transaction and manager is not None
                    _dispatch_checks(f, owner.task, manager, owner, entry, business)
                except Exception as exc:
                    f.errors.append(exc)
                    raise DeferredRootPause('private lineage check failed') from exc
            return business(owner, entry, manager)

        stack.enter_context(patch.object(TaskInvocation, '_business_uncommitted', late_lineage))
    claim = f.db._try_claim_for_step_uncommitted
    commit = TaskInvocation._commit_local
    outer = f.org.workflow_sequential_dispatch.outer_settled
    read = f.db.terminal_worktree_raw_audit
    recover = recovery.recover_owned_task

    def owned(db: Any, queue: Any, slug: str, task_id: str, **kwargs: Any) -> bool:
        result = recover(db, queue, slug, task_id, **kwargs)
        if task_id == f.parent:
            f.owned.append((classify_task(db, task_id, org_slug=slug).kind, result))
        return result

    def examined(db: Any, task_id: str, **kwargs: Any) -> dict | None:
        value = observation(db, task_id, **kwargs)
        if value and task_id == getattr(f, 'parent', None):
            f.examinations.append((value['disposition'], value['pending'], value['has_unfinished'],
                                   value['ordinary_outstanding'], value['continuation_result_id']))
        return value

    def claimed(*args: Any, **kwargs: Any) -> bool:
        if f.phase == 'volume' and f.sized and args[0] == f.parent:
            assert f.db._lock._is_owned() and f.conn.in_transaction
            assert f.actual == ['selection', 'writer']
            assert tuple(f.conn.execute(*f.volumes).fetchone()) == f.volume
        won = claim(*args, **kwargs)
        if won:
            assert f.conn.in_transaction
            f.claims.append(args)
        return won

    def committed(owner: Any, ctx: Any = None) -> bool:
        won = commit(owner, ctx)
        if won:
            f.commits.append(owner)
            f.clock.append(('commit', owner.task.id, time.monotonic_ns()))
        return won

    def settled(owner: Any, **kwargs: Any) -> Any:
        f.tails.append((owner, kwargs))
        f.clock.append(('release', owner.task.id, time.monotonic_ns()))
        return outer(owner, **kwargs)

    def window(task_id: str) -> list[tuple]:
        with closing(_reader(f)) as reader:
            return reader.execute('SELECT id,coalesce(length(CAST(payload AS BLOB)),0) FROM audit_log '
                                  'WHERE task_id=? ORDER BY id DESC LIMIT 65', (task_id,)).fetchall()

    def closure(task_id: str) -> list[dict]:
        if task_id != getattr(f, 'parent', None):
            return read(task_id)
        before = window(task_id)
        observed = []
        factory = f.conn.row_factory

        def observe(cursor: sqlite3.Cursor, values: tuple) -> Any:
            if tuple(item[0] for item in cursor.description) == ('id', 'payload_bytes'):
                observed.append(values)
            return factory(cursor, values) if factory else values

        # The real reader owns the connection lock throughout this call.
        assert f.db._lock._is_owned()
        f.conn.row_factory = observe
        try:
            return read(task_id)
        except ValueError as error:
            f.closures.append((before, observed, window(task_id), str(error)))
            raise
        finally:
            f.conn.row_factory = factory

    advance = f.db._advance_v2_attempt_stage_uncommitted
    evaluation = f.db.get_authenticated_authority_policy_v2_consumed_evaluation
    refuse = f.db.finalize_authority_policy_v2_attempt_refusal

    def stage(attempt: Any, new_stage: str) -> None:
        advance(attempt, new_stage)
        f.stages.append((attempt.result_id, new_stage))

    def evaluated(**kwargs: Any) -> Any:
        result = evaluation(**kwargs)
        f.evaluations.append((kwargs, result))
        return result

    def refused(**kwargs: Any) -> Any:
        result = refuse(**kwargs)
        f.refusals.append(result)
        return result

    stack.enter_context(patch.object(f.db, '_try_claim_for_step_uncommitted', claimed))
    stack.enter_context(patch.object(workflow_continuation, 'observation', examined))
    if f.phase == 'boot':
        stack.enter_context(patch.object(recovery, 'recover_owned_task', owned))
    stack.enter_context(patch.object(TaskInvocation, '_commit_local', committed))
    stack.enter_context(patch.object(f.org.workflow_sequential_dispatch, 'outer_settled', settled))
    stack.enter_context(patch.object(f.db, 'terminal_worktree_raw_audit', closure))
    stack.enter_context(patch.object(f.db, '_advance_v2_attempt_stage_uncommitted', stage))
    stack.enter_context(patch.object(f.db, 'get_authenticated_authority_policy_v2_consumed_evaluation', evaluated))
    stack.enter_context(patch.object(f.db, 'finalize_authority_policy_v2_attempt_refusal', refused))
    orch = f.org.orchestrator
    f.notified = stack.enter_context(patch.object(orch, 'notify_escalated', wraps=orch.notify_escalated))
    f.followup = stack.enter_context(patch.object(run_step, '_maybe_post_thread_escalation',
                                                 wraps=run_step._maybe_post_thread_escalation))
    f.consume = stack.enter_context(patch.object(run_step, '_consume_completion_report_body',
                                                wraps=run_step._consume_completion_report_body))
    f.batch = stack.enter_context(patch.object(run_step, '_root_worktree_batch', wraps=run_step._root_worktree_batch))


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
    f.deliveries = []
    f.drop = False
    f.inputs, f.handles, f.pages = [], {}, {}
    f.clock = []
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
    if f.mode not in (*RECOVERY_CASES, 'linked'):
        _observe_return(stack, f)

    async def gated_get() -> tuple:
        await f.permits.acquire()
        item = await get()
        f.clock.append(('take', item[1], time.monotonic_ns()))
        f.takes.append(item[1])
        delivery = (item[2] or {}).get('ordinary_return')
        if delivery is not None:
            assert item[1] == f.parent
            assert not queue.ordinary_pending(item[0], item[1], delivery)
            f.deliveries.append(delivery)
            print('DELIVERY', f.mode, 'repair', delivery.repair, 'N/S/R', delivery.identity[6:9],
                  'child', delivery.identity[11][0], 'generation', delivery.identity[12], flush=True)
        return item

    def trace_put(item: tuple) -> None:
        put(item)
        f.clock.append(('put', item[1], time.monotonic_ns()))
        f.puts.append(item[1])

    async def dispatch(dispatcher: Any, item: tuple) -> None:
        if f.drop:
            # A single lost handoff, strictly after tracked removal and before
            # native submission. Never replace the lost item from the fixture.
            f.drop = False
            f.dropped = (item[:2], dict(queue._pending_counts), queue._queue.qsize(),
                         len(queue._admission_reservations), len(queue._native_publication_puts))
            queue._queue.task_done()
        else:
            await consume(dispatcher, item)
        f.retired.put_nowait(item[1])

    def spawn(*args: Any, **kwargs: Any) -> Any:
        if f.scenario == 'spent':
            _failed_spawn(f, delegate, args, kwargs)
        outcome = delegate(*args, **kwargs)
        if f.scenario == 'spent':
            from runtime.infrastructure.db.tasks import LostClaim
            before = _watermark(f)
            assert isinstance(delegate(*args, **kwargs), LostClaim)
            assert _watermark(f) == before
        assert isinstance(outcome, Committed)
        f.children.extend(outcome.child_ids)
        if f.scenario in FAILED_CHILDREN or f.scenario in ('lineage-child', 'spent', 'later'):
            key, = outcome.child_ids
            claim = kwargs['expected_claim']
            with closing(_reader(f)) as reader:
                reader.execute('BEGIN')
                identity, = reader.execute('SELECT assigned_agent,current_session_id,orchestration_step_count,'
                    'block_kind,note,revision_count FROM tasks WHERE id=?', (f.parent,))
                assert identity == (MANAGER, claim.current_session_id, claim.step, 'delegated',
                                    f'Delegated to {WORKER} (child={key})', claim.revision + kwargs['revision_delta'])
                child, = reader.execute('SELECT parent_task_id,status,revisit_of_task_id FROM tasks WHERE id=?', (key,))
                prior = f.remote if f.scenario == 'lineage-child' else getattr(f, 'failed_child', None)
                assert child == (f.parent, 'pending', prior)
                # The capped fixture alone delegates before Start. Otherwise
                # the finished structural carrier precedes the ordinary worker.
                if f.scenario == 'later':
                    first, = reader.execute("SELECT id,assigned_agent FROM tasks WHERE parent_task_id=? "
                        "AND status IN ('completed','failed') ORDER BY created_at,id LIMIT 1", (f.parent,))
                    f.first_child = first
                    f.revisions = (claim.revision, kwargs['revision_delta'], identity[-1])
                else:
                    assert kwargs['revision_delta'] == int(f.scenario == 'capped-child' and len(f.children) == 2)
                if f.scenario in ('spent', 'later') and len(f.children) == 1:
                    assert reader.execute('SELECT spending_result_id,decision_state FROM '
                        'authority_policy_v2_continue_envelopes').fetchall() == [(claim.result_row_id, 'claimed')]
                    f.spawn = claim.result_row_id, key
                print('SPAWN committed', f.mode, claim.step, claim.result_row_id, key,
                      'revision', claim.revision, identity[-1], 'cap', kwargs['revision_cap'], flush=True)
        return outcome

    def observe_snapshot(conn: Any, parent: str, agent: str, sid: str, **kwargs: Any) -> Any:
        assert conn.in_transaction
        result = snapshot(conn, parent, agent, sid, **kwargs)
        f.snapshots.append(sid)
        f.pages[sid] = result
        return result

    def provider(cmd: Any, workspace: Path, session_id: str, timeout_seconds: int, **kwargs: Any) -> ExecutorResult:
        from runtime.adapters.codex import CodexAdapter
        from runtime.orchestrator.executors import CodexExecutor
        try:
            task, agent = f.org.sessions.get_by_session(session_id)
            f.inputs.append((task, agent, session_id))
            f.clock.append(('executor', task, time.monotonic_ns()))
            if hasattr(f, 'views') and task == f.parent:
                f.sampling = False
            handle = kwargs['running'].process
            f.handles[session_id] = handle
            assert Path(cmd[0]) == Path(os.environ['HAPPYRANCH_DAEMON_HOME']) / 'private-codex'
            assert handle.poll() is None
            if f.scenario == 'executor-child' and task == getattr(f, 'failed_child', None):
                return ExecutorResult(success=False, duration_seconds=1, session_id=session_id, returncode=7,
                                      provider_launched=True)
            linked = f.mode == 'linked'
            recovered = f.scenario == 'recovered-child' and task in f.children
            worker = recovered or f.phase == 'ordinary' and (task in f.children or linked)
            recovery = f.org.sessions.is_recovery_session(task, agent, session_id)
            usage = None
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
                    assert (recovered or f.mode in ('resume', 'pause')) and f.origin != session_id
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
                elif recovered or f.mode in RECOVERY_CASES:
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
    stack.enter_context(patch('runtime.orchestrator.executors._run_command', provider))
    f.child_wake = stack.enter_context(patch.object(run_step, '_enqueue_parent_if_waiting',
        wraps=run_step._enqueue_parent_if_waiting))
    f.publish = stack.enter_context(patch.object(run_step, '_enqueue_task_generation_aware',
        wraps=run_step._enqueue_task_generation_aware))
    continuation = f.org.orchestrator._workflow_continuation
    if f.scenario in ('retry-child', 'lineage-child', 'spent', 'later'):
        context = continuation.prompt_context
        page = sequential_initiator.delivered_page
        f.builds, f.reads = [], []

        def read(conn, task_id, principal, session_id):
            f.reads.append((task_id, principal, session_id))
            return page(conn, task_id, principal, session_id)

        def build(task, **kwargs):
            start = len(f.reads)
            with closing(_reader(f)) as reader:
                state, = reader.execute('SELECT status,current_session_id FROM tasks WHERE id=?', (task.id,))
            text = context(task, **kwargs)
            if task.id == f.parent and task.status == 'pending' and task.current_session_id:
                f.builds.append((task.current_session_id, state, f.reads[start:], text))
            return text

        stack.enter_context(patch.object(sequential_initiator, 'delivered_page', read))
        stack.enter_context(patch.object(continuation, 'prompt_context', build))
    wake = continuation.wake
    f.wake_reads = []

    def observed_wake(task_id: str, **kwargs: Any) -> bool | None:
        before = len(getattr(f, 'examinations', ()))
        answer = wake(task_id, **kwargs)
        if task_id == getattr(f, 'parent', None) and hasattr(f, 'examinations'):
            f.wake_reads.append((answer, f.examinations[before:]))
        return answer

    f.wake = stack.enter_context(patch.object(continuation, 'wake', wraps=observed_wake))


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
    if f.scale is not None:
        f.clock.append(('permit', queue._queue._queue[0][1], time.monotonic_ns()))
    f.permits.release()
    task_id = await asyncio.wait_for(f.retired.get(), 45)
    if f.errors:
        raise f.errors[0]
    _idle(f)
    if len(f.entries) != before + int(not drop):
        task = f.db.get_task(task_id)
        print('UNEXPECTED retirement', action, task.status, task.orchestration_step_count,
              'inputs', len(f.inputs), 'results', len(f.entries), flush=True)
        for event in f.db.get_audit_logs(task_id):
            if event['action'] == 'task_native_launch_boundary' and event['payload']['kind'] == 'refused':
                print('REFUSED', event['payload']['disposition'], event['payload']['first_cause'],
                      event['payload']['refusal'], flush=True)
    assert len(f.entries) == before + int(not drop), (action, task_id, f.db.get_task(task_id).status)
    if drop:
        assert task_id == f.parent
        assert f.dropped == (('scratch', f.parent), {}, 0, 0, 0)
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


async def _retired(f: Any) -> list[dict]:
    await asyncio.wait_for(f.queue._queue.join(), 5)
    _idle(f)
    assert not f.queue._pending_counts and not f.queue._queue.qsize()
    assert not getattr(f.queue, '_pending_deliveries', {})
    assert f.puts == f.takes, (f.puts, f.takes)
    # A retired worker and an empty live tracker can still leave a durable
    # unknown after outer cleanup. Require the original producers to be clear.
    with f.db.coherent_read_view() as conn:
        control = f.db._task_pause_store.row_uncommitted(getattr(f, 'outer', f.parent))
        assert control is not None
        entries = control['journal']['entries']
        retained = [(entry['task_id'], entry['phase']) for entry in entries]
        rows, size = conn.execute(
            'SELECT count(*),sum(length(CAST(payload AS BLOB))) FROM audit_log WHERE task_id=?',
            (f.parent,)).fetchone()
        if retained:
            print('Root audit counts', dict(conn.execute(
                'SELECT action,count(*) FROM audit_log WHERE task_id=? GROUP BY action',
                (f.parent,)).fetchall()), flush=True)
    print('DRAIN', f.phase, 'root audit rows/bytes', rows, size, 'retained', retained, flush=True)
    return entries


async def _drained(f: Any) -> None:
    assert not await _retired(f)


def _settled(f: Any, sid: str, *, retained: bool = False) -> dict:
    (invocation, tail), = [item for item in f.tails if item[0].session_id == sid]
    assert invocation.admitted and not invocation.unsettled
    assert f.handles[sid].poll() is not None
    capture = invocation.native_terminal_capture
    assert capture['cleanup_error'] is None
    receipt = capture['receipt']
    assert receipt['quiescent'] and receipt['backend'] != 'passthrough' and not receipt['survivors']
    assert receipt['cleanup_status'] != 'incomplete'
    close, release = tail['close_disposition'], tail['release_disposition']
    assert close['invocation'] == tail['native_entry']
    assert close['invocation']['id'] == release['owner_id'] == invocation.identity
    assert release['session_id'] == sid and release['task_id'] == invocation.task.id
    assert release['possible_launch'] and release['quiescent'] and not release['owner_live']
    assert tail['failed'] is release['cleanup_failed'] is retained
    assert close['removed'] is release['removed'] is (not retained)
    assert tail['cleanup'].kind == ('unknown' if retained else 'safe')
    if not retained:
        assert tail['native_entry']['phase'] == 'result_processing'
        assert invocation.identity not in f.org.orchestrator._team_moves._reservations
    return tail


async def _retained_done(f: Any, sid: str) -> None:
    entry, = await _retired(f)
    tail = _settled(f, sid, retained=True)
    assert entry == tail['native_entry']
    assert (entry['task_id'], entry['agent'], entry['session_id'], entry['owner'], entry['phase']) == (
        f.parent, MANAGER, sid, 'ordinary', 'unknown')
    assert entry['context']['execution_unknown'] and entry['context']['producer_settled']
    assert entry['fingerprint']['session_id'] == f.previous and entry['fingerprint']['count'] == f.step
    cleanup = tail['cleanup']
    assert cleanup.reason == 'cleanup_or_report_unsettled' and not cleanup.receipts and not cleanup.processes
    assert any(cleanup.reason in line for line in entry['context']['cleanup']['suffix_lines'])
    assert entry['id'] in f.org.orchestrator._team_moves._reservations
    before, actual, after, reason = f.closures[0]
    assert len(f.closures) == 1 and reason == 'prior_audit_closure_incomplete'
    assert before == actual == after and len(actual) == 65 and sum(size for _, size in actual) <= 262144
    # A losing worker may retire after the winner with an empty batch.
    transition, = (f.winning_batch if f.phase == 'collision' else f.batch.call_args).args[1]
    assert transition.attempted and transition.writer == '_complete'
    assert transition.before['status'] == 'in_progress' and transition.after['status'] == 'completed'
    for row in (transition.before, transition.after):
        assert row['parent_task_id'] is None and row['created_at'] == transition.before['created_at']
        assert (row['id'], row['assigned_agent'], row['current_session_id'], row['orchestration_step_count']) == (
            f.parent, MANAGER, sid, f.step + 1)
    assert not any(r['action'].startswith('root_worktree_reconciliation_') for r in f.db.get_audit_logs(f.parent))
    print('D applied, retained UNKNOWN', len(actual), sum(size for _, size in actual), reason, flush=True)


def _escalated(f: Any, sid: str, result_id: int) -> None:
    tail = _settled(f, sid)
    assert not f.closures and tail['cleanup'].reason == 'no_action'
    batch = f.winning_batch if f.phase == 'collision' else f.batch.call_args
    assert not batch.args[1] and f.org.orchestrator._notifier is None
    f.notified.assert_called_once_with(task_id=f.parent, agent=MANAGER, reason=QUESTION, last_summary='Private return')
    f.followup.assert_called_once_with(f.org.orchestrator, f.parent, reason=QUESTION)
    stages = ['claimed', 'claim_audited', 'evaluated', 'evaluation_audited', 'consumed', 'consumed_audited']
    assert [s for rid, s in f.stages if rid == result_id] == stages
    (request, proof), = [(req, value) for req, value in f.evaluations if req['result_id'] == result_id]
    assert (proof.root_task_id, proof.manager_agent, proof.manager_session_id, proof.result_id) == (
        f.parent, MANAGER, sid, result_id)
    assert proof.outcome == 'escalate_applies' and proof.diagnostic_code is None
    assert json.loads(proof.what_to_escalate_json) == f.assessment['what_to_escalate']
    assert json.loads(proof.what_not_to_escalate_json) == f.assessment['what_not_to_escalate']
    outcome, = [item for item in f.refusals if item.attempt_id == proof.attempt_id]
    assert (outcome.status, outcome.task_disposition, outcome.refusal_code) == (
        'refused', 'escalated', 'policy_no_continue')
    assert proof.attempt_id not in f.db._v2_live_attempt_owners
    with closing(_reader(f)) as reader:
        row, = reader.execute('SELECT stage,finalization_state,refusal_code,binding_id,origin_boot_id,owner_attempt_id '
            'FROM authority_policy_v2_attempts WHERE result_id=? AND attempt_id=?', (result_id, proof.attempt_id))
        assert row == ('consumed_audited', 'refused', 'policy_no_continue', proof.binding_id,
                       request['origin_boot_id'], request['owner_attempt_id'])
        joined, = reader.execute('SELECT p.permission_surface_digest,e.outcome,e.diagnostic_code FROM '
            'authority_policy_v2_candidates c JOIN authority_policy_v2_pins p USING(candidate_id,claim_key,attempt_id,'
            'result_id,binding_id) JOIN authority_policy_v2_evaluations e USING(candidate_id,claim_key,attempt_id,'
            'result_id,binding_id) WHERE c.candidate_id=? AND c.result_id=?', (proof.candidate_id, result_id))
        assert joined[0] and joined[1:] == ('escalate_applies', None)
        assert [r[0] for r in reader.execute('SELECT event FROM authority_policy_v2_candidate_audit '
            'WHERE result_id=? AND candidate_id=? ORDER BY id', (result_id, proof.candidate_id))] == [
                'claimed', 'evaluated', 'consumed', 'refused']
        audits = [json.loads(r[0]) for r in reader.execute(
            "SELECT payload FROM audit_log WHERE action='authority_policy_v2_result_stage' ORDER BY id")]
        assert [a['stage'] for a in audits if a['attempt_id'] == proof.attempt_id] == [
            'admitted', 'claim_audited', 'evaluation_audited', 'consumed_audited', 'refused']
        if f.scenario in ('spent', 'later'):
            _applied_receipt(f, reader)
        else:
            assert not reader.execute('SELECT 1 FROM authority_policy_v2_root_dispatch').fetchone()
        assert not reader.execute('SELECT 1 FROM jobs').fetchone()
    print('E applied, policy_no_continue, release removed', result_id, flush=True)


def _prior_steps(f: Any, prompt: str) -> None:
    with closing(_reader(f)) as reader:
        children = reader.execute('SELECT id,assigned_agent,brief,status,revisit_of_task_id,note FROM tasks '
                                  'WHERE parent_task_id=? ORDER BY created_at,id', (f.parent,)).fetchall()
        for i, (key, agent, brief, status, prior, note) in enumerate(children, 1):
            result = reader.execute('SELECT verdict FROM task_results WHERE task_id=? ORDER BY id DESC LIMIT 1',
                                    (key,)).fetchone()
            verdict = result[0] if result and result[0] else '(none)'
            expected = (f'**Step {i}** [{agent or "unknown"}] delegate [{key}]: {brief[:100]} -- '
                        f'task_id={key}; status={status}; verdict={verdict}; revisit_of_task_id={prior or "(none)"}; '
                        f'reason={note or "(no summary)"} ({"OK" if status == "completed" else "FAILED"})')
            # The executor receives role_guidance as a YAML block scalar,
            # including the second line of the structural carrier's brief.
            rendered = '\n'.join('    ' + line for line in expected.splitlines())
            assert prompt.count(rendered) == 1, (key, status, i, prompt.count(rendered))
    print('PRIOR complete', f.mode, len(children), flush=True)


def _parked(f: Any) -> None:
    task = f.db.get_task(f.parent)
    assert (task.status.value, task.block_kind.value, task.assigned_agent, task.team,
            task.orchestration_step_count, task.current_session_id) == (
                'in_progress', 'delegated', MANAGER, 'engineering', f.step, f.previous)
    if f.scenario in FAILED_CHILDREN:
        assert f.db.get_task(f.children[-1]).status.value == 'failed'
    else:
        assert f.db.get_task(f.children[0]).status.value == 'completed'
    value = observation(f.db, f.parent)
    assert value['disposition'] == 'pending' and not value['pending'] and not value['has_unfinished']
    assert not value['ordinary_outstanding'] and value['continuation_result_id'] is None
    # The fixture's own control read is not a prepared worker observation.
    if hasattr(f, 'views'):
        with patch.object(f, 'sampling', False):
            assert eligible(f.org.orchestrator, task)
    else:
        assert eligible(f.org.orchestrator, task)
    assert f.conn.execute('SELECT count(*) FROM workflow_seq_consumed_notifications').fetchone()[0] == 1 + f.background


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


async def _active_producer(f: Any, key: str, sid: str, phase: str) -> None:
    current = f.db.get_task(key)
    assert current.status == 'in_progress' and current.current_session_id == sid
    # A successful completion route clears the tracker while the provider
    # is still live. This is not proof that its outer custody has settled.
    tracked = f.org.sessions.get_by_session(sid)
    assert tracked == ((key, current.assigned_agent) if phase == 'input' else None)
    assert f.handles[sid].poll() is None
    with closing(_reader(f)) as reader:
        n, = reader.execute('SELECT count(*) FROM task_results WHERE task_id=? AND session_id=?',
                            (key, sid)).fetchone()
        assert n == int(phase == 'reported')
    state = _watermark(f)
    attempts = _attempts(f)
    await _periodic(f)
    _no_entry(f, state, attempts, takes=0)
    print('PRODUCER live', key, phase, 'tracked', tracked is not None, 'results', n, flush=True)


async def _producer_tail(f: Any) -> None:
    from runtime.orchestrator.task_pause import TaskInvocation
    parent = f.scenario == 'manager-tail'
    key = f.parent if parent else f.children[0]
    bridge = f.org.orchestrator._workflow_continuation
    loop = asyncio.get_running_loop()
    close = TaskInvocation.close
    arrived = [asyncio.Event(), asyncio.Event()]
    proceed = [threading.Event(), threading.Event()]
    held = []

    def pause(owner: Any, stage: int) -> None:
        assert not f.db._lock._is_owned() and not owner.orch._team_moves.gate._is_owned()
        loop.call_soon_threadsafe(arrived[stage].set)
        assert proceed[stage].wait(30)

    def gated(owner: Any, **kwargs: Any) -> dict:
        if owner.task.id != key:
            return close(owner, **kwargs)
        held.append(owner)
        pause(owner, 0)
        outcome = close(owner, **kwargs)
        assert outcome['removed']
        pause(owner, 1)
        return outcome

    with patch.object(TaskInvocation, 'close', gated):
        try:
            f.permits.release()
            await asyncio.wait_for(arrived[0].wait(), 20)
            owner, = held
            if f.errors:
                raise f.errors[0]
            if parent:
                # Let the child actually finish while the manager's own close
                # is still outstanding. The original wake keeps its fast path.
                assert f.entries[-1][:2] == ('delegate', key)
                f.publish.reset_mock()
                f.child_wake.reset_mock()
                f.wake.reset_mock()
                f.permits.release()
                assert await asyncio.wait_for(f.retired.get(), 20) == f.children[0]
                if f.errors:
                    raise f.errors[0]
                _settled(f, f.entries[-1][2])
            original = _queued_return(f)
            assert not original.repair and original.identity[11][0] == f.children[0]
            assert f.db.get_task(f.children[0]).status == 'completed'
            for stage in (0, 1):
                await asyncio.wait_for(arrived[stage].wait(), 10)
                assert not f.org.sessions.iter_active() and not f.db._task_pause_store._live
                assert f.handles[owner.session_id].poll() is not None
                assert owner.native_terminal_capture['receipt']['quiescent']
                assert owner.orch._team_moves._reservations[owner.identity] is owner.move_reservation
                assert all(owner.move_reservation.repository_obligations.values())
                state = _watermark(f)
                assert [e['id'] for e in state['journal']] == ([] if stage else [owner.identity])
                attempts = _attempts(f)
                start = time.monotonic_ns()
                await _periodic(f)
                records = [r for r in bridge._return_trace if r[0] >= start]
                assert records and all(r[1:3] == ('select', 'producer') for r in records), records
                _no_entry(f, state, attempts, takes=0)
                assert _queued_return(f) is original
                print('PRODUCER blocked repair', key, 'closed', stage, 'observations', len(records), flush=True)
                proceed[stage].set()
        finally:
            for gate in proceed:
                gate.set()
            assert await asyncio.wait_for(f.retired.get(), 30) == key
    _idle(f)
    assert not f.errors and f.entries[-1][:2] == ('child', f.children[0])
    _settled(f, owner.session_id)
    assert _queued_return(f) is original


def _outer_waiting(f):
    outer, sibling, task = (f.db.get_task(key) for key in (f.outer, f.sibling, f.parent))
    assert task.task_type == 'task' and task.parent_task_id == sibling.parent_task_id == f.outer
    assert sibling.status == 'completed' and outer.orchestration_step_count == 1
    assert outer.status == 'in_progress' and outer.block_kind == 'delegated'
    assert json.loads(outer.active_fanout)['children_ids'] == [f.sibling, f.parent]
    assert not any(e['action'] == 'fanout_join' for e in f.db.get_audit_logs(f.outer))
    assert not any(item[1] == f.outer for item in f.queue._queue._queue)


async def _refusals(f, key):
    from runtime.infrastructure.task_pause_controls import JournalCapacity
    from runtime.orchestrator import launch_refusals
    from runtime.orchestrator.orchestrator import WorkspaceNotInitialized

    manager = key == f.parent
    prepared = f.scenario == 'manager-prepared'
    limit = 1 if prepared else 3
    before = _watermark(f)
    attempts = []
    settle = launch_refusals.settle_refusal
    orch = f.org.orchestrator
    store = f.db._task_pause_store

    current = launch_refusals._current
    gates = []
    tails = []
    active = []
    terminal = run_step._fail_terminal_tail

    @contextmanager
    def view(invocation):
        assert not f.db._lock._is_owned() and not active
        with manager_view(invocation) as evidence:
            assert evidence is not None
            active.append(evidence)
            try:
                yield evidence
            finally:
                active.pop()

    def checked(owner, **kwargs):
        assert f.db._lock._is_owned() and active == [kwargs['manager']]
        count, = f.conn.execute("SELECT count(*) FROM audit_log WHERE task_id=? AND "
            "action='task_native_launch_boundary' AND json_extract(payload,'$.kind')='refused'", (key,)).fetchone()
        gate = 'failure' if count == limit else 'debit'
        gates.append(gate)
        # Use the same invocation, lock and winner predicate as the actual
        # debit and failure writers. Roll back only private competing facts.
        for fault, sql, args in (
            ('held', 'UPDATE task_pause_controls SET held=1,generation=generation+1 WHERE root_task_id=?', (key,)),
            ('stale', 'UPDATE tasks SET orchestration_step_count=orchestration_step_count+1 WHERE id=?', (key,)),
            ('changed', "UPDATE tasks SET assigned_agent='other' WHERE id=?", (key,)),
            ('cancelled', 'UPDATE tasks SET cancelled_at=created_at WHERE id=?', (key,)),
            ('callback', 'INSERT INTO task_results(task_id,agent,session_id,created_at) '
                         'SELECT id,assigned_agent,?,created_at FROM tasks WHERE id=?', (owner.session_id, key)),
        ):
            f.conn.execute('SAVEPOINT refusal_loser').close()
            try:
                with closing(f.conn.execute(sql, args)) as cursor:
                    assert cursor.rowcount == 1
                writes = f.conn.total_changes
                assert not current(owner, **kwargs), (gate, fault)
                assert f.conn.total_changes == writes
            finally:
                f.conn.execute('ROLLBACK TO refusal_loser').close()
                f.conn.execute('RELEASE refusal_loser').close()
        agent, revision = active[0]
        wrong = ('0' if revision[0] != '0' else '1') + revision[1:]
        assert not current(owner, **dict(kwargs, manager=(agent, wrong)))
        print('REFUSAL losers', f.scenario, gate, count, 'held stale changed cancelled callback roster', flush=True)
        return current(owner, **kwargs)

    def tail(*args, **kwargs):
        assert not active and not f.db._lock._is_owned()
        tails.append(args[1])
        return terminal(*args, **kwargs)

    from runtime.orchestrator.task_pause import TaskInvocation
    manager_view = TaskInvocation._manager_view

    def account(owner, error, **kwargs):
        attempts.append(owner)
        assert owner.task.id == key and not owner.admitted and not owner.launch_observed
        assert owner.prepare_complete == kwargs['prepared'] == prepared
        result = settle(owner, error, **kwargs)
        if not prepared and len(attempts) == 1:
            assert not result and not settle(owner, error, **kwargs)
        return result

    for n in range(1, limit + 1):
        assert [item[1] for item in f.queue._queue._queue] == [key]
        if manager:
            assert _queued_return(f).repair == (n > 1)
        with ExitStack() as faults:
            faults.enter_context(patch.object(launch_refusals, 'settle_refusal', account))
            if prepared:
                faults.enter_context(patch.object(orch, '_readiness_marker', return_value=f.root / 'absent-marker'))
            else:
                faults.enter_context(patch.object(store, 'price_uncommitted', side_effect=JournalCapacity))
            if manager:
                # Keep the original metadata. Run the actual step directly
                # after tracked dequeue so an unaccounted exception is
                # visible here without losing the queue's native owner.
                delivery = _queued_return(f)
                faults.enter_context(patch.object(TaskInvocation, '_manager_view', view))
                faults.enter_context(patch.object(launch_refusals, '_current', checked))
                faults.enter_context(patch.object(run_step, '_fail_terminal_tail', tail))
                await _advance(f, 'drop', drop=True)
                try:
                    await asyncio.to_thread(orch.run_step, key, dict(ordinary_return=delivery))
                except (JournalCapacity, WorkspaceNotInitialized) as exc:
                    recorded = [e['payload']['count'] for e in f.db.get_audit_logs(key)
                                if e['action'] == 'task_native_launch_boundary' and e['payload']['kind'] == 'refused']
                    assert len(attempts) == n and attempts[-1].prepare_complete == prepared
                    print('UNACCOUNTED', f.scenario, type(exc).__name__, 'debits', recorded, flush=True)
                    raise AssertionError(('unaccounted manager refusal', f.scenario, recorded)) from exc
            else:
                f.permits.release()
                assert await asyncio.wait_for(f.retired.get(), 30) == key
                if f.errors:
                    raise f.errors[0]
        assert len(attempts) == n, ('native refusal missing', key, n)
        rows = [e['payload'] for e in f.db.get_audit_logs(key)
                if e['action'] == 'task_native_launch_boundary' and e['payload']['kind'] == 'refused']
        print('DEBIT', f.scenario, key, n, [r['count'] for r in rows], flush=True)
        assert len(rows) == n and [r['count'] for r in rows] == list(range(1, n + 1)), ('debit', n, rows)
        assert len({r['logical_owner'] for r in rows}) == 1
        assert all(r['first_cause'] == rows[0]['first_cause'] for r in rows)
        assert [r['attempt_id'] for r in rows] == [o.refusal_attempt_id for o in attempts]
        assert [r['session_id'] for r in rows] == [o.session_id for o in attempts]
        assert rows[-1]['refusal']['exception_class'] == (
            WorkspaceNotInitialized.__name__ if prepared else JournalCapacity.__name__)
        assert not any(o.commit_entered or o.attempt_committed or o.admitted or o.launch_observed for o in attempts)
        after = _watermark(f)
        assert all(after[k] == before[k] for k in ('results', 'starts', 'bindings', 'deliveries', 'inbox', 'spent'))
        if n < limit:
            assert before == after
            await _periodic(f)
    failed = f.db.get_task(key)
    assert failed.status == 'failed' and failed.completed_at and not failed.cancelled_at
    assert failed.note.startswith('launch_refused: ' + rows[-1]['disposition'] + f'; attempts={limit};')
    if prepared:
        entry, = after['journal']
        assert entry['id'] == attempts[0].identity and entry['phase'] == 'unknown'
        assert orch._team_moves._reservations[entry['id']].cleanup_failed
    else:
        assert not after['journal'] and not orch._team_moves._reservations
    if manager:
        assert gates == ['debit'] * (limit + int(not prepared)) + ['failure'] and tails == [key]
        assert (failed.current_session_id, failed.orchestration_step_count) == (f.previous, f.step)
        await _periodic(f)
        assert after == _watermark(f) and f.puts == f.takes
    _idle(f)
    print('REFUSAL terminal', f.scenario, failed.status, limit, flush=True)


async def _prefix(shell: dict, f: Any) -> None:
    await _configure(shell, f)
    if f.scale is not None:
        f.parent = None
        history = await asyncio.to_thread(_background_settings, shell)
        await _seed_pages(shell, f, history)
    response = await f.client.post(API, headers=f.auth,
        json=dict(owner=MANAGER, team='engineering', brief='Private return'))
    assert response.status_code == 200, response.status_code
    f.parent = response.json()['task_id']
    pending = f.db.get_task(f.parent)
    assert pending.status.value == 'pending' and pending.current_session_id is None
    if f.scenario == 'nested':
        f.outer = f.parent
        await _advance(f, 'fanout')
        f.sibling, f.parent = json.loads(f.db.get_task(f.outer).active_fanout)['children_ids']
        assert shell['s6queue'](f) == [f.sibling, f.parent]
        f.permits.release()
        assert await asyncio.wait_for(f.retired.get(), 30) == f.sibling
        if f.errors:
            raise f.errors[0]
        assert f.entries[-1][:2] == ('sibling', f.sibling) and shell['s6queue'](f) == [f.parent]
        _outer_waiting(f)
    if f.scenario == 'lineage-child':
        _lineage(shell, f)
    if f.scenario == 'capped-child':
        # Establish the worker of record before the structural carrier.
        f.actions.insert(0, 'delegate')
        await _advance(f, 'delegate')
        await _advance(f, 'child')
        assert f.db.get_task(f.children[0]).status.value == 'completed'
    if f.phase != 'ordinary':
        await _advance(f, 'start')
        for node in OUTCOMES:
            await _advance(f, node)
        run, = f.conn.execute('SELECT state FROM workflow_seq_runs WHERE source_task_id=?', (f.parent,))
        assert run[0] == 'finished'
        await _advance(f, 'wait')
    if f.scenario in ('spent', 'later'):
        f.actions.insert(0, 'causal')
        await _advance(f, 'causal')
        _, _, old, f.causal = f.entries[-1]
        _settled(f, old)
        with closing(_reader(f)) as reader:
            assert reader.execute('SELECT status,current_session_id,orchestration_step_count FROM tasks '
                'WHERE id=?', (f.parent,)).fetchone() == ('pending', old, 3)
            (f.generation,), = reader.execute("SELECT generation_id FROM authority_policy_v2_root_dispatch "
                "WHERE state='pending' AND expected_manager_session_id=?", (old,))
            assert reader.execute('SELECT state,next_session_id FROM authority_policy_v2_recovery_notifications '
                'WHERE notification_id=?', (f.generation,)).fetchall() == [('published', None)]
    if f.scenario == 'lineage-child':
        assert f.actions.pop(0) == 'delegate'
        f.actions[:0] = ['over-depth', 'remote-retry']
        before = _watermark(f)
        await _advance(f, 'over-depth')
        _feedback(f, 3, 'lineage_record_limit_20', before, [])
        await _advance(f, 'remote-retry')
    elif f.scenario == 'manager-tail':
        await _producer_tail(f)
    else:
        await _advance(f, 'delegate')
    parent = f.db.get_task(f.parent)
    f.step, f.previous = parent.orchestration_step_count, parent.current_session_id
    if f.scenario in ('spent', 'later'):
        assert f.spawn == (f.entries[-1][3], f.children[0])
        f.receipt = (f.generation, f.causal, f.spawn[0])
        with closing(_reader(f)) as reader:
            _applied_receipt(f, reader)
        print('SPENT acknowledged after committed spawn', f.receipt, f.spawn[1], flush=True)
    assert len(f.children) == 1 + int(f.scenario == 'capped-child')
    child = f.children[-1]
    if f.scale is not None:
        f.clock.clear()
    if f.scenario == 'manager-tail':
        assert f.entries[-2][2] == f.previous and f.entries[-1][:2] == ('child', child)
    else:
        assert f.entries[-1][2] == f.previous and shell['s6queue'](f) == [child]
        f.publish.reset_mock()
        f.child_wake.reset_mock()
        f.wake.reset_mock()
    if f.mode in ('pause', 'landed'):
        await _defer(shell, f, child)
    if f.mode == 'unlaunched':
        await _without_callback(f, child)
        assert f.db.get_task(child).status.value == 'failed' and not f.db.get_latest_task_result(child, WORKER, f.origin)
    elif f.scenario == 'refused-child':
        f.failed_child = child
        await _refusals(f, child)
        failed = f.db.get_task(child)
        assert failed.current_session_id is None and failed.orchestration_step_count == 0
        assert not f.conn.execute('SELECT id FROM task_results WHERE task_id=?', (child,)).fetchall()
        assert not any(e['action'] in ('session_start', 'session_end', 'completion_report')
                       for e in f.db.get_audit_logs(child))
    elif f.scenario in FAILED_CHILDREN:
        f.failed_child = child
        if f.scenario == 'executor-child':
            await _without_callback(f, child)
        else:
            await _advance(f, 'child')
        failed = f.db.get_task(child)
        assert failed.status.value == 'failed'
        assert failed.completed_at and not failed.cancelled_at
        result = f.db.get_latest_task_result(child, WORKER, failed.current_session_id)
        if f.scenario == 'executor-child':
            assert result is None and failed.note.startswith('agent session failed (rc=7')
            assert not any(e['action'] == 'completion_report' for e in f.db.get_audit_logs(child))
        else:
            assert result['id'] == f.entries[-1][3] and result['status'] == 'blocked'
            assert failed.note == 'self-blocked: Private child blocker'
        _settled(f, failed.current_session_id)
        print('FAILED child', f.mode, child, 'result', result and result['id'],
              'parent queue', shell['s6queue'](f), flush=True)
    else:
        if f.scenario == 'child-tail':
            await _producer_tail(f)
        elif f.mode != 'landed' and f.scenario != 'manager-tail':
            await _advance(f, 'child')
        assert f.db.get_task(child).status.value == 'completed'
    if f.scenario == 'recovered-child':
        f.committed = _child_snapshot(shell, f, child, 'retired')
        _check_consumption(f, child)
        assert f.takes.count(child) == 1 and f.child_step == f.db.get_task(child).orchestration_step_count
        assert f.returns[0]._codex_origin.session_id == f.origin
        assert f.recovery_locks == ['select', 'put']
        print('RECOVERED child', f.origin, f.entries[-1][2:], flush=True)
    if f.phase == 'ordinary':
        f.committed = _child_snapshot(shell, f, child, 'retired')
        print('A7 retired launches/deliveries/results/attempts/rows', f.mode,
              len(f.launches), f.takes.count(child), len(f.committed[1]), len(f.attempts),
              f.conn.execute('SELECT count(*) FROM session_token_usage').fetchone()[0], flush=True)
        if f.mode == 'ordinary' or f.scale is not None:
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
    elif f.scenario == 'recovered-child':
        assert len(claims) == 1 and len(f.attempts) == 2 and all(p.poll() is not None for p in f.processes)
    else:
        assert not claims and len(f.attempts) == int(f.phase == 'ordinary')
    shell['check_usage'](f, 'A7 ' + f.mode)
    assert any(call.args[1] == child for call in f.child_wake.call_args_list)
    if f.scenario in TERMINAL_RETURNS:
        if f.scenario == 'nested':
            _outer_waiting(f)
        print('CURRENT handoff', f.scenario, f.parent, f.previous, child, shell['s6queue'](f), flush=True)
        assert shell['s6queue'](f) == [f.parent], ('missing original', f.scenario)
        assert not _queued_return(f).repair
    assert any(call.args[1] == f.parent for call in f.publish.call_args_list)
    assert shell['s6queue'](f) == [f.parent]
    if f.phase != 'ordinary':
        assert any(call.args[0] == f.parent for call in f.wake.call_args_list)
        _parked(f)
        extra = int(f.scenario == 'capped-child')
        remote = int(f.scenario in ('lineage-child', 'spent', 'later'))
        assert f.step == 3 + extra + remote
        missing = int(f.scenario in ('executor-child', 'refused-child'))
        assert len(f.entries) == 8 + 2 * extra + remote - missing + 2 * (f.scenario == 'nested')
        for _, _, sid, _ in f.entries:
            _settled(f, sid)
    if f.scale is not None:
        with closing(_reader(f)) as reader:
            sources = reader.execute('SELECT source_task_id FROM workflow_seq_source_wait_sets '
                                     'ORDER BY source_task_id').fetchall()
        expected = [(f'Z-settled-{i:02}',) for i in range(f.scale)]
        assert sources == ([(f.parent,)] if f.phase != 'ordinary' else []) + expected
        print('SCALE target', f.mode, f.parent, 'ahead 0', 'settled', f.background, flush=True)
    if f.phase in ('periodic', 'lose') or (f.phase == 'volume' and f.loss == 'drop'):
        baseline = _watermark(f)
        before = len(f.inputs), len(f.claims), len(f.snapshots), len(f.commits)
        if f.loss == 'drop':
            await _advance(f, 'loss', drop=True)
        elif f.loss == 'busy':
            await _busy_roster(f)
            await asyncio.to_thread(_reason_canaries, f)
        elif f.loss == 'drift':
            await _changed_roster(f)
        else:
            await _fault(f)
        f.clock.append(('loss', f.parent, time.monotonic_ns()))
        await _drained(f)
        _parked(f)
        if f.scenario in ('lineage-child', 'spent', 'later') or (
            f.phase == 'periodic' and f.scenario in TERMINAL_RETURNS):
            from runtime.orchestrator.prompt_loader import load_agent_with_revision
            manager = load_agent_with_revision(f.org.orchestrator._paths, MANAGER)
            assert manager is not None
            with f.db._lock:
                _dispatch_checks(f, parent, manager)
        assert before == (len(f.inputs), len(f.claims), len(f.snapshots), len(f.commits))
        assert not f.org.orchestrator._team_moves._reservations
        assert baseline == _watermark(f)
        print('LOSS after dequeue', f.loss, f.parent, f.step, f.previous, child, f.takes, flush=True)


async def _capture_order(f: Any) -> None:
    """Let a real snapshot seek reviewer DB at each worker's first roster wait."""
    from runtime.orchestrator import canonical_roster as roster, workflow_continuation as bridge
    from runtime.orchestrator.task_pause import TaskInvocation
    from runtime.workflows import authority
    from runtime.infrastructure.async_work import joined_thread

    clock = time.monotonic_ns
    ordered = f.scenario == 'ordered8'
    ready, enter, reviewer, proceed = [threading.Event() for _ in range(4)]
    actual = roster.canonical_roster
    resolve = authority.resolve_reviewer_configuration
    boundary = 'delegated_entry' if hasattr(bridge, 'delegated_entry') else 'ordinary_children'
    read = getattr(bridge, boundary)
    commit = TaskInvocation._commit_local
    business = TaskInvocation._business_uncommitted
    thread = threading.local()
    captures, edges, joins, visits = [], [], [], []

    def reviewer_db(*args, **kwargs):
        if not getattr(thread, 'align', False):
            return resolve(*args, **kwargs)
        assert thread.depth and not f.db._lock._is_owned()
        reviewer.set()
        assert proceed.wait(5)
        start = clock()
        result = resolve(*args, **kwargs)
        visits.append((threading.get_ident(), start, clock()))
        return result

    def capture():
        for index in range(8):
            thread.align = index == 7 and not ordered
            if thread.align:
                ready.set()
                assert enter.wait(8)
            start = clock()
            item = f.org.workflow_authority.capture_admission()
            assert item.ready.snapshot_bytes
            captures.append((start, clock()))
        ready.set()

    @contextmanager
    def traced(root, **kwargs):
        depth = getattr(thread, 'depth', 0)
        stage = getattr(thread, 'stage', None)
        began = clock()
        owned = f.db._lock._is_owned()
        if stage and not depth and stage == f.scenario:
            proceed.set()
        acquired = None
        try:
            with actual(root, **kwargs):
                acquired = clock()
                thread.depth = depth + 1
                try:
                    yield
                finally:
                    thread.depth = depth
        finally:
            if stage:
                edges.append((stage, threading.get_ident(), depth, owned, began, acquired, clock()))

    def at(stage, function, *args, **kwargs):
        assert not f.db._lock._is_owned()
        if stage == f.scenario:
            enter.set()
            assert reviewer.wait(5)
        thread.stage = stage
        try:
            return function(*args, **kwargs)
        finally:
            thread.stage = None

    def children(orch, task, **kwargs):
        if task.id != f.parent or getattr(thread, 'stage', None) == 'writer':
            return read(orch, task, **kwargs)
        stage = 'prepared' if joins else 'eligibility'
        joins.append(stage)
        return at(stage, read, orch, task, **kwargs)

    def writer(owner, ctx=None):
        return at('writer', commit, owner, ctx)

    def nested(owner, *args, **kwargs):
        assert f.db._lock._is_owned() and f.conn.in_transaction
        joins.append(('nested', getattr(thread, 'depth', 0)))
        return business(owner, *args, **kwargs)

    with patch.object(authority, 'resolve_reviewer_configuration', reviewer_db), \
            patch.object(roster, 'canonical_roster', traced), patch.object(bridge, boundary, children), \
            patch.object(TaskInvocation, '_commit_local', writer), \
            patch.object(TaskInvocation, '_business_uncommitted', nested):
        worker = asyncio.create_task(joined_thread(capture))
        try:
            assert await asyncio.to_thread(ready.wait, 8)
            f.permits.release()
            await _worker_returned(f)
        finally:
            enter.set()
            proceed.set()
            await worker
    take = [stamp for kind, key, stamp in f.clock if kind == 'take' and key == f.parent][-1]
    print('ORDER', f.scenario, 'take', take, 'captures', captures, 'reviewer', visits,
          'joins', joins, 'edges', edges, flush=True)
    assert len(captures) == 8 and sum(end < take for _, end in captures) == (8 if ordered else 7)
    first = [edge for edge in edges if not edge[2]]
    assert first and not any(edge[3] for edge in first), 'first roster wait under DB'
    assert joins == ['eligibility', 'prepared', ('nested', 1)]
    assert {edge[0] for edge in first} == {'eligibility', 'prepared', 'writer'}
    if not ordered:
        (other, start, done), = visits
        stage, ident, _, _, begin, acquired, _ = next(edge for edge in first if edge[0] == f.scenario)
        assert other != ident and take < captures[-1][0] <= begin <= start <= done <= acquired
    assert f.entries[-1][:2] == (f.ending, f.parent)


async def _busy_roster(f: Any) -> None:
    """A timed-out worker holds neither DB nor loop. Restore health before sweeping."""
    from runtime.orchestrator import canonical_roster as roster
    from runtime.infrastructure.async_work import joined_thread
    clock = time.monotonic_ns
    held, release = threading.Event(), threading.Event()
    waiting = asyncio.Event()
    loop = asyncio.get_running_loop()
    actual = roster.canonical_roster
    waits, ticks = [], []
    delivery = _queued_return(f)
    state, attempts = _watermark(f), _attempts(f)

    def hold():
        with actual(f.root):
            held.set()
            assert release.wait(8)

    @contextmanager
    def contender(root, **kwargs):
        if root != f.root:
            with actual(root, **kwargs):
                yield
            return
        assert not f.db._lock._is_owned()
        start = clock()
        loop.call_soon_threadsafe(waiting.set)
        try:
            with actual(root, **kwargs):
                yield
        finally:
            waits.append((start, clock()))

    def competing_writer():
        start = clock()
        with f.db._lock, f.conn:
            acquired = clock()
            with closing(f.conn.execute('UPDATE tasks SET brief=brief WHERE id=?', (f.children[0],))) as cursor:
                assert cursor.rowcount == 1 and f.conn.in_transaction
        return start, acquired, clock()

    async def ticker():
        while not release.is_set():
            ticks.append(clock())
            await asyncio.sleep(0.01)

    worker = asyncio.create_task(joined_thread(hold))
    pulse = asyncio.create_task(ticker())
    try:
        assert await asyncio.to_thread(held.wait, 5)
        with patch.object(roster, 'canonical_roster', contender):
            f.permits.release()
            await asyncio.wait_for(waiting.wait(), 5)
            writer, response = await asyncio.gather(joined_thread(competing_writer),
                f.client.get('/api/v1/orgs/peer/tasks', headers=f.auth))
            requested = clock()
            await _worker_returned(f)
    finally:
        release.set()
        await asyncio.gather(worker, pulse)
    _no_entry(f, state, attempts)
    await _drained(f)
    trace = [r for r in delivery.attachment._return_trace if r[0] == delivery.started]
    print('BUSY', waits, writer, response.status_code, requested, 'ticks', len(ticks),
          'largest gap', max(b-a for a, b in zip(ticks, ticks[1:])), trace, flush=True)
    (start, end), = waits
    assert response.status_code == 200 and response.json()['tasks'] == []
    assert start < writer[0] <= writer[1] < writer[2] <= requested < end
    assert sum(start < tick < end for tick in ticks) >= 2
    assert [row[1:3] for row in trace] == [('select', 'original'), ('put', 'published'),
                                        ('take', 'worker'), ('worker', 'roster')]
    assert not any(row[-1] for row in trace)
    _parked(f)


async def _changed_roster(f: Any) -> None:
    """Change valid manager bytes after preparation, before the real writer."""
    from runtime.orchestrator.task_pause import TaskInvocation
    from runtime.orchestrator.canonical_roster import canonical_roster
    from runtime.orchestrator.prompt_loader import load_agent_with_revision
    source = f.root / 'org/agents' / (MANAGER + '.md')
    original = source.read_bytes()
    delivery = _queued_return(f)
    state, counts = _watermark(f), _attempts(f)
    commit = TaskInvocation._commit_local
    attempted = []

    def drift(owner, ctx=None):
        assert owner.task.id == f.parent and owner.prepare_complete and not owner.admitted
        assert not f.db._lock._is_owned()
        with canonical_roster(f.root):
            assert source.read_bytes() == original
            source.write_bytes(original + b'\n')
            current, digest = load_agent_with_revision(f.org.orchestrator._paths, MANAGER)
            assert current.team == owner.task.team and bytes.fromhex(digest) != delivery.roster
        attempted.append(owner)
        return commit(owner, ctx)

    try:
        with patch.object(TaskInvocation, '_commit_local', drift):
            f.permits.release()
            await _worker_returned(f)
    finally:
        with canonical_roster(f.root):
            source.write_bytes(original)
    assert source.read_bytes() == original
    owner, = attempted
    trace = [r for r in delivery.attachment._return_trace if r[0] == delivery.started]
    assert not owner.admitted and not owner.commit_unknown and not owner.launch_observed
    assert trace[-1][1:3] == ('writer', 'owner') and not trace[-1][-1]
    _no_entry(f, state, counts)
    print('ROSTER changed, writer refused and bytes restored', trace[-1], flush=True)


def _reason_canaries(f: Any) -> None:
    """Exercise selection under repeated read failures without recording their text."""
    bridge = f.org.orchestrator._workflow_continuation
    trace = bridge._return_trace
    before = _attempts(f), _watermark(f)
    with f.db.coherent_read_view() as conn:
        last = conn.execute('SELECT max(id) FROM audit_log').fetchone()[0]

    def unavailable(*args, **kwargs):
        raise sqlite3.OperationalError('private query canary')

    with patch.object(sequential_initiator, 'observe_dependencies', side_effect=unavailable) as observed:
        for _ in range(132):
            try:
                bridge.ordinary_delivery(f.parent)
            except sqlite3.OperationalError as exc:
                assert str(exc) == 'private query canary'
            else:
                raise AssertionError('selection accepted unavailable evidence')
    assert observed.call_count == 132 and len(trace) == trace.maxlen == 128
    assert len({row[0] for row in trace}) == 128
    for start, phase, reason, elapsed, committed in trace:
        assert type(start) is type(elapsed) is int and elapsed >= 0
        assert (phase, reason, committed) == ('select', 'database', False)
    assert before == (_attempts(f), _watermark(f))
    with f.db.coherent_read_view() as conn:
        assert conn.execute('SELECT max(id) FROM audit_log').fetchone()[0] == last
    print('REASON 132 refusals, 128 bounded labels, no audit change', flush=True)


async def _fault(f: Any) -> None:
    """One SQLite failure on the decisive ordinary join read, after real submit."""
    from runtime.orchestrator import workflow_continuation
    # The combined reader replaces the second, decisive pre-fix barrier.
    combined = hasattr(workflow_continuation, 'delegated_entry')
    boundary = 'delegated_entry' if combined else 'ordinary_children'
    children = getattr(workflow_continuation, boundary)
    observe = sequential_initiator.observe_dependencies
    failures, answers = [], []

    def unavailable(conn: sqlite3.Connection, db: Any, task_id: str, **kwargs: Any) -> Any:
        if task_id == f.parent and not failures:
            failures.append(task_id)
            raise sqlite3.OperationalError('private dependency read')
        return observe(conn, db, task_id, **kwargs)

    def guarded(orch: Any, task: Any, **kwargs: Any) -> Any:
        if task.id != f.parent or failures or (combined and not kwargs.get('admission')):
            return children(orch, task, **kwargs)
        with patch.object(sequential_initiator, 'observe_dependencies', unavailable):
            result = children(orch, task, **kwargs)
        answers.append(result)
        return result

    with patch.object(workflow_continuation, boundary, guarded):
        if f.scale is not None:
            f.clock.append(('permit', f.parent, time.monotonic_ns()))
        f.permits.release()
        assert await asyncio.wait_for(f.retired.get(), 45) == f.parent
    assert failures == [f.parent] and answers == ([(False, None)] if combined else [None])
    assert not f.errors


def _watermark(f: Any) -> dict:
    with closing(_reader(f)) as reader:
        reader.execute('BEGIN')
        state = {name: [list(row) for row in reader.execute(sql)] for name, sql in {
            'tasks': 'SELECT id,assigned_agent,status,block_kind,current_session_id,orchestration_step_count,'
                     'revision_count FROM tasks ORDER BY id',
            'results': 'SELECT id,task_id,agent,session_id FROM task_results ORDER BY id',
            'starts': "SELECT id,task_id,agent FROM audit_log WHERE action IN "
                      "('session_start','session_end','orchestration_step') ORDER BY id",
            'bindings': 'SELECT binding_id FROM authority_policy_v2_session_bindings ORDER BY binding_id',
            'deliveries': 'SELECT * FROM workflow_seq_inbox_deliveries ORDER BY 1,2,3',
            'inbox': 'SELECT notification_id FROM workflow_seq_inbox ORDER BY 1',
            'spent': 'SELECT notification_id FROM workflow_seq_consumed_notifications ORDER BY 1',
            'runs': 'SELECT id,state FROM workflow_seq_runs ORDER BY 1',
            'visits': 'SELECT id,state FROM workflow_seq_visits ORDER BY 1',
        }.items()}
        raw, = reader.execute('SELECT admission_journal_json FROM task_pause_controls WHERE root_task_id=?',
                              (getattr(f, 'outer', f.parent),)).fetchone()
        state['journal'] = json.loads(raw)['entries']
        return state


async def _cancel_publication(f: Any) -> None:
    """The cancelled sweep must retain its attachment through the real loop put."""
    from runtime.daemon.org_state import _OrgBusyError

    loop = asyncio.get_running_loop()
    entered, release = asyncio.Event(), threading.Event()
    reserve = f.queue._reserve_bounded_enqueue
    before = _attempts(f)
    key = f.org.slug, f.parent

    def gated(slug, task, **kwargs):
        won = reserve(slug, task, **kwargs)
        if won and (slug, task) == key:
            assert not f.db._lock._is_owned() and not f.queue._admission_lock._is_owned()
            loop.call_soon_threadsafe(entered.set)
            assert release.wait(15)
        return won

    with patch.object(f.queue, '_reserve_bounded_enqueue', gated):
        sweep = asyncio.create_task(sweep_sequential(f.org, f.queue, publish=True))
        try:
            await asyncio.wait_for(entered.wait(), 10)
            assert sweep.cancel()
            await asyncio.sleep(0)
            assert not sweep.done() and sweep in f.org._runner_tasks
            assert f.queue._admission_reservations == {key} and _attempts(f) == before
            try:
                f.org._assert_runners_idle()
            except _OrgBusyError as exc:
                assert str(exc) == 'active_runners_in_flight'
            else:
                raise AssertionError('attachment close allowed before native retirement')
        finally:
            release.set()
            try:
                await asyncio.wait_for(sweep, 20)
            except asyncio.CancelledError:
                assert sweep.cancelled()
    assert sweep.cancelled() and sweep not in f.org._runner_tasks
    f.org._assert_runners_idle()
    _idle(f)
    assert _queued_return(f).repair and f.queue._pending_counts[key] == 1
    assert _attempts(f) == (before[0] + 1, *before[1:]) and _watermark(f) == f.baseline
    print('JOINED cancelled sweep, one published repair before retirement', flush=True)


async def _periodic(f: Any) -> None:
    for _ in range(2):
        await sweep_sequential(f.org, f.queue, publish=True)
        await discover_pause_work(f.org, f.queue)


def _queued_return(f: Any) -> Any:
    (slug, task, metadata), = f.queue._queue._queue
    assert (slug, task) == (f.org.slug, f.parent)
    delivery = metadata['ordinary_return']
    assert f.queue.ordinary_pending(slug, task, delivery)
    assert not f.queue.untagged_pending(slug, task)
    return delivery


async def _worker_returned(f: Any) -> None:
    assert await asyncio.wait_for(f.retired.get(), 40) == f.parent
    if f.errors:
        raise f.errors[0]


def _no_entry(f: Any, state: dict, attempts: tuple, *, puts: int = 0, takes: int = 1) -> None:
    assert _watermark(f) == state
    assert _attempts(f) == (attempts[0] + puts, attempts[1] + takes, *attempts[2:])


async def _defer_original(f: Any) -> Any:
    """Hold only the real selection writer's busy interval. No settings write."""
    from runtime.daemon.routes.agents import _SelectionWrite
    original = _queued_return(f)
    assert not original.repair
    before = _watermark(f), _attempts(f)
    selection = _SelectionWrite(f.org, MANAGER, None)
    selection.begin()
    try:
        f.permits.release()
        await _worker_returned(f)
    finally:
        selection.retire()
        selection.settled.set()
    await _drained(f)
    _no_entry(f, *before)
    moves = f.org.orchestrator._team_moves
    (task_id, metadata), = moves._released_task_notifications()
    assert task_id == f.parent and metadata['ordinary_return'] is original
    assert not moves._reservations
    return original


async def _publisher(f: Any, repair: bool) -> None:
    if repair:
        await sweep_sequential(f.org, f.queue, publish=True)
    else:
        await asyncio.to_thread(f.org.orchestrator.redeliver_team_move_tasks)


async def _pending_race(f: Any) -> None:
    """Both publishers attempt the exact slot while the winner has reserved it."""
    original = await _defer_original(f)
    moves = f.org.orchestrator._team_moves
    reserve = f.queue._reserve_bounded_enqueue
    entered, release = asyncio.Event(), threading.Event()
    loop = asyncio.get_running_loop()
    outcomes = []

    def gated(slug: str, task: str, **kwargs: Any) -> bool:
        won = reserve(slug, task, **kwargs)
        if task == f.parent:
            outcomes.append(won)
            if won:
                assert not f.db._lock._is_owned() and not f.queue._admission_lock._is_owned()
                loop.call_soon_threadsafe(entered.set)
                assert release.wait(15)
        return won

    with patch.object(f.queue, '_reserve_bounded_enqueue', gated):
        winner = asyncio.create_task(_publisher(f, f.expect_repair))
        try:
            await asyncio.wait_for(entered.wait(), 10)
            assert f.queue._admission_reservations == {(f.org.slug, f.parent)}
            await _publisher(f, not f.expect_repair)
            await discover_pause_work(f.org, f.queue)
            assert not f.queue._queue.qsize() and outcomes == [True, False, False], outcomes
            assert moves._released_task_notifications()[0][1]['ordinary_return'] is original
        finally:
            release.set()
            await winner
    assert not f.queue._admission_reservations
    f.winner = _queued_return(f)
    assert f.winner.pending_key == original.pending_key and f.winner.repair == f.expect_repair
    assert (f.winner is original) != f.expect_repair
    assert bool(moves._released_task_notifications()) == f.expect_repair
    await _periodic(f)
    assert _queued_return(f) is f.winner
    await _advance(f, f.ending)
    f.winning_batch = f.batch.call_args
    if f.expect_repair:
        # Refused move publication retained the real notification. A fresh
        # redelivery of that same item after the winner must do nothing.
        before = _watermark(f), _attempts(f)
        await _publisher(f, False)
        assert _queued_return(f) is original
        f.permits.release()
        await _worker_returned(f)
        _no_entry(f, *before, puts=1)
    assert not moves._released_task_notifications()
    print('COLLISION pending', f.mode, outcomes, flush=True)


async def _taken_race(f: Any) -> None:
    """Admit two real consumers up to prepare. Release one at each boundary."""
    from runtime.orchestrator.task_pause import TaskInvocation
    prepare, commit = TaskInvocation.prepare, TaskInvocation._commit_local
    loop = asyncio.get_running_loop()
    gates = [threading.Event(), threading.Event()]
    ready = [asyncio.Event(), asyncio.Event()]
    writing, proceed = asyncio.Event(), threading.Event()
    f.at_input, f.continue_input = asyncio.Event(), asyncio.Event()
    owners = {}
    first = f.expect_repair

    def before_prepare(owner: Any) -> None:
        repair = owner.metadata['ordinary_return'].repair
        assert not f.db._lock._is_owned() and not f.queue._admission_lock._is_owned()
        owners[repair] = owner
        loop.call_soon_threadsafe(ready[repair].set)
        assert gates[repair].wait(30)
        prepare(owner)

    def before_writer(owner: Any, ctx: Any = None) -> bool:
        if owner is owners[first]:
            assert not f.db._lock._is_owned() and not owner.orch._team_moves.gate._is_owned()
            loop.call_soon_threadsafe(writing.set)
            assert proceed.wait(12)
        return commit(owner, ctx)

    with patch.object(TaskInvocation, 'prepare', before_prepare), patch.object(
            TaskInvocation, '_commit_local', before_writer):
        try:
            for repair in (False, True):
                if repair:
                    await _periodic(f)
                assert _queued_return(f).repair == repair
                f.permits.release()
                await asyncio.wait_for(ready[repair].wait(), 10)
            assert len(f.deliveries) == 2 and f.deliveries[0].pending_key == f.deliveries[1].pending_key
            f.winner = f.deliveries[first]
            gates[first].set()
            await asyncio.wait_for(writing.wait(), 12)
            assert owners[first].prepare_complete and not owners[first].admitted
            if f.scenario == 'prepared':
                gates[not first].set()
                await _worker_returned(f)
            proceed.set()
            if f.scenario == 'live':
                await asyncio.wait_for(f.at_input.wait(), 12)
                gates[not first].set()
                await _worker_returned(f)
                assert owners[first].admitted and f.handles[owners[first].session_id].poll() is None
                f.continue_input.set()
            await _worker_returned(f)
            f.winning_batch = f.batch.call_args
            if f.scenario == 'late':
                gates[not first].set()
                await _worker_returned(f)
        finally:
            for gate in gates:
                gate.set()
            proceed.set()
            f.continue_input.set()
    loser = owners[not first]
    assert loser.journal_entered == (f.scenario == 'prepared')
    assert not loser.reserve_entered and not loser.prepare_complete and not loser.admitted
    assert owners[first].admitted and owners[first].session_id == f.entries[-1][2]
    print('COLLISION taken', f.mode, 'loser never prepared', flush=True)


async def _resume_collision(f: Any) -> None:
    from runtime.orchestrator.task_pause import discover_root_pause_work
    store = f.db._task_pause_store
    if f.loss == 'repair':
        await _advance(f, 'loss', drop=True)
        await _periodic(f)
    stale = _queued_return(f)
    assert stale.repair == (f.loss == 'repair') and stale.identity[12] == 0
    before = _watermark(f), _attempts(f)

    def control() -> tuple:
        with closing(_reader(f)) as reader:
            return reader.execute('SELECT generation,release_pending_generation FROM task_pause_controls '
                                  'WHERE root_task_id=?', (f.parent,)).fetchone()

    for generation in (0, 2):
        assert store.control(f.parent, held=True, expected_generation=generation,
                             actor='founder', sessions=f.org.sessions)
        await _periodic(f)
        assert _queued_return(f) is stale
        assert store.control(f.parent, held=False, expected_generation=generation + 1,
                             actor='founder', sessions=f.org.sessions)
        assert await discover_root_pause_work(f.org, f.queue, f.parent, generation + 2)
        assert control() == (generation + 2, generation + 2)
        assert _queued_return(f) is stale
    f.permits.release()
    await _worker_returned(f)
    _no_entry(f, *before)
    assert control() == (4, 4)
    await _drained(f)
    observe = sequential_initiator.observe_dependencies
    faults = []

    def unavailable(conn: sqlite3.Connection, db: Any, task_id: str, **kwargs: Any) -> Any:
        if task_id == f.parent:
            faults.append(task_id)
            raise sqlite3.OperationalError('private resume dependency read')
        return observe(conn, db, task_id, **kwargs)

    with patch.object(sequential_initiator, 'observe_dependencies', unavailable):
        assert await discover_root_pause_work(f.org, f.queue, f.parent, 4)
    assert faults == [f.parent] and control() == (4, 4)
    _no_entry(f, *before)
    # A publisher has been selected, but has yet to put anything on the
    # loop. Resume may acknowledge only after the real pending slot exists.
    reserved, release = asyncio.Event(), threading.Event()
    reserve = f.queue._reserve_bounded_enqueue
    loop = asyncio.get_running_loop()

    def gated(slug: str, task: str, **kwargs: Any) -> bool:
        won = reserve(slug, task, **kwargs)
        if task == f.parent and won:
            loop.call_soon_threadsafe(reserved.set)
            assert release.wait(15)
        return won

    with patch.object(f.queue, '_reserve_bounded_enqueue', gated):
        publisher = asyncio.create_task(_publisher(f, True))
        try:
            await asyncio.wait_for(reserved.wait(), 12)
            assert await discover_root_pause_work(f.org, f.queue, f.parent, 4)
            assert not f.queue._pending_counts and control() == (4, 4)
        finally:
            release.set()
            await publisher
    assert control() == (4, 4)
    f.winner = _queued_return(f)
    assert await discover_root_pause_work(f.org, f.queue, f.parent, 4)
    assert _queued_return(f) is f.winner
    f.expect_repair = True
    assert f.winner.identity[12] == 4 and control() == (4, None)
    await _advance(f, f.ending)
    f.winning_batch = f.batch.call_args
    print('COLLISION resume', f.mode, 'generation 4', flush=True)


def _observe_mail_reads(stack, f):
    # Observe the actual bounded query in the very view that determines
    # pending work. A second inbox read could race the late notification.
    observe = sequential_initiator.observe_dependencies
    f.mail_reads = []

    def record(conn, db, task_id, **kwargs):
        if db is not f.db or task_id != getattr(f, 'parent', None):
            return observe(conn, db, task_id, **kwargs)
        assert conn.in_transaction and db._lock._is_owned()
        selected = []

        def trace(sql):
            if 'LIMIT 257' in sql and 'FROM tasks ' in sql and 'workflow_seq_runs' in sql:
                selected.append(sql.startswith('SELECT rowid FROM tasks '))

        with db.observe_trace(trace) as reader:
            value = observe(conn, db, task_id, **kwargs)
        assert not reader.failed
        if value is not None and selected:
            kind = ('control' if value['continuation_result_id'] is not None else
                    'mail' if value['pending'] else 'unfinished' if value['has_unfinished'] else 'clear')
            f.mail_reads.append((kind, any(selected)))
        return value

    stack.enter_context(patch.object(sequential_initiator, 'observe_dependencies', record))


async def _mail_wait(f, sid, prompt):
    """Finish another admitted member only after observing the first real page."""
    page = f.pages[sid]
    notice, = page['notifications']
    key = notice['notification_id']
    rendered = prompt.split('Workflow events (stored delivery for this session):\n', 1)[1]
    with closing(_reader(f)) as reader:
        number, = reader.execute('SELECT rowid FROM workflow_seq_runs WHERE id=?', (notice['run_id'],)).fetchone()
    display = dict(notice, run_number=number, display_id=f'RUN-{number}')
    assert json.loads(rendered.splitlines()[0])['page'] == dict(page, notifications=[display])
    assert f.snapshots.count(sid) == 1 and f.handles[sid].poll() is None
    owner, = [v for v in f.commits if v.session_id == sid]
    assert owner.admitted and 'ordinary_return' not in owner.metadata
    assert _unread(f) == [key]
    if not f.delivered:
        assert key == f.first_notice and sid != f.aborted
        f.release_last.set()
        await asyncio.wait_for(f.last_retired.wait(), 12)
        assert f.entries[-1][:2] == ('finalize', f.last_visit)
        assert len(_unread(f)) == 2
        f.second_notice, = set(_unread(f)) - {key}
        assert f.second_notice not in prompt
    else:
        assert key == f.second_notice and f.delivered == [f.first_notice]
    with f.db.coherent_read_view() as conn:
        assert sequential_initiator.delivered_page(conn, f.parent, MANAGER, sid) == page
    f.delivered.append(key)
    print('MAIL before explicit spend', sid, key, _unread(f), flush=True)
    return dict(action='workflow_wait', run_ids=[notice['run_id']], consume_notifications=[key])


def _unread(f):
    state = _watermark(f)
    return [key for key, in state['inbox'] if [key] not in state['spent']]


async def _abort_delivery(f):
    from runtime.orchestrator.task_pause import DeferredRootPause
    store = f.db._task_pause_store
    save = store.save_journal_uncommitted
    state, counts = _watermark(f), _attempts(f)
    tentative = []
    moves = f.org.orchestrator._team_moves
    retained = set(moves._reservations)
    active = f.org.sessions.iter_active()
    assert f.org.sessions.get_by_session(f.last_sid) == (f.last_visit, MANAGER)

    def abort(row):
        save(row)
        for entry in row['journal']['entries']:
            if entry['task_id'] != f.parent or entry['phase'] != 'possible_launch':
                continue
            sid = entry['session_id']
            assert f.db._lock._is_owned() and f.conn.in_transaction
            assert f.org.sessions.get_by_session(sid) is None
            identity = f.conn.execute('SELECT current_session_id,orchestration_step_count,block_kind FROM tasks '
                                      'WHERE id=?', (f.parent,)).fetchone()
            assert tuple(identity) == (sid, 5, None)
            binding, = f.conn.execute('SELECT binding_id FROM authority_policy_v2_session_bindings '
                                      'WHERE manager_session_id=?', (sid,))
            assert binding[0]
            starts = f.conn.execute("SELECT payload FROM audit_log WHERE task_id=? AND action='session_start'",
                                    (f.parent,)).fetchall()
            assert [json.loads(r[0])['session_id'] for r in starts].count(sid) == 1
            delivered, = f.conn.execute('SELECT notification_id FROM workflow_seq_inbox_deliveries '
                                        'WHERE session_id=?', (sid,))
            assert delivered[0] == f.first_notice
            before = _watermark(f)
            assert all(before[k] == v for k, v in state.items() if k != 'journal')
            assert not any(e['task_id'] == f.parent and e['phase'] == 'possible_launch' for e in before['journal'])
            tentative.append(sid)
            print('MAIL tentative claim, binding, start and delivery', sid, delivered[0], flush=True)
            raise DeferredRootPause('private precommit rollback')

    with patch.object(store, 'save_journal_uncommitted', abort):
        f.permits.release()
        await _worker_returned(f)
    f.aborted, = tentative
    assert f.snapshots[-1] == f.aborted and f.claims[-1] == (f.parent, 'in_progress', 'delegated', 5)
    assert _watermark(f) == state and f.org.sessions.iter_active() == active
    # The prelaunch rollback leaves the notice due. The actual outer
    # settlement retries workflow publication even before the next sweep.
    print('MAIL rollback counters', counts, _attempts(f), flush=True)
    assert _attempts(f) == (counts[0]+1, counts[1]+1, counts[2], counts[3]+1, counts[4], counts[5]+1)
    assert f.queue.untagged_pending('scratch', f.parent)
    assert f.wake.call_args.args == (f.parent,) and f.wake.call_args.kwargs.get('settlement')
    assert f.aborted not in f.handles and set(moves._reservations) == retained
    print('MAIL rollback verified', f.aborted, _unread(f), flush=True)


async def _later_mail(f, old, release, delayed, put_allowed, taken, allowed):
    """Both entry visits have been published. Keep the stale reservation until finalization."""
    assert f.entries[-1][:2] == ('mail-start', f.parent)
    queue = f.queue
    for node in ('develop', 'review', 'qa'):
        for _ in range(2):
            assert queue._queue.qsize() == 2
            f.permits.release()
            task = await asyncio.wait_for(f.retired.get(), 15)
            if f.errors:
                raise f.errors[0]
            assert f.entries[-1][:2] == (node, task)
    first, second = list(queue._queue._queue)
    f.first_visit, f.last_visit = first[1], second[1]
    assert f.first_visit != f.last_visit and not _unread(f)
    f.release_last, f.last_retired = asyncio.Event(), asyncio.Event()
    f.permits.release()
    await asyncio.wait_for(taken.wait(), 10)
    put_allowed.set()
    await delayed
    allowed.set()
    assert await asyncio.wait_for(f.retired.get(), 15) == f.first_visit
    if f.errors:
        raise f.errors[0]
    assert f.entries[-1][:2] == ('finalize', f.first_visit)
    f.first_notice, = _unread(f)
    assert observation(f.db, f.parent)['pending']
    assert queue._queue.qsize() == 2
    f.permits.release()  # Gate at live input so the second visit is no longer rediscoverable.
    await asyncio.wait_for(f.last_taken.wait(), 5)
    assert _queued_return(f) is old
    before = _watermark(f), _attempts(f)
    release[old.repair].set()
    f.permits.release()
    await _worker_returned(f)
    _no_entry(f, *before)
    assert [r[1:3] for r in old.attachment._return_trace if r[0] == old.started][-1] == ('worker', 'owner')
    print('MAIL stale refused', f.loss, f.first_notice, flush=True)
    f.delivered = []
    for turn in range(3):
        await _periodic(f)
        print('MAIL sweep', turn, [item[1] for item in queue._queue._queue], _unread(f), flush=True)
        assert queue._queue.qsize() == 1 and queue.untagged_pending('scratch', f.parent)
        if turn == 0:
            await _abort_delivery(f)
            continue
        f.permits.release()
        if turn == 1:
            first = await asyncio.wait_for(f.retired.get(), 15)
            if f.errors:
                raise f.errors[0]
            assert first == f.last_visit
            f.last_retired.set()
        await _worker_returned(f)
        assert f.entries[-1][:2] == ('mail-wait', f.parent)
        _settled(f, f.entries[-1][2])
        assert _unread(f) == ([f.second_notice] if turn == 1 else [])
    assert f.delivered == [f.first_notice, f.second_notice]
    assert queue._queue.qsize() == 1 and queue.untagged_pending('scratch', f.parent)
    f.previous, f.step = f.entries[-1][2], 6
    await _advance(f, f.ending)
    assert len(f.children) == 1 and not f.errors and f.retired.empty()
    paths = set(f.mail_reads)
    print('MAIL membership acquisition', sorted(paths), flush=True)
    assert {('mail', False), ('control', False), ('clear', True)} <= paths
    assert all(kind == 'clear' or not fast for kind, fast in paths), ('ordinary read for event', paths)


async def _next_delegation(f: Any) -> None:
    """Delay N's put or its taken item across a real identical delegation."""
    mail = f.phase == 'mail'
    pending = mail or f.scenario == 'next-pending'
    old_repair = f.loss == 'repair'
    f.expect_repair = not old_repair
    if mail:
        f.actions[:0] = ['mail-start', 'mail-wait', 'mail-wait']
        f.last_taken = asyncio.Event()
    else:
        f.actions.insert(0, 'delegate')
    queue = f.queue
    old = None
    if pending and not old_repair:
        old = await _defer_original(f)
    loop = asyncio.get_running_loop()
    submit, enqueue = queue._consume, queue.enqueue
    taken = [asyncio.Event(), asyncio.Event()]
    release = [asyncio.Event(), asyncio.Event()]
    before_put, put_allowed = asyncio.Event(), threading.Event()
    child_taken, child_allowed = asyncio.Event(), asyncio.Event()
    delayed = None

    async def after_take(dispatcher: Any, item: tuple) -> None:
        delivery = (item[2] or {}).get('ordinary_return')
        if delivery is not None:
            taken[delivery.repair].set()
            await asyncio.wait_for(release[delivery.repair].wait(), 40)
        elif item[1] in f.children or mail and item[1] == getattr(f, 'first_visit', None):
            child_taken.set()
            await asyncio.wait_for(child_allowed.wait(), 15)
        await submit(dispatcher, item)

    def before_submit(slug: str, task: str, *, metadata: dict | None = None) -> None:
        nonlocal old
        delivery = (metadata or {}).get('ordinary_return')
        if delivery and delivery.repair == old_repair and not before_put.is_set():
            assert not queue._admission_lock._is_owned() and not f.db._lock._is_owned()
            assert old is None or old is delivery
            old = delivery
            loop.call_soon_threadsafe(before_put.set)
            assert put_allowed.wait(30)
        enqueue(slug, task, metadata=metadata)

    with ExitStack() as stack:
        stack.enter_context(patch.object(queue, '_consume', after_take))
        try:
            for repair in (False, True):
                if pending and repair == old_repair:
                    continue
                if repair:
                    await _publisher(f, True)
                item = _queued_return(f)
                assert item.repair == repair
                if repair == old_repair:
                    old = item
                else:
                    f.winner = item
                f.permits.release()
                await asyncio.wait_for(taken[repair].wait(), 10)
            if pending:
                stack.enter_context(patch.object(queue, 'enqueue', before_submit))
                delayed = asyncio.create_task(_publisher(f, old_repair))
                await asyncio.wait_for(before_put.wait(), 10)
                assert queue._admission_reservations == {(f.org.slug, f.parent)}
            assert old.pending_key == f.winner.pending_key and old.repair != f.winner.repair
            release[f.expect_repair].set()
            await _worker_returned(f)
            if mail:
                _settled(f, f.entries[-1][2])
                await _later_mail(f, old, release, delayed, put_allowed, child_taken, child_allowed)
                return
            assert f.entries[-1][:2] == ('delegate', f.parent)
            _settled(f, f.entries[-1][2])
            prior = f.db.get_task(f.children[0])
            fresh = f.db.get_task(f.children[1])
            assert prior.id != fresh.id and prior.brief == fresh.brief == 'ordinary work'
            assert prior.assigned_agent == fresh.assigned_agent == WORKER
            parent = f.db.get_task(f.parent)
            assert parent.current_session_id == f.entries[-1][2] and parent.orchestration_step_count == f.step + 1
            f.previous, f.step = parent.current_session_id, parent.orchestration_step_count
            assert queue._queue.qsize() == 1
            f.permits.release()
            await asyncio.wait_for(child_taken.wait(), 10)
            if pending:
                put_allowed.set()
                await delayed
                assert _queued_return(f) is old
            child_allowed.set()
            assert await asyncio.wait_for(f.retired.get(), 40) == fresh.id
            assert not f.errors and f.entries[-1][:2] == ('child', fresh.id)
            _settled(f, f.entries[-1][2])
            assert f.db.get_task(fresh.id).status == 'completed'
            assert any(call.args[1] == fresh.id for call in f.child_wake.call_args_list)
            assert queue._queue.qsize() == 1 and not queue._admission_reservations
            assert (_queued_return(f) is old) == pending
            before = _watermark(f), _attempts(f)
            release[old_repair].set()
            if pending:
                f.permits.release()
            await _worker_returned(f)
            _no_entry(f, *before, takes=int(pending))
        finally:
            for gate in release:
                gate.set()
            child_allowed.set()
            if hasattr(f, 'release_last'):
                f.release_last.set()
                f.last_retired.set()
            put_allowed.set()
            if delayed is not None:
                await delayed
    if pending:
        await _periodic(f)
    f.winner = _queued_return(f)
    f.expect_repair = pending
    assert f.winner.pending_key != old.pending_key and f.winner.identity[11][0] == fresh.id
    assert not f.org.orchestrator._team_moves._released_task_notifications()
    await _advance(f, f.ending)
    f.winning_batch = f.batch.call_args
    print('COLLISION stale', f.mode, prior.id, fresh.id, 'steps', f.step, f.step + 1, flush=True)


async def _collision(f: Any) -> None:
    before = _attempts(f)
    f.expect_repair = f.loss == 'repair'
    if f.scenario == 'pending':
        await _pending_race(f)
    elif f.scenario == 'resume':
        await _resume_collision(f)
    elif f.scenario.startswith('next-'):
        await _next_delegation(f)
    else:
        assert f.scenario in ('prepared', 'live', 'late')
        await _taken_race(f)
    extra = int(f.scenario.startswith('next-'))
    counts = tuple(n - start for n, start in zip(_attempts(f), before, strict=True))
    puts = 1 + 2 * extra + int(f.scenario in ('resume', 'pending') and f.loss == 'repair'
                               or f.scenario == 'next-pending' and f.loss == 'original')
    assert counts == (puts, puts + 1, 1 + 2 * extra, 1 + 2 * extra, 1 + 2 * extra, 1 + extra), counts
    assert len(f.children) == 1 + extra
    assert not f.errors and f.retired.empty()
    _idle(f)
    print('COLLISION counts', f.mode, 'puts/takes/executor/claim/commit/snapshot', counts, flush=True)


async def _seed_pages(shell: dict, f: Any, history: Any) -> None:
    """Only settlement fixtures run here, before the target or after its loss."""
    from scripts.workflow_run_baseline import _batch, _finish as finish_run, _source
    from runtime.infrastructure.async_work import joined_thread
    history.db, history.conn, history.org = f.db, f.conn, f.org
    history.dispatcher = f.org.workflow_sequential_dispatch
    original = len(f.inputs), len(f.claims), len(f.commits), len(f.entries)
    with f.db._lock, f.conn:
        for table, row in history.rows.items():
            values = ','.join('?' for _ in row)
            f.conn.execute(f'INSERT INTO workflow_seq_{table} VALUES ({values})', row).close()

    def settle(index: int) -> str:
        # Both lexical orders relative to the real target are exercised.
        key = ('Z' if f.scale is not None or f.scenario == 'control' else 'A') + f'-settled-{index:02}'
        _source(history, key)
        _batch(shell, history, f'page-{index:02}')
        finish_run(shell, history)
        sid = f'page-consume-{index:02}'
        shell['s5newsession'](history, sid)
        notice, = shell['s5page'](history, sid, write=True)['notifications']
        assert notice['run_id'] == history.ids.run_id
        shell['s5consume'](history, sid, dict(action='workflow_wait',
            consume_notifications=[notice['notification_id']]), lambda: dict(wait=True))
        f.db.update_task(key, status='completed', block_kind=None, completed_at=datetime.now(timezone.utc).isoformat())
        with f.db.coherent_read_view() as conn:
            assert not conn.execute("SELECT 1 FROM workflow_seq_runs WHERE state!='finished'").fetchone()
            visit, = conn.execute('SELECT task_id FROM workflow_seq_visits WHERE id=?', (history.ids.visit_id,))
        return visit[0]

    for index in range(32 if f.scale is None else f.scale):
        visit = await joined_thread(settle, index)
        # S5 already drove this background visit to terminal state. Retire
        # precisely its real entry notification, without taking the target.
        assert f.queue._queue.qsize() == 1, (index, f.puts[-2:])
        item = f.queue._queue.get_nowait()
        try:
            assert item[:2] == ('scratch', visit)
            f.takes.append(visit)
        finally:
            f.queue._queue.task_done()
        f.background += 1
        if f.scale is not None:
            continue
        key = ('Z' if f.scenario == 'source' else 'A') + f'-held-{index:02}'
        _source(history, key)
        assert f.db._task_pause_store.control(key, held=True, expected_generation=0,
                                              actor='founder', sessions=f.org.sessions)
        # Leave a real nonterminal held root with no dead executor to reap
        # and no runnable job or child for generic startup to publish.
        assert f.db.try_escalate_runtime(key, reason='Private held root at revision cap',
            agent='orchestrator', reason_code='runtime_revise_budget_exhausted')
    assert original == (len(f.inputs), len(f.claims), len(f.commits), len(f.entries))
    if f.scale is None:
        await _drained(f)
        _parked(f)
    else:
        await asyncio.wait_for(f.queue._queue.join(), 5)
        _idle(f)
        assert f.puts == f.takes and not f.queue._pending_counts and f.background == f.scale
        with closing(_reader(f)) as reader:
            assert reader.execute('SELECT count(*) FROM workflow_seq_consumed_notifications').fetchone() == (f.scale,)
            assert not reader.execute("SELECT 1 FROM tasks WHERE status!='completed'").fetchone()
        print('SCALE setup drained', f.scale, flush=True)


def _observe_pages(stack: ExitStack, f: Any) -> None:
    from runtime.orchestrator import workflow_continuation, task_pause
    with closing(_reader(f)) as reader:
        sources = [r[0] for r in reader.execute(
            'SELECT source_task_id FROM workflow_seq_source_wait_sets ORDER BY source_task_id')]
        controls = [r[0] for r in reader.execute('SELECT root_task_id FROM task_pause_controls p '
            "JOIN tasks t ON p.root_task_id=t.id WHERE t.status NOT IN ('completed','failed','cancelled','superseded') "
            'OR p.release_pending_generation IS NOT NULL ORDER BY root_task_id')]
        assert reader.execute('SELECT count(*) FROM task_pause_controls WHERE held=1').fetchone()[0] == 32
    assert len(sources) == len(controls) == 33, (sources, controls)
    assert sources.index(f.parent) == (0 if f.scenario == 'control' else 32)
    assert controls.index(f.parent) == (0 if f.scenario == 'source' else 32)
    f.source_pages, f.control_pages = [], []
    f.keys = sources, controls
    source, control = workflow_continuation._source_page, task_pause._pause_discovery_page

    def selected(conn, after, high, budget):
        rows = source(conn, after, high, budget)
        f.source_pages.append((after, high, [r[0] for r in rows]))
        return rows

    def roots(org, cursor):
        rows = control(org, cursor)
        f.control_pages.append((cursor, [r[0] for r in rows]))
        return rows

    stack.enter_context(patch.object(workflow_continuation, '_source_page', selected))
    stack.enter_context(patch.object(task_pause, '_pause_discovery_page', roots))
    print('RANK', f.mode, sources.index(f.parent)+1, controls.index(f.parent)+1, sources, controls, flush=True)


async def _one_publisher(f: Any) -> None:
    sources, controls = f.keys
    for iteration in range(2):
        if f.scenario == 'source':
            await sweep_sequential(f.org, f.queue, publish=True)
            assert not f.control_pages and f.queue._queue.qsize() == iteration
            await sweep_sequential(f.org, f.queue, publish=True)
            assert f.source_pages[-2:] == [('', None, sources), (sources[31], None, sources[32:])]
        else:
            await discover_pause_work(f.org, f.queue)
            assert not f.source_pages and f.queue._queue.qsize() == iteration
            await discover_pause_work(f.org, f.queue)
            await discover_pause_work(f.org, f.queue)
            assert f.control_pages[-3:] == [('', controls[:32]), (controls[31], controls[32:]), (controls[32], [])]
        assert f.queue._queue.qsize() == 1 and f.puts[-1] == f.parent
        print('PAGE', f.mode, iteration, f.source_pages, f.control_pages, flush=True)
    assert f.puts[len(f.takes):] == [f.parent] and not f.queue._admission_reservations


def _attempts(f: Any) -> tuple[int, ...]:
    return tuple(map(len, (f.puts, f.takes, f.inputs, f.claims, f.commits, f.snapshots)))


def _interrupt_load(stack: ExitStack) -> list[int]:
    """Expire only the live schema selector, from inside SQLite's progress hook."""
    from runtime.daemon import org_state
    from runtime.daemon.coding_startup_validation import deadline_interrupt
    from runtime.workflows.sequential_history import _sql_budgets
    read = org_state.read_workflow_schema_for_org_load
    progress = _ReadBudget.progress
    interrupted = []

    def load(conn, **kwargs):
        if interrupted or not kwargs.get('schema_only'):
            return read(conn, **kwargs)
        target = []

        def expire(meter):
            active = _sql_budgets.get()
            if not target and active and active[-1][0] is conn and active[-1][1] is meter:
                target.append(meter)
                meter.deadline = time.monotonic()
            return progress(meter)

        with patch.object(_ReadBudget, 'progress', expire):
            try:
                return read(conn, **kwargs)
            except sqlite3.OperationalError as exc:
                assert deadline_interrupt(exc) and not conn.in_transaction
                assert len(target) == 1 and exc.__cause__.allowance is target[0]
                interrupted.append(target[0].sql_steps)
                print('INTERRUPT original selector', exc.sqlite_errorcode, interrupted, flush=True)
                raise

    stack.enter_context(patch.object(org_state, 'read_workflow_schema_for_org_load', load))
    return interrupted


async def _boot_services(f: Any, state: Any, validation: Any) -> None:
    org, loop = f.org, asyncio.get_running_loop()
    await discover_completed_workflow_handoffs(state)
    await _wire_then_start_workers(state, loop)
    if validation is not None:
        await asyncio.wait_for(asyncio.shield(validation.task), 65)
    assert org.orchestrator._sessions is org.sessions and org.orchestrator._queue is f.queue
    assert org.orchestrator._host_supervisor is state.host_supervisor
    assert not org.db.recover_orphaned_running_jobs(now_iso=datetime.now(timezone.utc).isoformat())
    attach_jobs_resume_main_loop(loop, lambda slug: state.orgs[slug].orchestrator)
    assert not org.db.list_tasks_blocked_on_jobs()
    await discover_pause_work(org, f.queue)


async def _validation_boot(f: Any, state: Any, owner: Any, interrupted: list[int]) -> None:
    from runtime.daemon.coding_startup_validation import EXHAUSTED, PENDING, deadline_interrupt
    from runtime.daemon.queue import _AttachmentNotificationQueue
    assert len(interrupted) == 1 and interrupted[0] > 0 and owner.reason == PENDING
    stat = f.db_path.stat()
    assert owner.identity == (stat.st_dev, stat.st_ino) and owner.path == f.db_path.resolve()
    loop = asyncio.get_running_loop()
    entered, release = asyncio.Event(), threading.Event()
    validate, finish = owner.validate, owner.finish
    publish = f.org.orchestrator._rediscover_returned
    passes, completed, errors = [], [], []

    def gated():
        loop.call_soon_threadsafe(entered.set)
        if not release.wait(30):
            errors.append('validation gate timeout')
            raise TimeoutError('validation gate timeout')
        try:
            if f.scenario == 'exhaust':
                progress = _ReadBudget.progress

                def expire(meter):
                    meter.deadline = time.monotonic()
                    return progress(meter)

                with patch.object(_ReadBudget, 'progress', expire):
                    validate()
            else:
                validate()
        except Exception as exc:
            errors.append('deadline_interrupt' if deadline_interrupt(exc) else getattr(exc, 'code', type(exc).__name__))
            raise
        completed.append('validated')

    def finished(org):
        finish(org)
        completed.append('finished')

    def observed(*, queue):
        assert isinstance(queue, _AttachmentNotificationQueue)
        before = len(f.puts)
        publish(queue=queue)
        passes.append((owner.reason, f.queue.is_running(), f.puts[before:], queue))

    with patch.object(owner, 'validate', gated), patch.object(owner, 'finish', finished), \
            patch.object(f.org.orchestrator, '_rediscover_returned', observed):
        owner.start(state, f.org)
        try:
            await asyncio.wait_for(entered.wait(), 10)
            if f.scenario != 'early':
                await _boot_services(f, state, None)
                assert f.queue.is_running() and owner.reason == PENDING
                assert f.recovery_start == _attempts(f) and f.baseline == _watermark(f)
                assert [(reason, puts) for reason, _, puts, _ in passes] == [(PENDING, [])]
                if f.scenario == 'invalid':
                    # History is immutable. Append contradictory source evidence
                    # on the private DB after structure admission, before validate.
                    with f.db._lock, f.conn:
                        with closing(f.conn.execute(
                                "INSERT INTO workflow_seq_evidence(id,run_id,kind,evidence_bytes,evidence_digest,"
                                "task_id,principal,session_id,result_id) SELECT id||'-conflict',run_id,kind,"
                                "evidence_bytes,?,task_id,principal,session_id,result_id FROM workflow_seq_evidence "
                                "WHERE kind='outer' AND visit_id IS NULL", ('0' * 64,))) as cursor:
                            assert cursor.rowcount == 1
        finally:
            release.set()
            await asyncio.wait_for(asyncio.shield(owner.task), 65)
        if f.scenario == 'early':
            assert owner.reason is None and f.puts == [f.parent] and not f.queue.is_running()
            await _boot_services(f, state, None)
    assert all(not queue.has_unretired_puts() for _, _, _, queue in passes)
    observed = [(reason, running, puts) for reason, running, puts, _ in passes]
    print('VALIDATION', f.scenario, owner.reason, completed, errors, observed, flush=True)
    current = f.db_path.stat()
    assert owner.identity == (current.st_dev, current.st_ino)
    if f.scenario in ('early', 'late'):
        assert not errors and completed == ['validated', 'finished'] and owner.reason is None
        expected = ([(None, False, [f.parent]), (None, False, [])] if f.scenario == 'early'
                    else [(PENDING, False, []), (None, True, [f.parent])])
        assert observed == expected and f.queue._queue.qsize() == 1
    else:
        assert not completed and len(errors) == 1 and not f.puts and not f.inputs
        assert f.recovery_start == _attempts(f) and f.baseline == _watermark(f)
        if f.scenario == 'invalid':
            assert errors == ['initiator_source_outer_conflict'], errors
            assert owner.reason == 'coding_startup_validation_invalid' and f.org._startup_publication_held
            assert f.org.slug in state.broken_orgs and f.org.slug not in state.orgs
            assert state._startup_held_orgs[f.org.slug] is f.org and f.org._runner_admission_closed
        else:
            assert errors == ['deadline_interrupt'], errors
            assert owner.reason == EXHAUSTED and state.orgs[f.org.slug] is f.org
        _idle(f)


def _lineage(shell: dict, f: Any) -> None:
    """Two failed workers at 19 and 20 manual supersession edges, respectively."""
    from runtime.infrastructure.db.tasks import InvalidLineage, VerifiedRetry
    roots = [f.parent, *(f'prior-{i}' for i in range(1, 21))]
    f.lineage = tuple(roots[:20])
    f.remote, f.too_far = 'at-limit', 'outside-limit'
    stamp = datetime.now(timezone.utc)
    with f.db._lock, f.conn:
        f.conn.execute('BEGIN IMMEDIATE').close()
        for i in range(20, 0, -1):
            key = roots[i]
            f.db._insert_task_uncommitted(shell['TaskRecord'](id=key, assigned_agent=MANAGER,
                brief='Earlier root', status='superseded', completed_at=stamp))
            if i >= 19:
                f.db._insert_task_uncommitted(shell['TaskRecord'](id=f.remote if i == 19 else f.too_far,
                    assigned_agent=WORKER, task_type='subtask', brief='Failed earlier work',
                    parent_task_id=key, status='failed', completed_at=stamp))
            f.db.insert_audit_log_uncommitted(key, 'founder', 'escalation_resolved',
                dict(decision='supersede', resolution_path='manual_break_glass'))
            f.db.insert_audit_log_uncommitted(key, 'founder', 'escalation_superseded',
                dict(successor_root=roots[i - 1], prior_block_kind='escalated', actor='founder'))
    assert f.db.verify_retry_link(f.parent, WORKER, f.too_far) == InvalidLineage('lineage_record_limit_20')
    assert f.db.verify_retry_link(f.parent, WORKER, f.remote) == VerifiedRetry(f.lineage)


def _failed_spawn(f: Any, delegate: Any, args: tuple, kwargs: dict) -> None:
    # The callback, step and decision claim are durable before this writer.
    # Fail the initial attribute audit with the new child visible only inside.
    before = _watermark(f)
    inserted = []
    audit = f.db.insert_audit_log_uncommitted

    def fail(key: str, actor: str, action: str, payload: dict) -> int:
        if action != 'task_attribute_set':
            return audit(key, actor, action, payload)
        assert f.conn.in_transaction and f.db._lock._is_owned()
        assert payload['new'] == {'present': True, 'value': 'private'}
        assert f.conn.execute('SELECT 1 FROM tasks WHERE id=?', (key,)).fetchone()
        assert f.conn.execute('SELECT 1 FROM task_attribute_initial_values WHERE task_id=?', (key,)).fetchone()
        inserted.append(key)
        raise sqlite3.OperationalError('private admission failure')

    with patch.object(f.db, 'insert_audit_log_uncommitted', fail):
        try:
            delegate(*args, **kwargs)
        except sqlite3.OperationalError as exc:
            assert str(exc) == 'private admission failure'
        else:
            raise AssertionError('attribute audit failure committed')
    key, = inserted
    assert not f.conn.in_transaction and before == _watermark(f)
    with closing(_reader(f)) as reader:
        reader.execute('BEGIN')
        assert reader.execute('SELECT status,block_kind FROM tasks WHERE id=?',
                              (f.parent,)).fetchone() == ('in_progress', None)
        assert reader.execute("SELECT id FROM audit_log WHERE task_id=? AND action='orchestration_step' "
                              "AND json_extract(payload,'$.step_number')=4", (f.parent,)).fetchone()
        for table in ('task_attribute_admissions', 'task_attribute_initial_values',
                      'task_attribute_value_events', 'audit_log'):
            assert not reader.execute('SELECT 1 FROM ' + table + ' WHERE task_id=?', (key,)).fetchone()
    assert not eligible(f.org.orchestrator, f.db.get_task(f.parent))
    assert not f.queue._queue.qsize()
    print('SPAWN rollback with saved step, no child or eligible return', key, flush=True)


def _sibling_bounds(f: Any, task: Any, manager: Any, owner: Any, entry: Any, business: Any) -> None:
    """Separate a complete busy read from overflow and from unrelated history."""
    from runtime.models import TaskRecord
    from runtime.orchestrator.task_pause import DeferredRootPause
    from runtime.workflows._read_exhaustion import ReadExhaustion
    from runtime.workflows.coding_authority_history import CodingAuthorityHistoryError
    from runtime.workflows.sequential_history import _sql_budgets
    from runtime.workflows.sequential_refusals import HistoryRefusal

    assert f.db._lock._is_owned()
    before = _attempts(f)
    stage = 'selection' if owner is None else 'writer'
    observe = sequential_initiator.observe_dependencies
    # Tie the synthetic rows to each other, after the real first
    # carrier. Backdating them would change the revision evidence.
    stamp = datetime.now(timezone.utc)
    siblings = [f'private-sibling-{i}' for i in range(262)]
    seen, acquisitions = [], []
    fault = None

    def watch(sql: str) -> None:
        if not (sql.startswith('SELECT rowid FROM tasks ') and 'LIMIT 257' in sql):
            return
        conn, meter = _sql_budgets.get()[-1]
        assert conn is f.conn
        acquisitions.append((sql, meter, meter.accepted_rows))
        # Spend only the private probe's remaining allowance at the actual
        # key read. The unmodified reader and SQLite hook must refuse it.
        if fault == 'sql':
            meter.sql_limit = meter.sql_steps
        elif fault == 'deadline':
            meter.deadline = time.monotonic()
        elif fault == 'rows':
            meter.accepted_rows = 8192
        elif fault == 'bytes':
            meter.consumed += meter.remaining_bytes
        elif fault == 'work':
            meter.traversed = meter.traversal_limit

    def measured(*args: Any, **kwargs: Any) -> dict:
        try:
            state = observe(*args, **kwargs)
        except (ValueError, sqlite3.Error) as exc:
            cause = exc.__cause__
            if isinstance(cause, ReadExhaustion):
                assert cause.allowance is acquisitions[0][1]
                seen.append(cause.dimension)
            elif isinstance(exc, HistoryRefusal):
                seen.append(exc.code)
            elif isinstance(exc, CodingAuthorityHistoryError):
                seen.append('projection')
            raise
        seen.append((state['ordinary_task_ids'], state['ordinary_outstanding']))
        return state

    def blocked(expected: Any) -> None:
        outer = _ReadBudget()
        with _sql_budget(f.conn, outer), f.db.observe_trace(watch) as trace:
            if owner is None:
                assert not eligible(f.org.orchestrator, task, manager=manager)
            else:
                try:
                    business(owner, entry, manager)
                except DeferredRootPause:
                    pass
                else:
                    raise AssertionError('claim crossed live siblings')
            # Require restoration of the enclosing progress hook on refusal.
            with closing(f.conn.execute('SELECT count(*) FROM tasks WHERE length(id)>0')) as cursor:
                assert cursor.fetchone()[0] >= 256
            assert outer.sql_steps > 0
        assert not trace.failed and seen == [expected], (stage, fault, seen)
        assert _attempts(f) == before
        (query, meter, initial), = acquisitions
        if fault is None:
            width = 257 if expected == 'initiator_dependency_bounds' else 256
            assert meter.accepted_rows - initial >= width * 2
            with closing(f.conn.execute('EXPLAIN QUERY PLAN ' + query)) as plan:
                details = [row[-1] for row in plan]
            assert any('SEARCH tasks USING INDEX ' in line and
                       ('workflow_seq_live_children' in line or 'idx_tasks_parent' in line) for line in details), details
            print('SIBLING PLAN', stage, width, details, 'rows/work/bytes/steps', meter.accepted_rows,
                  meter.traversed, meter.consumed, meter.sql_steps, flush=True)
        else:
            print('SIBLING REFUSAL', stage, fault, seen[0], flush=True)
        seen.clear()
        acquisitions.clear()

    f.conn.execute('SAVEPOINT siblings').close()
    try:
        with patch.object(sequential_initiator, 'observe_dependencies', measured):
            for i, key in enumerate(siblings, 1):
                f.db._insert_task_uncommitted(TaskRecord(id=key, parent_task_id=f.parent,
                    assigned_agent=WORKER, team='engineering', task_type='subtask', brief='Other assignment',
                    created_at=stamp))
                if i == 256:
                    blocked((siblings[:i], siblings[:i]))
                    print('SIBLINGS', stage, i, 'busy', flush=True)
                    for fault in ('rows', 'work', 'bytes', 'deadline', 'sql'):
                        blocked(fault)
                    for fault, value in (('malformed', b'wrong storage'), ('oversize', 'x' * 1048577)):
                        f.conn.execute('UPDATE tasks SET team=? WHERE id=?', (value, key)).close()
                        blocked('projection')
                    f.conn.execute("UPDATE tasks SET team='engineering' WHERE id=?", (key,)).close()
                    fault = None
                if i == 257:
                    blocked('initiator_dependency_bounds')
                    print('SIBLINGS', stage, i, 'overflow', flush=True)
            with closing(f.conn.executemany("UPDATE tasks SET status='completed',completed_at=created_at "
                    "WHERE id=?", [(key,) for key in siblings])) as cursor:
                assert cursor.rowcount == 262
            assert eligible(f.org.orchestrator, task, manager=manager, invocation=owner)
            assert seen == [([], [])] and _attempts(f) == before
            print('SIBLINGS', stage, 262, 'settled', flush=True)
            # Retain one terminal and one live member. The live member
            # occurs in both the parent lookup and the join, exactly once.
            fanout = dict(manager_agent=MANAGER, children_ids=[siblings[1], siblings[0]], width=2)
            f.conn.execute("UPDATE tasks SET status='pending',completed_at=NULL WHERE id=?", (siblings[1],)).close()
            f.conn.execute('UPDATE tasks SET active_fanout=? WHERE id=?', (json.dumps(fanout), f.parent)).close()
            seen.clear()
            assert not eligible(f.org.orchestrator, task, manager=manager, invocation=owner)
            assert seen == [(siblings[:2], [siblings[1]])] and _attempts(f) == before
            print('SIBLINGS', stage, 'retained join', flush=True)
    finally:
        f.conn.execute('ROLLBACK TO siblings').close()
        f.conn.execute('RELEASE siblings').close()


def _dispatch_checks(f: Any, task: Any, manager: Any, owner: Any = None,
                     entry: Any = None, business: Any = None) -> None:
    if f.scenario == 'lineage-child':
        _lineage_checks(f, task, manager, owner, entry, business)
        return
    from runtime.orchestrator.ordinary_return import _Dispatch
    from runtime.orchestrator.task_pause import DeferredRootPause
    from runtime.workflows.sequential_refusals import HistoryRefusal
    stage = 'selection' if owner is None else 'writer'
    checks = [
        ('ordinary_live_generation', "UPDATE audit_log SET action='withheld' WHERE task_id=? "
         "AND action='authority_policy_v2_result_stage' AND json_extract(payload,'$.stage')='decision_applied'",
         (f.parent,)),
        ('ordinary_live_generation', "UPDATE audit_log SET payload=json_set(payload,'$.report_digest','drift') "
         "WHERE task_id=? AND action='authority_policy_v2_result_stage' "
         "AND json_extract(payload,'$.stage')='decision_applied'", (f.parent,)),
        ('ordinary_child_owner', "UPDATE tasks SET note='Delegated to other (child=wrong)' WHERE id=?", (f.parent,)),
        ('ordinary_child_ambiguous', "UPDATE tasks SET brief='other' WHERE id=?", (f.children[-1],)),
    ]
    if f.scenario in TERMINAL_RETURNS:
        child = f.children[-1]
        checks = [
            ('ordinary_child_owner', "UPDATE tasks SET note='wrong' WHERE id=?", (f.parent,)),
            ('ordinary_child_ambiguous', "UPDATE tasks SET brief='other' WHERE id=?", (child,)),
            ('ordinary_held', 'UPDATE task_pause_controls SET held=1,generation=generation+1 WHERE root_task_id=?',
             (getattr(f, 'outer', f.parent),)),
        ]
        if f.scenario == 'nested':
            for fault, change in (
                ('team', "team='other'"), ('actor', "assigned_agent='other'"),
                ('cancelled', 'cancelled_at=created_at'), ('superseded', "status='superseded'"),
                ('cycle', 'parent_task_id=id'), ('missing', "parent_task_id='absent'"),
                ('join', "active_fanout=json_set(active_fanout,'$.children_ids[1]','wrong')"),
            ):
                checks.append(('ordinary_ancestry', f'UPDATE tasks SET {change} WHERE id=?', (f.outer,), fault))
            checks.append(('ordinary_competing_owner', "UPDATE tasks SET parent_task_id='absent' WHERE id=?",
                           (f.outer,), 'non-root-control'))
            checks.append(('ordinary_control', 'UPDATE task_pause_controls SET root_task_id=? WHERE root_task_id=?',
                           (f.sibling, f.outer)))
        elif f.scenario == 'recovered-child':
            for fault, change in (
                ('claimed', "state='claimed'"), ('accepted', "state='callback_accepted'"),
                ('agent', "agent='other'"), ('origin', "origin_session_id='other'"),
                ('sid', "recovery_session_id='other'"), ('accepted-sid', "accepted_result_session_id='other'"),
                ('result', 'accepted_result_id=accepted_result_id-1'), ('settlement', 'settled_at=NULL'),
            ):
                checks.append(('ordinary_recovery', f'UPDATE task_completion_recoveries SET {change} WHERE task_id=?',
                               (child,), fault))
            for action, aggregate, value in (
                ('session_start', 'min', "agent='other'"), ('session_end', 'max', "agent='other'"),
                ('completion_report', 'min', "action='withheld'"),
                ('completion_report', 'max', "payload=json_set(payload,'$.confidence',1)"),
            ):
                code = 'ordinary_report_body' if 'confidence' in value else 'ordinary_recovery'
                checks.append((code, f'UPDATE audit_log SET {value} WHERE id=(SELECT {aggregate}(id) FROM audit_log '
                               'WHERE task_id=? AND action=?)', (child, action), aggregate, action))
        else:
            checks.extend([
                ('ordinary_no_launch', "UPDATE tasks SET note='failed' WHERE id=?", (child,), 'note'),
                ('ordinary_no_launch', 'UPDATE tasks SET orchestration_step_count=1 WHERE id=?', (child,), 'step'),
                ('ordinary_competing_owner', "INSERT INTO task_results(task_id,agent,session_id,created_at) "
                 "SELECT id,assigned_agent,'conflict',created_at FROM tasks WHERE id=?", (child,), 'result'),
            ])
            for fault, change in (
                ('missing', "action='withheld'"), ('agent', "agent='other'"),
                ('owner', "payload=json_set(payload,'$.logical_owner','other')"),
                ('count', "payload=json_set(payload,'$.count',1)"),
                ('started', "payload=json_set(payload,'$.kind','started')"),
                ('unclosed', "payload=json_set(payload,'$.disposition','unclosed_preparation')"),
                ('cause', "payload=json_set(payload,'$.first_cause.stage','changed')"),
            ):
                checks.append(('ordinary_no_launch', f'UPDATE audit_log SET {change} WHERE task_id=? '
                               "AND action='task_native_launch_boundary' AND json_extract(payload,'$.count')=2",
                               (child,), fault))
    if f.scenario == 'spent':
        _sibling_bounds(f, task, manager, owner, entry, business)
        # Replay only the shape of a retired producer inside each savepoint.
        # Its settled flag says nothing about surviving cleanup obligations.
        store = f.db._task_pause_store
        journal = store.row_uncommitted(f.parent)['journal']
        older = next(tail['native_entry'] for inv, tail in f.tails
                     if inv.task.id == f.parent and inv.session_id != f.previous)
        unknown = dict(older, phase='unknown', context=dict(older['context'],
                       execution_unknown=True, producer_settled=True))
        update = 'UPDATE task_pause_controls SET admission_journal_json=? WHERE root_task_id=?'
        checks.append(('ordinary_producer_busy', update, (json.dumps(dict(journal,
                       entries=[unknown, *journal['entries']])), f.parent)))
        if owner is not None:
            live, = journal['entries']
            assert live['id'] == owner.identity and live['phase'] == 'prepared'
            assert live == entry and live['retry']['ordinal'] == 0 and not live['context']
            previous = dict(live['retry'], ordinal=1, budget=1, schedule=[0])
            for name, entries in (
                ('missing', []),
                ('unknown', [dict(live, phase='unknown')]),
                ('agent', [dict(live, agent=WORKER)]),
                ('execution', [dict(live, context=dict(execution_unknown=True))]),
                ('settled', [dict(live, context=dict(execution_unknown=True, producer_settled=True))]),
                ('tag', [dict(live, owner_identity=dict(authority_v2_generation='stale'))]),
                ('fingerprint', [dict(live, fingerprint=dict(live['fingerprint'], count=0))]),
                ('prior', [dict(live, retry=previous)]),
                ('capture', [dict(live, captured_generation=1)]),
                ('started', [dict(live, started_at=previous['enqueued_at'])]),
            ):
                checks.append(('ordinary_preparation', update,
                               (json.dumps(dict(journal, entries=entries)), f.parent), name))
        checks.append(('ordinary_attribute_count', "UPDATE audit_log SET task_id='wrong' WHERE task_id=? "
                       "AND action='task_attribute_set'", (f.children[0],)))
    if len(f.children) == 2:
        # With the first child's start withheld neither candidate is excluded
        # by a positive pre-step start. The parent note still names the second.
        checks.append(('ordinary_child_ambiguous', "UPDATE audit_log SET task_id='wrong' WHERE task_id=? "
                       "AND action='session_start'", (f.children[0],)))
        prior, current = f.children
        checks.extend([
            ('ordinary_child_owner', 'UPDATE tasks SET note=? WHERE id=?',
             (f'Delegated to {WORKER} (child={prior})', f.parent)),
            ('ordinary_child_ambiguous', "UPDATE audit_log SET id=(SELECT max(id)+1 FROM audit_log) "
             "WHERE task_id=? AND action='session_start'", (prior,)),
            ('ordinary_child_ambiguous', 'UPDATE tasks SET parent_task_id=? WHERE id=?', (prior, current)),
            ('ordinary_start', "UPDATE tasks SET current_session_id='different' WHERE id=?", (current,)),
            ('ordinary_report_body', "UPDATE audit_log SET payload=json_set(payload,'$.confidence',1) "
             "WHERE task_id=? AND action='completion_report'", (current,)),
            ('ordinary_control', 'UPDATE task_pause_controls SET root_task_id=? WHERE root_task_id=?',
             (current, f.parent)),
            ('ordinary_held', 'UPDATE task_pause_controls SET held=1,generation=generation+1 WHERE root_task_id=?',
             (f.parent,)),
            ('ordinary_competing_owner', "INSERT INTO manager_supersessions(predecessor_task_id,"
             "successor_task_id,original_root_task_id,actor_agent,actor_session_id,rationale,attestation_evidence,"
             "predecessor_brief,successor_brief,predecessor_brief_sha256,successor_brief_sha256,created_at) "
             "VALUES(?,?,?,?,?,'conflict','{}','','','','',?)",
             (f.parent, prior, f.parent, MANAGER, f.previous, datetime.now(timezone.utc).isoformat())),
        ])
        for key in (f.parent, current):
            checks.extend([
                ('ordinary_competing_owner', "INSERT INTO jobs(id,task_id,agent_name,title,script_text,"
                 "interpreter,status,created_at) SELECT 'JOB-private',id,assigned_agent,'private','','bash',"
                 "'running',created_at FROM tasks WHERE id=?", (key,)),
                ('ordinary_competing_owner', "INSERT INTO task_completion_recoveries(task_id,agent,origin_session_id,"
                 "recovery_session_id,provider_session_id,claimed_at,expires_at,state) SELECT id,assigned_agent,"
                 "current_session_id,'private','provider',created_at,coalesce(completed_at,created_at),? FROM tasks "
                 "WHERE id=?", ('callback_accepted' if key == current else 'claimed', key)),
            ])
    prove = _Dispatch.prove
    reached = []

    def checked(proof: Any, *args: Any, **kwargs: Any) -> tuple:
        try:
            identity = prove(proof, *args, **kwargs)
            reached.append(identity[11][0])
            return identity
        except HistoryRefusal as exc:
            reached.append(exc.code)
            raise
        except ValueError as exc:
            reached.append(str(exc))
            raise

    before = _attempts(f)
    for code, sql, args, *fault in checks:
        reached.clear()
        f.conn.execute('SAVEPOINT dispatch_fault').close()
        try:
            if f.scenario == 'nested' and fault == ['missing']:
                # A control on a non-root independently vetoes the walk.
                # Isolate the missing ancestor without changing the prepared
                # task's fingerprint. Keep the displaced-control case above.
                with closing(f.conn.execute('UPDATE task_pause_controls SET root_task_id=? WHERE root_task_id=?',
                                            (f.sibling, f.outer))) as control:
                    assert control.rowcount == 1
            with closing(f.conn.execute(sql, args)) as cur:
                assert cur.rowcount == 1
            writes = f.conn.total_changes
            with patch.object(_Dispatch, 'prove', checked):
                if owner is None:
                    assert not eligible(f.org.orchestrator, task, manager=manager)
                else:
                    try:
                        business(owner, entry, manager)
                    except DeferredRootPause:
                        assert owner.return_reason == {
                            'ordinary_held': 'held', 'ordinary_producer_busy': 'producer',
                        }.get(code, 'owner')
                    else:
                        raise AssertionError(('accepted stale delegation', code, *fault))
            assert reached == [code], (code, reached, *fault)
            assert _attempts(f) == before and f.conn.total_changes == writes
            table = sql.split()[2 if sql.startswith('INSERT') else 1].split('(')[0]
            print('DISPATCH veto', stage, task.orchestration_step_count, code, table, *fault, flush=True)
        finally:
            f.conn.execute('ROLLBACK TO dispatch_fault').close()
            f.conn.execute('RELEASE dispatch_fault').close()
    if f.scenario == 'spent':
        assert store.row_uncommitted(f.parent)['journal'] == journal
        if owner is not None:
            # A failed cleanup latches locally even when its journal write rolled back.
            reservation = owner.move_reservation
            for field, value in (('cleanup_failed', True), ('possible_launch', True),
                                 ('owner_live', False), ('session_id', f.previous)):
                reached.clear()
                writes = f.conn.total_changes
                assert getattr(reservation, field) != value
                with patch.object(reservation, field, value), patch.object(_Dispatch, 'prove', checked):
                    try:
                        business(owner, entry, manager)
                    except DeferredRootPause:
                        assert owner.return_reason == 'owner'
                    else:
                        raise AssertionError(('accepted stale reservation', field))
                assert reached == ['ordinary_preparation'] and _attempts(f) == before
                assert f.conn.total_changes == writes and getattr(reservation, field) != value
                print('RESERVATION veto', stage, field, flush=True)
            assert entry == live and store.row_uncommitted(f.parent)['journal'] == journal
    if len(f.children) == 2:
        # Keep the earlier structural carrier first for revision accounting.
        # Vary the worker pair independently of the genuine causal audit.
        times = dict(f.conn.execute('SELECT id,created_at FROM tasks WHERE id IN (?,?)', (prior, current)))
        assert times[prior] < times[current]
        for order, stamp in (('tied', times[prior]), ('reversed', times[current])):
            reached.clear()
            f.conn.execute('SAVEPOINT worker_clock').close()
            try:
                f.conn.executemany('UPDATE tasks SET created_at=? WHERE id=?',
                                   [(stamp, prior), (times[prior], current)]).close()
                with patch.object(_Dispatch, 'prove', checked):
                    assert eligible(f.org.orchestrator, task, manager=manager, invocation=owner)
                assert reached == [current] and before == _attempts(f)
                print('CLOCK ORDER', stage, order, prior, current, flush=True)
            finally:
                f.conn.execute('ROLLBACK TO worker_clock').close()
                f.conn.execute('RELEASE worker_clock').close()
        assert dict(f.conn.execute('SELECT id,created_at FROM tasks WHERE id IN (?,?)', (prior, current))) == times
    f.lineage_checks.append(stage)


def _lineage_checks(f, task, manager, owner=None, entry=None, business=None):
    from runtime.infrastructure.db.tasks import InvalidLineage, VerifiedRetry
    from runtime.orchestrator.task_pause import DeferredRootPause
    stage = 'selection' if owner is None else 'writer'
    before = _attempts(f)
    for reason, sql, args in (
        ('manager_mismatch', "UPDATE tasks SET assigned_agent='other' WHERE id=?", (f.lineage[10],)),
        ('lineage_cycle', "UPDATE audit_log SET task_id=? WHERE action='escalation_superseded' AND task_id=?",
         (f.parent, f.lineage[10])),
        ('competing_successors', "INSERT INTO audit_log(task_id,agent,action,payload,timestamp) "
         "VALUES (?,'founder','escalation_superseded',?,?)", (f.lineage[1],
         json.dumps(dict(successor_root=f.lineage[2])), datetime.now(timezone.utc).isoformat())),
    ):
        f.conn.execute('SAVEPOINT lineage_fault').close()
        try:
            with closing(f.conn.execute(sql, args)) as cur:
                assert cur.rowcount == 1
            assert f.db.verify_retry_link(f.parent, WORKER, f.remote) == InvalidLineage(reason)
            if owner is None:
                assert not eligible(f.org.orchestrator, task, manager=manager)
            else:
                try:
                    business(owner, entry, manager)
                except DeferredRootPause:
                    assert owner.return_reason == 'owner'
                else:
                    raise AssertionError(('accepted changed lineage', reason))
            assert _attempts(f) == before
            print('LINEAGE veto', stage, reason, flush=True)
        finally:
            f.conn.execute('ROLLBACK TO lineage_fault').close()
            f.conn.execute('RELEASE lineage_fault').close()
        assert f.db.verify_retry_link(f.parent, WORKER, f.remote) == VerifiedRetry(f.lineage)
    f.lineage_checks.append(stage)


def _pending_input(f: Any, task: Any, sid: str, binding: dict, prompt: str, *, tagged: bool = False) -> None:
    from runtime.workflows.sequential_refusals import HistoryRefusal
    old = f.entries[-1][2]
    step = task.orchestration_step_count
    assert step in ((4,) if tagged or f.scenario == 'lineage-child' else (5, 6)) and old != sid and old not in prompt
    owner, = [call for call in f.commits if call.session_id == sid]
    assert owner.admitted and owner.owner == ('v2' if tagged else 'ordinary') and owner.task.status == 'pending'
    assert owner.task.current_session_id == old and owner.task.block_kind is None
    if tagged:
        assert owner.metadata['authority_v2_generation'] == f.generation
        assert not f.claims.count((f.parent, 'pending', None, step))
        with closing(_reader(f)) as reader:
            assert reader.execute('SELECT state,next_session_id FROM authority_policy_v2_recovery_notifications '
                'WHERE notification_id=?', (f.generation,)).fetchall() == [('settled', sid)]
            assert reader.execute('SELECT state,generation_id FROM authority_policy_v2_root_dispatch').fetchall() == [
                ('admitted', f.generation)]
            assert reader.execute('SELECT lifecycle_state,spending_result_id,decision_state FROM '
                'authority_policy_v2_continue_envelopes').fetchall() == [('active', None, None)]
        assert f.org.sessions.get_by_session(sid) == (f.parent, MANAGER)
    else:
        assert f.claims.count((f.parent, 'pending', None, step)) == 1
    assert f.inputs.count((f.parent, MANAGER, sid)) == 1 and f.handles[sid].poll() is None
    assert f.snapshots.count(sid) == 1 and binding['session_id'] == sid
    with closing(_reader(f)) as reader:
        row, = reader.execute('SELECT binding_id FROM authority_policy_v2_session_bindings '
                              'WHERE root_task_id=? AND manager_agent=? AND manager_session_id=?',
                              (f.parent, MANAGER, sid))
        assert row == (binding['binding_id'],)
        assert not reader.execute('SELECT 1 FROM task_results WHERE session_id=?', (sid,)).fetchone()
    preview, final = [row for row in f.builds if row[0] == old]
    assert preview == (old, ('pending', old), [], '')
    assert final[:3] == (old, ('in_progress', sid), [(f.parent, MANAGER, sid)])
    with f.db.coherent_read_view() as conn:
        try:
            sequential_initiator.delivered_page(conn, f.parent, MANAGER, old)
        except HistoryRefusal as exc:
            assert exc.code == 'initiator_session_conflict'
        else:
            raise AssertionError('former session read the correction delivery')
        page = sequential_initiator.delivered_page(conn, f.parent, MANAGER, sid)
    assert f.pages[sid] == page == dict(notifications=[], cursor=None)
    header = 'Workflow events (stored delivery for this session):\n'
    assert prompt.count(header) == 1 and final[3].startswith('\n' + header)
    rendered = json.loads(prompt.split(header)[1].splitlines()[0])
    assert rendered == json.loads(final[3].splitlines()[-1]) and rendered['page'] == page
    assert not rendered['ordinary_outstanding'] and not rendered['unfinished_runs']
    _prior_steps(f, prompt)
    print('TAGGED before POST' if tagged else 'CORRECTION before POST', step, 'no preview read, previous refused, one fresh delivery', flush=True)


def _feedback(f: Any, step: int, reason: str, before: dict, children: list[str]) -> None:
    _settled(f, f.entries[-1][2])
    parent = f.db.get_task(f.parent)
    assert parent.current_session_id == f.entries[-1][2]
    assert (parent.status, parent.block_kind, parent.revision_count, parent.orchestration_step_count) == (
        'pending', None, 0, step)
    after = _watermark(f)
    assert f.children == children and len(after['results']) == len(before['results']) + 2
    assert [t[0] for t in after['tasks']] == [t[0] for t in before['tasks']]
    feedback = [r['payload']['decision'] for r in f.db.get_audit_logs(f.parent)
                if r['action'] == 'orchestration_step' and r['payload']['step_number'] == step]
    assert [d['action'] for d in feedback] == ['delegate', 'feedback']
    text = feedback[-1]['reason']
    assert reason in text
    assert f.conn.execute("SELECT count(*) FROM task_results WHERE task_id=? AND session_id='' "
                          "AND output_summary=?", (f.parent, text)).fetchone()[0] == 1
    (_, target, metadata), = f.queue._queue._queue
    assert target == f.parent and not metadata
    print('FEEDBACK', f.mode, step, reason, 'no child or revision', flush=True)


async def _retry_after_failure(f: Any) -> None:
    failed, = f.children
    f.actions[:0] = ['missing-link', 'invalid-link', 'retry']
    for step, action, reason in ((4, 'missing-link', 'retry_link_required'), (5, 'invalid-link', 'retry_not_failed')):
        before = _watermark(f)
        await _advance(f, action)
        _feedback(f, step, reason, before, [failed])
        await _periodic(f)
        assert f.queue._queue.qsize() == 1
    await _advance(f, 'retry')
    _settled(f, f.entries[-1][2])
    old, fresh = f.children
    assert old == failed and old != fresh and f.db.get_task(fresh).revisit_of_task_id == old
    parent = f.db.get_task(f.parent)
    assert parent.revision_count == 0 and parent.orchestration_step_count == 6
    f.previous, f.step = parent.current_session_id, parent.orchestration_step_count
    await _advance(f, 'child')
    _settled(f, f.entries[-1][2])
    assert f.db.get_task(fresh).status == 'completed' and f.db.get_task(old).status == 'failed'
    assert not run_step._current_unresolved_failed_leaves(f.org.orchestrator, [f.db.get_task(old)], parent)
    assert _queued_return(f).identity[11][0] == fresh
    before = _watermark(f), _attempts(f)
    await _advance(f, 'loss', drop=True)
    await _drained(f)
    _no_entry(f, *before)
    await _periodic(f)
    assert _queued_return(f).identity[11][0] == fresh
    print('RETRY linked', f.mode, old, fresh, 'original retired', flush=True)


def _applied_receipt(f: Any, reader: sqlite3.Connection) -> None:
    rows = reader.execute('SELECT d.generation_id,e.result_id,e.spending_result_id,d.state,e.lifecycle_state,'
        'e.decision_state,n.state,n.next_session_id FROM authority_policy_v2_root_dispatch d '
        'JOIN authority_policy_v2_continue_envelopes e USING(root_task_id,envelope_id) '
        'JOIN authority_policy_v2_recovery_notifications n USING(root_task_id,envelope_id,result_id) '
        'WHERE n.notification_id=d.generation_id AND d.root_task_id=?', (f.parent,)).fetchall()
    first, = [sid for action, _, sid, result in f.entries if action == 'delegate' and result == f.spawn[0]]
    assert rows == [(*f.receipt, 'retired', 'consumed', 'applied', 'settled', first)]
    stages = [json.loads(raw) for raw, in reader.execute(
        "SELECT payload FROM audit_log WHERE action='authority_policy_v2_result_stage' ORDER BY id")]
    assert [a['stage'] for a in stages if a.get('spending_result_id') == f.spawn[0]] == [
        'spent', 'decision_claimed', 'decision_applied']


async def _later(f: Any) -> None:
    f.actions.insert(0, 'delegate')
    await _advance(f, 'delegate')
    _, _, f.previous, result = f.entries[-1]
    _settled(f, f.previous)
    prior, current = f.children
    assert prior != current and result > f.spawn[0]
    print('LATER first child and revision', f.first_child, f.revisions, flush=True)
    assert f.first_child[0] not in f.children and f.first_child[1] != WORKER
    assert f.revisions == (0, 0, 0)
    parent = f.db.get_task(f.parent)
    f.step = parent.orchestration_step_count
    assert f.step == 5 and parent.current_session_id == f.previous
    assert f.db.authority_policy_v2_completion_dispatch_context(
        root_task_id=f.parent, result_row_id=result).kind == 'later'
    with closing(_reader(f)) as reader:
        _applied_receipt(f, reader)
    await _advance(f, 'child')
    _settled(f, f.entries[-1][2])
    assert f.db.get_task(current).status == 'completed'
    assert _queued_return(f).identity[11][0] == current
    before = _watermark(f), _attempts(f)
    await _advance(f, 'loss', drop=True)
    await _drained(f)
    _no_entry(f, *before)
    from runtime.orchestrator.prompt_loader import load_agent_with_revision
    manager = load_agent_with_revision(f.org.orchestrator._paths, MANAGER)
    assert manager is not None
    with f.db._lock:
        _dispatch_checks(f, parent, manager)
    await _periodic(f)
    assert _queued_return(f).identity[11][0] == current
    print('LATER ordinary delegate', result, prior, current, flush=True)


async def _at_cap(f: Any) -> None:
    assert f.org.orchestrator._notifier is None
    before = _watermark(f)
    f.actions = ['retry']
    await _advance(f, 'retry')
    _settled(f, f.entries[-1][2])
    await _drained(f)
    parent = f.db.get_task(f.parent)
    assert (parent.status, parent.block_kind, parent.revision_count, parent.orchestration_step_count) == (
        'escalated', None, 1, 5)
    assert len(f.children) == 2 and f.db.get_task(f.failed_child).status == 'failed'
    events = f.db.get_audit_logs(f.parent)
    raised, = [r for r in events if r['action'] == 'escalation']
    hook, = [r for r in events if r['action'] == 'authority_hook']
    assert raised['payload']['reason'] == parent.note == 'iteration_budget_exhausted: revise budget (1 rounds) exhausted'
    assert hook['payload']['causal_escalation_audit_id'] == raised['id']
    assert hook['payload']['reason_code'] == 'runtime_revise_budget_exhausted'
    assert not f.evaluations and not f.refusals
    f.notified.assert_called_once()
    after = _watermark(f)
    assert len(after['tasks']) == len(before['tasks']) == 8 and len(after['results']) == 11
    await _periodic(f)
    await _drained(f)
    assert after == _watermark(f)
    print('CAP stopped', f.mode, 'revision 1, no third child', flush=True)


async def _finish(f: Any) -> None:
    if f.scenario in ('manager-capacity', 'manager-prepared'):
        await _refusals(f, f.parent)
        return
    if f.phase in ('boot', 'periodic'):
        if f.phase == 'boot':
            assert f.owned == [('seq_source_wait_set', True)], f.owned
            if f.scenario == 'tail':
                sources, controls = f.keys
                print('PAGE', f.mode, f.source_pages, f.control_pages, flush=True)
                assert f.source_pages == [('', sources[-1], sources), (sources[31], sources[-1], sources[32:])]
                assert f.control_pages == [('', controls[:32])]
                assert f.puts == [f.parent]
        wakes = sum(call.args[0] == f.parent for call in f.wake.call_args_list)
        assert wakes, 'target never reached by recovery'
        print('RECOVERY', f.mode, 'wakes', wakes, 'observations', f.examinations, 'owned', f.owned,
              'pending', f.queue._queue.qsize(),
              'parent puts/takes', f.puts.count(f.parent), f.takes.count(f.parent),
              'inbox pending', bool(observation(f.db, f.parent)['pending']), flush=True)
        examined = tuple(f.examinations)
        _parked(f)
        if not f.queue._queue.qsize():
            healthy = ('pending', False, False, [], None)
            assert healthy in examined, 'no healthy examination'
            assert any(answer is None and healthy in reads for answer, reads in f.wake_reads), f.wake_reads
            assert f.baseline == _watermark(f)
            assert not f.errors and f.puts == f.takes
            _idle(f)
            assert f.recovery_start == _attempts(f)
            if f.scale is not None:
                f.clock.append(('censored', f.parent, time.monotonic_ns()))
            print('MISS', f.mode, 'eligible, no new put/take/input/claim/commit/snapshot, unchanged DB',
                  f.recovery_start, flush=True)
            raise AssertionError(f'{f.mode}: examined eligible manager but lost ordinary return')
    if f.scenario == 'capped-child':
        await _at_cap(f)
        return
    if f.scenario == 'retry-child':
        await _retry_after_failure(f)
    if f.scenario == 'later':
        await _later(f)
    if f.phase == 'mail':
        await _next_delegation(f)
    elif f.phase == 'collision':
        await _collision(f)
    elif f.phase == 'intact' and f.scenario in ('ordered8', 'eligibility', 'prepared', 'writer'):
        await _capture_order(f)
    else:
        await _advance(f, f.ending)
    if f.phase == 'volume':
        assert f.sized == ['selection', 'writer']
    parent = f.db.get_task(f.parent)
    parked = f.ending == 'escalate'
    assert not f.actions and parent.status.value == ('escalated' if parked else 'completed')
    assert parent.block_kind is None and (parent.completed_at is None) == parked
    if parked:
        assert parent.note == 'authority_v2_refusal:policy_no_continue'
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
    if f.background:
        n = f.background
        assert counts == (workflow+n, 4*workflow+n, (9 if workflow else 3)+3*n, workflow+n), counts
        assert f.baseline['runs'] == _watermark(f)['runs']
        assert f.baseline['visits'] == _watermark(f)['visits']
    elif f.phase == 'mail':
        assert counts == (3, 12, 20, 3), counts
    elif f.mode == 'unlaunched':
        assert counts == (0, 0, f.step + 1, 0), counts
    elif f.phase == 'collision' and f.scenario.startswith('next-'):
        assert f.step == 4 and len(set(f.children)) == 2
        assert counts == (1, 4, 11, 1), counts
    elif f.scenario == 'later':
        assert f.step == 5 and len(set(f.children)) == 2 and counts == (1, 4, 12, 1), counts
    elif f.scenario == 'nested':
        assert counts == (1, 4, 11, 1), counts
    elif f.scenario in ('executor-child', 'refused-child'):
        assert counts == (1, 4, 8, 1), counts
    elif f.scenario == 'retry-child':
        assert f.step == 6 and counts == (1, 4, 15, 1), counts
    elif f.scenario == 'lineage-child':
        assert f.step == 4 and counts == (1, 4, 11, 1), counts
        assert f.db.get_task(f.children[0]).revisit_of_task_id == f.remote
        assert all(f.db.get_task(key).status == 'failed' for key in (f.remote, f.too_far))
    else:
        assert counts == (workflow, 4 * workflow, f.step + 2 + 4 * workflow, workflow), counts
    _, _, sid, result_id = f.entries[-1]
    assert parent.current_session_id == sid
    print('APPLIED', f.mode, f.parent, f.step, f.step + 1, f.previous, sid, counts, flush=True)
    if not hasattr(f, 'commits'):
        await _drained(f)
        return
    assert len([call for call in f.consume.call_args_list if call.args[1] == f.parent
                and call.kwargs['result_row_id'] == result_id]) == 1
    step, = [r for r in events if r['action'] == 'orchestration_step' and r['payload']['step_number'] == f.step + 1]
    assert step['payload']['decision']['action'] == f.ending
    begin, = [r for r in events if r['action'] == 'session_start' and r['payload']['session_id'] == sid]
    end, = [r for r in events if r['action'] == 'session_end' and r['id'] > begin['id']]
    assert begin['agent'] == end['agent'] == MANAGER and 'session_id' not in end['payload']
    if f.scenario == 'legacy':
        assert not parked and not f.db.get_authority_policy_v2_attempt_for_result(result_id)
    elif not parked:
        assert authenticated_omitted_result(f.db, result_id=result_id, task_id=f.parent, agent=MANAGER)
    if f.scenario == 'nested':
        _settled(f, sid)
        assert [item[1] for item in f.queue._queue._queue] == [f.outer]
        await _advance(f, 'join')
        assert f.db.get_task(f.outer).status == 'completed'
        assert len([r for r in f.db.get_audit_logs(f.outer) if r['action'] == 'fanout_join']) == 1
        await _drained(f)
        print('NESTED joined once', f.outer, f.parent, f.sibling, flush=True)
    elif workflow and not parked:
        await _retained_done(f, sid)
    else:
        await _drained(f)
        if parked:
            _escalated(f, sid, result_id)
        else:
            assert not f.snapshots
            _settled(f, sid)
    watermark = _watermark(f)
    extra = int(f.phase == 'collision' and f.scenario.startswith('next-') or f.scenario in ('retry-child', 'later'))
    if f.scenario == 'nested':
        extra += 2
    if f.scenario == 'lineage-child':
        extra += 22  # twenty earlier roots and two failed workers
    if f.phase == 'mail':
        extra += 10
        workflow += 2
    per_history = 4 if f.scale is None else 3  # Page cases also seed one held root each.
    assert len(watermark['tasks']) == (7 if workflow else 2) + per_history * f.background + extra
    assert watermark['inbox'] == watermark['spent'] and len(watermark['inbox']) == workflow + f.background
    await _periodic(f)
    assert watermark == _watermark(f) and f.puts == f.takes
    _idle(f)
    if f.scale is not None:
        f.clock.append(('drained', f.parent, time.monotonic_ns()))
        for name in ('start_audit', 'committed', 'commit', 'executor', 'report', 'release'):
            assert sum(kind == name and key == f.parent for kind, key, _ in f.clock) == 1, (name, f.clock)
        stamps = {kind: at for kind, key, at in f.clock if key == f.parent}
        assert stamps['put'] <= stamps['permit'] <= stamps['take'] <= stamps['start_audit']
        assert stamps['start_audit'] <= stamps['committed'] <= stamps['commit'] <= stamps['executor']
        assert stamps['executor'] <= stamps['report'] <= stamps['release'] <= stamps['drained']
        if f.phase != 'boot':
            worker = {kind: at for kind, key, at in f.clock if key == f.children[0]}
            assert worker['report'] <= worker['terminal'] <= worker['release'] <= stamps['permit']
    print('ONE', f.mode, sid, counts, f.clock, flush=True)


async def _arm(shell: dict, phase: str, scratch: str) -> None:
    entered = time.monotonic_ns()
    mode = phase
    fields = phase.split(':') if ':' in phase else [phase, 'none', 'done']
    phase, loss, ending = fields[:3]
    scenario = fields[3] if len(fields) == 4 else ''
    scale = int(scenario.split('-')[1]) if scenario.startswith(('scale-', 'time-')) else None
    assert scale in (None, 0, 4, 12, 61)
    deferred = phase == 'boot' and scenario in ('early', 'late', 'invalid', 'exhaust')
    if mode in RECOVERY_CASES or mode == 'linked':
        phase = 'ordinary'
    shell['usage_failures'] = []
    home = Path(scratch).resolve()
    os.environ['HAPPYRANCH_DAEMON_HOME'] = str(home)
    for key in ('HAPPYRANCH_TASK_TMP_ROOT', 'HAPPYRANCH_TASK_SCRATCH_MANIFEST'):
        os.environ.pop(key, None)
    lock = acquire_daemon_lock(home)
    prepare_layout_references()
    background = None
    if phase not in ('boot', 'reopen'):
        if scenario in ('source', 'control', 'tail'):
            background = await asyncio.to_thread(_background_settings, shell)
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
        with ExitStack() as startup:
            interrupted = _interrupt_load(startup) if deferred else []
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
                entries=[], snapshots=[], children=[], actions=[ending], loss=loss, ending=ending,
                scenario=scenario, scale=scale, background=0)
            checkpoint = home / 'return.json'
            if phase in ('boot', 'reopen'):
                f.parent, f.step, f.previous, child, inode, f.baseline = json.loads(checkpoint.read_text())
                if scenario == 'nested':
                    f.outer = f.db.get_task(f.parent).parent_task_id
                    f.sibling, = [key for key in f.db.get_children(f.outer) if key != f.parent]
                assert inode == f.db_path.stat().st_ino and f.baseline == _watermark(f)
                f.children.append(child)
                if scale is not None:
                    f.background = scale
                if scenario in ('source', 'control', 'tail'):
                    f.background = 32
                    if phase == 'boot':
                        _observe_pages(stack, f)
            else:
                f.actions = (['start', 'wait'] if phase != 'ordinary' else []) + ['delegate', ending]
            if phase == 'ordinary' or scenario == 'recovered-child' and phase not in ('boot', 'reopen'):
                shell['usage_register'](f)
            _instrument(stack, shell, f)
            if phase == 'boot':
                f.clock.append(('boot', f.parent, entered))
                f.recovery_start = _attempts(f)
            await asyncio.to_thread(_initialize_runnable_startup, state, lock_proof=lock.proof)
            assert state.orgs.get('scratch') is org and not state.broken_orgs
            state.host_cleanup_recovery.start()
            validation = getattr(f.db, '_coding_startup_validation', None)
            if deferred:
                await _validation_boot(f, state, validation, interrupted)
                if scenario in ('invalid', 'exhaust'):
                    return
            else:
                if validation is not None:
                    validation.start(state, org)
                await _boot_services(f, state, validation)
            _layout(shell, f.db, mode)
            if phase == 'reopen':
                assert not f.inputs and not f.puts and not f.takes
                assert f.baseline == _watermark(f)
                _idle(f)
                print('REOPEN no replay', mode, 'retained', len(f.baseline['journal']), flush=True)
                return
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_app(state)),
                                         base_url='http://private', trust_env=False) as f.client:
                if mode == 'linked':
                    await _linked(shell, f)
                    assert not shell['usage_failures'], shell['usage_failures']
                    return
                if phase != 'boot':
                    await _prefix(shell, f)
                    assert not shell['usage_failures'], shell['usage_failures']
                    if background is not None:
                        await _seed_pages(shell, f, background)
                        _observe_pages(stack, f)
                if phase == 'volume':
                    await asyncio.to_thread(_stage_volume, f)
                    await asyncio.to_thread(_volume_samples, f)
                    if f.loss == 'drop':
                        f.recovery_start = _attempts(f)
                        await _periodic(f)
                        assert f.discovery and f.queue._queue.qsize() == 1
                        assert not f.queue._admission_reservations
                if phase in ('periodic', 'lose') or scale is not None and phase != 'boot':
                    f.baseline = _watermark(f)
                if phase == 'lose':
                    print('LOSS clock', f.mode, f.clock, flush=True)
                if phase == 'periodic':
                    f.wake.reset_mock()
                    f.examinations.clear()
                    f.wake_reads.clear()
                    f.clock.append(('sweep', f.parent, time.monotonic_ns()))
                    f.recovery_start = _attempts(f)
                    if scenario == 'spent':
                        await _cancel_publication(f)
                    if scenario in ('source', 'control'):
                        await _one_publisher(f)
                    else:
                        await _periodic(f)
                try:
                    if phase != 'lose':
                        await _finish(f)
                finally:
                    if scale is not None:
                        print('CLOCK', f.mode, f.parent, f.children[0], json.dumps(f.clock), flush=True)
                        _scale_report(f)
                if hasattr(f, 'commits'):
                    checkpoint.write_text(json.dumps((f.parent, f.step, f.previous, f.children[0],
                                                       f.db_path.stat().st_ino, _watermark(f))))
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
            try:
                await queue.stop(timeout=30)
                queue.assert_native_idle()
            finally:
                try:
                    await state.close_all()
                finally:
                    state.metrics_store.close()
