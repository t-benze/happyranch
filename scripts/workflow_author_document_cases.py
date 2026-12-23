"""P3 cases in the disposable workflow schema venue."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from hashlib import sha256
import json
import sqlite3
import time
from typing import Any
from unittest.mock import patch

from runtime.org_secrets.matching import Snapshot
from runtime.workflows import sequential_author_document as compiler
from runtime.workflows._read_exhaustion import ReadExhaustion
from runtime.workflows.coding_authority_history import _Budget
from runtime.workflows.sequential_authoring import _internal_key
from runtime.workflows.sequential_definition import compile_generic_definition
from runtime.workflows.sequential_history import _ReadBudget, _bytes, read_sequential_history
from runtime.workflows.sequential_logical_audit import AUTHOR_DOMAINS, PageFailure, check_page, initial_position
from scripts.workflow_authoring_cases import ORG, A, B, C, D, save, retire, refused, snapshot, compare_layouts

BASE = '/api/v1/orgs/scratch/workflows/sequential/'
PATH = 'authoring/v1/'
IDENTITY = 'org/scratch/' + '0' * 32


def graph(count: int, width: int) -> dict:
    nodes = []
    for i in range(count):
        to = dict(kind='node', key=f'{i+2:016x}') if i+1 < count else dict(kind='complete')
        nodes.append(dict(key=f'{i+1:016x}', name=f'Step {i}', responsibilities='Check',
                          paths=[dict(label=f'Choice {j}', to=to) for j in range(width)]))
    return dict(format='org-workflow@1', name='Coding', nodes=nodes)


def compile_doc(doc: dict) -> dict:
    return json.loads(compiler.translate(_bytes(doc), IDENTITY, 1).raw)


def abi() -> None:
    doc = graph(3, 1)
    a, b, c = doc['nodes']
    a['paths'][0]['to']['key'] = C[2:]
    c['paths'][0]['to'] = dict(kind='node', key=B[2:])
    b['paths'][0]['to'] = dict(kind='complete')
    source = _bytes(doc)
    one = compiler.translate(source, IDENTITY, 1)
    two = compiler.translate(source, IDENTITY, 1)
    assert one.raw == two.raw, 'C4a compiled bytes'
    assert one.pin.definition_digest == two.pin.definition_digest == sha256(one.raw).hexdigest(), 'C4a pin digest'
    first = json.loads(one.raw)
    def direct(value: dict) -> None:
        assert value['nodes'][2]['outcomes']['p1'] == dict(action='next', node=B,
            consume_counter='node_revisions', invalidate_dependents=True), 'C4b return'
        assert value['roles']['r_'+C[2:]]['independent_of'] == ['r_'+B[2:]], 'C4b independence'
    direct(first)
    for node in first['nodes']:
        assert node['outcomes']['BLOCK'] == dict(action='hold', owner='initiator', remedy='no_automatic_retry')
        legend = json.loads(node['responsibilities'][1])
        assert legend['choices'][-1]['label'] == "Can't proceed" and legend['attributed_finding_bytes'] == 352
    doc['nodes'] = [a, c, b]
    second = compile_doc(doc)
    assert second['nodes'][1]['outcomes']['p1'] == dict(action='next', node=B)
    assert not second['roles']['r_'+C[2:]]['independent_of']
    assert second['nodes'][2]['inputs'][-1]['source'] == 'current.s_' + C[2:]
    broken = deepcopy(first)
    broken['nodes'][2]['outcomes']['p1'] = dict(action='next', node=B)
    compile_generic_definition(_bytes(broken), source_digest='0'*64)
    try:
        direct(broken)
    except AssertionError as exc:
        assert str(exc) == 'C4b return'
    else:
        raise AssertionError('C5a missed uncharged acyclic jump')
    for mode in ('slot', 'cycle', 'flag', 'terminal'):
        broken = deepcopy(first)
        if mode == 'slot':
            broken['nodes'][1]['inputs'].append(dict(name='missing', source='current.missing'))
        elif mode == 'cycle':
            broken['nodes'][2]['outcomes']['p1'] = dict(action='next', node=A)
        elif mode == 'flag':
            del broken['nodes'][2]['outcomes']['p1']['invalidate_dependents']
        else:
            broken['terminal_conditions'] = {}
        refused(lambda: compile_generic_definition(_bytes(broken), source_digest='0'*64))
    cycle = graph(3, 2)
    cycle['nodes'][2]['paths'].extend(dict(label=str(i), to=dict(kind='node', key=k[2:]))
                                     for i, k in enumerate((B, A, B)))
    compiled = compile_doc(cycle)
    assert len(compiled['terminal_conditions']) == 1
    assert compiled['roles']['r_'+C[2:]]['independent_of'] == ['r_'+A[2:], 'r_'+B[2:]]
    assert len(compiled['nodes'][1]['inputs']) == 3
    auto = save()['document']
    auto['nodes'].reverse()
    auto['nodes'][0]['name'] = 'New'
    assert compile_doc(auto)['nodes'][0]['outcomes']['p1']['node'] == B
    largest = compile_doc(graph(16, 7))
    assert len(largest['roles']) == len(largest['nodes']) == 16
    for node in largest['nodes']:
        assert set(node['outcomes']) == {'BLOCK', *(f'p{i}' for i in range(1, 8))}
        assert node['limits'] == dict(revisions=2, attempts=64, recoveries=1)
    assert largest['limits'] == dict(max_visits=64, max_events=4096, max_recoveries=4)
    assert compiler.event_bound() == 47008, 'A5a serialized models drifted'
    def cost(*texts: str) -> int:
        return sum(1 + len(_bytes(dict(source_visit='v'*74, source_result=9223372036854775807, text=t)))
                   for t in texts)
    assert cost('x'*212) == cost('中'*12, '中'*12) == cost('"'*18, '\\'*18) == 352
    assert cost('x'*213) == 353
    ref = dict(slot='s_'+'1'*16, contract='canonical-json-object@1', version=64,
               producer_visit='p'*128, task_id='t'*128, session_id='s'*128, result_id=9223372036854775807,
               digest='0'*64)
    assert 4608 + 32 * (len(_bytes(ref)) + 1) + sum(cost('x'*212) for _ in range(64)) == 47008
    with patch.object(compiler, 'event_bound', return_value=47009):
        refused(lambda: compile_doc(doc), 'compiler_invariant')
    print('PASS C3 C4a C4b C5a A5a exact emitted fields, graph backstop and serializer bound')


async def request(f: Any, url: str, body: dict | bytes | None = None, status: int = 200,
                  code: str | None = None) -> dict:
    response = await f.client.request('GET' if body is None else 'PUT', BASE + url,
        headers={**f.auth, 'content-type': 'application/json'},
        content=_bytes(body) if isinstance(body, dict) else body)
    assert response.status_code == status, (url, status, response.status_code, response.text[:180])
    assert response.headers.get('cache-control') == 'no-store'
    result = response.json()
    if code:
        assert result['detail']['code'] == code, result
    return result


async def errors(f: Any) -> None:
    start = snapshot(f.conn)
    cases = []
    def bad(code: str, ptr: str, doc: dict, related: str = '') -> None:
        cases.append((doc, dict(code=code, pointer='/document'+ptr,
                     **({'related_pointer': '/document'+related} if related else {}))))
    for n, w in ((0, 1), (17, 1), (1, 0), (1, 8)):
        bad('node_count' if n != 1 else 'path_count', '/nodes' if n != 1 else '/nodes/0/paths', graph(n, w))
    for target, field, value, code in (
        ('', 'name', ' ', 'workflow_name_required'), ('', 'name', 'a'*129, 'text_too_long'),
        ('', 'extra', 'x', 'invalid_shape'), ('/nodes/0', 'name', '', 'node_name_required'),
        ('/nodes/0', 'name', ' COMPLETE ', 'reserved_name'), ('/nodes/0', 'key', 'bad', 'invalid_node_key'),
        ('/nodes/0', 'responsibilities', ' ', 'responsibilities_required'),
        ('/nodes/0', 'responsibilities', 'x'*4097, 'text_too_long'),
        ('/nodes/0', 'name', 'x\ny', 'invalid_shape'), ('/nodes/0/paths/0', 'label', '', 'label_required'),
        ('/nodes/0/paths/0', 'label', 'é'*64 + 'x', 'text_too_long'),
        ('/nodes/0/paths/0', 'to', None, 'destination_required'),
        ('/nodes/0/paths/0', 'to', dict(kind='node', key=A[2:]), 'self_destination'),
        ('/nodes/0/paths/0', 'to', dict(kind='node', key=D[2:]), 'destination_missing'),
        ('/nodes/0/paths/0', 'to', dict(kind='auto'), 'auto_requires_single_path'),
        *(('/nodes/0/paths/0', 'label', x, 'reserved_label') for x in ('Complete', ' BLOCK ', "can't proceed"))):
        doc = graph(1, 2)
        obj = doc if not target else doc['nodes'][0]
        if 'paths' in target:
            obj = obj['paths'][0]
        obj[field] = value
        bad(code, target + ('/'+field if field != 'extra' else ''), doc)
    for field, values in (('name', (' Straße ', 'STRASSE')), ('name', ('\u1c89', '\u1c8a')),
                          ('key', (A[2:], A[2:]))):
        doc = graph(2, 1)
        for node, v in zip(doc['nodes'], values):
            node[field] = v
        bad('duplicate_node_'+field, '/nodes/1/'+field, doc, '/nodes/0/'+field)
    doc = graph(1, 2)
    doc['nodes'][0]['paths'][1]['label'] = ' choice 0 '
    bad('duplicate_label', '/nodes/0/paths/1/label', doc, '/nodes/0/paths/0/label')
    doc = graph(2, 1)
    doc['nodes'][0]['paths'][0]['to'] = dict(kind='complete')
    bad('unreachable_node', '/nodes/1', doc)
    doc = graph(3, 1)
    doc['nodes'][0]['paths'].append(dict(label='exit', to=dict(kind='complete')))
    doc['nodes'][2]['paths'][0]['to'] = dict(kind='node', key=B[2:])
    bad('no_complete_path', '/nodes/1/paths', doc)
    for doc, expected in cases:
        result = await request(f, PATH+'save', dict(save(), document=doc), 422, 'invalid_document')
        issues = result['detail']['issues']
        assert issues[0] == expected, (expected, issues)
        if expected['code'] in ('destination_missing', 'duplicate_node_key'):
            assert len(issues) == 1, issues
    for size in (131072, 131073):
        await request(f, PATH+'save', b'!'*size, 413 if size > 131072 else 422,
                      'request_too_large' if size > 131072 else 'invalid_request')
    await request(f, PATH+'save', b'{"a":1,"a":2}', 422, 'invalid_request')
    await request(f, PATH+'save', dict(save(), principal='founder'), 422, 'invalid_request')
    for name in ('release/happyranch/coding', 'release/happyranch/draft-review'):
        await request(f, PATH+'save', dict(save(), identity=name, base_version=1), 409, 'preset_read_only')
    await request(f, PATH+'save', dict(save(), identity=IDENTITY.replace('scratch','other'), base_version=1),
                  422, 'invalid_request')
    for field in ('name', 'node', 'label', 'responsibilities', 'pin', 'legend'):
        command = save()
        doc = command['document']
        node = doc['nodes'][0]
        value = 'synthetic-forbidden' if field != 'legend' else 'attributed_finding_bytes'
        if field == 'pin':
            doc['definition'] = dict(source_digest=value)
        elif field == 'label':
            node['paths'][0]['label'] = value
        elif field != 'legend':
            (doc if field == 'name' else node)['name' if field == 'node' else field] = value
        with patch('runtime.org_secrets.content.snapshot_for', return_value=Snapshot(1, 'ready', (value.encode(),))):
            result = await request(f, PATH+'save', command, 409, 'org_secret_content_refused')
            assert value not in str(result)
    assert snapshot(f.conn) == start
    print('PASS C1a C2a C3 S1b I3c ordered field, graph, auth and content refusals')


def size_document(kind: str, limit: int) -> dict:
    doc = graph(16, 1 if kind == 'document' else 7)
    if kind == 'compiled':
        for i, node in enumerate(doc['nodes']):
            node['name'] = str(i).ljust(128, 'n')
            for path in node['paths']:
                path['label'] = path['label'].ljust(128, 'p')
    current = len(_bytes(doc)) if kind == 'document' else len(_bytes(compile_doc(doc)))
    delta = limit - current
    for node in doc['nodes']:
        amount = min(delta, 8000)
        node['responsibilities'] += '"' * (amount // 2) + 'x' * (amount % 2)
        delta -= amount
    assert delta == 0
    exact = len(_bytes(doc)) if kind == 'document' else len(_bytes(compile_doc(doc)))
    assert exact == limit
    return doc


async def sizes(f: Any) -> None:
    for kind, limit in (('document', 98304), ('compiled', 131072)):
        doc = size_document(kind, limit)
        command = dict(save(limit), document=doc)
        plus = deepcopy(command)
        plus['document']['nodes'][-1]['responsibilities'] += 'x'
        before = snapshot(f.conn)
        refusal = await request(f, PATH+'save', plus, 422, 'invalid_document')
        assert refusal['detail']['issues'] == [dict(code=kind+'_too_large', pointer='/document')]
        assert snapshot(f.conn) == before
        await request(f, PATH+'save', command)
    print('PASS C1b exact and +1 document and definition bytes')


async def run_case(ns: dict, case: str) -> None:
    if case == 'author_abi':
        return abi()
    if case == 'author_integrity':
        failures = []
        for shape in ((1, 1), (16, 7)):
            async with ns['seq_fixture'](configured=False) as f:
                try:
                    await accumulated_edits(ns, f, shape)
                except AssertionError as error:
                    error.add_note(f'graph{shape}')
                    failures.append(error)
        if failures:
            raise ExceptionGroup('accumulated edits', failures)
    async with ns['seq_fixture'](configured=False) as f:
        if case == 'author_api':
            await errors(f)
            await sizes(f)
            await publication(ns, f)
            await uncertainty(f)
            await uncertainty(f, retire_head=await request(f, PATH+'save', save(112)))
            await races(ns, f)
        elif case == 'author_phase':
            await phase(ns, f)
        else:
            await integrity(f)


async def settings(f: Any, identity: str) -> dict:
    return (await f.client.get(BASE+'views/v2/settings', params={'definition_identity': identity},
                               headers=f.auth)).json()


async def admission(ns: dict, f: Any, original: dict, key: str, value: str = 'Allowed') -> dict:
    cmd = ns['setup_admission'](original['snapshot'], key, original['generation'], value)
    return (await ns['setup_put'](f, cmd)).json()['original']


async def phase(ns: dict, f: Any) -> None:
    from runtime.infrastructure.db.tasks import RetryClaim
    from runtime.workflows.sequential_start import prepare_generic_start
    command = dict(save(), document=graph(1, 1))
    command['document']['name'] = 'é'*64
    command['document']['nodes'][0].update(responsibilities='é'*2048, name='x'*128)
    command['document']['nodes'][0]['paths'][0]['label'] = 'x'*128
    receipt = await request(f, PATH+'save', command)
    identity = receipt['identity']
    active = await admission(ns, f, await settings(f, identity), 'allow-phase')
    assert active['snapshot']['admission'] == 'Allowed'
    before = ns['dr_inventory'](f)
    catalog = await ns['dr_read'](f)
    assert identity in catalog.text
    selected = (await ns['dr_read'](f, selector=identity+'@1')).json()['definitions']
    assert len(selected) == 1 and selected[0]['roles'][0]['node_id'] == A
    assert selected[0]['roles'][0]['title'] == 'x'*128
    index = await ns['dr_read'](f, params={'session_id': f.source.current_session_id, 'index': '1'})
    assert identity+'@1' in [item['selector'] for item in index.json()['entries']]
    member = dict(definition=identity+'@1', settings={k: active[k] for k in ('generation','snapshot_digest')},
        operation_key='custom-start', request='Check', inputs=[], step_overrides=[],
        role_overrides=[dict(role='r_'+A[2:], principal='s3_author')], lower_limits=active['snapshot']['limits'])
    f.catalog[identity] = compiler.translate(_bytes(command['document']), identity, 1)
    f.settings = {identity: active}
    f.custom_roles = {identity: member['role_overrides']}
    decision = await ns['dr_compose'](f, (identity,), overrides=dict(operation_key='custom-start', request='Check'))
    command = dict(member, definition=active['snapshot']['definition'], format='workflow-sequential-start@2')
    assert decision['workflows'] == [command]
    prepare_generic_start(f.org, start=_bytes(command), source=RetryClaim.from_task(f.source))
    assert ns['dr_inventory'](f) == before
    invalid = dict(command, lower_limits=dict(command['lower_limits'], node_revisions={A: 3}))
    await ns['dr_post'](f, dict(action='workflow_start', workflows=[invalid]), status=409)
    await ns['dr_post'](f, decision)
    assert f.conn.execute('SELECT count(*) FROM workflow_seq_runs').fetchone()[0] == 1
    print('PASS A1b A3b custom discovery, composition and direct callback')

    # A committed custom run must stay on its original even across a new
    # agent publication and a later real Founder Disable on that head.
    from scripts.workflow_authoring_cases import publication_fixture, target_fixture
    run, = f.conn.execute('SELECT id, definition_id, settings_id FROM workflow_seq_runs')
    assert tuple(run)[1:] == (receipt['definition_id'], active['id'])
    with f.conn:
        target_fixture(f.conn)
        edit, _ = publication_fixture(f.conn, identity, 2, 2, 'editor', 42, 3, 'Allowed',
                                      active['snapshot']['limits'])
    current = await request(f, 'views/v2/settings?definition_identity='+identity)
    assert current['id'] == edit['settings_id']
    disabled = await admission(ns, f, current, 'disable-after-edit', 'Disabled')
    assert disabled['generation'] == 4 and disabled['snapshot']['admission'] == 'Disabled'
    assert await request(f, PATH+'operations?operation_key='+receipt['operation_key']) == receipt
    detail = await request(f, 'views/v2/runs/'+run[0])
    assert detail['run']['definition']['version'] == 1 and detail['workflow_name'] == 'é'*64
    with ns['s5reopen'](f) as reader:
        assert run[0] in read_sequential_history(reader, expected_org_slug=ORG).run_ids
        assert tuple(reader.execute('SELECT id, definition_id, settings_id FROM workflow_seq_runs').fetchone()) == tuple(run)
    print('PASS original run after target edit, Disable and reopen')


async def publication(ns: dict, f: Any) -> None:
    command = save()
    async def put() -> dict:
        return await request(f, PATH+'save', command)
    original, same = await asyncio.gather(put(), put())
    assert original == same and original['version'] == original['generation'] == 1
    assert original['request_digest'] == sha256(_bytes(command)).hexdigest()
    identity = original['identity']
    read = PATH+'operations?operation_key='+command['operation_key']
    assert await request(f, read) == original
    raw = await settings(f, identity)
    assert raw['snapshot']['admission'] == 'Disabled'
    detail = await request(f, PATH+'workflows/'+original['definition_id'])
    assert detail['origin'] == 'org' and detail['document'] == command['document']
    assert detail['high_water'] == C[2:] and detail['resolved'][0]['choices'][0]['destination'] == B
    page = await request(f, PATH+'workflows')
    presets = [r for r in page['workflows'] if r['origin'] == 'release']
    assert sorted(r['identity'] for r in presets) == [ns['CODING']]
    assert presets[0]['actions'] == ['view', 'retire']
    items = page['workflows']
    while page['next_after']:
        page = await request(f, PATH+'workflows?after='+page['next_after'])
        items.extend(page['workflows'])
    assert sum(r['identity'] == identity for r in items) == 1
    await request(f, PATH+'save', dict(command, document={}), 409, 'operation_conflict')
    await request(f, PATH+'save', dict(command, submitted_revision='b'*32), 409, 'operation_conflict')
    await request(f, PATH+'save', dict(save(99), document=graph(16, 7)))
    first = await admission(ns, f, raw, 'allow')
    limits = dict(max_visits=23, max_events=300, max_recoveries=3, node_revisions={A:1, B:0})
    caps = dict(format='workflow-sequential-settings-put@2', definition=first['snapshot']['definition'],
                operation_key='caps', expected_generation=2, limits=limits)
    await ns['setup_put'](f, caps)
    edit = await request(f, PATH+'save', save(2, original))
    current = await settings(f, identity)
    assert current['generation'] == 4 and current['snapshot']['admission'] == 'Allowed'
    assert current['snapshot']['limits'] == dict(limits, node_revisions={A:1})
    assert current['snapshot']['definition']['definition_digest'] == edit['definition_digest']
    for label, pin, gen, error in (
        ('old-pin', first['snapshot']['definition'], 4, 'sequential_definition_conflict'),
        ('old-gen', current['snapshot']['definition'], 3, 'sequential_settings_generation_stale')):
        for cmd in (dict(caps, definition=pin, limits=current['snapshot']['limits'], operation_key=label,
                         expected_generation=gen), ns['setup_admission'](dict(definition=pin), label, gen, 'Disabled')):
            await ns['setup_put'](f, cmd, expected=409, code=error)
    disabled = await admission(ns, f, current, 'disable', 'Disabled')
    newer = await request(f, PATH+'save', save(3, edit))
    assert newer['generation'] == disabled['generation'] + 1
    assert (await settings(f, identity))['snapshot']['admission'] == 'Disabled'
    before = snapshot(f.conn)
    assert await request(f, read) == await put() == original
    await request(f, PATH+'save', save(5, original), 409, 'base_version_stale')
    revived = dict(save(6, newer), document=command['document'])
    issues = (await request(f, PATH+'save', revived, 422, 'invalid_document'))['detail']['issues']
    assert issues == [dict(code='retired_node_key', pointer='/document/nodes/1/key')]
    for field in ('bindings','defaults'):
        await ns['setup_put'](f, dict(caps, **{field: []}), expected=422)
    await ns['setup_put'](f, dict(caps, operation_key='author-save/bad'), expected=409,
                          code='sequential_settings_operation_conflict')
    assert snapshot(f.conn) == before
    with sqlite3.connect(f.conn.execute('PRAGMA database_list').fetchone()[2]) as reopened:
        assert json.loads(reopened.execute('SELECT receipt_bytes FROM workflow_seq_author_operations '
                    'WHERE operation_key=?', (command['operation_key'],)).fetchone()[0]) == original
    # A pre-prefix public settings command can be read and exactly replayed.
    from runtime.workflows.sequential_history import GenericStorageSettings
    from runtime.workflows.sequential_settings import GenericSettingsCommand, append_settings
    conflict = save(8)
    key = _internal_key(ORG, conflict['operation_key'])
    old = await settings(f, identity)
    snapshot_model = GenericStorageSettings.model_validate(old['snapshot'])
    with f.conn:
        append_settings(f.conn, ORG, key, newer['definition_id'], snapshot_model, newer['generation'])
    old_cmd = dict(caps, definition=old['snapshot']['definition'], limits=old['snapshot']['limits'],
                   expected_generation=newer['generation'], operation_key=key)
    assert GenericSettingsCommand.model_validate(old_cmd)
    saved = (await ns['setup_put'](f, old_cmd)).json()
    recovered = await f.client.get(BASE+'settings/v2/operations', params={'operation_key':key}, headers=f.auth)
    assert recovered.json() == saved
    await request(f, PATH+'save', conflict, 409, 'sequential_history_unverified')
    await request(f, PATH+'operations?operation_key='+conflict['operation_key'], None, 404, 'operation_not_found')
    assert await request(f, read) == original
    print('PASS S2b S2c S3b S4b S5b immutable receipt, mixed predicates, inherited limits and collision')


async def races(ns: dict, f: Any) -> None:
    authority = f.org.workflow_authority
    capture = authority.capture_admission
    for i, action in enumerate(('limits', 'Allowed', 'Disabled')):
        for edit_first in (False, True):
            index = 200 + 4*i + 2*int(edit_first)
            original = await request(f, PATH+'save', save(index))
            current = await settings(f, original['identity'])
            if action == 'Disabled':
                current = await admission(ns, f, current, 'seed-'+str(index))
            snap = current['snapshot']
            key = 'race-'+str(index)
            if action == 'limits':
                path = 'settings/v2'
                change = dict(format='workflow-sequential-settings-put@2', definition=snap['definition'],
                    operation_key=key, expected_generation=current['generation'],
                    limits=dict(max_visits=23, max_events=300, max_recoveries=3, node_revisions={A: 1, B: 0}))
            else:
                path = 'settings/admission'
                change = ns['setup_admission'](snap, key, current['generation'], action)
            edit = (PATH+'save', save(index+1, original))
            setup = (path, change)
            # Hold the real FIFO writer until both HTTP commands have captured
            # authority. Neither request can finish before the other is queued.
            queued = asyncio.Event()
            def observed(*args, **kwargs):
                value = capture(*args, **kwargs)
                queued.set()
                return value
            tasks = []
            async with asyncio.timeout(5), authority._async_writer_lock:
                with patch.object(authority, 'capture_admission', observed):
                    for url, body in ((edit, setup) if edit_first else (setup, edit)):
                        queued.clear()
                        tasks.append(asyncio.create_task(f.client.put(BASE+url, content=_bytes(body),
                            headers={**f.auth, 'content-type': 'application/json'})))
                        await queued.wait()
            results = await asyncio.gather(*tasks)
            assert [r.status_code for r in results] == [200, 409 if edit_first else 200]
            if edit_first:
                assert results[1].json()['detail']['code'] == 'sequential_definition_conflict'
            updated = await settings(f, original['identity'])
            assert updated['generation'] == current['generation'] + (1 if edit_first else 2)
            saved = updated['snapshot']
            assert saved['definition']['version'] == 2
            assert saved['admission'] == (snap['admission'] if edit_first or action == 'limits' else action)
            expected = snap['limits'] if edit_first or action != 'limits' else dict(change['limits'], node_revisions={A: 1})
            assert saved['limits'] == expected
    print('PASS S2b limits, Allow and Disable vs edit, both HTTP writer orders')


async def uncertainty(f: Any, retire_head: dict | None = None) -> None:
    from runtime.workflows import sequential_authoring as author
    perform = author.author_operation
    path = PATH + ('retire' if retire_head else 'save')
    for committed in (False, True):
        command = retire(retire_head, 113 + int(committed)) if retire_head else save(110 + int(committed))
        key = command['operation_key']
        before = snapshot(f.conn)
        async def fault(org, raw, compiler, revalidate):
            def verify():
                if not committed and f.conn.execute(
                    'SELECT 1 FROM workflow_seq_author_operations WHERE operation_key=?', (key,)).fetchone():
                    with patch.dict(f.app.state.daemon.orgs, {ORG: object()}):
                        revalidate()
                revalidate()
            await perform(org, raw, compiler, verify)
            assert committed
            raise OSError('lost acknowledgment')
        with patch.object(author, 'author_operation', fault):
            await request(f, path, command, 409, 'sequential_authority_unverified')
        lookup = PATH+'operations?operation_key='+key
        if committed:
            receipt = await request(f, lookup)
            assert receipt['request_digest'] == sha256(_bytes(command)).hexdigest()
            after = snapshot(f.conn)
            assert after != before and await request(f, path, command) == receipt
            assert snapshot(f.conn) == after
        else:
            await request(f, lookup, None, 404, 'operation_not_found')
            after = snapshot(f.conn)
            # Native ownership always records its reservation and disposition
            # outside the transaction. Check those exact append-only effects.
            added, removed = set(after) - set(before), set(before) - set(after)
            sequence = "INSERT INTO \"sqlite_sequence\" VALUES('audit_log',"
            assert len(removed) == 1 and removed.pop().startswith(sequence)
            audit = [line for line in added if line.startswith('INSERT INTO "audit_log"')]
            assert len(added) == 3 and len(audit) == 2 and any(line.startswith(sequence) for line in added)
            assert all('team_move_native_writer' in line for line in audit)
            records = f.conn.execute('SELECT payload FROM audit_log ORDER BY id DESC LIMIT 2').fetchall()
            last, opened = (json.loads(row[0]) for row in records)
            assert opened['publisher'] == 'org_settings' and opened['state'] == 'active'
            assert last == dict(opened, state='unknown')
    print('PASS', path, 'stale attachment rollback vs lost post-commit acknowledgment')


async def accumulated_edits(ns: dict, f: Any, shape: tuple[int, int]) -> None:
    catalog = await request(f, 'definitions')
    package = set(read_sequential_history(f.conn, expected_org_slug=ORG).definition_ids)
    assert catalog['definitions'] and len(package) == len(ns['EXPECTED_REGISTERED_DEFINITIONS'])
    assert sorted(tuple(r) for r in f.conn.execute(
        'SELECT identity,version,source_digest,definition_digest FROM workflow_seq_definitions'
    )) == sorted(ns['EXPECTED_REGISTERED_DEFINITIONS'])
    document = graph(*shape)
    ids = set()

    async def append(previous: dict | None) -> dict:
        number = len(ids) + 1
        document['name'] = f'Revision {number}'
        command = dict(save(number, previous), document=document, submitted_revision=f'{100+number:032x}')
        saved = await request(f, PATH+'save', command)
        assert saved['version'] == command['base_version'] + 1
        assert saved['definition_id'] not in ids
        ids.add(saved['definition_id'])
        return saved

    for count in (128, 32):
        previous = None
        for version in range(1, count + 1):
            previous = await append(previous)
            assert previous['version'] == version
            if len(ids) == 28:
                for startup in (False, True):
                    history = read_sequential_history(f.conn, expected_org_slug=ORG, startup=startup)
                    assert set(history.definition_ids) == package | ids
            try:
                assert await request(f, 'definitions') == catalog
            except AssertionError as error:
                error.add_note(f'Definitions after v{version}, {len(ids)} org Saves')
                raise
        for startup in (False, True):
            started = time.monotonic()
            deadline = started + 5
            budgets = tuple(_ReadBudget(deadline=deadline, sql_limit=limit)
                            for limit in (2000000, 2000000, 2000000, 32000000))
            retained = _Budget()
            history = read_sequential_history(f.conn, expected_org_slug=ORG, startup=startup,
                                              deadline=deadline, _budgets=budgets, retained_budget=retained)
            assert set(history.definition_ids) == package | ids
            meter = budgets[2]
            print('F1', shape, len(ids), startup, 'work/bytes/rows/sql/retained_bytes/seconds', meter.traversed,
                  meter.consumed, meter.accepted_rows, meter.sql_steps, retained.consumed, round(time.monotonic()-started, 3))
    with sqlite3.connect(f.db.path) as reader:
        reader.execute('PRAGMA query_only=ON')
        for domain in (*AUTHOR_DOMAINS, 'settings', 'settings_operations'):
            pos = initial_position(domain)
            total = 0
            while True:
                reader.execute('BEGIN')
                _, pos, count = check_page(reader, ORG, domain, pos)
                reader.rollback()
                total += count
                if pos == initial_position(domain):
                    break
            assert total == f.conn.execute('SELECT count(*) FROM workflow_seq_' + domain).fetchone()[0], domain
    compare_layouts(f.conn)
    print('PASS F1', shape, '128+32 Saves, package GET after each, complete/startup and deferred pages')
    if shape == (16, 7):
        # Selected publication remains possible beyond the complete reader's
        # retained-byte envelope. No partial inventory may escape as complete.
        for node in document['nodes']:
            node['responsibilities'] = 'x' * 4096
        while len(ids) < 220:
            previous = await append(previous)
        writes = f.conn.total_changes
        await request(f, 'definitions', None, 409, 'sequential_history_unverified')
        for startup in (False, True):
            try:
                read_sequential_history(f.conn, expected_org_slug=ORG, startup=startup)
            except ValueError as error:
                cause = error.__cause__
                assert isinstance(cause, ReadExhaustion) and cause.dimension == 'bytes', error
                assert type(cause.allowance) is _Budget, cause
                print('F1 retained bytes refused', startup, cause.requested, cause.remaining)
            else:
                raise AssertionError('exhausted history returned as complete')
        assert f.conn.total_changes == writes
        assert await request(f, PATH+'operations?operation_key='+previous['operation_key']) == previous
        print('PASS F1 220 Saves, HTTP 409, complete/startup byte refusal, unchanged original')


async def integrity(f: Any) -> None:
    first = await request(f, PATH+'save', save())
    second = await request(f, PATH+'save', save(2, first))
    clean = await request(f, PATH+'save', save(3))
    conn = f.conn
    path = conn.execute('PRAGMA database_list').fetchone()[2]
    def audit(domain: str) -> None:
        with sqlite3.connect(path) as reader:
            reader.execute('PRAGMA query_only=ON')
            reader.execute('BEGIN')
            pos = initial_position(domain)
            while True:
                _, pos, _ = check_page(reader, ORG, domain, pos)
                if pos == initial_position(domain):
                    break
    for domain in AUTHOR_DOMAINS:
        audit(domain)
    read_sequential_history(conn, expected_org_slug=ORG)
    def change(table: str, sql: str, args: tuple) -> None:
        with conn:
            trigger = table+'_no_update'
            ddl = conn.execute('SELECT sql FROM sqlite_schema WHERE name=?', (trigger,)).fetchone()[0]
            conn.execute('DROP TRIGGER '+trigger)
            conn.execute('UPDATE '+table+' SET '+sql, args)
            conn.execute(ddl)
    for table, field, column, target, damage in (
        ('author_versions','document_bytes','definition_id',second['definition_id'],b'{}'),
        ('author_versions','high_water','definition_id',second['definition_id'],'0'*16),
        ('definitions','source_digest','id',second['definition_id'],'0'*64),
        ('definitions','validator_pin','id',second['definition_id'],'other'),
        ('author_operations','receipt_digest','operation_key',second['operation_key'],'0'*64),
        ('settings','snapshot_digest','id',second['settings_id'],'0'*64),
        ('settings','snapshot_digest','id',first['settings_id'],'0'*64)):
        name = 'workflow_seq_'+table
        original = conn.execute(f'SELECT {field} FROM {name} WHERE {column}=?',(target,)).fetchone()[0]
        change(name, f'{field}=? WHERE {column}=?', (damage, target))
        before = snapshot(conn)
        refused(lambda: read_sequential_history(conn, expected_org_slug=ORG))
        refused(lambda: audit('definitions'))
        await request(f, PATH+'workflows/'+second['definition_id'], None, 409)
        await request(f, PATH+'workflows', None, 409)
        await request(f, 'views/v2/definitions/'+second['definition_id'], None, 409)
        await request(f, 'views/v2/settings?definition_identity='+second['identity'], None, 409)
        if target != first['settings_id']:
            assert await request(f, PATH+'operations?operation_key='+first['operation_key']) == first
        assert (await request(f, PATH+'workflows/'+clean['definition_id']))['origin'] == 'org'
        assert snapshot(conn) == before
        change(name, f'{field}=? WHERE {column}=?', (original, target))
    from runtime.workflows.sequential_authoring import author_operation
    await author_operation(f.org, _bytes(retire(second)), compiler.translate, lambda: None)
    audit('retirements')
    await request(f, PATH+'workflows/'+second['definition_id'], None, 404)
    for digest in ('0'*64, second['definition_digest']):
        change('workflow_seq_retirements', 'definition_digest=? WHERE identity=?', (digest, second['identity']))
        if digest != second['definition_digest']:
            refused(lambda: read_sequential_history(conn, expected_org_slug=ORG))
            refused(lambda: audit('retirements'))
            await request(f, PATH+'workflows', None, 409)
    for i in range(4, 18):
        await request(f, PATH+'save', save(i))
    stray = compiler.translate(_bytes(graph(1,1)), IDENTITY, 1)
    from runtime.workflows.sequential_engine import _identity
    p = stray.pin
    with conn:
        conn.execute('INSERT INTO workflow_seq_definitions VALUES (?,?,?,?,?,?,?,?,?,?)',
                     (_identity('definition', p.definition_digest), p.identity, 1, stray.raw, p.definition_digest,
                      p.source_digest, p.compiler, p.validator, p.interpreter, p.capabilities))
    refused(lambda: read_sequential_history(conn, expected_org_slug=ORG))
    try:
        audit('definitions')
    except PageFailure as exc:
        assert exc.job['after'] > 0 and exc.reason == 'logical_page_invalid', exc.job
    else:
        raise AssertionError('I4a missed late orphan')
    await request(f, PATH+'workflows', None, 409)
    print('PASS I3c I4a damaged links, scoped isolation and late orphan')
