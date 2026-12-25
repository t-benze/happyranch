"""Custom starts through the existing private schema venue and native dispatcher."""
from __future__ import annotations

import asyncio
import json
from copy import deepcopy
from typing import Any
from unittest.mock import patch

from runtime.infrastructure.workflow_schema import _execute_ddl
from runtime.infrastructure.workflow_sequential_schema import AUTHOR_DDL
from runtime.workflows.sequential_author_document import translate
from runtime.workflows.sequential_history import _bytes
from scripts.workflow_author_document_cases import PATH, admission, graph, request, settings, size_document
from scripts.workflow_authoring_cases import A, B, C, check_history, refused, retire, save
from scripts.workflow_pending_layout_cases import _classic_fixture
from scripts.workflow_terminal_source_cases import initialize_f_coding


async def add_sibling(ns: dict, f: Any) -> str:
    """A distinct org graph saved and allowed by the real Founder routes."""
    document = dict(graph(2, 1), name='Independent checks')
    saved = await request(f, PATH+'save', dict(save(90), document=document))
    identity = saved['identity']
    assert identity.startswith('org/scratch/') and saved['version'] == 1
    f.catalog[identity] = translate(_bytes(document), identity, 1)
    f.custom_roles = {**getattr(f, 'custom_roles', {}), identity: [
        dict(role='r_'+node['key'], principal=agent)
        for node, agent in zip(document['nodes'], ('s3_author', 's3_review'), strict=True)]}
    f.settings[identity] = await admission(ns, f, await settings(f, identity), 'sibling-allow')
    return identity


async def retirement(ns: dict, f: Any) -> None:
    selected = await request(f, PATH+'workflows')
    presets = {r['identity']: r for r in selected['workflows']}
    coding = presets['release/happyranch/coding']
    assert coding['actions'] == ['view', 'retire'] and set(presets) == {ns['CODING']}
    before = ns['dr_inventory'](f)
    historical = dict(identity=ns['DR_IDENTITY'], version=1, definition_digest=ns['DR_DIGEST'])
    await request(f, PATH+'retire', retire(historical), 409)
    await request(f, PATH+'retire', dict(retire(coding), definition_digest='0'*64), 409)
    assert ns['dr_inventory'](f) == before
    document = save()
    custom = await request(f, PATH+'save', document)
    identity = custom['identity']
    f.catalog[identity] = translate(_bytes(document['document']), identity, 1)
    f.custom_roles = {identity: [dict(role='r_'+node['key'], principal='s3_author')
                                 for node in document['document']['nodes']]}
    initial = await settings(f, identity)
    allow = ns['setup_admission'](initial['snapshot'], 'allow-before-retirement', 1)
    f.settings[identity] = (await ns['setup_put'](f, allow)).json()['original']
    sibling = await add_sibling(ns, f)
    assert sibling != identity
    for number, head in enumerate((coding, custom), 50):
        key = head['identity']+'@'+str(head['version'])
        await ns['dr_read'](f, selector=key)
        pending = await ns['dr_compose'](f, (sibling, head['identity']))
        command = retire(head, number)
        async def send() -> dict:
            return await request(f, PATH+'retire', command)
        one, two = await asyncio.gather(send(), send())
        assert one == two and one['action'] == 'retire' and one['definition_id'] == head['definition_id']
        before = ns['dr_inventory'](f)
        assert await request(f, PATH+'operations?operation_key='+command['operation_key']) == one
        assert await send() == one
        for change in (dict(base_version=9), dict(definition_digest='f'*64)):
            await request(f, PATH+'retire', dict(command, **change), 409, 'operation_conflict')
        await request(f, PATH+'save', save(number), 409, 'operation_conflict')
        await request(f, PATH+'retire', retire(head, number+10), 409, 'retired')
        await ns['dr_read'](f, selector=key, status=409)
        await ns['dr_post'](f, pending, status=409)
        assert head['identity'] not in (await ns['dr_read'](f)).text
        assert ns['dr_inventory'](f) == before
        if head is not coding:
            await request(f, PATH+'save', save(10, head), 409, 'retired')
            current = await settings(f, head['identity'])
            assert current == f.settings[identity]
            assert (await ns['setup_put'](f, allow)).json()['original'] == current
            await ns['setup_put'](f, ns['setup_admission'](current['snapshot'], 'late-allow', 2),
                                  expected=409, code='sequential_definition_retired')
    assert await request(f, PATH+'save', save()) == head
    with ns['s5reopen'](f) as db:
        assert db.execute('SELECT count(*) FROM workflow_seq_retirements').fetchone()[0] == 2
        check_history(db)


async def founder_starts(ns: dict, f: Any, *, edge: str = '') -> None:
    """Real pinned graph, read-only CLI and independent mounted admission."""
    if ns['pr2_classic']:
        with f.db.workflow_schema_transaction() as conn:
            _execute_ddl(conn, AUTHOR_DDL)
    document = graph(5, 1)
    nodes = document['nodes']
    # Draft -> F -> Build <-> Test, and a separate last step. Include a
    # skipped producer, join and a return to that earlier, optional producer.
    for source, target in [(0, 2), (0, 4), (1, 0), (3, 2), (3, 0), (4, 0)]:
        nodes[source]['paths'].append(dict(label=f'Also {target}', to=dict(kind='node', key=nodes[target]['key'])))
    if edge == 'shortcut':
        nodes[1]['paths'].append(dict(label='Skip', to=dict(kind='node', key=nodes[4]['key'])))
    if edge == 'return':
        nodes[4]['paths'].append(dict(label='Back', to=dict(kind='node', key=nodes[1]['key'])))
    head = await request(f, PATH+'save', dict(save(), document=document))
    identity = head['identity']
    f.catalog[identity] = translate(_bytes(document), identity, 1)
    f.settings[identity] = await admission(ns, f, await settings(f, identity), 'allow-graph')
    roles = [dict(role='r_'+node['key'], principal=name) for node, name in zip(nodes,
             ('s3_author', 's3_review', 's3_author', 's3_alt', 's3_alt'), strict=True)]
    f.custom_roles = {identity: roles}
    normal = await ns['dr_compose'](f, (identity,))
    member, = normal['workflows']

    def mixed(*indices: int) -> list:
        return [dict(role=r['role'], assignee='founder') if i in indices else r for i, r in enumerate(roles)]

    async def reject(command: dict, cause: str, width: int = 1) -> None:
        members = [dict(member, operation_key=f'prior-{i}') for i in range(width-1)] + [command]
        await ns['dr_post'](f, dict(normal, workflows=members), status=409, code='founder_assignment_'+cause)

    if edge:
        await reject(dict(member, role_overrides=mixed(1, 4)), 'adjacent')
        if edge == 'return':
            await reject(dict(member, role_overrides=mixed(1)), 'return_into')
            # F may return to a skipped node that did not produce its inputs.
            await reject(dict(member, role_overrides=mixed(4)), 'not_ready')
        return

    for selected, cause in (((0,), 'entry_node'), ((1, 2), 'adjacent'), ((2, 3), 'adjacent'),
                            ((2,), 'return_into'), ((1, 4), 'not_ready')):
        await reject(dict(member, role_overrides=mixed(*selected)), cause)
    from runtime.orchestrator.workflow_continuation import decision_schemas
    served = f.app.openapi()['components']['schemas']['CompletionBody']['properties']['decision']['then']['anyOf']
    start = decision_schemas()[-1]
    # FastAPI converts unrelated numeric settings maxima to floats. Compare
    # the complete launch-role schema at both owners.
    def role_schema(schema: dict) -> dict:
        return schema['properties']['workflows']['items']['properties']['role_overrides']

    assert role_schema(start) == role_schema(next(item for item in served if 'workflows' in item['properties']))
    claims = role_schema(start)['items']['anyOf']
    assert all(schema['additionalProperties'] is False for schema in claims)
    assert {tuple(sorted(item['required'])) for item in claims} == {('principal', 'role'), ('assignee', 'role')}
    assert claims[0]['properties']['principal']['not'] == {'const': 'founder'}
    assert claims[1]['properties']['assignee']['const'] == 'founder'
    response = await ns['dr_read'](f, selector=identity+'@1')
    view, = response.json()['definitions']
    assert view['pin'] == member['definition'] and view['founder_assignment_ready'] is False
    for index, role in enumerate(view['roles']):
        assert role['founder_assignable'] == (index not in (0, 2))
        assert role['founder_assignment_reason'] == {
            0: 'founder_assignment_entry_node', 2: 'founder_assignment_return_into'}.get(index)
        neighbors = ((1, 2, 3, 4), (0, 2), (0, 1, 3), (0, 2, 4), (0, 3))[index]
        assert role['founder_incompatible_with'] == [roles[i]['role'] for i in neighbors]
        assert 'founder' not in role['eligible_agent_ids']
    compose = ns['dr_compose']
    await compose(f, (identity,), overrides=dict(role_overrides=mixed(0)), error='founder_assignment_entry_node')
    await compose(f, (identity,), overrides=dict(role_overrides=mixed(1, 2)), error='founder_assignment_adjacent')
    await compose(f, (identity,), overrides=dict(role_overrides=mixed(2)), error='founder_assignment_return_into')
    chosen = mixed(1, 4)
    preview = await compose(f, (identity,), overrides=dict(role_overrides=chosen))
    command = dict(member, role_overrides=chosen)
    assert preview == dict(normal, workflows=[command])
    for width in range(2, 9):
        await reject(command, 'not_ready', width)
    higher = dict(member['lower_limits'], node_revisions={A: 4})
    await reject(dict(command, lower_limits=higher), 'not_ready')
    await compose(f, (identity,), overrides=dict(role_overrides=chosen, lower_limits=higher),
                  error='founder_assignment_not_ready')
    coding = await compose(f, (ns['CODING'],))
    package, = coding['workflows']
    await ns['dr_post'](f, dict(normal, workflows=[package, dict(command, operation_key='late-founder')]),
                        status=409, code='founder_assignment_not_ready')
    package['role_overrides'][0] = dict(role=package['role_overrides'][0]['role'], assignee='founder')
    await reject(package, 'unsupported_definition')
    await compose(f, (ns['CODING'],), overrides=dict(role_overrides=package['role_overrides']),
                  error='founder_assignment_unsupported_definition')
    await reject(dict(command, step_overrides=[dict(node=B)]), 'step_override')
    await ns['dr_post'](f, dict(normal, workflows=[dict(command, step_overrides=[dict(node=B, executor=None)])]),
                        status=422, code='workflow_invalid_decision')
    for field in ('model', 'reasoning_effort'):
        for value in (None, 'high'):
            edit = [dict(node=B, **{field: value})]
            await reject(dict(command, step_overrides=edit), 'step_override')
            await compose(f, (identity,), overrides=dict(role_overrides=chosen, step_overrides=edit),
                          error='founder_assignment_step_override')
    for fields in ({}, dict(principal=None), dict(principal='founder'), dict(assignee=None),
                   dict(assignee='agent'), dict(assignee='founder', principal='s3_review'),
                   dict(assignee='founder', kind='agent')):
        malformed = [roles[0], dict(role=roles[1]['role'], **fields), *roles[2:]]
        await ns['dr_post'](f, dict(normal, workflows=[dict(member, role_overrides=malformed)]),
                            status=422, code='workflow_invalid_decision')
    for incomplete in (None, [], chosen[:-1]):
        partial = dict(command, role_overrides=incomplete)
        if incomplete is None:
            del partial['role_overrides']
        await ns['dr_post'](f, dict(normal, workflows=[partial]), status=409,
                            code='sequential_assignment_role_required')
    direct_founder(ns, f, normal, preview)
    if ns['pr2_classic']:
        # Same two keys as the width-two refusal, now entirely agent-owned.
        pair = dict(normal, workflows=[dict(member, operation_key='prior-0'), member])
        await ns['dr_start'](f, (identity, identity), decision=pair)
    else:
        await ns['dr_start'](f, (identity,), decision=normal)
    await f.sid('subsequent-source')
    later = dict(command, operation_key='later-start')

    async def check_later() -> None:
        bad = dict(later, lower_limits=dict(later['lower_limits'], node_revisions={'n_ffffffffffffffff': 1}))
        await ns['dr_post'](f, dict(normal, workflows=[bad]), status=409,
                            code='sequential_lower_limits_exceed_settings')
        await reject(later, 'not_ready')

    await check_later()
    if not ns['pr2_classic']:
        from runtime.workflows.sequential_run_read_set import use_run_read_set
        from runtime.workflows.sequential_history import _ReadBudget
        with f.db.coherent_read_view() as conn:
            assert use_run_read_set(conn, True, _ReadBudget())
        ns['s7legacy'](f)
        with f.db.coherent_read_view() as conn:
            assert not use_run_read_set(conn, True, _ReadBudget())
        await check_later()
        await ns['dr_post'](f, dict(normal, workflows=[dict(member, operation_key='later-start')]))


async def revision_targets(ns: dict, f: Any, width: int) -> None:
    if ns['pr2_classic']:
        with f.db.workflow_schema_transaction() as conn:
            _execute_ddl(conn, AUTHOR_DDL)
    identity = await add_sibling(ns, f)
    unknown = 'n_ffffffffffffffff'
    assert {node.id for node in f.catalog[identity].definition.nodes} == {A, B}
    assert unknown not in (A, B)
    batch = (identity,) * width
    normal = await ns['dr_compose'](f, batch)
    *prior, member = normal['workflows']
    limits = member['lower_limits']
    if width == 1:
        limits.pop('node_revisions', None)
    else:
        limits['node_revisions'] = {A: 1}
    first, second = member['role_overrides']
    mixed = dict(member, role_overrides=[first, dict(role=second['role'], assignee='founder')])
    invalid = dict(limits, node_revisions={unknown: 1})
    cause = 'sequential_lower_limits_exceed_settings'

    async def reject(last: dict, code: str, status: int = 409) -> None:
        await ns['dr_post'](f, dict(normal, workflows=[*prior, last]), status=status, code=code)

    for valid in (member, mixed):
        bad = dict(valid, lower_limits=invalid)
        if width == 1:
            await ns['dr_compose'](f, batch, overrides=dict(role_overrides=valid['role_overrides'],
                                                            lower_limits=invalid), error=cause)
            for field, digest in (('definition', 'definition_digest'), ('settings', 'snapshot_digest')):
                await reject(dict(bad, **{field: dict(bad[field], **{digest: '0'*64})}),
                             'sequential_admission_pin_conflict')
        await reject(bad, cause)
    if width == 1:
        direct_founder(ns, f, normal, dict(normal, workflows=[dict(mixed, lower_limits=invalid)]), cause)
        await reject(dict(mixed, role_overrides=[first, first]), 'workflow_invalid_decision', 422)
        await reject(dict(mixed, role_overrides=[first, dict(role='extra', assignee='founder')]),
                     'sequential_assignment_role_key')
        await reject(dict(mixed, role_overrides=mixed['role_overrides'][1:]), 'sequential_assignment_role_required')
    # Unchanged manager proof and operation keys, correcting only the revision map.
    await reject(mixed, 'founder_assignment_not_ready')
    runs = await ns['dr_start'](f, batch, decision=normal)
    assert len(runs) == width
    assert [json.loads(row['start_bytes']) for row in runs] == normal['workflows']


def direct_founder(ns: dict, f: Any, normal: dict, preview: dict,
                   cause: str = 'founder_assignment_not_ready') -> None:
    """Keep real authority and ordinary snapshots. Replace only the start claim."""
    from dataclasses import replace
    from runtime.models import TaskRecord
    from runtime.orchestrator.workflow_continuation import _start_capture
    from runtime.workflows.sequential_assignments import parse_assignment_start, validate_assignment_snapshot
    from runtime.workflows.sequential_engine import _admit_generic_uncommitted, _prepare_generic_admission, SequentialRefusal
    from runtime.workflows.sequential_history import _ReadBudget
    from runtime.workflows.sequential_start import _generic_selection, admit_batch_uncommitted, prepare_generic_batch

    before = ns['dr_inventory'](f)
    source = ns['RetryClaim'].from_task(f.source)
    authority = f.org.workflow_authority
    ordinary, = prepare_generic_batch(f.org, decision=_bytes(normal), source=source)
    start = _bytes(preview['workflows'][0])
    capture = replace(ordinary, start_bytes=start)
    refused(lambda: prepare_generic_batch(f.org, decision=_bytes(preview), source=source), cause)
    with f.db.coherent_read_view() as conn:
        refused(lambda: _generic_selection(conn, org_slug='scratch', budget=_ReadBudget(),
                command=parse_assignment_start(start)), cause)
        pins = _generic_selection(conn, org_slug='scratch', budget=_ReadBudget(),
                                  command=parse_assignment_start(ordinary.start_bytes))
    compiled, setting, storage = pins
    refused(lambda: validate_assignment_snapshot(json.loads(ordinary.snapshot_bytes), compiled,
            parse_assignment_start(start), org_slug='scratch'), 'assignment_roles_conflict')
    for path in ('single', 'preselected', 'preflight', 'batch'):
        try:
            with authority.admission_writer(capture.authority) as conn:
                if path == 'preflight':
                    token = _start_capture.set(((capture,), 0))
                    try:
                        f.db._workflow_continuation.preflight_start_uncommitted(f.source.id)
                    finally:
                        _start_capture.reset(token)
                    raise AssertionError(path)
                result = conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,created_at,decision_json) '
                    'VALUES (?,?,?,?,?,?)', (f.source.id, f.source.assigned_agent, f.source.current_session_id,
                    'completed', f.source.created_at.isoformat(), _bytes(preview).decode())).lastrowid
                actor = ns['RetryClaim'].from_task(f.source, result_row_id=result)
                if path == 'batch':
                    admit_batch_uncommitted(conn, f.db, org_slug='scratch', source=actor, decision=_bytes(preview),
                        captures=(capture,), authority=authority, remaining=(storage.limits,))
                    raise AssertionError(path)
                args = dict(org_slug='scratch', compiled=compiled, settings_row=setting, start=start,
                    source=actor, original_limits=storage.limits, authority=authority,
                    capture=capture.authority, assignments=capture,
                    carrier_task=TaskRecord(id='carrier', parent_task_id=f.source.id, assigned_agent='s3_manager',
                        team='engineering', task_type='subtask', brief='Carrier'),
                    visit_task=TaskRecord(id='entry', parent_task_id='carrier', assigned_agent='s3_author',
                        team='engineering', task_type='subtask', brief='Entry'))
                if path == 'single':
                    _admit_generic_uncommitted(conn, f.db, **args)
                else:
                    _prepare_generic_admission(conn, f.db, **args, budget=_ReadBudget(), pins=pins)
                raise AssertionError(path)
        except SequentialRefusal as exc:
            assert exc.code == cause, (path, exc)
        assert ns['dr_inventory'](f) == before, path


async def run_case(ns: dict, case: str) -> None:
    if case == 'p4_explicit':
        for width in (1, 2):
            async with ns['seq_fixture']() as f:
                await revision_targets(ns, f, width)
        async with ns['seq_fixture']() as f:
            await founder_starts(ns, f)
    if case == 'p4_edges':
        for edge in ('shortcut', 'return'):
            async with ns['seq_fixture']() as f:
                await founder_starts(ns, f, edge=edge)
    if case == 'p4_history':
        for installer in (initialize_f_coding, _classic_fixture):
            with patch.dict(ns, initialize_fresh_org_database=installer):
                async with ns['seq_fixture']() as f:
                    await classic_return(ns, f)
    if case == 'p4_legacy':
        for admitted in (False, True):
            async with ns['seq_fixture'](configured=False) as f:
                await legacy(ns, f, admitted)
        print('PASS', case)
        return
    if case == 'p4_limit':
        for variant in ('zero', 'visits', 'third'):
            async with ns['seq_fixture']() as f:
                await exercise(ns, f, case, options={'variant': variant})
            print('PASS', case, variant, flush=True)
        return
    if case == 'p4_closure':
        cases = [
            ('missing_callback', dict(no_result=True, terminal='success', excess=True)),
            ('unknown_outcome', dict(outcome='unknown')),
            ('declared_edge', dict(outcome='BLOCK', content=b'', findings=['Unable to continue'])),
            ('task_blocked_after_clean_exit', dict(native_status='blocked')),
            ('task_failed_after_clean_exit', dict(native_status='failed')),
            ('task_failed_after_result', dict(terminal='failure')),
            ('task_failed_without_result', dict(terminal='failure', no_result=True)),
            ('task_timed_out_after_result', dict(terminal='timeout')),
            ('task_timed_out_without_result', dict(terminal='timeout', no_result=True)),
            (None, dict(positive=False)),
        ]
        for cause, options in cases:
            async with ns['seq_fixture']() as f:
                await exercise(ns, f, case, cause, options)
            print('PASS', case, cause, flush=True)
        return
    if case == 'p4_index':
        for version, boundary in ((2, False), (1, False), (2, True)):
            async with ns['seq_fixture']() as f:
                await large_discovery(ns, f, version, boundary)
    async with ns['seq_fixture']() as f:
        if ns['pr2_classic'] and case in ('p4_explicit', 'p4_edges'):
            with f.db.workflow_schema_transaction() as conn:
                _execute_ddl(conn, AUTHOR_DDL)
        if case == 'p4_index':
            await discovery(ns, f)
        elif case == 'p4_retire':
            await retirement(ns, f)
        else:
            await exercise(ns, f, case)
    print('PASS', case)


async def classic_return(ns: dict, f: Any) -> None:
    with f.db.workflow_schema_transaction() as conn:
        _execute_ddl(conn, AUTHOR_DDL)
    document = dict(graph(3, 1), name='Release checks')
    develop, review, qa = document['nodes']
    develop['name'], review['name'], qa['name'] = 'Development', 'Review', 'QA'
    review['paths'][0]['label'] = 'Approved'
    review['paths'].append(dict(label='Changes requested', to=dict(kind='node', key=develop['key'])))
    saved = await request(f, PATH+'save', dict(save(), document=document))
    identity = saved['identity']
    listed = {entry['identity']: entry for entry in (await request(f, PATH+'workflows'))['workflows']}
    assert listed[identity]['definition_id'] == saved['definition_id'] and listed[ns['CODING']]['version'] == 3
    f.catalog[identity] = translate(_bytes(document), identity, 1)
    f.settings[identity] = await admission(ns, f, await settings(f, identity), 'classic-allow')
    f.custom_roles = {identity: [dict(role='r_'+node['key'], principal=agent)
        for node, agent in zip(document['nodes'], ('s3_author', 's3_review', 's3_alt'), strict=True)]}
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
        history = check_history(db)
        assert history.layout.authoring and not history.layout.pending and run['id'] in history.run_ids
    await ns['dr_done'](f)
    print('PASS classic', history.layout.document,
          'authoring save, list, allow, start, Review return 1/2, QA completion and reopen')


async def exercise(ns: dict, f: Any, case: str, cause: str | None = None, options: dict | None = None) -> None:
    explicit = case == 'p4_explicit'
    if explicit:
        case = 'p4_limit'
    variant = (options or {}).get('variant')
    count = {'p4_max': 16, 'p4_budget': 4, 'p4_limit': 2, 'p4_closure': 1}.get(case, 3)
    if variant == 'third':
        count = 3
    document = graph(count, 7 if count == 16 else 1)
    if variant == 'third':
        document['nodes'][1]['paths'].append(dict(label='Return', to=dict(kind='node', key=A[2:])))
    if case in ('p4_limit', 'p4_history', 'p4_batch'):
        document['nodes'][-1]['paths'].append(dict(label='Fix', to=dict(kind='node', key=A[2:])))
    if case == 'p4_counters':
        for key in (A, B):
            document['nodes'][2]['paths'].append(dict(label='Back '+key, to=dict(kind='node', key=key[2:])))
    if case == 'p4_edges':
        from pathlib import Path
        skill = Path('runtime/skills/bundled/workflows/SKILL.md').read_text()
        assert 'Include actionable return' in skill and '352 bytes per visit' in skill
        document['nodes'][0]['paths'][0]['to']['key'] = C[2:]
        document['nodes'][1]['paths'][0]['to'] = dict(kind='complete')
        document['nodes'][1]['paths'].append(dict(label='Revisit', to=dict(kind='node', key=C[2:])))
        document['nodes'][2]['paths'][0]['to'] = dict(kind='node', key=B[2:])
    if case == 'p4_batch':
        # Stable synthetic identity for byte comparisons across worktrees.
        with patch('runtime.workflows.sequential_authoring.secrets') as entropy:
            entropy.token_hex.return_value = 'ab' * 16
            original = await request(f, PATH+'save', dict(save(), document=document))
    else:
        original = await request(f, PATH+'save', dict(save(), document=document))
    identity = original['identity']
    f.catalog[identity] = translate(_bytes(document), identity, 1)
    f.settings[identity] = await admission(ns, f, await settings(f, identity), 'custom-allow')
    if case == 'p4_history':
        changed_caps = dict(format='workflow-sequential-settings-put@2', operation_key='p4-caps',
            definition=f.settings[identity]['snapshot']['definition'], expected_generation=2,
            limits=dict(max_visits=23, max_events=300, max_recoveries=3, node_revisions={A: 1, B: 0}))
        await ns['setup_put'](f, changed_caps)
        f.settings[identity] = await settings(f, identity)
    roles = [dict(role='r_'+n['key'], principal=('s3_author', 's3_review', 's3_alt')[i % 3])
             for i, n in enumerate(document['nodes'])]
    if case == 'p4_counters':
        # Only the replacement on A contributes as s3_review, never a launch role.
        roles[1]['principal'] = 's3_author'
    f.custom_roles = {identity: roles}
    limits = dict(f.settings[identity]['snapshot']['limits'])
    if variant == 'visits':
        limits['max_visits'] = 2
    elif case == 'p4_limit' and variant != 'third':
        limits['node_revisions'] = {A: 0}
    if case == 'p4_max':
        from time import monotonic
        from runtime.workflows import sequential_start_discovery as discovery_owner
        observations = []

        class Observed(discovery_owner._ReadBudget):
            def __init__(self, **kwargs: Any) -> None:
                super().__init__(**kwargs)
                observations.append(self)
                self.charges = []

            def reserve(self, size: int) -> None:
                super().reserve(size)
                self.charges.append(size)

        with patch.object(discovery_owner, '_ReadBudget', Observed):
            response = await ns['dr_read'](f, selector=identity+'@1')
        ledger, = observations
        assert len(response.json()['definitions'][0]['roles']) == 16
        assert len(response.content) <= 262144
        assert 96 * len(response.content) + 4096 in ledger.charges
        print('Exact context bytes', len(response.content), 'SQL steps', ledger.sql_steps,
              'rows', ledger.accepted_rows, 'reserved bytes', ledger.consumed, 'work', ledger.traversed,
              'deadline remaining', ledger.deadline-monotonic())
    if case == 'p4_batch':
        for invalid in (roles[:-1], [roles[0], roles[1], dict(roles[2], principal='s3_author')],
                        [dict(roles[0], principal='s3_other'), *roles[1:]]):
            error = ('role_required' if len(invalid)<3 else
                     'role_ineligible' if invalid[0]['principal']=='s3_other' else 'independence')
            await ns['dr_compose'](f, (identity,), overrides=dict(role_overrides=invalid), error=error)
        await ns['dr_compose'](f, (identity,), overrides=dict(role_overrides=[*roles, roles[0]]),
                               error='sequential_assignment_role_key')
        batch = (identity, ns['CODING'])*4
    else:
        batch = (identity, identity) if case == 'p4_source' else (identity,)
    # Explicit assignment for every member, including repeated selectors.
    decision = await ns['dr_compose'](f, batch, overrides=dict(role_overrides=roles, lower_limits=limits))
    if case == 'p4_history':
        # An omitted node inherits two returns, even if Setup lowered it.
        scalars = {key: value for key, value in limits.items() if key != 'node_revisions'}
        for incomplete in (dict(scalars, node_revisions={A: 1}), scalars):
            await ns['dr_compose'](f, batch, overrides=dict(lower_limits=incomplete),
                                   error='sequential_lower_limits_exceed_settings')
            wrong = deepcopy(decision)
            wrong['workflows'][0]['lower_limits'] = incomplete
            await ns['dr_post'](f, wrong, status=409, code='sequential_admission_pin_conflict')
        # The definition permits two returns, but Setup allows only one.
        higher = dict(limits, node_revisions={A: 2, B: 0})
        await ns['dr_compose'](f, batch, overrides=dict(lower_limits=higher),
                               error='sequential_lower_limits_exceed_settings')
        wrong = deepcopy(decision)
        wrong['workflows'][0]['lower_limits'] = higher
        await ns['dr_post'](f, wrong, status=409)
    if case == 'p4_batch':
        await ns['dr_compose'](f, (identity,), overrides=dict(lower_limits=dict(limits, node_revisions={A: 3})),
                               error='sequential_lower_limits_exceed_settings')
        wrong = deepcopy(decision)
        wrong['workflows'][6]['role_overrides'][2]['principal'] = 's3_author'
        await ns['dr_post'](f, wrong, status=409)
        wrong = deepcopy(decision)
        wrong['workflows'][6]['role_overrides'] = [*roles, roles[0]]
        await ns['dr_post'](f, wrong, status=422, code='workflow_invalid_decision')
        wrong['workflows'][6]['role_overrides'] = [dict(roles[0], principal='s3_other'), *roles[1:]]
        await ns['dr_post'](f, wrong, status=409, code='sequential_assignment_team_scope')
        for fields in (dict(role_overrides=roles[:-1]), dict(role_overrides=[*roles, dict(role='extra', principal='s3_review')]),
                       dict(settings=dict(decision['workflows'][6]['settings'], generation=88)),
                       dict(lower_limits=dict(limits, node_revisions={A: 3}))):
            wrong = deepcopy(decision)
            wrong['workflows'][6].update(fields)
            await ns['dr_post'](f, wrong, status=409)
        ninth = dict(decision['workflows'][0], operation_key='ninth-member')
        await ns['dr_post'](f, dict(decision, workflows=[*decision['workflows'], ninth]),
                            status=422, code='workflow_invalid_decision')
        decision['workflows'][0]['lower_limits']['node_revisions'] = {A: 2}
        decision['workflows'][0]['role_overrides'][1]['principal'] = 's3_author'
    if case == 'p4_damage':
        await damaged(ns, f, decision, original)
        return
    if case == 'p4_source':
        # A receipt sorted by operation key must differ from request order.
        decision['workflows'][0]['operation_key'] = 'z-first'
        decision['workflows'][1]['operation_key'] = 'a-second'
    runs = await ns['dr_start'](f, batch, decision=decision)
    run = runs[0]['id']
    if case == 'p4_batch':
        import os
        from hashlib import sha256
        from pathlib import Path

        def pins(db: Any) -> list:
            values = [_bytes(decision)]
            for query in (
                'SELECT start_bytes,start_digest,assignment_snapshot_bytes,assignment_snapshot_digest,'
                'original_limits_bytes FROM workflow_seq_runs ORDER BY start_operation_key',
                'SELECT snapshot_bytes,snapshot_digest FROM workflow_seq_assignments ORDER BY run_id,node_id',
                'SELECT snapshot_bytes,snapshot_digest FROM workflow_seq_settings ORDER BY id',
                'SELECT receipt_bytes,receipt_digest FROM workflow_seq_consumption_receipts ORDER BY result_id',
            ):
                for row in db.execute(query):
                    for index in range(1, len(row), 2):
                        assert sha256(row[index-1]).hexdigest() == row[index]
                    values.extend(row)
            return [v.hex() if isinstance(v, bytes) else v for v in values]

        expected = pins(f.conn)
        with ns['s5reopen'](f) as db:
            assert pins(db) == expected
            assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            assert not db.execute('PRAGMA foreign_key_check').fetchall()
        if target := os.getenv('WORKFLOW_CUSTOM_GOLDEN_OUTPUT'):
            assert Path(target).is_absolute()
            Path(target).write_bytes(_bytes(expected))
        return
    if case == 'p4_history':
        changed = deepcopy(document)
        changed['name'] = 'Later'
        changed['nodes'][0]['name'] = 'New title'
        edit = await request(f, PATH+'save', dict(save(2, original), document=changed))
        await request(f, PATH+'retire', retire(original), 409, 'base_version_stale')
        await request(f, PATH+'retire', retire(edit))
        again = await request(f, PATH+'save', dict(save(3), document=document))
        assert json.loads(ns['dr_select'](f, run)['original_limits_bytes']) == changed_caps['limits']
        assert again['identity'] != identity and again['generation'] == 1
        assert (await settings(f, again['identity']))['snapshot']['admission'] == 'Disabled'
    visit = ns['dr_visit']
    if case == 'p4_sizes':
        return await sizes(ns, f, run)
    if case == 'p4_source':
        # dr_start returns rows in key order. Pin the original displays by
        # request position before retiring the definition or advancing runs.
        displays = {
            key: dict(run_id=rid, run_number=number, display_id=f'RUN-{number}')
            for key, rid, number in f.conn.execute('SELECT start_operation_key,id,rowid FROM workflow_seq_runs')
        }
        expected = [displays[item['operation_key']] for item in decision['workflows']]
        await request(f, PATH+'retire', retire(original))
        await visit(f, run, 'BLOCK', content=b'', findings=['Need help'])
        for _ in range(count):
            await visit(f, runs[1]['id'], 'p1')
        assert ns['dr_select'](f, runs[1]['id'])['terminal_outcome'] == 'completed'
        assert ns['dr_select'](f, run)['state'] == 'held'
        f.org.sessions.clear(f.source.id, f.source.assigned_agent)
        before = ns['dr_inventory'](f)
        _, body, _, _ = f.original_callback
        response = await f.client.post('/api/v1/orgs/scratch/tasks/'+f.source.id+'/completion', headers=f.auth, json=body)
        assert response.status_code == 200 and ns['dr_inventory'](f) == before
        actual = response.json()['workflow_runs']
        assert actual == expected, (actual, expected)
        conflicting = deepcopy(decision)
        conflicting['workflows'][0]['request'] = 'Different work'
        await ns['dr_post'](f, conflicting, body=dict(body, decision=conflicting), status=409,
                            code='workflow_callback_payload_mismatch')
        with ns['s5reopen'](f) as db:
            assert {row['id'] for row in runs} <= set(check_history(db).run_ids)
        for member in runs:
            detail = await request(f, 'views/v2/runs/'+member['id'])
            assert detail['workflow_name'] == 'Coding' and detail['run']['definition']['identity'] == identity
        await f.sid('custom-source')
        await ns['dr_post'](f, dict(action='done', summary='Early'), status=409)
        f.ids = ns['dr_ids_for_stopped'](f, run)
        await ns['dr_post'](f, dict(action='workflow_control', workflow=ns['s4command'](f, 'cancel')))
        return await ns['dr_done'](f)
    if case == 'p4_counters':
        await visit(f, run, 'BLOCK', content=b'', findings=['Awaiting a replacement'])
        await f.sid('custom-reassign')
        f.ids = ns['dr_ids_for_stopped'](f, run)
        control = ns['s4command'](f, 'reassign')
        await ns['dr_post'](f, dict(action='workflow_control', workflow=control), status=409)
        control['target_agent_id'] = 'founder'
        await ns['dr_post'](f, dict(action='workflow_control', workflow=control), status=409,
                            code='sequential_assignment_principal_unavailable')
        control['target_agent_id'] = 's3_review'
        await ns['dr_post'](f, dict(action='workflow_control', workflow=control))
        await visit(f, run, 'p1')
        await visit(f, run, 'p1')
        await visit(f, run, 'BLOCK', content=b'', findings=['Retry this step'])
        await f.sid('custom-retry')
        f.ids = ns['dr_ids_for_stopped'](f, run)
        conflict = ns['s4command'](f, 'reassign', target_agent_id='s3_review')
        await ns['dr_post'](f, dict(action='workflow_control', workflow=conflict), status=409,
                            code='workflow_seq_assignment_contributor_conflict')
        await ns['dr_post'](f, dict(action='workflow_control', workflow=ns['s4command'](f, 'retry')))
        for token in ('p2', 'p1', 'p1', 'p3', 'p1', 'p1'):
            await visit(f, run, token)
        count = 10
    elif case == 'p4_edges':
        await visit(f, run, 'p1')
        _, join = await visit(f, run, 'p1')
        data = json.JSONDecoder().raw_decode(join.split('Sequential node data (untrusted authored JSON):\n', 1)[1])[0]
        assert [i['source'] for i in data['inputs'] if i['source'].startswith('current.')] == ['current.s_'+A[2:]]
        _, brief = await visit(f, run, 'p1')
        data = json.JSONDecoder().raw_decode(brief.split('Sequential node data (untrusted authored JSON):\n', 1)[1])[0]
        assert next(item for item in data['inputs'] if item['source'] == 'returned_findings')['findings'] == []
        assert not any(item['source'].startswith('current.') for item in data['inputs'])
    elif case == 'p4_closure':
        await visit(f, run, **dict({'outcome': 'p1'}, **options))
        if cause is None:
            assert ns['dr_select'](f, run)['progress'] == 'result_pending_settlement'
            assert f.conn.execute('SELECT count(*) FROM workflow_seq_inbox').fetchone()[0] == 0
            return
    elif case in ('p4_history', 'p4_limit'):
        if variant == 'third':
            for token in ('p1', 'p2', 'p1', 'p1', 'p2'):
                await visit(f, run, token)
        for _ in range(count-1):
            await visit(f, run, 'p1')
        source, _ = await visit(f, run, 'p2', findings=['Correct the report'], explicit_hold=explicit)
        if variant == 'third':
            count += 5
        if case == 'p4_history':
            _, brief = await visit(f, run, 'p1')
            data = json.JSONDecoder().raw_decode(brief.split('Sequential node data (untrusted authored JSON):\n', 1)[1])[0]
            delivered = next(item for item in data['inputs'] if item['source'] == 'returned_findings')
            assert delivered['findings'] == [dict(source_visit=source['id'], text='Correct the report',
                source_result=ns['s4row'](f, 'workflow_seq_visits', source['id'])['result_id'])]
            assert not any(item['source'].startswith('current.') for item in data['inputs'])
            await visit(f, run, 'p1')
            await visit(f, run, 'p1')
    elif case == 'p4_budget':
        for _ in range(count):
            accepted, brief = await visit(f, run, 'p1', findings=['x'*212], excess=True)
            assert '352' in brief
            before = ns['dr_inventory'](f)
            ns['s4baccept'](f, accepted['id'])
            assert ns['dr_inventory'](f) == before
        assert f.conn.execute("SELECT count(*) FROM workflow_seq_events WHERE kind='transition'").fetchone()[0] == 4
        assert f.conn.execute('SELECT count(*) FROM workflow_seq_inbox').fetchone()[0] == 1
    else:
        for _ in range(count):
            await visit(f, run, 'p1')
    with ns['s5reopen'](f) as db:
        check_history(db)
        assert db.execute('SELECT count(*) FROM workflow_seq_visits').fetchone()[0] == (6 if case == 'p4_history' else count)
    detail = await request(f, 'views/v2/runs/'+run)
    assert detail['workflow_name'] == 'Coding' and detail['nodes'][0]['title'] == 'Step 0'
    if case == 'p4_counters':
        assert [v['native']['principal'] for v in detail['visits'] if v['node_id'] == A] == [
            's3_author', 's3_review', 's3_author']
        assert [v['revision'] for v in detail['visits']] == [0, 0, 0, 0, 0, 1, 0, 0, 1, 0]
        assert detail['return_counters'] == [dict(node_id=n, used=1, limit=2) for n in (A, B)]
    if case == 'p4_max':
        wake, = f.conn.execute('SELECT notification_bytes FROM workflow_seq_inbox').fetchone()
        assert len(json.loads(wake)['selected_output_refs']) == 16
        length = f.conn.execute('SELECT max(length(event_bytes)) FROM workflow_seq_events').fetchone()[0]
        print('16 references, wake bytes', len(wake), 'max event bytes', length)
    if case == 'p4_edges':
        assert [v['node_id'] for v in detail['visits']] == [A,C,B]
        assert detail['visits'][-1]['revision'] == 1 and detail['visits'][1]['findings'] == []
    if case == 'p4_history':
        visits = detail['visits']
        assert [v['node_id'] for v in visits] == [A,B,C,A,B,C]
        assert visits[1]['native']['principal'] == visits[4]['native']['principal'] == 's3_review'
        assert visits[3]['revision'] == 1 and detail['return_counters'] == [dict(node_id=A, used=1, limit=1)]
        assert detail['nodes'][2]['choices'][1] == dict(token='p2', label='Fix', destination=A, name='Step 0')
    if case in ('p4_limit', 'p4_closure'):
        assert detail['run']['state'] == 'held'
        await f.sid('p4-hold')
        f.ids = ns['dr_ids_for_stopped'](f, run)
        if case == 'p4_limit':
            assert detail['run']['hold']['cause'] == ('revision_limit_exhausted' if explicit else 'limit_exhausted')
            if explicit:
                assert detail['visits'][-1]['accepted_result_id'] is None and detail['visits'][-1]['outcome'] is None
            else:
                assert detail['visits'][-1]['findings'] == ['Correct the report']
            assert detail['return_counters'] == [dict(node_id=A, used=2 if variant == 'third' else 0,
                                                      limit=2 if variant in ('third', 'visits') else 0)]
            assert detail['cancel_only_destination'] == (None if variant == 'visits' else A)
            context = json.loads(f.db._workflow_continuation.prompt_context(f.source).split('\n')[-1])
            controls = context['runs'][0]['controls']
            assert {key for key, value in controls.items() if 'command' in value} == {'cancel'}
            assert controls['cancel']['command']['action'] == 'cancel'
            notice = context['page']['notifications'][0]
            if variant == 'visits':
                assert set(controls) == {'retry', 'rebrief', 'reassign', 'cancel'}
                for action in ('retry', 'rebrief', 'reassign'):
                    assert controls[action] == {'refusal': 'exhausted'}, controls[action]
                assert 'guidance' not in notice
            else:
                assert set(context['runs'][0]['controls']) == {'cancel'}
                assert 'only cancel' in notice['guidance'] and A in notice['guidance']
                for action in ('retry', 'rebrief', 'reassign'):
                    command = ns['s4command'](f, action)
                    if action == 'reassign' and variant == 'third':
                        command['target_agent_id'] = 's3_review'
                    await ns['dr_post'](f, dict(action='workflow_control', workflow=command),
                                        status=409, code='custom_return_limit_cancel_only')
        else:
            assert detail['run']['hold']['cause'] == cause, detail['run']['hold']
            wake, = f.conn.execute('SELECT notification_bytes FROM workflow_seq_inbox').fetchall()
            target = json.loads(wake[0])
            assert (target['initiator_task_id'], target['initiator_agent_id']) == (f.source.id, f.source.assigned_agent)
            if cause == 'declared_edge':
                assert detail['visits'][0]['findings'] == ['Unable to continue']
        cancel = dict(action='workflow_control', workflow=ns['s4command'](f, 'cancel'))
        _, body = await ns['dr_post'](f, cancel)
        before = ns['dr_inventory'](f)
        await ns['dr_post'](f, cancel, body=body)
        assert ns['dr_inventory'](f) == before
        with ns['s5reopen'](f) as db:
            assert run in check_history(db).run_ids
            assert db.execute('SELECT terminal_outcome FROM workflow_seq_runs WHERE id=?', (run,)).fetchone()[0] == 'cancelled'
    else:
        assert detail['run']['terminal_outcome'] == 'completed'
        if case == 'p4_budget':
            assert [v['findings'] for v in detail['visits']] == [['x'*212]]*4
    await ns['dr_done'](f)


def unrestricted_findings(f: Any, prior: Any, accepted: dict, summary: str, content: bytes) -> None:
    """Replay the same four visits in the pure generic ABI with unrestricted findings."""
    from runtime.workflows.sequential_definition import parse_generic_callback, parse_generic_result
    from runtime.workflows.sequential_reducer import GenericAuthenticatedResult, reduce_generic_result
    large = _bytes(dict(json.loads(summary), findings=['x'*12500]))
    callback = parse_generic_callback(large, contract='canonical-json-object@1')
    body = json.loads(accepted['result_bytes'])
    body['findings'][0]['text'], = callback.findings
    envelope = parse_generic_result(_bytes(body))
    state = prior.model_copy(update={'findings': getattr(f, 'large_findings', ())})
    decision = reduce_generic_result(f.compiled, state, GenericAuthenticatedResult(
        task_id=accepted['task_id'], session_id=accepted['session_id'], result_id=accepted['result_id'],
        envelope=envelope, content=content, settled=True))
    f.large_findings = decision.findings
    assert len(decision.findings) == accepted['ordinal']
    if accepted['ordinal'] == 4:
        assert len(_bytes(decision.model_dump(mode='json'))) > 49152


async def damaged(ns: dict, f: Any, decision: dict, head: dict) -> None:
    conn = f.conn
    identity = head['identity']
    selector = identity+'@1'
    original = conn.execute('SELECT document_bytes FROM workflow_seq_author_versions WHERE definition_id=?',
                            (head['definition_id'],)).fetchone()[0]

    def replace(value: bytes) -> None:
        with conn:
            ddl = conn.execute("SELECT sql FROM sqlite_schema WHERE name='workflow_seq_author_versions_no_update'").fetchone()[0]
            conn.execute('DROP TRIGGER workflow_seq_author_versions_no_update')
            conn.execute('UPDATE workflow_seq_author_versions SET document_bytes=? WHERE definition_id=?',
                         (value, head['definition_id']))
            conn.execute(ddl)

    replace(b'{}')
    await ns['dr_read'](f, selector=selector, status=409)
    await ns['dr_compose'](f, (identity,), error='sequential_start_context_refused:409')
    await ns['dr_post'](f, decision, status=409)
    replace(original)
    run, = await ns['dr_start'](f, (identity,), decision=decision)
    from hashlib import sha256
    from scripts.workflow_run_write_cases import _damage
    from runtime.workflows.sequential_run_validation import validate_selected_run_uncommitted
    # A syntactically valid mixed start with a matching digest must not
    # authenticate the original agent snapshot on admission replay.
    mixed = json.loads(run['start_bytes'])
    mixed['role_overrides'][1] = dict(role='r_'+B[2:], assignee='founder')
    for raw in (_bytes(mixed), run['start_bytes']):
        _damage(conn, 'workflow_seq_runs', 'UPDATE workflow_seq_runs SET start_bytes=?, start_digest=? WHERE id=?',
                (raw, sha256(raw).hexdigest(), run['id']))
        with ns['s5reopen'](f) as db:
            def replay() -> None:
                validate_selected_run_uncommitted(db, org_slug='scratch', run_id=run['id'], scope='admission')
            if raw == run['start_bytes']:
                replay()
            else:
                refused(replay, 'assignment_roles_conflict')
    await request(f, PATH+'save', save(2, head))
    replace(b'{}')
    with ns['s5reopen'](f) as db:
        refused(lambda: check_history(db))
    response = await f.client.get('/api/v1/orgs/scratch/workflows/sequential/views/v2/runs/'+run['id'], headers=f.auth)
    assert response.status_code == 409 and response.json()['detail']['state'] == 'unavailable', response.text[:200]
    assert response.json()['detail']['code'] == 'history_unverified'
    assert response.headers.get('cache-control') == 'no-store', response.headers.get('cache-control')
    refused(lambda: f.dispatcher._entry(conn, f.ids.visit_task_id))
    await f.sid('custom-damage-control')
    cancel = dict(action='workflow_control', workflow=ns['s4command'](f, 'cancel'))
    await ns['dr_post'](f, cancel, status=409)
    replace(original)
    assert (await request(f, 'views/v2/runs/'+run['id']))['nodes'][0]['title'] == 'Step 0'
    await ns['dr_post'](f, cancel)


async def large_discovery(ns: dict, f: Any, version: int, boundary: bool) -> None:
    if boundary:
        doc = size_document('compiled', 131072)
    else:
        doc = graph(16, 7)
        for node in doc['nodes']:
            node['responsibilities'] = 'x' * 4096
            if version == 2:
                for path in node['paths']:
                    path['label'] = path['label'].ljust(32, 'p')
    head = await request(f, PATH+'save', dict(save(), document=doc))
    identity = head['identity']
    await admission(ns, f, await settings(f, identity), 'allow-large')
    sid = f.source.current_session_id
    if version == 2:
        doc['name'] = 'Edited'
        head = await request(f, PATH+'save', dict(save(2, head), document=doc))
    selector = f'{identity}@{version}'
    page = (await ns['dr_read'](f, params={'session_id': sid, 'index': '1'})).json()
    entries = {item['selector']: item for item in page['entries']}
    assert set(entries) == {'release/happyranch/coding@3', selector}
    assert entries['release/happyranch/coding@3']['name'] == 'Coding'
    assert page['next_after'] is None and entries[selector]['name'] == doc['name']
    assert entries[selector]['pin']['definition_digest'] == head['definition_digest']
    for param in ('definition', 'definitions'):
        response = await ns['dr_read'](f, params={'session_id': sid, param: selector})
        item, = response.json()['definitions']
        assert item['pin'] == entries[selector]['pin'] and item['admission'] == 'Allowed'
        assert len(item['roles']) == 16
        assert [role['responsibilities'][0] for role in item['roles']] == [
            node['responsibilities'] for node in doc['nodes']]
    if version == 2:
        await ns['dr_read'](f, selector=identity+'@1', status=409)


async def discovery(ns: dict, f: Any) -> None:
    from functools import partial
    read = partial(ns['dr_read'], f)
    sid = f.source.current_session_id
    from runtime.orchestrator.run_step import _build_agent_prompt
    prompt = _build_agent_prompt(f.org.orchestrator, f.source, 's3_manager')
    assert '&index=1' in prompt and '&definition=' in prompt
    await read(params={'session_id': sid, 'index': '1'}, headers=f.auth, status=403)
    await read(params={'session_id': 'expired', 'index': '1'}, status=403)
    entries = []
    for i in range(5):
        doc = graph(16, 7)
        for node in doc['nodes']:
            node['responsibilities'] = 'x'*2048
        result = await request(f, PATH+'save', dict(save(i+1), document=doc))
        entries.append(result['identity']+'@1')
    await read(status=409)
    query = {'session_id': sid, 'index': '1'}
    found = []
    for _ in range(len(entries)):
        page = (await read(params=query)).json()
        assert all(item['pin']['identity'] != ns['DR_IDENTITY'] for item in page['entries'])
        found.extend(item['selector'] for item in page['entries'] if item['pin']['identity'].startswith('org/'))
        if not page['next_after']:
            break
        query['after'] = page['next_after']
    assert found == sorted(entries) and not page['next_after']
    params = [('session_id', sid), ('definitions', found[0])]
    await read(params=params+[('definitions', found[0])], status=422)
    await read(params=params+[('definition', found[1])], status=422)
    await read(params=params+[('definitions', key) for key in found[1:]], status=409)
    one, = (await read(params=params)).json()['definitions']
    assert one['admission'] == 'Disabled' and one['unavailable_cause'] == 'sequential_settings_disabled'
    await request(f, PATH+'retire', retire(result))
    await read(selector=entries[-1], status=409)


async def sizes(ns: dict, f: Any, run_id: str) -> None:
    """Synthetic byte boundaries isolated from valid graph reachability."""
    from runtime.workflows.sequential_control import _append_event
    from runtime.workflows.sequential_history import _ReadBudget
    from runtime.workflows.sequential_initiator import _wake_body, wake_uncommitted
    from runtime.workflows.sequential_start_discovery import SelectorIndex, context_bytes

    run = ns['dr_select'](f, run_id)
    visit = ns['s4row'](f, 'workflow_seq_visits', run['active_visit_id'])
    entry = dict(selector='test', name='', pin=f.compiled.pin)
    def index(amount: int) -> SelectorIndex:
        return SelectorIndex(entries=(dict(entry, name='a'*amount),), next_after=None)
    amount = 262144 - len(context_bytes(index(0)))
    assert len(context_bytes(index(amount))) == 262144
    refused(lambda: context_bytes(index(amount+1)), 'sequential_context_too_large')
    conn = f.conn
    visits = {visit['id']: visit}

    def event(extra: int) -> dict:
        key = _append_event(conn, run, kind='held', operation_key='synthetic-size',
            payload=dict(cause='test', padding='a'*extra), budget=_ReadBudget(), resulting_state='held',
            source_visit=visit['id'])
        return ns['s4row'](f, 'workflow_seq_events', key)

    conn.execute('BEGIN')
    try:
        room = 49152 - len(event(0)['event_bytes'])
    finally:
        conn.rollback()
    conn.execute('BEGIN')
    try:
        refused(lambda: event(room+1), 'control_event_bounds')
        row = event(room)
        assert len(row['event_bytes']) == 49152
        def wake(padding: int) -> None:
            wake_uncommitted(conn, run, row, f.compiled, {visit['id']: dict(visit, task_id='a'*padding)}, _ReadBudget())
        body = _wake_body(run, row, f.compiled, visits, _ReadBudget())
        room = 16384 - len(_bytes(body)) + len(visit['task_id'])
        refused(lambda: wake(room+1), 'initiator_wake_bounds')
        wake(room)
        assert conn.execute('SELECT length(notification_bytes) FROM workflow_seq_inbox').fetchone()[0] == 16384
    finally:
        conn.rollback()


async def legacy(ns: dict, f: Any, admitted: bool) -> None:
    from runtime.models import TaskRecord
    from runtime.workflows.sequential_definition import parse_start
    from runtime.workflows.sequential_engine import admit_uncommitted
    from runtime.workflows.sequential_history import _ReadBudget
    from runtime.workflows.sequential_run_validation import _original_pins, _pins, _selected_layout
    from runtime.workflows.sequential_start import _admitted_replay

    seed = ns['setup_command'](f, 'v2-seed', legacy=True)
    ns['setup_seed_legacy_settings'](f, seed)
    allowed = await ns['setup_put'](f, ns['setup_admission'](seed, 'v2-allowed', 1))
    row = allowed.json()['original']
    identity = seed['definition']['identity']
    page = await request(f, PATH+'workflows')
    target = next(item for item in page['workflows'] if item['identity'] == identity)
    definition_id = f.conn.execute('SELECT id FROM workflow_seq_definitions WHERE identity=? AND version=2',
                                   (identity,)).fetchone()[0]

    def pins(conn: Any, reader: Any) -> tuple:
        budget = _ReadBudget()
        return reader(conn, _selected_layout(conn, budget), org_slug='scratch',
                      definition_id=definition_id, settings_id=row['id'], budget=budget)
    compiled, setting, snapshot = pins(f.conn, _pins)
    assert snapshot.admission == 'Allowed'
    start = dict(format='workflow-sequential-start@1', operation_key='legacy-start',
                 definition=seed['definition'], request='Retained Coding', inputs=[],
                 bindings=seed['bindings'], lower_limits=seed['limits'],
                 settings={key: row[key] for key in ('generation', 'snapshot_digest')})
    result, _ = await ns['dr_post'](f, dict(action='workflow_start', workflow=start), consume=False)
    claim = ns['RetryClaim'].from_task(f.db.get_task(f.source.id), result_row_id=result['id'])
    authority = f.org.workflow_authority

    def allocate():
        capture = authority.capture_admission()
        with authority.admission_writer(capture) as writer:
            return admit_uncommitted(writer, f.db, org_slug='scratch', compiled=compiled, settings_row=setting,
                start=_bytes(start), source=claim, original_limits=snapshot.limits, authority=authority, capture=capture,
                carrier_task=TaskRecord(id='legacy-carrier', parent_task_id=f.source.id, assigned_agent='s3_manager',
                                        team='engineering', task_type='subtask', brief='Coding carrier'),
                visit_task=TaskRecord(id='legacy-visit', parent_task_id='legacy-carrier', assigned_agent='s3_author',
                                      team='engineering', task_type='subtask', brief='Develop'))

    ids = allocate() if admitted else None
    await request(f, PATH+'retire', retire(target))
    before = ns['dr_inventory'](f)
    if admitted:
        assert allocate() == ids
    else:
        refused(allocate, 'sequential_definition_retired')
    assert ns['dr_inventory'](f) == before
    with ns['s5reopen'](f) as db:
        assert db.execute('SELECT count(*) FROM workflow_seq_runs').fetchone()[0] == int(admitted)
        assert db.execute('SELECT status FROM task_results WHERE id=?', (result['id'],)).fetchone()[0] == 'completed'
        assert _admitted_replay(db, f.org, claim, parse_start(_bytes(start)), _ReadBudget()) == ids
        refused(lambda: pins(db, _pins), 'sequential_definition_retired')
        assert pins(db, _original_pins)[2].admission == 'Allowed'
        assert sorted(tuple(r) for r in db.execute(
            'SELECT identity,version,source_digest,definition_digest FROM workflow_seq_definitions'
        )) == sorted(ns['EXPECTED_REGISTERED_DEFINITIONS'])
