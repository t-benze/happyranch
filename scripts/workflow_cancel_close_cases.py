"""Never-launched cancellation cases in the existing private released-graph schema-shell venue."""
from __future__ import annotations

import asyncio
from contextlib import closing, contextmanager, redirect_stdout
from io import StringIO
from pathlib import Path
import os

import httpx
import hashlib
import json
import sqlite3
from typing import Any, Callable
from unittest.mock import patch

from runtime.daemon.routes.tasks import CancelBody, cancel_task
from runtime.orchestrator.task_pause import fingerprint
from runtime.workflows.sequential_cancel_close import ACTION
from runtime.workflows.sequential_cancellation_tail import drain_source_cancellations
from runtime.workflows.sequential_history import _ReadBudget, read_sequential_history

PATH = '/api/v1/orgs/scratch/workflows/sequential/cancel-close-never-launched'


@contextmanager
def _event_damage(conn: sqlite3.Connection) -> Any:
    triggers = [tuple(row) for row in conn.execute(
        "SELECT name,sql FROM sqlite_schema WHERE type='trigger' AND tbl_name='workflow_seq_events'")]
    for name, _ in triggers:
        conn.execute('DROP TRIGGER "' + name + '"')
    try:
        yield
    finally:
        for _, sql in triggers:
            conn.execute(sql)


async def run_cases(fixture: Callable[..., Any], installed: Callable[..., Any],
                    queued: Callable[..., Any], inventory: Callable[..., Any], *, classic: bool) -> None:
    for context in (installed, fixture):
        async with context() as f:
            run = await queued(f)
            identity = json.loads(run['start_bytes'])['definition']['identity']
            assert identity == ('release/happyranch/draft-review' if context is installed else 'release/happyranch/coding')
            tid, vid = f.ids.visit_task_id, f.ids.visit_id
            # Literal retained uncertainty, not a test implementation of closure.
            # Reserve 256 historical SIDs without executing or settling anything.
            store = f.db._task_pause_store
            with store.writer(tid) as (root, row):
                row = store.ensure_uncommitted(root['id'])
                entries = []
                for n in range(256):
                    entries.append(dict(id='historical-' + str(n), org='scratch', root_task_id=root['id'],
                        task_id=tid, agent=f.db.get_task(tid).assigned_agent, session_id='reserved-' + str(n),
                        owner='sequential', owner_identity={}, fingerprint=fingerprint(f.db.get_task(tid)),
                        generation=row['generation'], phase='unknown', retry={},
                        context=dict(execution_unknown=True, producer_settled=True), started_at=None, captured_generation=None))
                row['journal']['entries'] = entries
                store.save_journal_uncommitted(row)
            await cancel_task(f.source.id, CancelBody(rationale='private historical stop'), f.org)
            current = dict(f.conn.execute('SELECT * FROM workflow_seq_runs WHERE id=?', (run['id'],)).fetchone())
            assert (current['state'], current['progress']) == ('running', 'cancelling'), current
            assert f.db.get_task(tid).status == 'cancelled'
            command = dict(operation_key='private-human-close', run_id=run['id'], expected_cas=current['cas'])
            journal = f.conn.execute('SELECT admission_journal_json FROM task_pause_controls WHERE root_task_id=?',
                (root['id'],)).fetchone()[0]
            from runtime.workflows import sequential_history as history_owner
            reserve = history_owner._reserve_generic_cancellation
            charges = []
            def observe_reserve(data: dict, budget: _ReadBudget, **kwargs: object) -> None:
                before = budget.consumed
                reserve(data, budget, **kwargs)
                charges.append(budget.consumed-before)
            with patch.object(history_owner, '_reserve_generic_cancellation', side_effect=observe_reserve):
                read_sequential_history(f.conn, expected_org_slug='scratch', reserve_cancellation=True)
            assert charges == [charges[0]] and charges[0] > 16*1048576
            original = inventory(f)
            # The ordinary native tail still needs terminal+outer and must not
            # adopt historical unknowns as closure proof.
            drain_source_cancellations(f.org, f.source.id)
            assert inventory(f) == original, 'automatic drain broadened'

            async def post(body: dict = command, *, status: int = 200, code: str | None = None,
                           headers: dict | None = None) -> Any:
                before = inventory(f)
                response = await f.client.post(PATH, json=body, headers=f.auth if headers is None else headers)
                assert response.status_code == status, (status, response.status_code, response.text)
                if code:
                    assert response.json()['detail']['code'] == code, response.text
                    assert inventory(f) == before, code + ' mutated persistent/queue state'
                return response

            from runtime.workflows import sequential_cancel_clock as clocks
            raw = f.conn.execute("SELECT payload FROM audit_log WHERE action='sequential_cancel_observed' AND task_id=?",
                (tid,)).fetchone()
            upper = json.loads(raw[0])['upper']
            due = dict(upper, utc_us=upper['utc_us']+60000000, elapsed_us=upper['elapsed_us']+60000000)
            with patch.object(clocks, '_sample', return_value=due):
                refusal = await post(status=409, code='shutdown_unconfirmed')
                assert refusal.json()['detail']['committed'] is False
                assert not f.conn.execute('SELECT 1 FROM audit_log WHERE action=?', (ACTION,)).fetchall()
            print('PASS T3 fresh human close refused at D without receipt', identity, flush=True)

            # Stage the real receipt while timely. Only the clock advances
            # after the write, before the final validation and commit.
            insert = f.db.insert_audit_log_uncommitted
            for offset in (0, 1):
                observed = dict(due, utc_us=due['utc_us']-3, elapsed_us=due['elapsed_us']-3)
                staged = []
                def advance_after_audit(*args: Any, **kwargs: Any) -> Any:
                    result = insert(*args, **kwargs)
                    if args[2] == ACTION:
                        assert f.conn.in_transaction
                        staged.append(args[0])
                        observed.update(utc_us=due['utc_us']+offset, elapsed_us=due['elapsed_us']+offset)
                    return result
                with patch.object(clocks, '_sample', side_effect=lambda boot: observed.copy()), \
                        patch.object(f.db, 'insert_audit_log_uncommitted', advance_after_audit):
                    refusal = await post(status=409, code='shutdown_unconfirmed')
                assert staged == [tid] and refusal.json()['detail']['committed'] is False
                print('PASS T3 after audit D+', offset, identity, flush=True)

            for invalid in ({}, dict(command, extra=1), dict(command, expected_cas=True),
                    dict(command, expected_cas=-1), dict(command, operation_key='bad\n'),
                    dict(command, run_id='bad'), dict(command, operation_key='a'*129)):
                await post(invalid, status=422, code='invalid_request')
            response = await f.client.post(PATH, content=b'{"operation_key":"a","operation_key":"b"}', headers=f.auth)
            assert response.status_code == 422 and response.json()['detail']['code'] == 'invalid_request'
            await post(headers=dict(f.auth, **{'X-HappyRanch-Task-Session': 'private'}), status=422, code='invalid_request')
            await post(dict(command, run_id='seq-run-' + '0'*64), status=404, code='run_not_found')
            await post(dict(command, expected_cas=99), status=409, code='stale_state')
            # A request without the human bearer cannot use this route.
            response = await f.client.post(PATH, json=command, headers=f.cli)
            assert response.status_code in (401, 403), response.text
            assert inventory(f) == original
            status_path = '/api/v1/orgs/scratch/workflows/sequential/runs/' + run['id'] + '/cancel-close-never-launched'
            response = await f.client.get(status_path, params={'operation_key': command['operation_key']}, headers=f.auth)
            assert response.status_code == 404 and response.json()['detail']['code'] == 'operation_not_found'
            assert inventory(f) == original

            # Each private mutation is restored from a transactionally consistent
            # SQLite backup. Constraints stay enabled for the supported fixtures.
            saved = sqlite3.connect(':memory:')
            f.conn.backup(saved)
            mutations = [
                ('run_not_cancelling', 409, "UPDATE workflow_seq_runs SET progress='queued' WHERE id=?", (run['id'],)),
                ('visit_not_never_bound', 409, "UPDATE workflow_seq_visits SET session_id='old',state='running' WHERE id=?", (vid,)),
                ('visit_task_not_cancelled', 409, "UPDATE tasks SET status='pending',cancelled_at=NULL WHERE id=?", (tid,)),
                ('history_conflict', 409, "UPDATE tasks SET assigned_agent='s3_alt' WHERE id=?", (tid,)),
                ('session_start_present', 409, "INSERT INTO audit_log(task_id,agent,action,payload,timestamp) VALUES (?,'old','session_start','{}','2026-11-25T00:00:00+00:00')", (tid,)),
                ('executor_admission_present', 409, "UPDATE tasks SET current_session_id='old' WHERE id=?", (tid,)),
                ('executor_admission_present', 409, 'UPDATE tasks SET executor_pid=123 WHERE id=?', (tid,)),
                ('executor_admission_present', 409, 'UPDATE tasks SET orchestration_step_count=1 WHERE id=?', (tid,)),
                ('executor_admission_present', 409, "INSERT INTO audit_log(task_id,agent,action,payload,timestamp) VALUES (?,'old','authority_policy_session_binding','{}','2026-11-25T00:00:00+00:00')", (tid,)),
                ('executor_admission_present', 409, "INSERT INTO audit_log(task_id,agent,action,payload,timestamp) VALUES (?,'old','authority_policy_selector_session_binding','{}','2026-11-25T00:00:00+00:00')", (tid,)),
                ('preparation_audit_present', 409, "INSERT INTO audit_log(task_id,agent,action,payload,timestamp) VALUES (?,'old','repository_preparation_refused','{}','2026-11-25T00:00:00+00:00')", (tid,)),
                ('launch_boundary_present', 409, "INSERT INTO audit_log(task_id,agent,action,payload,timestamp) VALUES (?,'old','task_native_launch_boundary','{}','2026-11-25T00:00:00+00:00')", (tid,)),
                ('workflow_evidence_present', 409, "INSERT INTO workflow_seq_evidence(id,run_id,visit_id,kind,evidence_bytes,evidence_digest) VALUES ('private-proof',?,?,'outer',X'7b7d','bad')", (run['id'], vid)),
                ('callback_result_present', 409, "INSERT INTO task_results(task_id,agent,session_id,status,output_summary,created_at) VALUES (?,'old','old','completed','private','2026-11-25T00:00:00+00:00')", (tid,)),
                ('callback_result_present', 409, "UPDATE workflow_seq_visits SET generic_checks_bytes=X'7b7d' WHERE id=?", (vid,)),
                ('workflow_result_event_present', 409, "INSERT INTO workflow_seq_events(id,run_id,engine_version,sequence,operation_key,kind,prior_digest,event_bytes,event_digest,source_visit_id) VALUES ('private-result-event',?,2,3,'private-result','held','private',X'7b7d','private',?)", (run['id'], vid)),
                ('workflow_output_present', 409, "INSERT INTO workflow_seq_outputs(id,run_id,engine_version,visit_id,slot,contract,task_id,session_id,result_id,content_bytes,content_digest,recipients_bytes) VALUES ('private-output',?,2,?,'draft','immutable-document@1',?,'old',?,X'7b7d','bad',X'5b5d')", (run['id'], vid, tid, run['source_result_id'])),
                ('evidence_unavailable', 503, "UPDATE task_pause_controls SET admission_journal_json='broken' WHERE root_task_id=?", (root['id'],)),
            ]
            try:
                from runtime.models import TaskRecord
                f.db.insert_task(TaskRecord(id='TASK-legacy-carrier', assigned_agent=f.source.assigned_agent,
                    task_type='task', status='cancelled', brief='Private retained carrier'))
                legacy = dict(current, id='seq-run-' + '1'*64, carrier_task_id='TASK-legacy-carrier',
                    engine_version=1, state='cancelled', progress=None, active_visit_id=None, epoch=1,
                    content_returns=0, assignment_snapshot_bytes=None, assignment_snapshot_digest=None,
                    assignment_generation=None, start_operation_key='private-old')
                f.conn.execute('INSERT INTO workflow_seq_runs (' + ','.join(legacy) + ') VALUES (' +
                    ','.join('?' for _ in legacy) + ')', tuple(legacy.values())); f.conn.commit()
                await post(dict(command, run_id=legacy['id']), status=422, code='unsupported_engine')
                saved.backup(f.conn)
                binding = dict(f.conn.execute('SELECT * FROM authority_policy_v2_session_bindings LIMIT 1').fetchone())
                binding.update(binding_id='private-historical-binding', root_task_id=tid)
                f.conn.execute('INSERT INTO authority_policy_v2_session_bindings (' + ','.join(binding) + ') VALUES (' +
                    ','.join('?' for _ in binding) + ')', tuple(binding.values())); f.conn.commit()
                await post(status=409, code='executor_admission_present'); saved.backup(f.conn)
                for state in ('pending', 'running', 'completed', 'failed', 'rejected'):
                    f.conn.execute('INSERT INTO jobs(id,task_id,agent_name,title,script_text,interpreter,status,created_at) '
                        "VALUES ('JOB-private',?,'private','private','exit 0','bash',?,'2026-11-25T00:00:00+00:00')", (tid,state))
                    f.conn.commit()
                    await post(status=409, code='job_present'); saved.backup(f.conn)
                for code, status, sql, args in mutations:
                    f.conn.execute(sql, args); f.conn.commit()
                    await post(status=status, code=code)
                    saved.backup(f.conn)
                    print('PASS cancel-close refusal', identity, code, flush=True)
                for field, value in (('phase', 'possible_launch'), ('phase', 'running'),
                        ('phase', 'result_processing'), ('phase', 'action_started'),
                        ('started_at', '2026-11-25T00:00:00+00:00'), ('captured_generation', 1)):
                    changed = json.loads(journal); changed['entries'][0][field] = value
                    f.conn.execute('UPDATE task_pause_controls SET admission_journal_json=? WHERE root_task_id=?',
                        (json.dumps(changed), root['id'])); f.conn.commit()
                    await post(status=409, code='journal_launch_evidence')
                    saved.backup(f.conn)
                changed = json.loads(journal); changed['entries'][0]['owner'] = 'job'
                changed['entries'][0]['context']['job_submission'] = dict(audit_id=1,digest='0'*64)
                f.conn.execute('UPDATE task_pause_controls SET admission_journal_json=? WHERE root_task_id=?',
                    (json.dumps(changed), root['id'])); f.conn.commit()
                await post(status=409, code='journal_launch_evidence'); saved.backup(f.conn)
                for sid, status, detail in (
                    ('return', 503, dict(code='evidence_unavailable', committed=None, readback_required=True)),
                    ('reserved-0', 409, dict(code='journal_launch_evidence', committed=False)),
                ):
                    assert inventory(f) == original
                    changed = json.loads(journal)
                    entry = changed['entries'][0]
                    assert entry['session_id'] == 'reserved-0' and entry['id'] == 'historical-0'
                    entry['owner'] = 'recovery'
                    entry['context']['recovery_return'] = dict(origin_session_id='old', provider_session_id='provider',
                        duration_seconds=0, recovery_session_id=sid, deadline_at=None)
                    raw = json.dumps(changed)
                    f.conn.execute('UPDATE task_pause_controls SET admission_journal_json=? WHERE root_task_id=?',
                        (raw, root['id']))
                    f.conn.commit()
                    assert f.conn.execute('SELECT admission_journal_json FROM task_pause_controls WHERE root_task_id=?',
                        (root['id'],)).fetchone()[0] == raw
                    response = await post(status=status, code=detail['code'])
                    assert response.json() == {'detail': detail}
                    saved.backup(f.conn)
                    assert inventory(f) == original
                    print('PASS cancel-close recovery', identity, sid, status, detail, flush=True)
                changed = json.loads(journal); changed['entries'][0]['context']['audit_ids'] = [999999]
                f.conn.execute('UPDATE task_pause_controls SET admission_journal_json=? WHERE root_task_id=?',
                    (json.dumps(changed), root['id'])); f.conn.commit()
                await post(status=503, code='evidence_unavailable'); saved.backup(f.conn)

                # Real rollback, including deferred-FK failure at COMMIT.
                actual_transaction = f.org.workflow_authority._admission_transaction
                @contextmanager
                def fail_commit() -> Any:
                    with actual_transaction() as conn:
                        yield conn
                        conn.execute('PRAGMA defer_foreign_keys=ON')
                        conn.execute('INSERT INTO workflow_seq_inbox_deliveries '
                            '(initiator_task_id,session_id,notification_id) VALUES (?,?,?)',
                            (f.source.id, 'private-commit-fault', 'missing-notification'))
                with patch.object(f.org.workflow_authority, '_admission_transaction', fail_commit):
                    await post(status=503, code='evidence_unavailable')
                with patch('runtime.workflows.sequential_control._append_event', side_effect=sqlite3.OperationalError('private event fault')):
                    await post(status=503, code='evidence_unavailable')
                # Real rollback after a finish event/member/inbox was written.
                with patch.object(f.db, 'insert_audit_log_uncommitted', side_effect=sqlite3.OperationalError('private audit fault')):
                    await post(status=503, code='evidence_unavailable')
                assert inventory(f) == original
                from runtime.workflows import sequential_cancel_close as owner
                original_read = owner.validate_control_write
                from runtime.workflows import sequential_control as control
                for target in ('finish', 'close'):
                    for fault in ('missing', 'changed', 'duplicate'):
                        seen = []
                        def observe_final(position: str, conn: sqlite3.Connection, **kwargs: Any) -> None:
                            if conn.execute('SELECT state FROM workflow_seq_runs WHERE id=?',
                                    (run['id'],)).fetchone()[0] == 'finished':
                                rows = conn.execute('SELECT id,task_id,agent,payload FROM audit_log WHERE action=?',
                                    (ACTION,)).fetchall()
                                assert len(rows) == 1, (position, 'expected staged human audit', len(rows))
                                aid, task, agent, payload = rows[0]
                                assert (task, agent) == (tid, 'founder') and conn.in_transaction
                                assert json.loads(payload)['command'] == command
                                seen.append(position)
                                if position == target:
                                    if fault == 'missing':
                                        conn.execute('DELETE FROM audit_log WHERE id=?', (aid,)).close()
                                    elif fault == 'duplicate':
                                        conn.execute('INSERT INTO audit_log(task_id,agent,action,payload,timestamp) '
                                            'SELECT task_id,agent,action,payload,timestamp FROM audit_log WHERE id=?',
                                            (aid,)).close()
                                    else:
                                        # Same parsed JSON, different canonical bytes.
                                        conn.execute("UPDATE audit_log SET payload=payload||' ' WHERE id=?", (aid,)).close()
                            original_read(conn, **kwargs)
                        with patch.object(control, 'validate_control_write',
                                lambda conn, **kw: observe_final('finish', conn, **kw)), \
                                patch.object(owner, 'validate_control_write',
                                lambda conn, **kw: observe_final('close', conn, **kw)):
                            await post(status=503, code='evidence_unavailable')
                        assert seen == (['finish'] if target == 'finish' else ['finish', 'close']), seen
                        print('PASS T3 staged audit rollback', identity, target, fault, flush=True)
                reads = []
                def fail_postwrite(*args: Any, **kwargs: Any) -> Any:
                    reads.append(1)
                    if len(reads) == 2:
                        raise ValueError('private postwrite validation fault')
                    return original_read(*args, **kwargs)
                with patch.object(owner, 'validate_control_write', side_effect=fail_postwrite):
                    await post(status=503, code='evidence_unavailable')
                assert len(reads) == 2 and inventory(f) == original
                with patch.object(_ReadBudget, 'check', side_effect=ValueError('private exhausted allowance')):
                    await post(status=503, code='evidence_unavailable')
                with patch.object(f.org.workflow_authority, 'capture_admission', side_effect=OSError('private authority unavailable')):
                    await post(status=503, code='control_unavailable')

                event_count = f.conn.execute('SELECT count(*) FROM workflow_seq_events').fetchone()[0]
                from runtime.workflows import sequential_task_history as selected_owner
                # Move to D-1 after release, then cross D only inside SQLite
                # COMMIT. Exact replay must roll back even with no stale owner.
                timeline = []
                tick = -3
                release = f.org.workflow_authority._release_lease
                def after_release(*args: Any, **kwargs: Any) -> None:
                    nonlocal tick
                    release(*args, **kwargs)
                    if tick == -3:
                        tick = -1
                        timeline.append('released')
                def sample(boot: str | None) -> dict:
                    timeline.append(tick)
                    return dict(due, utc_us=due['utc_us']+tick, elapsed_us=due['elapsed_us']+tick)
                def trace(statement: str) -> None:
                    nonlocal tick
                    if statement.strip().upper() == 'COMMIT':
                        timeline.append('commit')
                        tick = 1
                    elif tick == -1:
                        timeline.append('sql')
                # D33 cap removal: the real eligible finish mutation never needs H.
                with patch.object(selected_owner, 'read_cancellation_headroom',
                        side_effect=AssertionError('D33 cap removal: eligible close selected org H')), \
                        patch.object(f.org.workflow_authority, '_release_lease', after_release), \
                        patch.object(clocks, '_sample', sample):
                    f.conn.set_trace_callback(trace)
                    try:
                        responses = await asyncio.gather(f.client.post(PATH, json=command, headers=f.auth),
                            f.client.post(PATH, json=command, headers=f.auth))
                    finally:
                        f.conn.set_trace_callback(None)
                assert all(r.status_code == 200 for r in responses), [r.text for r in responses]
                assert -3 in timeline and timeline[timeline.index('released'):] == ['released', -1, 'commit'], timeline
                print('PASS T3 final gate and commit crossing', timeline, identity, flush=True)
                receipt = responses[0].json()
                assert responses[1].json() == receipt
                assert (receipt['before_cas'], receipt['after_cas']) == (current['cas'], current['cas']+1)
                assert receipt['native_cleanup'] == 'unresolved_unchanged'
                assert receipt['journal_sha256'] == hashlib.sha256(journal.encode()).hexdigest()
                assert f.conn.execute('SELECT admission_journal_json FROM task_pause_controls WHERE root_task_id=?',
                    (root['id'],)).fetchone()[0] == journal
                assert f.conn.execute('SELECT count(*) FROM workflow_seq_events').fetchone()[0] == event_count+1
                assert f.conn.execute('SELECT count(*) FROM audit_log WHERE action=?', (ACTION,)).fetchone()[0] == 1
                assert [(e['id'], e['session_id'], e['phase']) for e in json.loads(journal)['entries']] == [
                    (f'historical-{n}', f'reserved-{n}', 'unknown') for n in range(256)]
                assert tuple(f.conn.execute('SELECT state,terminal_outcome,cas FROM workflow_seq_runs WHERE id=?',
                    (run['id'],)).fetchone()) == ('finished', 'cancelled', current['cas'] + 1)
                assert [tuple(r) for r in f.conn.execute(
                    "SELECT e.id,i.initiator_task_id FROM workflow_seq_events e LEFT JOIN workflow_seq_inbox i "
                    "ON i.event_id=e.id WHERE e.run_id=? AND e.kind='cancellation_finished'", (run['id'],)
                )] == [(receipt['event_id'], f.source.id)]
                audit = f.conn.execute('SELECT task_id,agent,payload FROM audit_log WHERE action=?', (ACTION,)).fetchone()
                assert tuple(audit)[:2] == (tid, 'founder')
                assert json.loads(audit[2]) == dict(command=command, response=receipt)
                assert f.db.get_task(f.source.id).status == 'cancelled'
                assert not f.dispatcher.queue_admission_allowed(tid)
                with patch.object(history_owner, '_reserve_generic_cancellation', side_effect=observe_reserve):
                    read_sequential_history(f.conn, expected_org_slug='scratch', reserve_cancellation=True)
                assert charges[-1] == 0
                closed = inventory(f)
                assert (await post()).json() == receipt and inventory(f) == closed
                with patch.object(clocks, '_sample', return_value=due):
                    assert (await post()).json() == receipt and inventory(f) == closed
                response = await f.client.get(status_path, params={'operation_key': command['operation_key']}, headers=f.auth)
                assert response.json() == receipt and inventory(f) == closed
                await post(dict(command, expected_cas=0), status=409, code='operation_key_conflict')
                await post(dict(command, operation_key='different'), status=409, code='already_closed')
                detail = await f.client.get('/api/v1/orgs/scratch/workflows/sequential/views/v2/runs/' + run['id'],
                    headers=f.auth)
                assert detail.status_code == 200, (identity, detail.status_code, detail.text)
                view = detail.json()
                assert view['run']['terminal_outcome'] == 'cancelled' and view['visits'][-1]['state'] == 'cancelled'
                assert view['run']['cancellation'] == dict(origin='founder_cancel', step_task_id=tid,
                    timing_uncertain=False, reason=None, cleanup='pending'), (
                    'V1 human close is not native release', identity, view['run']['cancellation'])
                assert inventory(f) == closed
                print('PASS V1 human close pending custody', identity, flush=True)
                # Drive the real thin CLI/client through this ASGI application.
                from cli.main import build_parser
                loop = asyncio.get_running_loop()
                native_client = httpx.Client
                requests = []
                def transport(request: httpx.Request) -> httpx.Response:
                    requests.append((request.method, request.url.path))
                    received = asyncio.run_coroutine_threadsafe(f.client.send(request), loop).result(timeout=10)
                    return httpx.Response(received.status_code, content=received.content, headers=received.headers, request=request)
                def private_client(*args: Any, **kwargs: Any) -> httpx.Client:
                    return native_client(*args, **dict(kwargs, transport=httpx.MockTransport(transport)))
                command_file = Path(os.environ['HAPPYRANCH_DAEMON_HOME']) / 'private-human-close.json'
                command_file.write_text(json.dumps(command))
                for argv in (['sequential-cancel-close-never-launched', '--org', 'scratch', '--from-file', str(command_file)],
                        ['sequential-cancel-close-status', run['id'], '--org', 'scratch', '--operation-key', command['operation_key']]):
                    args = build_parser().parse_args(argv)
                    output = StringIO()
                    with patch('httpx.Client', private_client), redirect_stdout(output):
                        await asyncio.to_thread(args.func, args)
                    assert json.loads(output.getvalue()) == receipt
                assert sum(method == 'POST' for method, _ in requests) == 1
                assert inventory(f) == closed
                # Concurrent same-key requests serialize to the original receipt.
                responses = await asyncio.gather(post(), post())
                assert all(r.json() == receipt for r in responses) and inventory(f) == closed
                # Corrupt committed evidence, including syntactically valid replacements.
                from runtime.workflows.sequential_refusals import HistoryRefusal
                f.conn.backup(saved)
                def canonical(value: dict) -> bytes:
                    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
                event = f.conn.execute('SELECT event_bytes FROM workflow_seq_events WHERE id=?',
                    (receipt['event_id'],)).fetchone()[0]
                from runtime.workflows import sequential_logical_audit as pages
                def page(position: dict, check: Callable = pages.check_page) -> tuple:
                    with closing(sqlite3.connect(f.db.path)) as reader, patch.object(pages, 'PAGE_ROWS', 1):
                        reader.execute('PRAGMA foreign_keys=ON')
                        reader.execute('PRAGMA query_only=ON')
                        reader.execute('BEGIN')
                        return check(reader, 'scratch', 'events', position)
                def classic_exclusion(position: dict) -> None:
                    from runtime.workflows.sequential_logical_inventory import compatibility_page
                    from scripts.workflow_run_write_cases import _refused
                    _refused(lambda: page(position), 'audit_compatibility')
                    try:
                        page(position, compatibility_page)
                    except pages.PageFailure as exc:
                        assert exc.reason == 'not_audited_compatibility', exc.reason
                        assert exc.job['causes'] == ['old_layout'] and exc.job['count'] == 1
                        assert exc.job['keys'] == [run['id']]
                    else:
                        raise AssertionError('classic human close reported audited')
                if context is fixture:
                    rowid = f.conn.execute('SELECT rowid FROM workflow_seq_runs WHERE id=?', (run['id'],)).fetchone()[0]
                    start = dict(after=rowid-1, high=rowid, marks=[])
                if context is fixture and classic:
                    classic_exclusion(start)
                    print('PASS H1 classic human close excluded with exact run and layout', flush=True)
                elif context is fixture:
                    _, admitted, count = page(start)
                    assert count == 1 and admitted['marks'][0]['sequence'] == 1
                    _, fenced, count = page(admitted)
                    assert count == 1 and fenced['marks'][0]['sequence'] == 2
                    assert page(fenced)[1:] == (pages.initial_position('events'), 1)
                for defect in ('key', 'journal', 'missing', 'strip', 'both', 'clock', 'owner'):
                    changed = json.loads(event)
                    if defect in ('key', 'journal'):
                        alt = dict(command=command, response=receipt)
                        if defect == 'key':
                            alt = dict(command=dict(command, operation_key='other'), response=dict(receipt, operation_key='other'))
                        else:
                            alt['response'] = dict(receipt, journal_sha256='a'*64)
                        f.conn.execute('UPDATE audit_log SET payload=? WHERE action=?', (canonical(alt).decode(), ACTION))
                    if defect in ('missing', 'both'):
                        f.conn.execute('DELETE FROM audit_log WHERE action=?', (ACTION,))
                    if defect in ('strip', 'both', 'clock', 'owner'):
                        if defect in ('strip', 'both'):
                            del changed['human']
                        else:
                            changed['human'][defect] = 'f'*64
                        raw = canonical(changed)
                        with _event_damage(f.conn):
                            f.conn.execute('UPDATE workflow_seq_events SET event_bytes=?,event_digest=? WHERE id=?',
                                (raw, hashlib.sha256(raw).hexdigest(), receipt['event_id']))
                    f.conn.commit()
                    damaged = inventory(f)
                    if context is fixture and classic:
                        classic_exclusion(start)
                    elif context is fixture:
                        try:
                            page(fenced)
                        except pages.PageFailure as exc:
                            assert exc.reason == 'logical_page_invalid', (defect, exc.reason)
                        else:
                            raise AssertionError(('checkpoint accepted changed close', defect))
                    for key in ('other', command['operation_key']):
                        result = await f.client.get(status_path, params={'operation_key': key}, headers=f.auth)
                        assert result.status_code == 503 and result.json()['detail']['code'] == 'evidence_unavailable', (
                            defect, key, result.status_code, result.text)
                        assert inventory(f) == damaged
                        await post(dict(command, operation_key=key), status=503, code='evidence_unavailable')
                    try:
                        read_sequential_history(f.conn, expected_org_slug='scratch')
                    except HistoryRefusal as exc:
                        assert exc.code == 'human_close_conflict', (defect, exc.code)
                    else:
                        raise AssertionError(('full history accepted changed close', defect))
                    assert inventory(f) == damaged
                    saved.backup(f.conn)
                    if context is fixture and classic:
                        classic_exclusion(start)
                    elif context is fixture:
                        assert page(fenced)[1:] == (pages.initial_position('events'), 1)
                    assert (await post()).json() == receipt and inventory(f) == closed
                    print('PASS H1 linked close', identity, defect, flush=True)
                link = json.loads(event)['human']
                assert len(canonical(link)) <= 2048 and link['version'] == 1
                assert link['command'] == hashlib.sha256(canonical(command)).hexdigest()
                assert link['audit'] == hashlib.sha256(canonical(dict(command=command, response=receipt))).hexdigest()
                f.conn.execute("UPDATE audit_log SET payload='{}' WHERE action=?", (ACTION,)); f.conn.commit()
                await post(status=503, code='evidence_unavailable')
                print('PASS cancel-close accept/replay/readback/rollback/256-unknowns/ordinary-tail', identity, flush=True)
            finally:
                saved.close()

    # Normal pristine cancellation can win first without a human-close receipt.
    async with fixture() as f:
        run = await queued(f)
        await cancel_task(f.source.id, CancelBody(rationale='private engine winner'), f.org)
        assert f.conn.execute('SELECT state FROM workflow_seq_runs WHERE id=?', (run['id'],)).fetchone()[0] == 'finished'
        before = inventory(f)
        response = await f.client.post(PATH, json=dict(operation_key='late-human',run_id=run['id'],expected_cas=0), headers=f.auth)
        assert response.status_code == 409 and response.json()['detail']['code'] == 'already_closed'
        assert inventory(f) == before

        # A valid-looking audit cannot turn the pristine engine win into a human close.
        from runtime.workflows.sequential_refusals import HistoryRefusal
        cas, event_id = f.conn.execute('SELECT cas,last_event_id FROM workflow_seq_runs WHERE id=?',
            (run['id'],)).fetchone()
        request = dict(operation_key='other', run_id=run['id'], expected_cas=cas-1)
        forged = dict(version=1, code='cancel_closed', committed=True, run_id=run['id'],
            task_id=f.ids.visit_task_id, visit_id=f.ids.visit_id, state='finished', terminal_outcome='cancelled',
            event_id=event_id, before_cas=cas-1, after_cas=cas, operation_key='other',
            journal_sha256='a'*64, native_cleanup='unresolved_unchanged')
        f.db.insert_audit_log_uncommitted(f.ids.visit_task_id, 'founder', ACTION,
            dict(command=request, response=forged), canonical_payload=True)
        f.conn.commit()
        damaged = inventory(f)
        status_path = '/api/v1/orgs/scratch/workflows/sequential/runs/' + run['id'] + '/cancel-close-never-launched'
        response = await f.client.get(status_path, params={'operation_key': 'other'}, headers=f.auth)
        assert response.status_code == 503 and response.json()['detail']['code'] == 'evidence_unavailable', response.text
        try:
            read_sequential_history(f.conn, expected_org_slug='scratch')
        except HistoryRefusal as exc:
            assert exc.code == 'human_close_conflict', exc.code
        else:
            raise AssertionError('full history accepted founder receipt on pristine finish')
        assert inventory(f) == damaged
        print('PASS H1 pristine engine finish rejects unrelated founder audit', flush=True)


async def run_scope_cases(fixture: Callable[..., Any], start: Callable[..., Any],
                          inventory: Callable[..., Any], legacy: Callable[..., Any], *, classic: bool = False) -> None:
    """Human close/replay authenticates the selected run; classic keeps source scope."""
    for defect in ('valid', 'unrelated', 'selected_event', 'sibling_event', 'native'):
        async with fixture() as f:
            runs = await start(f)
            run = next(row for row in runs if row['id'] == f.ids.run_id)
            tid = f.ids.visit_task_id
            store = f.db._task_pause_store
            with store.writer(tid) as (root, row):
                row = store.ensure_uncommitted(root['id'])
                row['journal']['entries'] = [dict(id='scope-original-unknown', org='scratch', root_task_id=root['id'],
                    task_id=tid, agent=f.db.get_task(tid).assigned_agent, session_id='scope-never-bound',
                    owner='sequential', owner_identity={}, fingerprint=fingerprint(f.db.get_task(tid)),
                    generation=row['generation'], phase='unknown', retry={},
                    context=dict(execution_unknown=True, producer_settled=True), started_at=None, captured_generation=None)]
                store.save_journal_uncommitted(row)
            await cancel_task(f.source.id, CancelBody(rationale='Private scope cancellation'), f.org)
            current = dict(f.conn.execute('SELECT * FROM workflow_seq_runs WHERE id=?', (run['id'],)).fetchone())
            assert (current['state'], current['progress']) == ('running', 'cancelling')
            command = dict(operation_key='scope-human-close', run_id=run['id'], expected_cas=current['cas'])

            def damage_event(run_id: str) -> None:
                with _event_damage(f.conn):
                    f.conn.execute('UPDATE workflow_seq_events SET event_digest=? WHERE run_id=?', ('0'*64, run_id))
                f.conn.commit()

            if defect == 'unrelated':
                damage_event(legacy(f).run_id)
            elif defect in ('selected_event', 'sibling_event'):
                damage_event(run['id'] if defect == 'selected_event' else next(row['id'] for row in runs if row['id'] != run['id']))
            elif defect == 'native':
                f.conn.execute('UPDATE tasks SET executor_pid=123 WHERE id=?', (tid,)); f.conn.commit()
            def stale_lease() -> None:
                f.conn.execute('INSERT INTO workflow_publication_leases VALUES (?,?,?)',
                    (f.org.workflow_authority.namespace, 'private-stale', 2147483647))
                f.conn.commit()
            if defect == 'valid':
                stale_lease()
                prior = inventory(f)
                refused = await f.client.post(PATH, json=dict(command, expected_cas=current['cas']+1), headers=f.auth)
                assert refused.status_code == 409 and refused.json()['detail']['code'] == 'stale_state'
                assert inventory(f) == prior, 'refusal discarded the stale publication lease'
            before = inventory(f)
            response = await f.client.post(PATH, json=command, headers=f.auth)
            if defect in ('selected_event', 'native') or (classic and defect == 'sibling_event'):
                assert response.status_code == (409 if defect == 'native' else 503), (defect, response.text)
                assert response.json()['detail']['code'] == ('executor_admission_present' if defect == 'native' else 'evidence_unavailable')
                assert inventory(f) == before, (defect, 'refusal changed rows')
            else:
                assert response.status_code == 200, (defect, response.status_code, response.text)
                receipt = response.json()
                assert (receipt['before_cas'], receipt['after_cas'], receipt['native_cleanup']) == (current['cas'], current['cas']+1, 'unresolved_unchanged')
                audit = f.conn.execute('SELECT task_id,agent,payload FROM audit_log WHERE action=?', (ACTION,)).fetchall()
                expected = json.dumps(dict(command=command, response=receipt), sort_keys=True, separators=(',', ':'), ensure_ascii=False)
                assert len(audit) == 1 and tuple(audit[0]) == (tid, 'founder', expected), 'canonical original audit bytes changed'
                if defect == 'valid':
                    assert not f.conn.execute('SELECT 1 FROM workflow_publication_leases WHERE namespace=?',
                        (f.org.workflow_authority.namespace,)).fetchall()
                    stale_lease()
                closed = inventory(f)
                for body in (command, dict(command, expected_cas=command['expected_cas']+1)):
                    replay = await f.client.post(PATH, json=body, headers=f.auth)
                    assert replay.status_code == (200 if body == command else 409), replay.text
                    assert (replay.json() == receipt if body == command else replay.json()['detail']['code'] == 'operation_key_conflict')
                    assert inventory(f) == closed
                status_path = '/api/v1/orgs/scratch/workflows/sequential/runs/' + run['id'] + '/cancel-close-never-launched'
                replay = await f.client.get(status_path, params={'operation_key': command['operation_key']}, headers=f.auth)
                assert replay.status_code == 200 and replay.json() == receipt and inventory(f) == closed
                damage_event(run['id'])
                damaged = inventory(f)
                for method in ('POST', 'GET'):
                    response = await (f.client.post(PATH, json=command, headers=f.auth) if method == 'POST' else
                        f.client.get(status_path, params={'operation_key': command['operation_key']}, headers=f.auth))
                    assert response.status_code == 503 and response.json()['detail']['code'] == 'evidence_unavailable', response.text
                    assert inventory(f) == damaged, 'damaged replay changed rows'
            print('PASS cancel-close scope', defect, flush=True)
