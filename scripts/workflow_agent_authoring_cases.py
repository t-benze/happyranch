"""Manager creation through the disposable workflow schema venue."""
from __future__ import annotations

import asyncio
from contextlib import closing, redirect_stdout
from copy import deepcopy
from hashlib import sha256
import io
from itertools import product
import json
import os
import sqlite3
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx

from cli.main import build_parser
from runtime.infrastructure.workflow_schema import _execute_ddl
from runtime.infrastructure.workflow_sequential_schema import AUTHOR_DDL
from runtime.workflows import sequential_authoring as owner
from runtime.workflows.sequential_author_document import translate
from runtime.workflows.sequential_history import _bytes, read_sequential_layout
from runtime.workflows.sequential_logical_audit import AUTHOR_DOMAINS, check_page, initial_position
from scripts.workflow_author_document_cases import BASE, PATH, admission, graph, request, settings, size_document
from scripts.workflow_authoring_cases import A, B, C, ORG, check_history, historical, refused, retire, save, snapshot
from scripts.workflow_pending_layout_cases import _classic_fixture
from scripts.workflow_terminal_source_cases import initialize_f_coding

CREATE = BASE + PATH + 'agent/create'


async def create(f: Any, body: dict, status: int = 200, code: str | None = None,
                 *, sid: str | None = None, bearer: bool = False) -> dict:
    response = await f.client.put(CREATE, params={'session_id': sid or f.source.current_session_id},
        headers={**(f.auth if bearer else f.cli), 'content-type': 'application/json'}, content=_bytes(body))
    assert response.status_code == status, (code, status, response.status_code, response.text[:200])
    if code:
        assert response.json()['detail']['code'] == code, response.text
    return response.json()


async def founder_bytes(ns: dict, f: Any) -> None:
    with patch.object(owner, 'secrets') as random:
        random.token_hex.return_value = 'b' * 32
        original = await request(f, PATH+'save', save())
    tombstone = await request(f, PATH+'retire', retire(original))
    # Canonical bytes on 8250f1e8 with fixed identity, including the original settings ID.
    for receipt, digest in (
        (original, '4788704100674987c0b339d6280bd6cc56b12b811df669e2be11349df632c6cf'),
        (tombstone, '40633bfce679ce933ee353545fee3f9cb3df83f51e537dbf14bea393d29adbd2'),
    ):
        assert receipt['format'] == 'org-workflow-receipt@1' and receipt['principal'] == 'founder'
        assert sha256(_bytes(receipt)).hexdigest() == digest, receipt['action']
    print('PASS Founder save and retire @1 bytes')


async def refusals(ns: dict, f: Any) -> None:
    sessions = f.org.sessions
    worker = ns['s6ordinary'](f)
    sessions.set_active(worker.id, worker.assigned_agent, worker.current_session_id, org_slug=ORG)
    for sid in ('stale', 'recovery', 'foreign'):
        task = ns['s6ordinary'](f, agent='s3_manager', task_id=sid, sid='old' if sid == 'stale' else sid)
        sessions.set_active(task.id, task.assigned_agent, sid, org_slug='other' if sid == 'foreign' else ORG)
    assert sessions.mark_recovery_session('recovery', 's3_manager', 'recovery')
    before = snapshot(f.conn)
    for sid, code in ((worker.current_session_id, 'team_manager_required'), ('stale', 'session_not_current'),
                      ('recovery', 'recovery_purpose_forbidden'), ('foreign', 'cross_org_session'),
                      ('unknown', 'unknown_session')):
        await create(f, save(), 403, code, sid=sid)
    await create(f, save(), 401, 'bearer_not_accepted', bearer=True)
    await create(f, dict(save(), base_version=1), 403, 'agent_create_only')
    await create(f, dict(save(), identity=ns['CODING'], base_version=3), 403, 'agent_create_only')
    await create(f, dict(save(), agent_id='s3_manager'), 422, 'invalid_request')
    assert snapshot(f.conn) == before
    print('PASS binding, purpose, team, bearer, target and spoof refusals')

    # Change purpose only once both rows are visible to the uncommitted writer.
    def late_recovery(task_id: str, agent: str, sid: str) -> bool:
        if not f.conn.execute("SELECT 1 FROM audit_log WHERE action='workflow_agent_created'").fetchone():
            return False
        assert f.conn.in_transaction and f.conn.execute('SELECT 1 FROM workflow_seq_author_versions').fetchone()
        return True

    # Native writer reservations bracket the rollback in separate transactions.
    with closing(sqlite3.connect(':memory:')) as expected:
        f.conn.backup(expected)
        watermark, = expected.execute('SELECT max(id) FROM audit_log').fetchone()
        with patch.object(sessions, 'is_recovery_session', late_recovery):
            await create(f, save(), 403, 'recovery_purpose_forbidden')
        events = f.conn.execute('SELECT * FROM audit_log WHERE id>? ORDER BY id', (watermark,)).fetchall()
        assert [row['action'] for row in events] == ['team_move_native_writer'] * 2
        opened, closed = (json.loads(row['payload']) for row in events)
        assert opened['publisher'] == 'org_settings' and opened['state'] == 'active'
        assert closed == dict(opened, state='settled'), closed['state']
        expected.executemany('INSERT INTO audit_log VALUES (?,?,?,?,?,?)', events)
        assert snapshot(f.conn) == snapshot(expected), 'late binding refusal left committed rows'
    print('PASS late recovery rolled back publication and audit')


async def cli_create(f: Any, command: dict) -> dict:
    path = Path(os.environ['HAPPYRANCH_DAEMON_HOME']) / 'create.json'
    path.write_bytes(_bytes(command))
    args = build_parser().parse_args(['workflows', 'authoring', 'create', '--org', ORG,
        '--session-id', f.source.current_session_id, '--from-file', str(path), '--json'])
    loop, client, out = asyncio.get_running_loop(), httpx.Client, io.StringIO()

    def transport(sent: httpx.Request) -> httpx.Response:
        assert sent.method == 'PUT' and sent.url.path == CREATE and 'authorization' not in sent.headers
        assert sent.content == path.read_bytes() and sent.url.params['session_id'] == f.source.current_session_id
        result = asyncio.run_coroutine_threadsafe(f.client.send(sent), loop).result(timeout=10)
        return httpx.Response(result.status_code, content=result.content, headers=result.headers)

    with redirect_stdout(out), patch.object(httpx, 'Client',
            lambda **kw: client(transport=httpx.MockTransport(transport), **kw)):
        await asyncio.to_thread(args.func, args)
    return json.loads(out.getvalue())


async def publication(ns: dict, f: Any) -> None:
    doc = dict(graph(3, 1), name='ZZ scratch done-test THR-424')
    dev, review, qa = doc['nodes']
    dev['name'], review['name'], qa['name'] = 'Development', 'Review', 'QA'
    review['paths'][0]['label'] = 'Approved'
    review['paths'].append(dict(label='Changes requested', to=dict(kind='node', key=dev['key'])))
    command = dict(save(), document=doc)
    limit, dead = deepcopy(doc), deepcopy(doc)
    limit['nodes'][1]['paths'][1]['return_limit'] = 2
    dead['nodes'][2]['paths'][0]['to'] = dict(kind='node', key=A[2:])
    before = snapshot(f.conn)
    for invalid, code in ((limit, 'invalid_shape'), (dead, 'no_complete_path'), (graph(17, 1), 'node_count')):
        body = dict(save(10), document=invalid)
        founder = await request(f, PATH+'save', body, 422, 'invalid_document')
        assert founder['detail']['issues'][0]['code'] == code
        assert await create(f, body, 422, 'invalid_document') == founder, code
        assert snapshot(f.conn) == before
    print('PASS identical document errors and no writes')
    # The same operation key belongs independently to the Founder and the manager.
    founder = await request(f, PATH+'save', command)
    before = snapshot(f.conn)
    saved = await cli_create(f, command)
    agent, sid = f.source.assigned_agent, f.source.current_session_id
    provenance = dict(agent_id=agent, session_id=sid, task_id=f.source.id)
    assert saved['format'] == 'org-workflow-receipt@2' and saved['provenance'] == provenance
    assert saved['principal'] == 'agent:'+agent and saved['generation'] == saved['version'] == 1
    stored, = f.conn.execute('SELECT receipt_bytes FROM workflow_seq_author_operations '
                             'WHERE principal=? AND operation_key=?',
                             (saved['principal'], command['operation_key'])).fetchone()
    assert stored == _bytes(saved) and saved['request_digest'] == sha256(_bytes(command)).hexdigest()
    identity = saved['identity']
    assert founder['identity'] != identity and snapshot(f.conn) != before
    for receipt in (saved, founder):
        raw, = f.conn.execute('SELECT definition_bytes FROM workflow_seq_definitions WHERE id=?',
                              (receipt['definition_id'],)).fetchone()
        nodes = json.loads(raw)['nodes']
        assert nodes[0]['id'] == A and nodes[0]['limits']['revisions'] == 2
        assert nodes[1]['outcomes']['p2']['consume_counter'] == 'node_revisions'
        row, = f.conn.execute('SELECT operation_key FROM workflow_seq_settings_operations WHERE settings_id=?',
                              (receipt['settings_id'],)).fetchone()
        parts = [ORG, saved['principal'], command['operation_key']] if receipt is saved else [ORG, command['operation_key']]
        assert row == 'author-save/' + sha256(_bytes(parts)).hexdigest()
    assert await request(f, PATH+'operations?operation_key='+command['operation_key']) == founder
    assert await create(f, command) == saved
    audits = f.conn.execute("SELECT task_id,agent,payload FROM audit_log WHERE action='workflow_agent_created'").fetchall()
    assert len(audits) == 1, 'one creation audit across replay'
    audit = audits[0]
    expected = {key: saved[key] for key in ('identity', 'version', 'definition_id', 'operation_key')}
    assert tuple(audit[:2]) == (f.source.id, agent)
    assert json.loads(audit[2]) == dict(expected, session_id=sid, receipt_digest=sha256(_bytes(saved)).hexdigest())
    creator = dict(kind='agent', agent_id=agent, task_id=f.source.id)
    listed = {item['identity']: item for item in (await request(f, PATH+'workflows'))['workflows']}
    assert listed[identity]['created_by'] == creator
    assert listed[founder['identity']]['created_by'] == dict(kind='founder')
    assert (await request(f, PATH+'workflows/'+saved['definition_id']))['created_by'] == creator
    print('PASS CLI, scoped replay, @2 creator, audit and revision defaults')
    initial = await settings(f, identity)
    assert initial['snapshot']['admission'] == 'Disabled'
    allow = ns['setup_admission'](initial['snapshot'], 'agent-allow', 1)
    before = snapshot(f.conn)
    await create(f, dict(command, submitted_revision='f'*32), 409, 'operation_conflict')
    for path, body in ((PATH+'save', save(3, saved)), (PATH+'retire', retire(saved)),
                       ('settings/admission', allow)):
        await create(f, body, 403, 'agent_create_only')
        denial = await f.client.put(BASE+path, params={'session_id': sid}, headers=f.cli, content=_bytes(body))
        assert denial.status_code == 401, (path, denial.status_code)
    assert snapshot(f.conn) == before
    f.catalog[identity] = translate(_bytes(doc), identity, 1)
    roles = [dict(role='r_'+node['key'], principal=principal)
             for node, principal in zip(doc['nodes'], ('s3_author', 's3_review', 's3_alt'), strict=True)]
    f.custom_roles = {identity: roles}
    direct = dict(format='workflow-sequential-start@2', operation_key='disabled-direct',
        definition=initial['snapshot']['definition'], settings={k: initial[k] for k in ('generation', 'snapshot_digest')},
        request='Private request', inputs=[], role_overrides=roles, step_overrides=[],
        lower_limits=initial['snapshot']['limits'])
    denial = await ns['dr_post'](f, dict(action='workflow_start', workflows=[direct]), status=409)
    assert 'sequential_admission_pin_conflict' in denial.text, denial.text
    f.settings[identity] = await admission(ns, f, initial, 'founder-allow')
    other = await create(f, dict(command, operation_key='a'*32))
    assert other['identity'] != identity and other['generation'] == 1
    assert (await settings(f, other['identity']))['snapshot']['admission'] == 'Disabled'
    assert (await settings(f, identity))['snapshot']['admission'] == 'Allowed'
    edit = await request(f, PATH+'save', save(11, other))
    assert (await request(f, PATH+'workflows/'+edit['definition_id']))['created_by'] == creator
    await request(f, PATH+'retire', retire(edit))
    with closing(sqlite3.connect(f.db.path)) as reader:
        reader.execute('PRAGMA query_only=ON')
        for domain in AUTHOR_DOMAINS:
            reader.execute('BEGIN')
            _, _, count = check_page(reader, ORG, domain, initial_position(domain))
            assert count > 0, domain
            reader.rollback()
    run, = await ns['dr_start'](f, (identity,))
    await ns['dr_visit'](f, run['id'], 'p1')
    await ns['dr_visit'](f, run['id'], 'p2', findings=['Correct the report'])
    await ns['dr_finish'](f, run['id'])
    detail = await request(f, 'views/v2/runs/'+run['id'])
    assert detail['run']['terminal_outcome'] == 'completed'
    assert [v['node_id'] for v in detail['visits']] == [A, B, A, B, C]
    assert detail['return_counters'] == [dict(node_id=A, used=1, limit=2)]
    assert [p['label'] for p in detail['nodes'][1]['choices'][:2]] == ['Approved', 'Changes requested']
    with ns['s5reopen'](f) as db:
        assert run['id'] in check_history(db).run_ids
    await ns['dr_done'](f)
    print('PASS Disabled refusal, independent same name, Founder ownership, one return and completion')


async def retired_page(ns: dict, f: Any, creator: str, compiled_size: int | None) -> None:
    if compiled_size is None:
        doc = graph(16, 7)
        for node in doc['nodes']:
            node['responsibilities'] = 'x' * 4096
    else:
        doc = size_document('compiled', compiled_size)
    saved = []
    for number in (1, 2):
        body = dict(save(number), document=doc)
        saved.append(await create(f, body) if creator == 'manager' else await request(f, PATH+'save', body))
    assert saved[0]['identity'] != saved[1]['identity']
    for number, receipt in enumerate(saved, 51):
        await request(f, PATH+'retire', retire(receipt, number))
    page = await request(f, PATH+'workflows')
    assert sorted(item['identity'] for item in page['workflows']) == [ns['CODING'], ns['DR_IDENTITY']]
    assert page['next_after'] is None


def old_layout(ns: dict) -> None:
    legacy = AUTHOR_DDL.replace(
        " OR (substr(principal,1,6)='agent:' AND length(principal) BETWEEN 7 AND 70\n"
        "    AND substr(principal,7) NOT GLOB '*[^a-z0-9_-]*')", "")
    for guard in ("principal='founder' OR action='save'", "principal='founder' OR version=1", "principal='founder'"):
        legacy = legacy.replace(f'  CHECK({guard}),\n', '')
    assert sha256(legacy.encode()).hexdigest() == 'c8604a7594a737da71b5675716ca7918222749875799cbe6754e9938416bcd88'
    for installer in (_classic_fixture, historical):
        with patch.dict(ns, initialize_fresh_org_database=installer), ns['s5fixture']() as old:
            with old.db.workflow_schema_transaction() as conn:
                _execute_ddl(conn, legacy)
            refused(lambda: read_sequential_layout(old.conn), 'workflow_seq_complete_layout_mismatch')
    print('PASS exact pre-change authoring DDL refused on classic and pending')


async def run_case(ns: dict) -> None:
    failures = []
    try:
        old_layout(ns)
    except AssertionError as exc:
        failures.append(exc)
    for case in (founder_bytes, refusals, publication):
        async with ns['seq_fixture']() as f:
            try:
                await case(ns, f)
            except AssertionError as exc:
                exc.add_note(case.__name__)
                failures.append(exc)
    for layout, installer in (('pending', ns['initialize_fresh_org_database']), ('classic F', initialize_f_coding)):
        with patch.dict(ns, initialize_fresh_org_database=installer):
            for creator, compiled_size in product(('founder', 'manager'), (None, 130575)):
                label = f'retired_page {layout} {creator} {compiled_size or "full responsibilities"}'
                async with ns['seq_fixture']() as f:
                    if installer is initialize_f_coding:
                        with f.db.workflow_schema_transaction() as conn:
                            _execute_ddl(conn, AUTHOR_DDL)
                    try:
                        await retired_page(ns, f, creator, compiled_size)
                        print('PASS', label)
                    except AssertionError as exc:
                        exc.add_note(label)
                        failures.append(exc)
    if failures:
        raise ExceptionGroup('manager creation', failures)
