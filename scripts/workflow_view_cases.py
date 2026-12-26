"""Paged projection contracts in the existing private schema/ASGI venue."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import sqlite3
import time
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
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


def _charged(f, get, path: str, *, expire: bool = False, **kwargs) -> dict:
    """Observe the real final reservation and both validators without changing any meter."""
    from runtime.workflows import sequential_task_history as classic, sequential_task_page as page_reader
    from runtime.workflows import sequential_views as views
    from runtime.workflows.sequential_task_page import TaskPage

    project, result = views._projection_authority, TaskPage.result
    validate = f.org.workflow_authority._validate_admission_uncommitted
    checks, charges, projected = [], [], []
    stats, replays = {}, []
    replay = classic._replay
    revision, revision_runs = page_reader._revision, []

    def counted(org, task, run, data, budget):
        revision_runs.extend(row['id'] for row in data['workflow_seq_runs'])
        return revision(org, task, run, data, budget)

    def traced(conn, metadata, data, **options):
        compiled = replay(conn, metadata, data, **options)
        replays.append((options.get('run_batch') is not None, [r['id'] for r in data['workflow_seq_runs']]))
        return compiled

    def observed(conn, capture):
        assert conn.in_transaction
        if expire and checks:
            time.sleep(max(0, checks[0].deadline - time.monotonic()) + .01)
        validate(conn, capture)
        checks.append(current[0])

    current = []
    def authority(conn, owner, capture, budget):
        current[:] = [budget]
        before = budget.consumed
        try:
            project(conn, owner, capture, budget)
        finally:
            charges.append((before, budget.consumed - before))

    def produced(page, history):
        value = result(page, history)
        projected.append((page.budget.consumed, value.model_dump(mode='json')))
        return value

    with patch.object(classic, '_replay', traced), patch.object(page_reader, '_replay', traced), \
            patch.object(page_reader, '_revision', counted), \
            patch.object(views, '_projection_authority', authority), patch.object(TaskPage, 'result', produced), \
            patch.object(f.org.workflow_authority, '_validate_admission_uncommitted', observed):
        body = get(f, path, expected=409 if expire else 200, task_observation=stats, **kwargs)
    assert len(checks) == len(charges) == 2 and checks[0] is checks[1]
    before, response = projected[0]
    size = len(json.dumps(response, ensure_ascii=False, separators=(',', ':')).encode())
    assert charges[1][0] - before == 96 * size + 4096, 'missing serialized charge before close'
    assert charges[0][1] == charges[1][1] > 0 and not f.conn.in_transaction
    if expire:
        assert body == {'detail': dict(format='workflow-sequential-unavailable@2', state='unavailable',
                                      org_slug='scratch', code='read_budget_exhausted')}
    else:
        assert body == response and stats['wire'] == size
    entries = response.get('entries')
    displayed = ([response['binding']['run_id']] if entries is None else
                 [entry['binding']['run_id'] for entry in entries])
    if displayed:
        assert replays
        if entries is not None:
            assert revision_runs == displayed, ('repeated revision scan', len(revision_runs), len(displayed))
        if replays[0][0]:
            assert replays == [(True, [key]) for key in displayed], 'lookahead replay or widened pending proof'
        else:
            assert len(replays) == 1 and set(displayed) <= set(replays[0][1])
    if len(displayed) in (2, 32):
        print('TASK_KEY_PLANS', stats['plans'], flush=True)
    budget = checks[0]
    print('TASK_PAGE', 'expired' if expire else 'returned', len(response.get('entries', [])),
          'bytes', size, 'closing', charges[1][1], 'consumed', budget.consumed,
          'work', budget.traversed, 'sql', budget.sql_steps, 'replays', len(replays), flush=True)
    return body


def _classic_writer_boundary(ns, f, count: int) -> None:
    """The native result commits before the writer. Only workflow allocation rolls back."""
    from runtime.workflows import sequential_start as start
    from runtime.workflows._read_exhaustion import ReadExhaustion
    from runtime.workflows.coding_authority_history import CodingAuthorityHistoryError, _Budget

    def inventory():
        return tuple(line for line in f.conn.iterdump() if line.startswith((
            'INSERT INTO "workflow_seq_', 'INSERT INTO "workflow_task_ownership"',
            'INSERT INTO "tasks"', 'INSERT INTO "task_results"')))

    admit = start.admit_batch_uncommitted
    validate = start.validate_selected_run_uncommitted
    saved, allocated = [], []

    def before(conn, db, **kwargs):
        assert conn.in_transaction
        saved.append(inventory())
        assert any(row.startswith('INSERT INTO "workflow_seq_runs"') for row in saved[0])
        return admit(conn, db, **kwargs)

    def after(conn, **kwargs):
        assert kwargs['scope'] == 'admission' and conn.in_transaction
        allocated.append(conn.execute('SELECT source_result_id FROM workflow_seq_runs WHERE id=?',
                                      (kwargs['run_id'],)).fetchone()[0])
        return validate(conn, **kwargs)

    tag = 'task-page-%03d' % count
    with (patch.object(start, 'admit_batch_uncommitted', before),
          patch.object(start, 'validate_selected_run_uncommitted', after)):
        try:
            _batch(ns, f, tag)
        except CodingAuthorityHistoryError as exc:
            cause = exc.__cause__
            assert isinstance(cause, ReadExhaustion) and type(cause.allowance) is _Budget
            assert str(exc) == cause.code == 'coding_authority_history_invalid'
            assert (cause.dimension, cause.requested, cause.remaining) == ('work', 1, 0)
            assert cause.allowance.traversal_limit == 32768 and cause.allowance.traversed == 32769
        else:
            raise AssertionError('classic writer boundary moved, recheck reachable widths')
    assert not f.conn.in_transaction and saved == [inventory()], 'partial workflow allocation'
    decision, = f.conn.execute('SELECT id,decision_json FROM task_results WHERE task_id=? AND session_id=?',
                               (f.source.id, 'baseline-source-session-' + tag))
    assert allocated == [decision[0]] and decision[1] == f.decision.decode()
    print('PASS classic admission', count, 'work 32769/32768, allocation rolled back, native result saved', flush=True)


def _classic_continuation(f, get, root, page, opened):
    keys = [row['binding']['run_id'] for row in page['entries']]
    assert len(keys) >= 2 and page['next_cursor'] is None
    # This is a valid constructed cursor after a real key, never an emitted cursor.
    params = dict(cursor=_token('task', task=f.source.id, after=keys[0]))
    summaries, detail = root+'/summaries', root+'/runs/'+keys[-1]
    following = _charged(f, get, summaries, params=params)
    assert following == dict(page, entries=page['entries'][1:]), 'classic continuation repeated boundary'
    old = get(f, root, params=params)
    assert [row['id'] for row in old['runs']] == keys[1:] and old['next_cursor'] is None
    # The excluded key remains part of the classic source proof, even for direct open.
    event, digest = f.conn.execute('SELECT id,event_digest FROM workflow_seq_events WHERE run_id=? AND sequence=1',
                                   (keys[0],)).fetchone()
    damage = 'UPDATE workflow_seq_events SET event_digest=? WHERE id=?'
    _damage(f.conn, 'workflow_seq_events', damage, ('0'*64, event))
    try:
        for path, query in ((summaries, {}), (summaries, params), (detail, {})):
            assert get(f, path, params=query, expected=409)['detail']['code'] == 'history_unverified'
    finally:
        _damage(f.conn, 'workflow_seq_events', damage, (digest, event))
    assert _charged(f, get, summaries) == page
    assert _charged(f, get, summaries, params=params) == following
    assert _charged(f, get, detail) == opened
    print('PASS classic constructed continuation, excluded key damage and restoration', flush=True)


def _task_pages(ns: dict, get, *, dense: bool) -> None:
    classic = ns['pr2_classic']
    prefix = 2 if dense else 14
    with ns['s5fixture'](admitted=False) as f:
        root = '/tasks/'+f.source.id+'/sequential-workflows'
        summaries = root+'/summaries'
        expected = {}
        total = 32 if dense else 65
        if dense:
            # Exactly 16 KiB of UTF-8. Multibyte text and JSON escapes both count.
            f.command['request'] = '界"\\abc' * 2048
            assert len(f.command['request'].encode()) == 16384

        def drain() -> None:
            keys = sorted(row[0] for row in f.conn.execute(
                'SELECT id FROM workflow_seq_runs WHERE source_task_id=?', (f.source.id,)))
            assert keys == sorted(expected)
            if classic:
                old = get(f, root)
                assert [row['id'] for row in old['runs']] == keys and old['next_cursor'] is None
            found, widths, params = [], [], {}
            while True:
                body = _charged(f, get, summaries, params=params)
                entries = body['entries']
                widths.append(len(entries))
                assert len(entries) <= 32 and (entries or not keys)
                for entry in entries:
                    key = entry['binding']['run_id']
                    assert key == keys[len(found)] == entry['presentation']['run_id']
                    assert entry['presentation']['scope'] == expected[key]
                    found.append(key)
                cursor = body['next_cursor']
                if cursor is None:
                    break
                assert cursor == _token('task', task=f.source.id, after=found[-1])
                params = {'cursor': cursor}
                if len(keys) == total and len(widths) == 1:
                    second = get(f, summaries, params=params)
                    unseen = keys[len(found)]
                    assert second['entries'][0]['binding']['run_id'] == unseen
                    event, digest = f.conn.execute(
                        'SELECT id,event_digest FROM workflow_seq_events WHERE run_id=? AND sequence=1',
                        (unseen,)).fetchone()
                    damage = 'UPDATE workflow_seq_events SET event_digest=? WHERE id=?'
                    _damage(f.conn, 'workflow_seq_events', damage, ('0'*64, event))
                    try:
                        if ns['pr2_classic']:
                            assert get(f, summaries, expected=409)['detail']['code'] == 'history_unverified'
                        else:
                            assert _charged(f, get, summaries) == body, 'lookahead selected damaged run'
                        assert get(f, summaries, params=params, expected=409)['detail']['code'] == 'history_unverified'
                    finally:
                        _damage(f.conn, 'workflow_seq_events', damage, (digest, event))
                    assert get(f, summaries) == body and get(f, summaries, params=params) == second
                    print('PASS task first unseen event damage, restoration and cursor replay', flush=True)
            assert found == keys
            if not dense:
                assert widths == [32] * (len(keys)//32) + ([len(keys)%32] if not keys or len(keys)%32 else [])
            print('TASK_DRAIN', 'dense' if dense else 'ordinary', len(keys), widths, flush=True)
            if keys:
                selected = entries[-1]['binding']
                opened = _charged(f, get, root+'/runs/'+keys[-1])
                assert opened['binding'] == selected
                assert opened['history'] == get(f, PATH+'/'+keys[-1])
                if classic:
                    assert opened['history']['run'] == old['runs'][-1]
                    if len(keys) == prefix:
                        _classic_continuation(f, get, root, body, opened)

        drain()
        for count in range(1, total+1):
            if classic and count == prefix + 1:
                _classic_writer_boundary(ns, f, count)
                print('UNVERIFIED classic widths', [n for n in (31, 32, 33, 65) if n <= total],
                      'dense' if dense else 'ordinary', flush=True)
                return
            run = _batch(ns, f, 'task-page-%03d' % count)
            _finish(ns, f)
            expected[run.run_id] = f.command['request']
            if count in (1, 2, 31, 32, 33, 65) or (classic and count == prefix):
                drain()
        print('PASS task pages', total, 'dense' if dense else 'ordinary', flush=True)


def _integrity(ns: dict, get) -> None:
    from runtime.workflows.sequential_history import read_sequential_history
    from scripts.workflow_logical_audit_cases import _replay_all, _scan_rows, pages
    from scripts.workflow_run_baseline import _source
    from scripts.workflow_run_write_cases import _refused

    unavailable = {'detail': dict(format='workflow-sequential-unavailable@2',
        state='unavailable', code='history_unverified', org_slug='scratch')}

    def pair(task: str, run: str, *, refused: bool = False) -> list:
        prefix = '/tasks/' + task + '/sequential-workflows/'
        bodies = [get(f, prefix + suffix, expected=409 if refused else 200)
                  for suffix in ('summaries', 'runs/' + run)]
        if refused:
            assert bodies == [unavailable, unavailable], 'partial or misclassified damaged history'
        else:
            entry, = bodies[0]['entries']
            assert bodies[0]['next_cursor'] is None and entry['binding'] == bodies[1]['binding']
            assert entry['binding']['run_id'] == run and entry['binding']['direct']['task_id'] == task
        return bodies

    with ns['s5fixture'](admitted=False) as f:
        first = _batch(ns, f, 'task-first')
        _finish(ns, f)
        _source(f, 'disconnected')
        second = _batch(ns, f, 'task-second')
        _finish(ns, f)
        healthy = pair(first.visit_task_id, first.run_id)
        other = pair(second.carrier_task_id, second.run_id)
        link = '/tasks/' + first.visit_task_id + '/sequential-workflows/runs/'
        assert get(f, link + second.run_id, expected=404) == get(f, link + 'missing', expected=404)
        for path in (link + first.run_id, link.removesuffix('runs/') + 'summaries'):
            get(f, path, expected=401, headers={})
            assert get(f, path, expected=422, content=b'x')['detail']['code'] == 'sequential_read_invalid'
            assert get(f, path, expected=422, params={'unrecognized': 'x'})['detail']['code'] == 'sequential_read_invalid'
            f.conn.execute('BEGIN')
            try:
                assert get(f, path, expected=409) == unavailable
                assert f.conn.in_transaction
            finally:
                f.conn.rollback()
        assert pair(first.visit_task_id, first.run_id) == healthy
        rowid, digest = f.conn.execute('SELECT r.rowid,e.event_digest FROM workflow_seq_runs r '
            'JOIN workflow_seq_events e ON e.run_id=r.id WHERE e.id=?', (second.event_id,)).fetchone()
        damage = 'UPDATE workflow_seq_events SET event_digest=? WHERE id=?'
        _damage(f.conn, 'workflow_seq_events', damage, ('0'*64, second.event_id))
        assert pair(first.visit_task_id, first.run_id) == healthy, 'disconnected damage widened proof'
        pair(second.carrier_task_id, second.run_id, refused=True)
        _refused(lambda: read_sequential_history(f.conn, expected_org_slug='scratch'), 'workflow_seq_digest_invalid')
        if ns['pr2_classic']:
            for path in (PATH, PATH + '/' + first.run_id):
                assert get(f, path, expected=409) == unavailable
        else:
            try:
                _replay_all(f)
            except pages.PageFailure as exc:
                assert exc.reason == 'logical_page_invalid' and exc.job['kind'] == 'events'
                assert exc.job['mark']['run'] == rowid
            else:
                raise AssertionError('independent audit missed corrupted event')
        _damage(f.conn, 'workflow_seq_events', damage, (digest, second.event_id))
        assert pair(second.carrier_task_id, second.run_id) == other
        read_sequential_history(f.conn, expected_org_slug='scratch')
        if not ns['pr2_classic']:
            _replay_all(f)
        print('PASS task disconnected event, selected refusal, independent detection and restoration', flush=True)

    with ns['s5fixture']() as f:
        a = f.batch_ids[0]
        extra = f.source.parent_task_id
        mark = 'UPDATE workflow_task_ownership SET version=?,kind=?,owner_id=? WHERE task_id=?'
        original = tuple(f.conn.execute('SELECT version,kind,owner_id FROM workflow_task_ownership '
                                        'WHERE task_id=?', (extra,)).fetchone())
        wait, = f.conn.execute('SELECT owner_id FROM workflow_task_ownership WHERE task_id=?',
                               (f.source.id,)).fetchone()
        for version, kind, owner in ((2, 'seq_carrier', a.run_id), (2, 'seq_visit', a.visit_id),
                                     (3, 'seq_source_wait_set', wait)):
            healthy = pair(a.visit_task_id, a.run_id)
            _damage(f.conn, 'workflow_task_ownership', mark, (version, kind, owner, extra))
            pair(extra, a.run_id, refused=True)
            if ns['pr2_classic']:
                pair(a.visit_task_id, a.run_id, refused=True)
            else:
                assert pair(a.visit_task_id, a.run_id) == healthy
                try:
                    _scan_rows(f, 'ownership', restart=False)
                except pages.PageFailure as exc:
                    assert exc.job['kind'] == 'ownership' and exc.reason == 'logical_inventory_invalid'
                    key, = f.conn.execute('SELECT rowid FROM workflow_task_ownership WHERE task_id=?',
                                          (extra,)).fetchone()
                    assert exc.job['after'] < key <= exc.job['end']
                else:
                    raise AssertionError('independent ownership scan accepted ' + kind)
            _damage(f.conn, 'workflow_task_ownership', mark, (*original, extra))
            assert pair(a.visit_task_id, a.run_id) == healthy
            if not ns['pr2_classic']:
                _scan_rows(f, 'ownership', restart=False)
            print('PASS task reverse ownership and restoration', kind, flush=True)
        ns['s5release'](f)
        ns['s4closed'](f, a.visit_id, summary=ns['s4bsummary'](), terminal='success', positive=False)
        healthy = pair(a.visit_task_id, a.run_id)
        assert healthy[0]['entries'][0]['presentation']['progress'] == 'result_pending_settlement'
        result, evidence = f.conn.execute("SELECT result_id,evidence_bytes FROM workflow_seq_evidence "
            "WHERE visit_id=? AND kind='terminal'", (a.visit_id,)).fetchone()
        assert result is None and ns['s4row'](f, 'workflow_seq_visits', a.visit_id)['result_id'] is None
        callback = json.loads(evidence)['callback']['result_id']
        decision, = f.conn.execute('SELECT decision_json FROM task_results WHERE id=?', (callback,)).fetchone()
        sql = 'UPDATE task_results SET decision_json=? WHERE id=?'
        _damage(f.conn, 'task_results', sql, ('{"action":"workflow_start","workflow":{"identity":"release/happyranch/coding"}}', callback))
        pair(a.visit_task_id, a.run_id, refused=True)
        _damage(f.conn, 'task_results', sql, (decision, callback))
        assert pair(a.visit_task_id, a.run_id) == healthy
        print('PASS task pending native result damage and restoration', flush=True)


def _task_recovery(ns: dict, get: Callable) -> None:
    # Run room remains after one replacement. Isolate each node limit on
    # independent starts, including zero revisions (no return required).
    for label, attempts, recoveries, expected in (
        ('last recovery', 3, 1, 'exhausted'),
        ('last attempt', 2, 2, 'exhausted'),
        ('room', 3, 2, 'qualified'),
        ('lower revision', 3, 2, 'exhausted'),
    ):
        definition = ns['s3_definition']()
        definition['limits'].update(max_visits=8, max_recoveries=3)
        dev = definition['nodes'][0]
        dev['limits'].update(attempts=attempts, recoveries=recoveries)
        revision = label == 'lower revision'
        if revision:
            dev['limits']['revisions'] = 2
            dev['outcomes']['revise'] = dict(action='next', node='develop',
                consume_counter='node_revisions', invalidate_dependents=True)
        with ns['s3_fixture'](definition=definition) as f:
            if revision:
                f.command['lower_limits']['node_revisions'] = {'develop': 1}
            f.ids = f.admit(f.command)
            run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
            f.actor = ns['RetryClaim'].from_task(f.source, result_row_id=run['source_result_id'])
            root = '/tasks/' + f.source.id + '/sequential-workflows/'

            def observe() -> str:
                entry, = get(f, root+'summaries')['entries']
                opened = get(f, root+'runs/'+f.ids.run_id)
                assert opened['binding'] == entry['binding']
                view = entry['presentation']
                actual = opened['history']['run']
                assert view['owner'] == actual['initiator_agent_id'] == 's3_manager'
                assert view['stopped']['attempt'] == actual['visits']
                assert actual['visits'] < 8 and actual['recoveries'] < 3 and actual['result_events'] < 8
                return view['recovery']

            if revision:
                ns['s4closed'](f, f.ids.visit_id, summary=ns['s4bsummary']('revise'), terminal='success')
                ns['s4baccept'](f)
                replacement = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['active_visit_id']
            else:
                ns['s4held'](f)
                assert observe() == 'qualified'
                replacement = json.loads(ns['s4apply'](f, ns['s4command'](f)))['new_visit_id']
            ns['s4closed'](f, replacement)
            ns['s4hold'](f)
            guidance = observe()
            if expected == 'qualified':
                assert json.loads(ns['s4apply'](f, ns['s4command'](f)))['new_visit_id']
            else:
                for action in ('retry', 'rebrief', 'reassign'):
                    ns['s4refuses'](f, lambda: ns['s4apply'](f, ns['s4command'](f, action)), 'exhausted')
                ns['s4apply'](f, ns['s4command'](f, 'cancel'))
                cancelled, = get(f, root+'summaries')['entries']
                assert cancelled['presentation']['terminal_outcome'] == 'cancelled'
                assert cancelled['presentation']['recovery'] is None
            assert guidance == expected, (label, guidance, expected)
            print('PASS task recovery', label, guidance, flush=True)


def _cases(ns, case):
    read = ns['s7read']
    def get(f, path=PATH, **kwargs):
        return asyncio.run(read(f, path, **kwargs))
    if case in ('views_dense', 'views_task_pages'):
        _task_pages(ns, get, dense=case == 'views_dense')
    elif case == 'views_closing':
        with ns['s5fixture']() as f:
            root = '/tasks/'+f.source.id+'/sequential-workflows/'
            for suffix in ('summaries', 'runs/'+f.ids.run_id):
                before = _charged(f, get, root+suffix)
                _charged(f, get, root+suffix, expire=True)
                assert _charged(f, get, root+suffix) == before
        print('PASS task closing deadline after serialized reservation and restored reads', flush=True)
    elif case == 'views_integrity':
        with TemporaryDirectory() as dist, patch.dict(os.environ, HAPPYRANCH_WEB_DIST=dist):
            Path(dist, 'index.html').write_text('<html>synthetic app</html>')
            _integrity(ns, get)
    elif case == 'views_task':
        _task_recovery(ns, get)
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
            for path, kind, task in ((PATH, 'runs', None), (task_path, 'task', f.source.id),
                                     (task_path+'/summaries', 'task', f.source.id)):
                good = dict(kind=kind, task=task, after=f.ids.run_id)
                token = _token(**good)
                first = get(f, path, params={'cursor': token})
                assert first == get(f, path, params={'cursor': token}), 'duplicate cursor changed fresh stable page'
                for bad in ('', '!', token+'=', token+'A', _token(**dict(good, org='other')),
                        _token(**dict(good, kind='run')), _token(**good, v=2), _token(**good, extra=1),
                        _token(**dict(good, task='other')), _token(**good, v=True),
                        _token(**dict(good, after='')), _token(**dict(good, after='-'+'x'*10)),
                        _token(**dict(good, after='x'*129))):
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
