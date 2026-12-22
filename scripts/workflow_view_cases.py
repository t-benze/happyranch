"""Paged projection contracts in the existing private schema/ASGI venue."""
from __future__ import annotations

import asyncio
import base64
import json
import sqlite3
from contextlib import nullcontext
from unittest.mock import patch

from scripts.workflow_run_baseline import _batch, _finish, _measure
from scripts.workflow_run_write_cases import _damage
from scripts.workflow_setup_scope_cases import _flat


PATH = '/workflows/sequential/views/v2/runs'


def _token(kind='runs', org='scratch', task=None, after='seq-run-0', **changes):
    value = dict(v=1, kind=kind, org=org, after=after)
    if task is not None:
        value['task'] = task
    value.update(changes)
    return base64.urlsafe_b64encode(json.dumps(value, sort_keys=True,
        separators=(',', ':')).encode()).decode().rstrip('=')


def view_cases(ns, case):
    connect = sqlite3.connect
    def uncached(*args, **kwargs):
        return connect(*args, **dict(kwargs, cached_statements=0))
    with patch.object(sqlite3, 'connect', side_effect=uncached):
        _cases(ns, case)


def _cases(ns, case):
    read = ns['s7read']
    def get(f, path=PATH, **kwargs):
        return asyncio.run(read(f, path, **kwargs))
    if case == 'views_task':
        with ns['s5fixture']() as f:
            a, b = f.batch_ids
            def root(task):
                return '/tasks/' + task + '/sequential-workflows/'
            source = root(f.source.id)
            carrier = root(a.carrier_task_id)
            history = 'runs/' + a.run_id
            for prefix, role in ((source, 'source'), (carrier, 'carrier'), (root(a.visit_task_id), 'visit')):
                page = get(f, prefix+'summaries')
                expected = sorted([a.run_id, b.run_id] if role == 'source' else [a.run_id])
                assert [e['presentation']['run_id'] for e in page['entries']] == expected
                assert page['next_cursor'] is None and page['storage'] == 'readable'
                entry = page['entries'][expected.index(a.run_id)]
                opened = get(f, prefix+history)
                assert opened['binding'] == entry['binding']
                assert opened['binding']['direct']['relationship'] == role
                assert opened['history'] == get(f, PATH+'/'+a.run_id)
                assert entry['presentation']['owner'] == f.source.assigned_agent
                assert entry['presentation']['current']['ordinal'] == opened['history']['visits'][0]['ordinal']
            missing = get(f, carrier+'runs/absent', expected=404)
            assert missing == {'detail': {'code': 'sequential_run_not_found'}}
            assert get(f, carrier+'runs/'+b.run_id, expected=404) == missing
            for suffix in ('summaries', history):
                get(f, source+suffix, expected=401, headers={})
                get(f, source+suffix, expected=422, params={'extra': '1'})
                get(f, source+suffix, expected=422, content=b'x')
                get(f, root('missing')+suffix, expected=404)
            get(f, source+'summaries', expected=422, params=[('cursor', 'x'), ('cursor', 'y')])
            keys = sorted((a.run_id, b.run_id))
            cursor = _token('task', task=f.source.id, after=keys[0])
            following = get(f, source+'summaries', params={'cursor': cursor})
            assert [e['binding']['run_id'] for e in following['entries']] == keys[1:]
            assert following['next_cursor'] is None
            get(f, carrier+'summaries', params={'cursor': cursor}, expected=422)
            before = get(f, carrier+history)
            digest, = f.conn.execute('SELECT event_digest FROM workflow_seq_events WHERE id=?',
                                     (a.event_id,)).fetchone()
            damage = 'UPDATE workflow_seq_events SET event_digest=? WHERE id=?'
            _damage(f.conn, 'workflow_seq_events', damage, ('0'*64, a.event_id))
            for suffix in ('summaries', history):
                assert get(f, carrier+suffix, expected=409)['detail']['code'] == 'history_unverified'
            sibling = root(b.carrier_task_id)
            for suffix in ('summaries', 'runs/'+b.run_id):
                if ns['pr2_classic']:
                    assert get(f, sibling+suffix, expected=409)['detail']['code'] == 'history_unverified'
                else:
                    get(f, sibling+suffix)
            _damage(f.conn, 'workflow_seq_events', damage, (digest, a.event_id))
            assert get(f, carrier+history) == before
            ns['s5release'](f)
            released = get(f, carrier+history)
            assert released['binding']['revision'] != before['binding']['revision']
            assert released['history']['run']['visits'] == before['history']['run']['visits']
            ns['s5hold'](f, 0)
            ns['s5finish'](f, 1)
            entries = get(f, source+'summaries')['entries']
            states = {entry['binding']['run_id']: entry['presentation'] for entry in entries}
            assert states[a.run_id]['state'] == 'held' and states[a.run_id]['stopped']['agent'] == 's3_author'
            assert states[b.run_id]['terminal_outcome'] == 'completed'
        with ns['s4fixture']() as f:
            legacy = ns['s7legacy'](f)
            prefix = root('s7-source')
            entry, = get(f, prefix+'summaries')['entries']
            opened = get(f, prefix+'runs/'+legacy.run_id)
            assert opened['binding'] == entry['binding'] and opened['binding']['abi'] == '@1'
            assert opened['history'] == get(f, PATH+'/'+legacy.run_id)
            assert entry['presentation']['scope'] == 'Retained request'
            assert entry['presentation']['owner'] == 's3_manager'
        print('PASS PR3 views_task direct task bindings, sibling refusal, history and errors', flush=True)
    elif case == 'views_cursor':
        with ns['s5fixture']() as f:
            task_path = '/tasks/'+f.source.id+'/sequential-workflows'
            for path, kind, task in ((PATH, 'runs', None), (task_path, 'task', f.source.id)):
                good = dict(kind=kind, task=task, after=f.ids.run_id)
                token = _token(**good)
                first = get(f, path, params={'cursor': token})
                assert first == get(f, path, params={'cursor': token}), 'duplicate cursor changed fresh stable page'
                for bad in ('', '!', token+'=', token+'A', _token(**dict(good, org='other')),
                        _token(**dict(good, kind='run')), _token(**good, v=2), _token(**good, extra=1),
                        _token(**dict(good, task='other'))):
                    body = get(f, path, expected=422, params={'cursor': bad})
                    assert body['detail']['code'] == 'sequential_cursor_invalid'
                get(f, path, expected=422, params=[('cursor', token), ('cursor', token)])
                # Duplicate JSON keys are refused even when the final value matches.
                raw = base64.urlsafe_b64decode(token+'='*(-len(token)%4))
                duplicate = base64.urlsafe_b64encode(b'{"v":1,'+raw[1:]).decode().rstrip('=')
                get(f, path, expected=422, params={'cursor': duplicate})
                get(f, path, expected=401, headers={}, params={'cursor': token})
            # A task cursor is not usable by another task or by the org list.
            foreign = _token('task', task=f.source.id, after=f.ids.run_id)
            get(f, '/tasks/'+f.ids.carrier_task_id+'/sequential-workflows', expected=422, params={'cursor': foreign})
            get(f, PATH, expected=422, params={'cursor': foreign})
        print('PASS PR3 views_cursor canonical/duplicate/foreign/version/kind/task/org/no authority', flush=True)
    elif case == 'views_boundary':
        with ns['s5fixture'](admitted=False) as f:
            root = '/tasks/'+f.source.id+'/sequential-workflows/'
            summaries = root+'summaries'
            for index in range(33):
                _batch(ns, f, 'page-%03d' % index)
                _finish(ns, f)
                if index == 31:
                    page = get(f, summaries)
                    assert len(page['entries']) == 32 and page['next_cursor'] is None, 'task summary width'
                    from runtime.workflows.sequential_views import read_projection_v2
                    measured = _measure('page_width', 32, 'org-page32',
                        lambda: asyncio.run(read_projection_v2(f.org, kind='runs')))
                    assert measured['status'] == 'returned', measured
                    for path in (PATH, '/tasks/'+f.source.id+'/sequential-workflows'):
                        body = get(f, path)
                        assert 'next_cursor' in body, 'D34 nullable cursor missing'
                        assert len(body['runs']) == 32 and body['next_cursor'] is None, '32 boundary'
            expected = sorted(row[0] for row in f.conn.execute('SELECT id FROM workflow_seq_runs'))
            for path in (PATH, '/tasks/'+f.source.id+'/sequential-workflows'):
                first = get(f, path)
                assert [r['id'] for r in first['runs']] == expected[:32] and first['next_cursor'], '33 lookahead'
                next_page = get(f, path, params={'cursor': first['next_cursor']})
                assert [r['id'] for r in next_page['runs']] == expected[32:] and next_page['next_cursor'] is None
                assert next_page == get(f, path, params={'cursor': first['next_cursor']}), 'cursor replay'
            page = get(f, summaries)
            assert [e['binding']['run_id'] for e in page['entries']] == expected[:32], 'task first page'
            cursor = page['next_cursor']
            assert cursor == _token('task', task=f.source.id, after=expected[31])
            last = get(f, summaries, params={'cursor': cursor})
            assert last == get(f, summaries, params={'cursor': cursor}) and last['next_cursor'] is None
            assert [e['binding']['run_id'] for e in last['entries']] == expected[32:], 'task last page'
            histories = []
            for entry in (page['entries'][0], last['entries'][0]):
                selected = entry['binding']['run_id']
                opened = get(f, root+'runs/'+selected)
                assert opened['binding'] == entry['binding'] and opened['history'] == get(f, PATH+'/'+selected)
                histories.append(opened)
            first = get(f, PATH)
            import os
            from pathlib import Path
            if output := os.environ.get('WORKFLOW_VIEW_BROWSER_FIXTURE'):
                Path(output).write_text(json.dumps(dict(first=first,
                    last=get(f, params={'cursor': first['next_cursor']}),
                    summaries=[page, last], histories=histories, task=f.source.model_dump(mode='json'))))
            # Page snapshots are live: a later insert below the cursor appears
            # on refresh, and is never smuggled into the continuation.
            from runtime.workflows.sequential_engine import _identity
            tag = next('refresh-%03d' % i for i in range(1000) if _identity('run', 'scratch',
                f.source.assigned_agent, f.source.id, 'baseline-start-refresh-%03d-0' % i) < expected[31])
            added = _batch(ns, f, tag)
            assert added.run_id < expected[31]
            refreshed = get(f)
            assert added.run_id in [r['id'] for r in refreshed['runs']], 'live insert missing on refresh'
            assert added.run_id not in [r['id'] for r in get(f, params={'cursor': first['next_cursor']})['runs']]
            assert added.run_id in [e['binding']['run_id'] for e in get(f, summaries)['entries']]
            assert added.run_id not in [e['binding']['run_id'] for e in
                                        get(f, summaries, params={'cursor': cursor})['entries']]
            # Damage on the lookahead is deferred until the page that shows it.
            _damage(f.conn, 'workflow_seq_events',
                'UPDATE workflow_seq_events SET event_digest=? WHERE run_id=?', ('0'*64, expected[-1]))
            get(f)
            get(f, summaries)
            assert get(f, summaries, expected=409, params={'cursor': cursor})['detail']['code'] == 'history_unverified'
            refused = get(f, expected=409, params={'cursor': first['next_cursor']})
            assert refused['detail']['code'] == 'history_unverified'
            get(f, PATH+'/'+expected[-1], expected=409)
            get(f, PATH+'/'+expected[0])
        print('PASS PR3 views_boundary 32/33 replay/live refresh/act-local selected damage', flush=True)
    elif case == 'views_cost':
        from runtime.workflows.sequential_engine import _identity
        for dimension, sizes in (('finished', (0, 4, 12)), ('unfinished', (0, 1, 2))):
            rows = []
            for size in sizes:
                with ns['s5fixture'](admitted=False) as f:
                    _batch(ns, f, 'fixed-target')
                    target, source = f.ids, f.source
                    after = target.run_id[:-1]
                    tags = iter('growth-%04d' % i for i in range(10000) if _identity('run', 'scratch',
                        source.assigned_agent, source.id, 'baseline-start-growth-%04d-0' % i) < after)
                    for _ in range(size):
                        _batch(ns, f, next(tags))
                        if dimension == 'finished':
                            _finish(ns, f)
                    f.ids, f.source = target, source
                    for label, path, cursor in (('org-page', PATH, _token(after=after)),
                            ('task-page', '/tasks/'+source.id+'/sequential-workflows',
                                _token('task', task=source.id, after=after)),
                            ('detail', PATH+'/'+target.run_id, None)):
                        def call():
                            body = get(f, path, **({} if cursor is None else dict(params={'cursor': cursor})))
                            assert ([r['id'] for r in body['runs']] if cursor else [body['run']['id']]) == [target.run_id], (label, target.run_id, body)
                        rows.append(_measure(dimension, size, label, call))
            _flat(rows)
        print('PASS PR3 views_cost nonempty pages/detail measured SQL/bytes/work/rows flat', flush=True)
    elif case == 'views_compatibility':
        from scripts.workflow_pending_layout_cases import _classic_fixture
        for mode in ('classic', 'engine1', 'retained'):
            creation = patch.dict(ns, {'initialize_fresh_org_database': _classic_fixture}) if mode == 'classic' else nullcontext()
            with creation, ns['s4fixture']() as f:
                if mode == 'engine1':
                    ns['s7legacy'](f)
                elif mode == 'retained':
                    f.conn.execute('INSERT INTO workflow_coding_mappings VALUES (?,?,?,?,?,?,?,?,?,?)',
                        ('retained-mapping', 'scratch', 'release/happyranch/coding', 1, 'founder',
                         'retained-op', 'a'*64, b'{}', 'b'*64, '2026-12-03T00:00:00+00:00'))
                    f.conn.commit()
                if mode == 'retained':
                    for path in (PATH, PATH+'/'+f.ids.run_id):
                        body = get(f, path, expected=409)
                        assert body['detail']['code'] == 'history_unverified'
                    print('PASS PR3 views_compatibility retained original malformed-row refusal', flush=True)
                    continue
                for path in (PATH, '/tasks/'+f.source.id+'/sequential-workflows'):
                    body = get(f, path)
                    assert 'next_cursor' in body, 'D34 nullable cursor missing'
                    assert body['next_cursor'] is None
                    kind = 'task' if path != PATH else 'runs'
                    ids = [r['run']['id'] if r['abi']=='@1' else r['id'] for r in body['runs']]
                    if ids:
                        page = get(f, path, params={'cursor': _token(kind, task=f.source.id if kind=='task' else None, after=ids[0])})
                        assert page['runs'] == body['runs'][1:], 'compatibility content/order drift'
                get(f, PATH+'/'+f.ids.run_id)
            print('PASS PR3 views_compatibility', mode, flush=True)
