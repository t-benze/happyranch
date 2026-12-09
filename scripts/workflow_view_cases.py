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
    if case == 'views_cursor':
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
            for index in range(33):
                _batch(ns, f, 'page-%03d' % index)
                _finish(ns, f)
                if index == 31:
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
            first = get(f, PATH)
            import os
            from pathlib import Path
            if output := os.environ.get('WORKFLOW_VIEW_BROWSER_FIXTURE'):
                Path(output).write_text(json.dumps(dict(first=first,
                    last=get(f, params={'cursor': first['next_cursor']}),
                    task=f.source.model_dump(mode='json'))))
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
            # Damage on the lookahead is deferred until the page that shows it.
            _damage(f.conn, 'workflow_seq_events',
                'UPDATE workflow_seq_events SET event_digest=? WHERE run_id=?', ('0'*64, expected[-1]))
            get(f)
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
