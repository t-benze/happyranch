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
        assert state['runs'] == ([] if state['source_paged'] else first['runs'])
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
