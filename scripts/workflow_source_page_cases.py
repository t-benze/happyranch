"""D35 own-session source continuation in the existing private ASGI venue."""
from __future__ import annotations

import asyncio
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from unittest.mock import patch

import httpx


async def source_page_cases(ns: dict) -> None:
    from cli.main import build_parser
    from runtime.workflows.sequential_source_pages import source_cursor
    from runtime.workflows.sequential_initiator import observe_dependencies
    from scripts.workflow_run_write_cases import _damage, _refused
    path = '/api/v1/orgs/scratch/workflows/sequential/source-runs'
    async with ns['seq_fixture']() as f:
        runs = await ns['dr_start'](f, (ns['CODING'],))
        target = runs[0]['id']
        await f.sid('source-page-current')
        sid = f.source.current_session_id
        after = f.conn.execute('SELECT rowid FROM workflow_seq_runs WHERE id=?', (target,)).fetchone()[0]
        cursor = source_cursor('scratch', f.source.id, after)
        async def get(*, params=None, headers=None, status=200, body=None):
            before, changes = ns['dr_inventory'](f), f.conn.total_changes
            sql = []
            with f.db.observe_trace(sql.append):
                response = await f.client.request('GET', path,
                    params=params if params is not None else [('session_id', sid)],
                    headers=f.cli if headers is None else headers, content=body)
            assert response.status_code == status, (status, response.status_code, response.text)
            assert response.headers['cache-control'] == 'no-store'
            assert ns['dr_inventory'](f) == before and f.conn.total_changes == changes
            assert not any(q.lstrip().split(' ', 1)[0].upper() in
                ('INSERT', 'UPDATE', 'DELETE', 'REPLACE', 'CREATE', 'ALTER', 'DROP', 'COMMIT', 'END') for q in sql)
            return response
        first = (await get()).json()
        assert set(first) == {'format', 'org_slug', 'source_task_id', 'has_unfinished', 'runs', 'next_cursor'}
        assert first['has_unfinished'] is True and [row['run_id'] for row in first['runs']] == [target]
        empty = (await get(params=[('session_id', sid), ('cursor', cursor)])).json()
        assert empty['runs'] == [] and empty['next_cursor'] is None and empty['has_unfinished'] is True
        # Honest D35 access test: the D34 route keeps its Founder-only audience.
        founder_route = await f.client.get('/api/v1/orgs/scratch/tasks/'+f.source.id+'/sequential-workflows', headers=f.cli)
        assert founder_route.status_code == 401
        for headers in ({}, f.auth, dict(f.cli, origin='http://browser'), {'x-happyranch-surface': 'web'}):
            await get(headers=headers, status=403)
        await get(params=[('session_id', 'foreign-session')], status=403)
        with patch.object(f.org.sessions, 'is_recovery_session', return_value=True):
            await get(status=403)
        with patch.object(f.org.sessions, 'get_active', return_value='another-current-session'):
            await get(status=403)
        for bad in ('', '!', cursor+'=', cursor+'A', source_cursor('foreign', f.source.id, after),
                source_cursor('scratch', 'foreign-source', after), source_cursor('scratch', f.source.id, True)):
            response = await get(params=[('session_id', sid), ('cursor', bad)], status=422)
            assert response.json()['detail']['code'] == 'sequential_cursor_invalid'
        await get(params=[('session_id', sid), ('session_id', sid)], status=422)
        await get(params=[('session_id', sid), ('cursor', cursor), ('cursor', cursor)], status=422)
        await get(params=[('session_id', sid), ('unknown', 'x')], status=422)
        await get(body=b'{}', status=422)
        with f.db.coherent_read_view() as conn:
            state = observe_dependencies(conn, f.db, f.source.id, unfinished_after=after,
                addressed_run_ids=(target, 'foreign-run'))
        assert state['has_unfinished'] and state['run_ids'] == [target]
        # Display fields are public additions to the authenticated core header.
        header, = first['runs']
        core = {key: header[key] for key in
                ('run_id', 'state', 'progress', 'cas', 'held_event_id', 'terminal_outcome')}
        assert header == dict(core, run_number=after, display_id=f'RUN-{after}')
        assert state['runs'] == ([] if state['source_paged'] else [core])
        # Selected membership is authenticated even beyond the last displayed page.
        import sqlite3
        with sqlite3.connect(':memory:') as saved:
            f.conn.backup(saved)
            f.conn.execute('PRAGMA foreign_keys=OFF')
            try:
                _damage(f.conn, 'workflow_seq_source_memberships',
                    "UPDATE workflow_seq_source_memberships SET start_operation_key='wrong-key' WHERE run_id=?", (target,))
            finally:
                f.conn.execute('PRAGMA foreign_keys=ON')
            def addressed() -> None:
                with f.db.coherent_read_view() as conn:
                    observe_dependencies(conn, f.db, f.source.id, unfinished_after=after, addressed_run_ids=(target,))
            _refused(addressed, 'workflow_seq_initiator_membership_conflict' if state['source_paged']
                else 'workflow_seq_foreign_key_invalid')
            saved.backup(f.conn)
        # Invoke the real packaged parser/command against the actual ASGI route.
        loop, real_client = asyncio.get_running_loop(), httpx.Client
        async def cli(*, wire=None, expected=0):
            output, errors, calls = io.StringIO(), io.StringIO(), []
            args = build_parser().parse_args(['workflows', 'sequential', 'source-runs', '--org', 'scratch',
                '--session-id', sid, '--cursor', cursor, '--json'])
            def transport(request):
                assert request.method == 'GET' and request.url.path == path
                assert 'authorization' not in request.headers and request.headers['x-happyranch-surface'] == 'cli'
                assert request.url.params.multi_items() == [('session_id', sid), ('cursor', cursor)]
                calls.append(request)
                response = asyncio.run_coroutine_threadsafe(f.client.send(request), loop).result(timeout=10)
                return httpx.Response(response.status_code, content=response.content if wire is None else wire,
                    headers=response.headers)
            def invoke():
                with redirect_stdout(output), redirect_stderr(errors), patch.object(httpx, 'Client',
                        lambda **kwargs: real_client(transport=httpx.MockTransport(transport), **kwargs)):
                    try:
                        args.func(args)
                    except SystemExit as exc:
                        return exc.code
                return 0
            before, changes = ns['dr_inventory'](f), f.conn.total_changes
            assert await asyncio.to_thread(invoke) == expected, errors.getvalue()
            assert len(calls) == 1 and ns['dr_inventory'](f) == before and f.conn.total_changes == changes
            if expected == 0:
                assert json.loads(output.getvalue()) == empty
            else:
                assert output.getvalue() == '' and errors.getvalue() == 'error: sequential_source_page_unavailable\n'
        await cli()
        await cli(wire=json.dumps(dict(empty, extra='refused')).encode(), expected=2)
        await cli(wire=json.dumps(dict(empty, has_unfinished='true')).encode(), expected=2)
        await cli(wire=b' ' * 262145, expected=2)
        # Genuine wait remains legal with no notifications but a live member.
        await ns['dr_post'](f, dict(action='workflow_wait', run_ids=[target], consume_notifications=[]))
        print('PASS PR3 source_continuation own-current SID/CLI/no-write/empty-not-done/addressed damage/strict transport', flush=True)

    await asyncio.to_thread(_pending_manager, ns)
    if not ns["pr2_classic"]:
        for mode in ('fanout', 'partial', 'late', 'early', 'consuming'):
            await asyncio.to_thread(_retained_failure, ns, mode)


def header_boundary(ns: dict, f: object, delivered: dict, live: object) -> None:
    """33-header projection boundary; never claims 33 starts passed the cap."""
    import sqlite3
    from runtime.workflows.sequential_initiator import observe_dependencies
    from runtime.workflows.sequential_source_pages import source_after
    from scripts.workflow_run_write_cases import _damage
    def prompt() -> dict:
        text = f.db._workflow_continuation.prompt_context(f.db.get_task(f.source.id))
        return json.loads(text.split('Workflow events (stored delivery for this session):\n')[-1])
    from scripts.workflow_run_baseline import _measure
    values = []
    record = _measure('delivered_members', 32, 'source_prompt32', lambda: values.append(prompt()))
    assert record['status'] == 'returned', record
    original = values[0]
    print('D31 source prompt32 largest ledger', max(m['increments']['accepted_rows'] for m in record['meters']),
        max(m['increments']['consumed'] for m in record['meters']), flush=True)
    delivered_ids = {row['run_id'] for row in delivered['notifications']}
    assert delivered_ids <= {row['run_id'] for row in original['runs']}
    assert live.run_id in {row['run_id'] for row in original['runs']}
    # Only the prompt copies carry readable IDs. Check every stored field and
    # the two display fields against the original insertion numbers.
    numbers = dict(f.conn.execute('SELECT id, rowid FROM workflow_seq_runs'))
    assert all('run_number' not in item and 'display_id' not in item for item in delivered['notifications'])
    expected = dict(delivered, notifications=[
        dict(item, run_number=numbers[item['run_id']], display_id=f"RUN-{numbers[item['run_id']]}")
        for item in delivered['notifications']])
    sid = f.db.get_task(f.source.id).current_session_id
    assert original['continuation'] is None
    assert original['page'] == expected
    assert ns['s5page'](f, sid) == delivered
    with sqlite3.connect(':memory:') as saved:
        f.conn.backup(saved)
        # Real finished-run rows/memberships are retained. Only their displayed
        # state is adversarially changed to exercise the reader's 33rd header.
        # This is not a valid replay and grants no admission/act authority.
        _damage(f.conn, 'workflow_seq_runs', "UPDATE workflow_seq_runs SET state='held', progress=NULL, "
            "terminal_outcome=NULL, held_node_id='develop', held_event_id=last_event_id WHERE state='finished'", ())
        try:
            view = prompt()
            assert view['page'] == expected
            assert ns['s5page'](f, sid) == delivered, 'D35 changed the stored notification page'
            assert len(view['runs']) == 32 and delivered_ids == {row['run_id'] for row in view['runs']}
            assert view['continuation'] is not None, 'D35 omitted more-unfinished marker'
            assert view['continuation']['marker'] == 'more unfinished runs exist'
            assert 'source-runs' in view['continuation']['command']
            after = source_after(view['continuation']['cursor'], 'scratch', f.source.id)
            with f.db.coherent_read_view() as conn:
                state = observe_dependencies(conn, f.db, f.source.id, unfinished_after=after,
                    addressed_run_ids=(live.run_id,))
            assert state['has_unfinished'] and state['next_unfinished_after'] is None
            assert live.run_id in state['run_ids'] and live.run_id in {r['run_id'] for r in state['runs']}
            assert len(state['runs']) == 33, '32 delivered members plus one remaining header'
            # Past all unfinished headers: all delivered members still survive.
            last = f.conn.execute('SELECT max(rowid) FROM workflow_seq_runs').fetchone()[0]
            with f.db.coherent_read_view() as conn:
                state = observe_dependencies(conn, f.db, f.source.id, unfinished_after=last,
                    addressed_run_ids=(live.run_id,))
            assert state['has_unfinished'] and state['next_unfinished_after'] is None
            assert {r['run_id'] for r in state['runs']} == delivered_ids and live.run_id in state['run_ids']
            with f.db.coherent_read_view() as conn:
                plan = list(conn.execute("EXPLAIN QUERY PLAN SELECT rowid,id FROM workflow_seq_runs "
                    "INDEXED BY workflow_seq_unfinished_source WHERE source_task_id=? "
                    "AND state IN ('running','held') AND rowid>? ORDER BY rowid LIMIT 33", (f.source.id, after)))
            assert not any('TEMP B-TREE' in row[-1] for row in plan), plan
        finally:
            saved.backup(f.conn)
    print('PASS D35 prompt full delivered32 + header32/33 marker, continuation and addressed member; synthetic projection only', flush=True)


def _pending_manager(ns: dict) -> None:
    """A real tagged generation changes the SID inside the claim, before common binding."""
    from runtime.daemon.routes.tasks import CompletionBody, submit_completion
    from runtime.orchestrator.active_authority_policy import load_session_policy_binding
    from runtime.orchestrator.task_pause import TaskInvocation
    from scripts.workflow_run_write_cases import _refused

    with ns['s5fixture'](start_receipt=True, source_root=True) as f:
        ns['s5release'](f)
        ns['s5hold'](f)
        origin, sid = 'pending-origin', 'pending-next'
        f.source = ns['s6sid'](f, origin)
        source, agent = f.source.id, f.source.assigned_agent
        f.db._task_pause_store.ensure_uncommitted(source)
        f.conn.commit()
        f.org.sessions.set_active(source, agent, origin, org_slug='scratch')
        ns['s6bind_v2'](f, origin)
        first = ns['s5page'](f, origin, write=True)['notifications']
        assert len(first) == 1 and first[0]['kind'] == 'held'
        binding = load_session_policy_binding(db=f.db, task_id=source, session_id=origin, agent_name=agent)
        assessment = {key: binding[key] for key in ('activation_id', 'contract_digest', 'contract_id',
            'contract_version', 'executor_kind', 'model_id', 'policy_digest', 'policy_version',
            'provider_id', 'release_id')}
        assessment.update(root_task_id=source, manager_session_id=origin, activation_epoch=binding['selector_epoch'],
            what_to_escalate=dict(applicability='does_not_apply', confidence=100, uncertainty_codes=[]),
            what_not_to_escalate=dict(applicability='applies', confidence=100, uncertainty_codes=[]))
        decision = dict(action='escalate', escalation=dict(trigger='Routine same-goal continuation',
            blocked_work='Assign next independent step', authority_gap='Prior notice still pending',
            decision_requested='Continue?', recommendation='Continue unrelated work'))
        body = CompletionBody(session_id=origin, agent=agent, status='completed', confidence=80,
            output_summary='Continue?\nContinue unrelated work', decision=decision, manager_self_evaluation=assessment)
        assert asyncio.run(submit_completion(source, body, f.org))['ok']
        causal = f.db.get_latest_task_result(source, agent, origin)
        attempt = f.db.get_authority_policy_v2_attempt_for_result(causal['id'])
        f.db.bind_authority_policy_v2_permission_surface_reader(lambda agent: 'a' * 64)
        identity = dict(root_task_id=source, manager_agent=agent, manager_session_id=origin, result_id=causal['id'])
        stage = dict(identity, origin_boot_id=attempt.origin_boot_id, owner_attempt_id=attempt.owner_attempt_id)
        for method, status in (
            ('claim_authority_policy_v2_candidate', 'claimed'),
            ('audit_authority_policy_v2_candidate_claim', 'claim_audited'),
            ('evaluate_authority_policy_v2_candidate', 'evaluated'),
            ('audit_authority_policy_v2_candidate_evaluation', 'evaluation_audited'),
            ('consume_authority_policy_v2_candidate', 'consumed'),
            ('audit_authority_policy_v2_candidate_consumption', 'consumed_audited'),
            ('finalize_authority_policy_v2_continuation', 'continued')):
            result = getattr(f.db, method)(**stage)
            assert result.status == status, (method, result.status)
        report = ns['completion_report_from_result_row'](source, causal, fallback_agent=agent)
        f.org.orchestrator._log_step_result(source, None, report, result_row_id=causal['id'])
        f.db.bind_authority_policy_v2_process_boot_id(attempt.origin_boot_id)
        publication = f.db.claim_authority_policy_v2_notification_publication(**identity)
        assert publication.status == 'claimed'
        previous = f.db.get_task(source)
        assert previous.status == 'pending' and previous.current_session_id == origin
        before = tuple(f.conn.iterdump())
        assert not f.db.try_claim_for_step(source, previous.status, None, previous.orchestration_step_count + 1,
                                           expected=previous, metadata={})
        assert tuple(f.conn.iterdump()) == before
        for changed, reasons in (
            (dict(generation_id='stale'), {'stale_generation'}),
            (dict(result_id=causal['id'] + 1), {'identity_mismatch', 'evidence_drift'}),
        ):
            arguments = dict(identity, generation_id=publication.generation_id, next_session_id=sid)
            result = f.db.try_claim_v2_continuation_generation(**(arguments | changed))
            assert result.status == 'generation_pending' and result.reason in reasons, result
            assert tuple(f.conn.iterdump()) == before
        invocation = TaskInvocation(f.org.orchestrator, previous, agent, sid, owner='v2',
            metadata={'authority_v2_generation': publication.generation_id})
        invocation.prepare()
        from runtime.orchestrator.run_step import _build_agent_prompt
        before = tuple(f.conn.iterdump())
        preliminary = _build_agent_prompt(f.org.orchestrator, previous, agent)
        assert first[0]['notification_id'] not in preliminary and tuple(f.conn.iterdump()) == before
        claim = invocation._claim_and_bind_uncommitted
        def damage(entry: dict, audit_ids: list[int]) -> None:
            assert f.db.get_task(source) == previous
            staged = f.conn.execute('SELECT notification_id FROM workflow_seq_inbox_deliveries '
                'WHERE initiator_task_id=? AND session_id=?', (source, sid))
            assert [row[0] for row in staged] == [first[0]['notification_id']]
            claim(entry, audit_ids)
            assert not audit_ids and f.db.get_task(source).current_session_id == sid
            settled = f.db.get_authority_policy_v2_recovery_notification(publication.generation_id)
            assert settled.state == 'settled' and settled.next_session_id == sid
            assert all(getattr(settled, key) == value for key, value in identity.items())
            f.conn.execute("UPDATE tasks SET current_session_id='foreign' WHERE id=?", (source,))
        before = tuple(f.conn.iterdump())
        with patch.object(invocation, '_claim_and_bind_uncommitted', damage):
            _refused(invocation.commit, 'workflow_seq_initiator_session_conflict')
        assert not invocation.admitted and tuple(f.conn.iterdump()) == before
        statements = []
        with f.db.observe_trace(statements.append):
            assert invocation.commit()
        writes = [q.strip().split()[0] for q in statements if 'INSERT INTO workflow_seq_inbox_deliveries' in q
                  or ('UPDATE tasks' in q and 'current_session_id' in q)]
        assert writes[0] == 'INSERT' and 'UPDATE' in writes, writes
        assert ns['s5page'](f, sid)['notifications'] == first
        final = _build_agent_prompt(f.org.orchestrator, invocation.task, agent)
        assert final.count('Workflow events (stored delivery for this session):') == 1
        notice, = json.loads(final.splitlines()[-1])['page']['notifications']
        assert all(notice[key] == value for key, value in first[0].items())
        executable = f.org.orchestrator._build_agent_prompt('codex', agent, source, sid, previous.brief, final)
        assert notice['notification_id'] in executable and sid in executable
        _close_source(f, invocation)
        with ns['s5reopen'](f) as conn:
            assert conn.execute('SELECT current_session_id FROM tasks WHERE id=?', (source,)).fetchone()[0] == sid
            assert not conn.execute("SELECT 1 FROM audit_log WHERE task_id=? AND action='task_resumed_from_jobs'",
                                    (source,)).fetchone()
            keys = conn.execute('SELECT notification_id FROM workflow_seq_inbox_deliveries '
                'WHERE initiator_task_id=? AND session_id=?', (source, sid))
            assert [r[0] for r in keys] == [first[0]['notification_id']]
            assert not conn.execute('SELECT 1 FROM workflow_seq_consumed_notifications '
                'WHERE initiator_task_id=?', (source,)).fetchall()
        print('PASS M2 pending v2 manager, substituted binding rollback, delivery before SID replacement, reopen', flush=True)


async def report_failure(f: object, sid: str, notice: dict) -> str:
    from runtime.daemon.routes.tasks import ProgressBody, submit_progress
    message = (f"{notice['run_id']} step {notice['step_task_id']} blocked. Shutdown unconfirmed. "
               "Effects are unverified. Continue independent work. No automatic retry. "
               "Conflicting work requires verified release and approval.")
    progress = ProgressBody(session_id=sid, agent=f.source.assigned_agent, message=message)
    assert await submit_progress(f.source.id, progress, f.org) == {'ok': True}
    return message


def check_failure_receipt(ns: dict, f: object, sid: str, decision: dict, result: dict,
                          notice: dict, message: str) -> None:
    """One addressed notice, independent progress and durable result replay."""
    import hashlib
    from runtime.workflows.sequential_initiator import consume_decision_uncommitted
    from scripts.workflow_run_write_cases import _refused

    source, agent = f.source.id, f.source.assigned_agent
    key, = decision['consume_notifications']
    assert (notice['notification_id'], notice['initiator_task_id'], notice['initiator_agent_id'],
            notice['kind'], notice['terminal_outcome'], notice['cause'], notice['effect_disposition']) == (
        key, source, agent, 'cancellation_finished', 'failed', 'Shutdown unconfirmed', 'unverified')
    assert decision['run_ids'] == [notice['run_id']]
    assert type(result['id']) is int
    with ns['s5reopen'](f) as reader:
        raw, digest = reader.execute('SELECT notification_bytes,notification_digest FROM workflow_seq_inbox '
                                     'WHERE notification_id=?', (key,)).fetchone()
        assert raw == ns['s4bytes'](notice) and digest == hashlib.sha256(raw).hexdigest()
        if not ns['pr2_classic']:
            assert not reader.execute('SELECT 1 FROM workflow_seq_pending WHERE notification_id=?', (key,)).fetchone()
        else:
            assert not reader.execute("SELECT 1 FROM sqlite_schema WHERE name='workflow_seq_pending'").fetchone()
        edge, = reader.execute('SELECT session_id FROM workflow_seq_consumed_notifications WHERE notification_id=?',
                               (key,))
        assert edge[0] == sid
        beats = reader.execute("SELECT payload FROM audit_log WHERE task_id=? AND agent=? AND action='progress'",
                               (source, agent))
        assert [json.loads(r[0]) for r in beats].count({'message': message}) == 1
        row, = reader.execute('SELECT t.id,t.decision_json,r.decision_bytes,r.receipt_bytes,c.notification_id '
            'FROM task_results t JOIN workflow_seq_consumption_receipts r ON r.result_id=t.id '
            'JOIN workflow_seq_consumed_notifications c ON c.receipt_id=r.id AND c.session_id=t.session_id '
            'WHERE t.task_id=? AND t.session_id=? AND t.agent=?', (source, sid, agent))
        assert row[0] == result['id'] and row[4] == key
        saved = json.loads(row[1])
        assert ns['s4bytes'](saved) == row[2]
        saved.pop('_manager_self_evaluation', None)
        assert saved == decision
        receipt = json.loads(row[3])
        assert receipt['effects'] == {'action': 'workflow_wait'} and receipt['consume_notifications'] == [key]
        def unexpected():
            raise AssertionError('repeated wait effects')
        def replay(payload):
            return consume_decision_uncommitted(reader, initiator_task_id=source, principal=agent,
                session_id=sid, result_id=result['id'], decision=payload, apply=unexpected)
        before = reader.total_changes
        assert replay(row[2]) == row[3]
        altered = dict(json.loads(row[1]), consume_notifications=[])
        _refused(lambda: replay(ns['s4bytes'](altered)), 'workflow_seq_initiator_decision_conflict')
        assert reader.total_changes == before
    print('PASS D6 current blocker progress, one F edge, exact and altered replay', sid, flush=True)


def _ack_failure(ns: dict, f: object, sid: str, decision: dict) -> dict:
    notice, = ns['s5page'](f, sid)['notifications']
    message = asyncio.run(report_failure(f, sid, notice))
    result = ns['s6callback'](f, sid, decision)
    check_failure_receipt(ns, f, sid, decision, result, notice, message)
    return result


def _retained_failure(ns: dict, mode: str) -> None:
    """S5 writer setup, S6 native wait and admission. No live hosts."""
    from contextlib import ExitStack
    import time
    from scripts.workflow_cancel_recovery_cases import _reopen
    from scripts.workflow_run_baseline import _measure
    from scripts.workflow_run_write_cases import _refused
    from runtime.infrastructure.db.tasks import RetryClaim
    from runtime.orchestrator.task_pause import TaskInvocation
    from runtime.workflows import sequential_cancel_clock as clocks
    from runtime.workflows.sequential_cancellation_tail import drain_source_cancellations
    from runtime.workflows.sequential_initiator import consume_decision_uncommitted
    from runtime.workflows.sequential_start import admit_batch_uncommitted, prepare_generic_batch

    with ns['s5fixture'](admitted=False) as f, ExitStack() as stack:
        source, principal = f.source.id, f.source.assigned_agent
        f.org.orchestrator.attach_sessions(f.org.sessions)

        def admit_source(session):
            prior = f.db.get_task(source)
            assert prior.block_kind == 'delegated'
            entry = TaskInvocation(f.org.orchestrator, prior, principal, session)
            entry.prepare()
            assert entry.commit()
            f.source = f.db.get_task(source)
            assert f.source.current_session_id == session and f.source.block_kind is None
            return entry
        # Operation keys chosen before admission so the event-3 failure sorts
        # strictly above every event-2 hold for this actual fixture identity.
        numbers = [*range(1, 7), 8, 9, *range(11, 17), *range(18, 21), 22,
                   *range(24, 34), 36, 37, 39, 40]
        print('S5 manager delivery', mode, flush=True)
        partial, consuming = mode == 'partial', mode == 'consuming'
        consumed = []
        for group in range(5):
            sid = f'retained-start-{group}'
            if not group:
                f.source = ns['s6sid'](f, sid)
            if group:
                entry = admit_source(sid)
                page = ns['s5page'](f, sid)['notifications']
                assert len(page) == 1 + 7 * group
                returns = len(page) if consuming else 2 if partial and group == 4 else 1
                assert sum(item['kind'] == 'returned' for item in page) == returns
                consumed = [item['notification_id'] for item in page
                            if item['run_id'] == f.batch_ids[-1].run_id and item['kind'] == 'returned']
                assert len(consumed) == 1
            keys = [f'page-{n:02}' for n in numbers[group*7:group*7+7]]
            if partial and group == 4:
                keys.append('page-41')  # Lower arrival, deferred until after the full snapshot.
            keys.append(f'return-{group+1}' if group < 4 else 'page-07')
            decision = ns['s4bytes'](dict(action='workflow_start', consume_notifications=consumed,
                workflows=[dict(f.command, operation_key=key) for key in keys]))
            result = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,decision_json,created_at) '
                'VALUES (?,?,?,?,?,?)', (source, principal, sid, 'completed', decision.decode(),
                '2026-12-03T00:00:00+00:00')).lastrowid
            f.conn.commit()
            actor = RetryClaim.from_task(f.source, result_row_id=result)
            captures = prepare_generic_batch(f.org, decision=decision, source=actor)
            with f.org.workflow_authority.admission_writer(captures[0].authority) as writer:
                f.batch_ids = admit_batch_uncommitted(writer, f.db, org_slug='scratch', source=actor,
                    decision=decision, captures=captures, authority=f.org.workflow_authority,
                    remaining=tuple(f.remaining for _ in keys))
                if not group:
                    assert not ns['snapshot_delivery'](writer, source, principal, sid)['notifications']
                consume_decision_uncommitted(writer, initiator_task_id=source, principal=principal,
                    session_id=sid, result_id=result, decision=decision, apply=lambda: dict(
                        action='workflow_start', run_ids=[item.run_id for item in f.batch_ids]))
                # The low-level S5 history seeds the delegated park. Every
                # subsequent delivery now goes through the actual claim.
                writer.execute("UPDATE tasks SET block_kind='delegated' WHERE id=?", (source,))
            if group:
                _close_source(f, entry)
            ns['s5release'](f)
            for index, f.ids in enumerate(f.batch_ids[:-1]):
                if keys[index] == 'page-41':
                    continue
                if consuming or (partial and keys[index] == 'page-27'):
                    ns['s5finish'](f, index)
                    continue
                summary = ns['s4bytes'](dict(format='workflow-sequential-callback@2', outcome='pause',
                    content_base64='', findings=['held'])).decode()
                ns['s4closed'](f, f.ids.visit_id, summary=summary, terminal='success')
                ns['s4baccept'](f)
            if group < 4:
                ns['s5finish'](f, -1)
            print('S5 retained batch', group, len(keys), flush=True)

        f.ids = target = ns['s6blaunch'](f, -1)
        before = time.time_ns() // 1000
        assert ns['s6bcancel'](f, target.carrier_task_id)['ok']
        upper = json.loads(ns['s6bclock'](f, target, before)[1])['upper']
        sid = 'retained-first'
        due = dict(upper, elapsed_us=upper['elapsed_us']+60000000, utc_us=upper['utc_us']+60000000)
        def expire():
            with patch.object(clocks, '_sample', return_value=due):
                drain_source_cancellations(f.org, source)
        def key_for(run):
            key, = f.conn.execute('SELECT notification_id FROM workflow_seq_inbox WHERE run_id=?',
                                  (run.run_id,)).fetchone()
            return key
        def pending():
            return [r[0] for r in f.conn.execute('SELECT notification_id FROM workflow_seq_pending '
                                                 'ORDER BY notification_id')]
        if mode == 'early':
            expire()
        entry = admit_source(sid)
        page = ns['s5page'](f, sid)['notifications']
        keys = [item['notification_id'] for item in page]
        assert len(set(keys)) == len(page) == 32 and keys == sorted(keys)
        count = 32 if consuming else 1 if partial else 0
        assert [item['kind'] for item in page] == ['held'] * (32-count) + ['returned'] * count
        subset = keys[32-count:]
        remaining = keys[:32-count]
        if partial:
            ns['s5finish'](f, -2)
            lower = key_for(f.batch_ids[-2])
            assert lower < keys[-1] and lower not in keys
            remaining = sorted([*remaining, lower])
        if mode != 'early':
            expire()
        failure = key_for(target)
        assert keys[-1] < failure
        assert pending() == sorted([*remaining, *subset, failure])
        assert ns['s5page'](f, sid)['notifications'] == page
        join = None
        if mode == 'fanout':
            join = _fanout_return(ns, f, sid, page, entry)
            sid = join.session_id
            assert pending() == [*keys, failure]
        wait = dict(action='workflow_wait', run_ids=[page[0]['run_id']])
        refusals = [(dict(wait, consume_notifications=[failure]), 'initiator_consume_not_delivered')]
        if not consuming:
            refusals.extend(((wait, 'initiator_consume_unhandled_hold'),
                             (dict(action='done'), 'workflow_done_outstanding')))
        else:
            refusals.append((dict(action='done'), 'workflow_shutdown_pending'))
        for bad, cause in refusals:
            before_rows = tuple(f.conn.iterdump())
            _refused(lambda: ns['s6callback'](f, sid, bad), 'workflow_seq_' + cause)
            assert tuple(f.conn.iterdump()) == before_rows, cause
        first_wait = dict(wait, consume_notifications=subset)
        if mode == 'late':
            _interrupt_callback(ns, f, sid, first_wait)
        previous = ns['s6callback'](f, sid, first_wait)
        _close_source(f, join or entry)
        edges = f.conn.execute('SELECT c.notification_id FROM workflow_seq_consumed_notifications c '
            'JOIN workflow_seq_consumption_receipts r ON r.id=c.receipt_id WHERE r.result_id=? '
            'ORDER BY c.notification_id', (previous['id'],))
        assert [item[0] for item in edges] == subset
        assert pending() == [*remaining, failure]
        task = f.db.get_task(source)
        assert task.current_session_id == sid and task.block_kind == 'delegated'
        if mode in ('early', 'late'):
            # Drop any earlier S5 publications before testing this one.
            while not f.queue._queue.empty():
                f.queue._queue.get_nowait()
            continuation = f.org.orchestrator._workflow_continuation
            if mode == 'early':
                with patch.object(f.queue, '_stopping', True):
                    assert continuation.wake(source) is False and not ns['s6queue'](f)
            else:
                assert continuation.wake(source) and ns['s6queue'](f) == [source]
                f.queue._queue.get_nowait()
            f = stack.enter_context(_reopen(f))
            assert f.db.get_task(source) == task and not ns['s6queue'](f)
            f.org.orchestrator._workflow_continuation.rediscover()
            assert ns['s6queue'](f) == [source]
            f.queue._queue.get_nowait()
            print('PASS D6-M cold wake after', 'refusal' if mode == 'early' else 'lost publication', flush=True)
        invocation = TaskInvocation(f.org.orchestrator, task, principal, 'retained-next')
        invocation.prepare()
        invocation.publish_binding = lambda: f.org.sessions._set_active_locked(
            source, principal, invocation.session_id, org_slug='scratch', recovery=False)
        if mode == 'late' or partial:
            _damaged_predecessor(ns, f, invocation, previous['id'], sid, page, failure, subset)
        if mode == 'late':
            def interrupt():
                rows = f.conn.execute('SELECT notification_id FROM workflow_seq_inbox_deliveries '
                    'WHERE session_id=?', (invocation.session_id,)).fetchall()
                assert [r[0] for r in rows] == [failure]
                raise ValueError('stop after snapshot')
            before_rows = tuple(f.conn.iterdump())
            with patch.object(invocation, 'admission_effects', interrupt):
                _refused(invocation.commit, 'stop after snapshot')
            assert not invocation.admitted and tuple(f.conn.iterdump()) == before_rows
            print('PASS M2 interrupted admission rolled back binding and page', flush=True)
        def admit():
            assert invocation.commit()
        record = _measure('retained-' + mode, 32, 'retained_wait_admission', admit)
        assert record['status'] == 'returned', record['code']
        delivered = ns['s5page'](f, invocation.session_id)['notifications']
        assert not any(row['action'] == 'task_resumed_from_jobs' for row in f.db.get_audit_logs(source))
        assert [item['notification_id'] for item in delivered] == [failure], (
            'retained wait starved shutdown failure', len(delivered), delivered[0]['kind'] if delivered else None)
        from runtime.orchestrator.run_step import _build_agent_prompt
        prompt = _build_agent_prompt(f.org.orchestrator, invocation.task, principal)
        notice, = json.loads(prompt.splitlines()[-1])['page']['notifications']
        assert notice['notification_id'] == failure and notice['cause'] == 'Shutdown unconfirmed'
        executable = f.org.orchestrator._build_agent_prompt(
            'codex', principal, source, invocation.session_id, invocation.task.brief, prompt)
        assert all(value in executable for value in (
            failure, notice['run_id'], notice['step_task_id'], 'Shutdown unconfirmed', invocation.session_id))
        last_wait = dict(action='workflow_wait', run_ids=[target.run_id], consume_notifications=[failure])
        last_sid = invocation.session_id
        if mode == 'late':
            _interrupt_callback(ns, f, last_sid, last_wait)
        row = _ack_failure(ns, f, last_sid, last_wait)
        f.org.sessions.clear_if_active_session(source, principal, last_sid)
        edge, = f.conn.execute('SELECT r.result_id FROM workflow_seq_consumed_notifications c '
            'JOIN workflow_seq_consumption_receipts r ON r.id=c.receipt_id WHERE c.notification_id=?',
            (failure,)).fetchall()
        assert edge[0] == row['id']
        assert pending() == remaining
        print('PASS M2 retained wait delivers and consumes only shutdown failure', mode, flush=True)

        def replay():
            def unexpected():
                raise AssertionError('replayed wait effect')
            with ns['s5reopen'](f) as conn:
                before = conn.total_changes
                for session, result, decision in ((sid, previous, first_wait), (last_sid, row, last_wait)):
                    saved, = conn.execute('SELECT receipt_bytes FROM workflow_seq_consumption_receipts '
                                          'WHERE result_id=?', (result['id'],)).fetchone()
                    assert consume_decision_uncommitted(conn, initiator_task_id=source, principal=principal,
                        session_id=session, result_id=result['id'], decision=ns['s4bytes'](decision),
                        apply=unexpected) == saved
                assert conn.total_changes == before
            assert pending() == remaining
            print('PASS M2 two immutable wait receipts on reopen', mode, flush=True)
        if consuming:
            replay()
            return

        # Private writer fixture only. Synthetic positive original closure
        # between admissions, as for the S6 source owner.
        for next_sid in ('after-short-tail', 'after-exhaustion'):
            _close_source(f, invocation)
            invocation = TaskInvocation(f.org.orchestrator, f.db.get_task(source), principal, next_sid)
            invocation.prepare()
            record = _measure('retained-' + mode, 32, next_sid, admit)
            assert record['status'] == 'returned', record['code']
            wrapped = ns['s5page'](f, next_sid)['notifications']
            assert [item['notification_id'] for item in wrapped] == remaining
            if not partial:
                assert wrapped == page
            if next_sid == 'after-exhaustion':
                replay()
            if next_sid == 'after-short-tail':
                ns['s6callback'](f, next_sid, dict(wait, consume_notifications=[]))
        print('PASS M2 retained wait wraps after short tail and exact exhaustion', mode, flush=True)


def _close_source(f: object, invocation: object) -> None:
    invocation.unsettled = False
    invocation.move_reservation.quiescent = True
    invocation.phase('result_processing', started_at=None, captured_generation=None)
    assert invocation.close()['removed']
    f.org.orchestrator._team_moves.release_task(invocation)
    invocation.store.remove_live(invocation)


def _fanout_return(ns: dict, f: object, sid: str, page: list, caller: object) -> object:
    """Real ordinary callback, synthetic completed children, real join admission."""
    from runtime.orchestrator.fanout import FanoutState
    from runtime.orchestrator.task_pause import TaskInvocation
    source, principal = f.source.id, f.source.assigned_agent
    children = [dict(agent=agent, prompt='Independent work') for agent in ('s3_author', 's3_review')]
    result = ns['s6callback'](f, sid, dict(action='fanout', children=children, width_cap_ack=2))
    assert json.loads(result['decision_json'])['action'] == 'fanout'
    _close_source(f, caller)
    assert not f.conn.execute('SELECT 1 FROM workflow_seq_consumption_receipts WHERE result_id=?',
                              (result['id'],)).fetchone()
    ids = [ns['s6ordinary'](f, parent=source, task_id='ordinary-' + child['agent'],
        agent=child['agent'], sid='child-' + child['agent']).id for child in children]
    joined = FanoutState(children_ids=ids, children_details=children, width=2, manager_agent=principal,
                         join_summary='Independent work finished')
    f.db.update_task_active_fanout(source, joined.serialize())
    f.db.update_task(source, block_kind='delegated')
    from runtime.orchestrator.fanout_dispatch import fanout_join_ready
    for child_id in ids:
        active = f.db.get_task(source)
        assert active.active_fanout == joined.serialize() and not fanout_join_ready(f.org.orchestrator, active)
        assert not f.conn.execute("SELECT 1 FROM audit_log WHERE task_id=? AND action='fanout_join'", (source,)).fetchone()
        f.db.update_task(child_id, status='completed')
    assert fanout_join_ready(f.org.orchestrator, f.db.get_task(source))
    invocation = TaskInvocation(f.org.orchestrator, f.db.get_task(source), principal, 'after-fanout')
    invocation.prepare()
    assert invocation.commit()
    assert f.db.get_task(source).active_fanout is None
    with ns['s5reopen'](f) as reader:
        event, = reader.execute("SELECT id,payload FROM audit_log WHERE task_id=? AND action='fanout_join'", (source,))
        assert json.loads(event[1])['children_ids'] == ids
        raw, = reader.execute('SELECT admission_journal_json FROM task_pause_controls WHERE root_task_id=?',
                              (f.source.parent_task_id,))
        entry, = [e for e in json.loads(raw[0])['entries'] if e['session_id'] == invocation.session_id]
        assert entry['context']['audit_ids'] == [event[0]]
    assert ns['s5page'](f, invocation.session_id)['notifications'] == page, 'non-wait advanced delivery'
    print('PASS M2 ordinary fanout redelivers full prefix without consumption', flush=True)
    return invocation


def _interrupt_callback(ns: dict, f: object, sid: str, decision: dict) -> None:
    from runtime.workflows import sequential_initiator as initiator
    from scripts.workflow_run_write_cases import _refused
    consume = initiator.consume_decision_uncommitted
    def interrupt(*args, **kwargs):
        receipt = json.loads(consume(*args, **kwargs))
        assert receipt['session_id'] == sid and receipt['consume_notifications'] == decision['consume_notifications']
        raise ValueError('stop after wait receipt')
    before = tuple(f.conn.iterdump())
    with patch.object(initiator, 'consume_decision_uncommitted', interrupt):
        _refused(lambda: ns['s6callback'](f, sid, decision), 'stop after wait receipt')
    assert tuple(f.conn.iterdump()) == before
    print('PASS M2 interrupted wait rolled back result, receipt and edges', sid, flush=True)


def _damaged_predecessor(ns: dict, f: object, invocation: object, result_id: int,
                         sid: str, page: list, failure: str, subset: list) -> None:
    import hashlib
    import sqlite3
    from contextlib import closing
    from runtime.orchestrator.task_pause import DeferredRootPause
    from runtime.orchestrator.workflow_continuation import observation
    from runtime.workflows.sequential_history import _ReadBudget, _sql_budget
    from runtime.workflows.sequential_source_history import session_mode, validate_session
    from scripts.workflow_run_write_cases import _damage, _refused

    with closing(sqlite3.connect(':memory:')) as saved:
        f.conn.backup(saved)
        def reject(table, sql, args, cause, *, readiness=None):
            try:
                _damage(f.conn, table, sql, args)
                before = tuple(f.conn.iterdump())
                if readiness is None:
                    _refused(invocation.commit, 'workflow_seq_' + cause)
                else:
                    # Eligibility sees the current page before a new SID can bind.
                    # Independently check its result-bound receipt on reopen.
                    with ns['s5reopen'](f) as conn:
                        budget = _ReadBudget()
                        with _sql_budget(conn, budget):
                            metadata, narrow = session_mode(conn, budget)
                            assert narrow
                            _refused(lambda: validate_session(conn, metadata, f.org.slug, f.source.id,
                                sid, budget, result_id=result_id), 'workflow_seq_' + cause)
                    _refused(lambda: observation(f.db, f.source.id), 'workflow_seq_' + readiness)
                    try:
                        invocation.commit()
                    except DeferredRootPause as exc:
                        assert str(exc) == 'preparation owner changed', str(exc)
                    else:
                        raise AssertionError('damaged page passed readiness: ' + readiness)
                assert not invocation.admitted and tuple(f.conn.iterdump()) == before
            finally:
                saved.backup(f.conn)
            print('PASS M2 damaged predecessor rolled back admission', table, cause, flush=True)

        if subset:
            reject('workflow_seq_consumed_notifications',
                'DELETE FROM workflow_seq_consumed_notifications WHERE notification_id=?',
                (subset[0],), 'initiator_consumption_conflict', readiness='initiator_pending_conflict')
        else:
            raw, = f.conn.execute('SELECT receipt_bytes FROM workflow_seq_consumption_receipts '
                'WHERE result_id=?', (result_id,)).fetchone()
            receipt = json.loads(raw)
            assert receipt['effects'] == {'action': 'workflow_wait'} and receipt['consume_notifications'] == []
            substituted = ns['s4bytes'](dict(receipt, effects={'action': 'workflow_start'}))
            reject('workflow_seq_consumption_receipts',
                'UPDATE workflow_seq_consumption_receipts SET receipt_bytes=?, receipt_digest=? WHERE result_id=?',
                (substituted, hashlib.sha256(substituted).hexdigest(), result_id), 'initiator_effects_invalid')
            reject('workflow_seq_consumption_receipts',
                'DELETE FROM workflow_seq_consumption_receipts WHERE result_id=?',
                (result_id,), 'initiator_receipt_conflict')
            reject('workflow_seq_consumption_receipts',
                'UPDATE workflow_seq_consumption_receipts SET decision_digest=? WHERE result_id=?',
                ('0'*64, result_id), 'digest_invalid')
            reject('workflow_seq_inbox_deliveries', 'INSERT INTO workflow_seq_inbox_deliveries VALUES (?,?,?)',
                (f.source.id, sid, failure), 'initiator_page_bounds', readiness='initiator_page_bounds')
            reject('workflow_seq_pending', 'DELETE FROM workflow_seq_pending WHERE notification_id=?',
                (page[0]['notification_id'],), 'initiator_pending_conflict', readiness='initiator_pending_conflict')
            reject('workflow_seq_source_memberships', 'DELETE FROM workflow_seq_source_memberships WHERE run_id=?',
                (page[0]['run_id'],), 'initiator_membership_conflict', readiness='initiator_membership_conflict')


async def source_job_waits(ns: dict) -> None:
    """The ordinary wait still belongs to the original task after plural Start."""
    for cut in ('spent', 'terminal', 'early', 'lost', 'rollback'):
        async with ns['seq_fixture']() as f:
            f.loop = asyncio.get_running_loop()
            f.call = lambda coro: asyncio.run_coroutine_threadsafe(coro, f.loop).result(30)
            f.org.orchestrator.attach_sessions(f.org.sessions)
            f.queue.bind_loop(f.loop)
            await asyncio.to_thread(_source_job_wait, ns, f, cut)


def _source_job_wait(ns: dict, f: object, cut: str) -> None:
    """Private writers and prompt construction. Only the job process is synthetic."""
    from contextlib import contextmanager, nullcontext
    import time
    from types import SimpleNamespace
    from fastapi import HTTPException
    from runtime.daemon.job_recovery import JobRecovery
    from runtime.daemon.routes import jobs
    from runtime.orchestrator.active_authority_policy import (
        _persist_session_policy_binding_uncommitted, resolve_active_team_policy_snapshot)
    from runtime.orchestrator.authority_policy_store import AuthorityPolicyStore
    from runtime.orchestrator.run_step import _build_agent_prompt, _consume_completion_report
    from runtime.orchestrator.task_pause import TaskInvocation, release_live
    from runtime.workflows import sequential_cancel_clock as clocks
    from runtime.workflows.recovery import classify_task
    from scripts.workflow_cancel_recovery_cases import _reopen
    from scripts.workflow_run_write_cases import _refused

    source, principal = f.source.id, f.source.assigned_agent
    (f.root / 'workspaces' / principal).mkdir(parents=True, exist_ok=True)
    call = f.call
    print('D6-X source job', cut, flush=True)

    def submit(label: str) -> dict:
        body = jobs.SubmitBody(task_id=source, session_id=f.source.current_session_id, title=label,
                               script='exit 0', interpreter='bash', persistent=True)
        return call(jobs.submit_job(f.org.slug, body, f.org))

    @contextmanager
    def running(label: str):
        with ns['visit_job_controlled'](f, None, auto_start=False) as control:
            jid = submit(label)['id']
            assert control['entered'].wait(5)
            job = f.db.get_job(jid)
            assert (job.task_id, job.agent_name, job.persistent, job.status) == (source, principal, True, 'running')
            yield jid
        assert not control['signals'] and f.db.get_job_status(jid) == 'completed'

    def block(ids: list[str]) -> dict:
        body = dict(session_id=f.source.current_session_id, agent=principal, status='blocked',
                    output_summary='Wait for original jobs', confidence=0, waiting_on_job_ids=ids)
        result, _ = call(ns['dr_post'](f, None, body=body, consume=False))
        assert result['status'] == 'blocked' and set(json.loads(result['decision_json'])) == {'_manager_self_evaluation'}
        return result

    def park(row: dict, ids: list[str]) -> None:
        report = ns['completion_report_from_result_row'](source, row, fallback_agent=principal)
        _consume_completion_report(f.org.orchestrator, source, report, result_row_id=row['id'])
        task = f.db.get_task(source)
        assert task.block_kind == 'blocked_on_job' and json.loads(task.blocked_on_job_ids) == sorted(set(ids))
        assert len([e for e in f.db.get_audit_logs(source) if e['action'] == 'task_blocked_on_jobs']) == 1

    def admit(owner: object, sid: str, trigger: str | None, *, abort: bool = False):
        assert ns['s6queue'](owner) == [source], (cut, trigger, ns['s6queue'](owner))
        _, _, metadata = owner.queue._queue.get_nowait()
        assert (metadata or {}).get('trigger') == trigger, metadata
        task = owner.db.get_task(source)
        invocation = TaskInvocation(owner.org.orchestrator, task, principal, sid, metadata=metadata or {})
        invocation.prepare()
        snapshot = resolve_active_team_policy_snapshot(root=owner.root, store=AuthorityPolicyStore(owner.db),
            teams=owner.org.teams, agent_name=principal, team='engineering', eligible=True)
        assert snapshot.family == 'v2'
        invocation.publish_binding = lambda: owner.org.sessions._set_active_locked(
            source, principal, sid, org_slug='scratch', recovery=False)
        invocation.admission_effects = lambda: _persist_session_policy_binding_uncommitted(
            db=owner.db, task_id=source, session_id=sid, agent_name=principal,
            snapshot=snapshot, provider_id='synthetic', executor_kind='synthetic', model_id='synthetic')
        if abort:
            def interrupt() -> None:
                assert owner.db.get_task(source).current_session_id == sid
                assert [r[0] for r in owner.conn.execute('SELECT notification_id FROM workflow_seq_inbox_deliveries '
                    'WHERE session_id=?', (sid,))] == [failure]
                assert len(resumes(owner)) == 1
                raise ValueError('interrupt source after bind')
            before = tuple(owner.conn.iterdump())
            with patch.object(invocation, 'admission_effects', interrupt):
                _refused(invocation.commit, 'interrupt source after bind')
            assert not invocation.admitted and tuple(owner.conn.iterdump()) == before
            assert owner.org.sessions.get_active(source, principal) is None
            release_live(invocation)
            return
        assert invocation.commit()
        owner.source = owner.db.get_task(source)
        assert owner.source.orchestration_step_count == task.orchestration_step_count + 1
        assert owner.source.current_session_id == sid and owner.source.block_kind is owner.source.blocked_on_job_ids is None
        assert owner.org.sessions.get_active(source, principal) == sid
        with ns['s5reopen'](owner) as reader:
            control, = reader.execute('SELECT admission_journal_json FROM task_pause_controls WHERE root_task_id=?',
                                      (task.parent_task_id,))
            entry, = [e for e in json.loads(control[0])['entries'] if e['session_id'] == sid and e['owner'] == 'ordinary']
            assert entry['phase'] == 'possible_launch'
            assert entry['context']['audit_ids'] == ([resumes(owner)[0]['id']] if trigger else [])
        prompt = _build_agent_prompt(owner.org.orchestrator, task, principal)
        assert prompt.count('=== BLOCKED-JOBS-RESULTS (system) ===') == int(trigger is not None), (cut, sid)
        if trigger:
            receipt, = resumes(owner)
            assert type(receipt['id']) is int and receipt['payload']['trigger'] == trigger
            assert receipt['payload']['blocking_job_ids'] == sorted(waited)
            assert receipt['payload']['job_outcomes'] == {jid: 'completed' for jid in waited}
            assert 'You self-blocked on ' + ', '.join(sorted(waited)) + '.' in prompt
        if sid == 'source-final':
            assert json.loads(prompt.splitlines()[-1])['page'] == dict(notifications=[], cursor=None)
        elif sid != 'source-1':
            notice, = json.loads(prompt.splitlines()[-1])['page']['notifications']
            assert notice['notification_id'] == failure and notice['cause'] == 'Shutdown unconfirmed'
        return invocation

    def resumes(owner: object) -> list:
        return [e for e in owner.db.get_audit_logs(source) if e['action'] == 'task_resumed_from_jobs']

    def retry(owner: object) -> None:
        call(JobRecovery().run_pass(SimpleNamespace(orgs_snapshot=lambda: {'scratch': owner.org})))

    spent = cut == 'spent'
    if spent:
        with running('B') as b:
            with running('A') as a:
                waited = [a, b]
                park(block([b, a, b]), waited)
            assert not ns['s6queue'](f)
        first = admit(f, 'source-1', 'job_terminal')

        async def release() -> None:
            _close_source(f, first)
        f.before_release = release

    with (nullcontext() if spent else running('C')) as job:
        decision = call(ns['dr_compose'](f))
        decision['consume_notifications'] = []
        run, = call(ns['dr_start'](f, decision=decision))
        assert not ns['s5page'](f, f.source.current_session_id)['notifications']
        assert f.db.get_task(source).block_kind == 'delegated'
        assert classify_task(f.db, source, org_slug='scratch').kind == 'seq_source_wait_set'
        assert not ns['s6queue'](f)
        target = f.ids
        grant = f.dispatcher.queue_started(target.visit_task_id)['invocation']
        assert grant.commit()
        start = time.time_ns() // 1000
        assert call(ns['founder_cancel_task'](target.carrier_task_id, ns['CancelBody'](rationale='private stop'), f.org))['ok']
        upper = json.loads(ns['s6bclock'](f, target, start)[1])['upper']
        due = dict(upper, elapsed_us=upper['elapsed_us']+60000000, utc_us=upper['utc_us']+60000000)
        with patch.object(clocks, '_sample', return_value=due):
            f.org.orchestrator._workflow_continuation.wake(source)
        failure, = [row[0] for row in f.conn.execute('SELECT notification_id FROM workflow_seq_inbox')]
        second = admit(f, 'source-2', None)
        assert not any(e['action'] == 'orchestration_step' for e in f.db.get_audit_logs(source))
        if not spent:
            waited = [job]
            assert f.db.get_job_status(job) == 'running'
            jobs_before = tuple(f.conn.iterdump())
            try:
                submit('refused')
            except HTTPException as exc:
                assert exc.status_code == 403 and exc.detail['code'] == 'workflow_document_only'
            else:
                raise AssertionError('adopted manager allocated a fresh job')
            assert tuple(f.conn.iterdump()) == jobs_before
            row = block(waited)
            if cut != 'early':
                park(row, waited)
            _close_source(f, second)
            if cut != 'early':
                f.org.orchestrator._workflow_continuation.rediscover()
            assert not ns['s6queue'](f) and not resumes(f)
    if not spent:
        if cut == 'early':
            assert not ns['s6queue'](f)
            park(row, waited)
        assert f.db.get_task(source).current_session_id == 'source-2'
        assert classify_task(f.db, source, org_slug='scratch').kind == 'seq_source_wait_set'
        assert not f.conn.execute('SELECT 1 FROM workflow_seq_consumption_receipts WHERE result_id=?', (row['id'],)).fetchone()
        assert not f.conn.execute('SELECT 1 FROM workflow_seq_consumed_notifications').fetchone()
        assert ns['s6queue'](f) == [source], ('lost own-job publication', cut)
        if cut == 'lost':
            f.queue._queue.get_nowait()
        if cut == 'rollback':
            admit(f, 'aborted', 'job_terminal', abort=True)
            assert not resumes(f) and f.db.get_task(source).block_kind == 'blocked_on_job'

    cold = cut in ('lost', 'rollback')
    with (_reopen(f) if cold else nullcontext(f)) as owner:
        if not spent:
            if cold:
                assert not ns['s6queue'](owner)
                owner.org.orchestrator._main_loop = f.loop
                owner.queue.bind_loop(f.loop)
            retry(owner)
            retry(owner)
            trigger = 'startup_recovery' if cold else 'block_submit' if cut == 'early' else 'job_terminal'
            last = admit(owner, 'source-3', trigger)
        else:
            last = second
        decision = dict(action='workflow_wait', run_ids=[run['id']], consume_notifications=[failure])
        result = _ack_failure(ns, owner, last.session_id, decision)
        assert type(result['id']) is int
        with ns['s5reopen'](owner) as reader:
            edge, = reader.execute('SELECT r.result_id,c.session_id,c.notification_id FROM workflow_seq_consumed_notifications c '
                'JOIN workflow_seq_consumption_receipts r ON r.id=c.receipt_id')
            assert tuple(edge) == (result['id'], last.session_id, failure)
        assert len(resumes(owner)) == 1
        _close_source(owner, last)
        if spent:
            from runtime.orchestrator.run_step import _enqueue_parent_if_waiting
            sibling = ns['s6ordinary'](owner, parent='s5-parent', agent='s3_review')
            report = ns['completion_report_from_result_row'](source, result, fallback_agent=principal)
            for _ in range(2):
                _consume_completion_report(owner.org.orchestrator, source, report, result_row_id=result['id'])
            final = admit(owner, 'source-final', None)
            blocker = f"{run['id']} step {target.visit_task_id} Shutdown unconfirmed. Effects unverified."
            body = dict(session_id=final.session_id, agent=principal, status='blocked',
                        output_summary=blocker, confidence=0)
            call(ns['dr_post'](owner, None, body=body))
            _close_source(owner, final)
            failed = owner.db.get_task(source)
            assert failed.status.value == 'failed' and failed.note == 'self-blocked: ' + blocker
            assert not ns['s6queue'](owner)
            owner.db.update_task(sibling.id, status='completed')
            _enqueue_parent_if_waiting(owner.org.orchestrator, sibling.id)
            assert ns['s6queue'](owner) == ['s5-parent']
            assert len(resumes(owner)) == 1
            print('PASS M3 empty final delivery, non-root blocker and sibling-gated parent wake', flush=True)
        print('PASS D6-X source jobs', cut, 'one winning resume and result-bound notice', flush=True)
