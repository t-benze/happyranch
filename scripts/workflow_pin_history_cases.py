"""Installed engine-2 runs in the private workflow schema venue (THR-436)."""
from __future__ import annotations

import asyncio
import base64
from contextlib import closing, contextmanager
from copy import deepcopy
from hashlib import sha256
import io
import json
import logging
import lzma
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time
from types import SimpleNamespace
from typing import Any, Iterator
from unittest.mock import patch

import httpx

from runtime.workflows import sequential_release as release
from runtime.workflows.sequential_definition import (
    compile_generic_definition, parse_generic_callback, parse_generic_result, parse_generic_start,
)
from runtime.workflows.sequential_history import _bytes, read_sequential_history
from scripts.workflow_authoring_cases import ORG, refused, save

DRAFT = 'release/happyranch/draft-review'
CODING = 'release/happyranch/coding'
BASE = '/api/v1/orgs/scratch'
VIEW = '/workflows/sequential/views/v2/'
FIXTURE = Path('scripts/fixtures/workflow-pin-history.json.xz')
WRITER = '6ebe3d088c29066ecd23844009480717c66e036c'
STATES = {
    'source': ('running', 'queued', None),
    'queued': ('running', 'queued', None),
    'bound': ('running', 'executing', None),
    'result': ('running', 'result_pending_settlement', None),
    'held': ('held', None, None),
    'job': ('running', 'executing', None),
    'cancelling': ('running', 'cancelling', None),
    'complete': ('finished', None, 'completed'),
    'cancelled': ('finished', None, 'cancelled'),
}


def runs(f: Any) -> list[dict]:
    return [dict(r) for r in f.conn.execute('SELECT * FROM workflow_seq_runs ORDER BY rowid')]


def job_owner(f: Any) -> None:
    # Called in a worker thread. Route calls stay on the private ASGI loop.
    f.loop = f.org.orchestrator._main_loop
    f.org.orchestrator._sessions = f.org.sessions
    f.call = lambda coro: asyncio.run_coroutine_threadsafe(coro, f.loop).result(20)
    f.task_id = f.ids.visit_task_id
    f.agent = f.db.get_task(f.task_id).assigned_agent
    (f.root / 'workspaces' / f.agent).mkdir(parents=True, exist_ok=True)


def park(ns: dict, f: Any) -> None:
    from runtime.orchestrator.task_pause import _invocation

    job_owner(f)
    f.owner = f.dispatcher.queue_started(f.task_id)
    inv = f.invocation = f.owner['invocation']
    f.sid = inv.session_id
    inv.publish_binding = lambda: f.org.sessions._set_active_locked(
        f.task_id, f.agent, f.sid, org_slug=ORG, recovery=False)
    assert inv.commit()
    token = _invocation.set(inv)
    try:
        jid = ns['visit_job_submit'](f)['id']
        ns['visit_job_report'](f, [jid])
        ns['visit_job_close'](f)
        assert f.db.get_task(f.task_id).block_kind == 'blocked_on_job'
    finally:
        _invocation.reset(token)


async def responses(f: Any) -> dict:
    paths = set()
    for run in runs(f):
        paths.add(VIEW + 'runs/' + run['id'])
        paths.add(VIEW + 'definitions/' + run['definition_id'])
        tasks = [run['source_task_id'], run['carrier_task_id']]
        tasks.extend(r[0] for r in f.conn.execute(
            'SELECT task_id FROM workflow_seq_visits WHERE run_id=?', (run['id'],)))
        paths.update('/tasks/' + task + '/sequential-workflows' for task in tasks)
    result = {}
    for path in sorted(paths):
        response = await f.client.get(BASE + path, headers=f.auth)
        assert response.status_code == 200, (path, response.text)
        result[path] = response.content.decode()
    return result


async def capture(ns: dict) -> None:
    """Run with original writers only. Never refresh expected data in reader cases."""
    snapshots = {}

    async def freeze(name: str) -> None:
        run = runs(f)[0]
        assert tuple(run[k] for k in ('state', 'progress', 'terminal_outcome')) == STATES[name], (
            name, run['state'], run['progress'], run['terminal_outcome'])
        assert not f.conn.in_transaction
        views = await responses(f)
        with tempfile.TemporaryDirectory() as scratch:
            path = Path(scratch) / 'private.sqlite'
            with closing(sqlite3.connect(path)) as dest:
                f.conn.backup(dest)  # includes committed WAL and original rowids
            raw = path.read_bytes()
        snapshots[name] = dict(db=base64.b64encode(raw).decode(), digest=sha256(raw).hexdigest(),
            views=views, callback=f.original_callback[1], commands=[f.draft_save,
                ns['setup_admission'](f.draft_save, 'draft-save-allow', 1)],
            receipts={k: v.decode() for k, v in f.operation_receipts.items()})
        print(name, run['id'], snapshots[name]['digest'], flush=True)

    async with ns['dr_fixture']() as f:
        f.before_release = lambda: freeze('source')
        run = (await ns['dr_start'](f))[0]['id']
        await freeze('queued')
        f.before_callback = lambda: freeze('bound')
        await ns['dr_visit'](f, run, 'produced', positive=False)
        await freeze('result')
    async with ns['dr_fixture']() as f:
        first, sibling = await ns['dr_start'](f, (DRAFT, CODING))
        await ns['dr_visit'](f, first['id'], 'BLOCK', findings=['Await the original initiator'])
        await ns['dr_visit'](f, sibling['id'], 'produced')
        await freeze('held')
    async with ns['dr_fixture']() as f:
        await ns['dr_start'](f)
        await asyncio.to_thread(park, ns, f)
        await freeze('job')
    async with ns['dr_fixture']() as f:
        run = (await ns['dr_start'](f))[0]['id']
        visit, _ = await ns['dr_visit'](f, run, 'BLOCK', findings=['Await closure'], positive=False)
        await f.sid('draft-cancel-unknown')
        ns['dr_select'](f, run)
        await ns['dr_post'](f, dict(action='workflow_control', workflow=ns['s4command'](f, 'cancel')))
        await freeze('cancelling')
        from runtime.workflows.sequential_cancellation_tail import drain_source_cancellations
        ns['s4outer'](f, visit['id'])
        drain_source_cancellations(f.org, f.source.id)
        await freeze('cancelled')
    async with ns['dr_fixture']() as f:
        run = (await ns['dr_start'](f))[0]['id']
        await ns['dr_finish'](f, run)
        await freeze('complete')
    assert snapshots.keys() == STATES.keys()
    raw = _bytes(dict(writer=WRITER, snapshots=snapshots))
    print('fixture', sha256(raw).hexdigest())
    Path(os.environ['WORKFLOW_PIN_CAPTURE']).write_bytes(lzma.compress(raw, preset=7))


def fixtures() -> dict:
    raw = lzma.decompress(FIXTURE.read_bytes())
    assert sha256(raw).hexdigest() == '67990855da4fd471f4cd33720e91cb8fe2097c37e7f92d78b0e9b7df66514fd8'
    data = json.loads(raw)
    assert data['writer'] == WRITER and data['snapshots'].keys() == STATES.keys()
    return data['snapshots']


@contextmanager
def isolated() -> Iterator[None]:
    """In-place exclusion catches imported aliases. Trap actual calls, including old imports."""
    from runtime.workflows import sequential_builtin, sequential_start_discovery

    attempted = []
    registry = release.STAGED_GENERIC
    assert registry is release.GENERIC_CATALOG is sequential_builtin.STAGED_GENERIC
    with patch.dict(registry):
        registry.pop((DRAFT, 1), None)
        refused(lambda: release.generic_start_catalog(DRAFT + '@1'), 'sequential_release_unavailable')
        monitoring = sys.monitoring
        tool = monitoring.PROFILER_ID
        event = monitoring.events.PY_START

        def deny(code: Any, offset: int) -> None:
            attempted.append(code.co_name)
            raise AssertionError(attempted)

        def audit(kind: str, args: tuple) -> None:
            if active and kind == 'open' and str(args[0]).endswith('.json'):
                if 'builtin_templates' in str(args[0]):
                    attempted.append('open')
                    raise PermissionError('resource denied')

        active = True
        sys.addaudithook(audit)
        monitoring.use_tool_id(tool, 'private schema reader')
        watched = (release.generic_start_catalog, release.select_staged_release,
                   release.select_bundled_release, sequential_start_discovery.read_start_context_v2,
                   sequential_builtin.preset_catalog)
        try:
            refused(release.read_generic_coding_release, 'sequential_release_unavailable')
            assert attempted == ['open']
            monitoring.register_callback(tool, event, deny)
            for fn in watched:
                monitoring.set_local_events(tool, fn.__code__, event)
            try:
                release.generic_start_catalog()
            except AssertionError:
                assert attempted == ['open', 'generic_start_catalog']
            else:
                raise AssertionError('live selector trap inactive')
            attempted.clear()
            yield
            assert not attempted, attempted
        finally:
            active = False
            for fn in watched:
                monitoring.set_local_events(tool, fn.__code__, 0)
            monitoring.register_callback(tool, event, None)
            monitoring.free_tool_id(tool)


@contextmanager
def restored(ns: dict, snapshot: dict) -> Iterator[Any]:
    from runtime.daemon.app import create_app
    from runtime.daemon.coding_startup_validation import require_ready
    from runtime.daemon.queue import TaskQueue
    from runtime.daemon.state import DaemonState
    from runtime.config import Settings
    from runtime.runtime import RuntimeDir

    raw = base64.b64decode(snapshot['db'])
    assert sha256(raw).hexdigest() == snapshot['digest']
    with patch.dict(release.STAGED_GENERIC):
        release.STAGED_GENERIC.pop((DRAFT, 1), None)
        with ns['s3_fixture'](released=True, snapshot=raw) as f:
            require_ready(f.db)
            if 'views' in snapshot:
                with tempfile.TemporaryDirectory() as scratch:
                    original = Path(scratch) / 'original.sqlite'
                    original.write_bytes(raw)
                    with closing(sqlite3.connect(original)) as frozen:
                        before = business_rows(rows(frozen))
                if runs(f)[0]['progress'] == 'executing' and not before['jobs']:
                    # Cold boot retains the bound owner but marks a possible
                    # launch unknown. No other journal field may drift.
                    control, = before['task_pause_controls']
                    journal = json.loads(control[-1])
                    entry, = journal['entries']
                    assert entry['phase'] == 'possible_launch'
                    entry.update(phase='unknown', started_at=None, captured_generation=None)
                    before['task_pause_controls'] = ((*control[:-1], _bytes(journal).decode()),)
                after = business_rows(rows(f.conn))
                assert after == before, [k for k in before if before[k] != after.get(k)]
            state = DaemonState(runtime=RuntimeDir(f.root.parent.parent), settings=Settings())
            state.orgs[ORG], state.profile_coordinator = f.org, f.coordinator
            f.queue = f.org.orchestrator._queue = TaskQueue()
            f.org.orchestrator._main_loop = asyncio.get_running_loop()
            f.dispatcher = f.org.workflow_sequential_dispatch
            f.ids = ns['dr_ids'](f, runs(f)[0]) if runs(f)[0]['active_visit_id'] else None
            f.auth = {'authorization': 'Bearer synthetic-setup-founder', 'x-happyranch-surface': 'cli'}
            (Path(os.environ['HAPPYRANCH_DAEMON_HOME']) / 'daemon.token').write_text('synthetic-setup-founder')
            try:
                f.app = create_app(state)
                with isolated():
                    yield f
            finally:
                state.metrics_store.close()
                state.direct_connect_authority_store.close()


def rows(conn: sqlite3.Connection) -> dict:
    contents = {}
    for table, no_rowid in conn.execute(
            "SELECT name,wr FROM pragma_table_list WHERE schema='main' AND type='table' ORDER BY name"):
        keys = '*' if no_rowid else 'rowid,*'
        contents[table] = tuple(tuple(r) for r in conn.execute(
            f'SELECT {keys} FROM "{table}" ORDER BY 1,2'))
    return contents


def inventory(ns: dict, f: Any) -> tuple:
    with ns['s5reopen'](f) as conn:
        return rows(conn), dict(f.db._v2_live_attempt_owners), tuple(ns['s6queue'](f))


def business_rows(contents: dict) -> dict:
    return {k: v for k, v in contents.items() if k.startswith('workflow_seq_') or
            k in ('tasks', 'task_results', 'jobs', 'task_pause_controls', 'workflow_task_ownership')}


@contextmanager
def unchanged(ns: dict, f: Any) -> Iterator[None]:
    before = inventory(ns, f)
    writes = []
    try:
        with f.db.observe_trace(lambda sql: writes.append(sql.split()[0]) if sql.lstrip().upper().startswith(
                ('INSERT', 'DELETE', 'UPDATE', 'REPLACE', 'CREATE', 'ALTER', 'DROP')) else None):
            yield
    finally:
        assert not writes, writes
        assert inventory(ns, f) == before, 'reader mutated durable rows, ownership or queue'


async def fresh(ns: dict) -> None:
    from runtime.workflows.sequential_builtin import SequentialBuiltinStore

    async with ns['dr_fixture'](configured=False) as f:
        rows = f.conn.execute('SELECT identity,version,source_digest,definition_digest FROM '
                              'workflow_seq_definitions ORDER BY identity,version')
        assert tuple(map(tuple, rows)) == ns['EXPECTED_REGISTERED_DEFINITIONS']
        with unchanged(ns, f):
            SequentialBuiltinStore(f.org).ensure_registered()
        for path, pins in (('/workflows/sequential/definitions', {(CODING, 2)}),
                           (VIEW + 'definitions', {(CODING, 2), (CODING, 3), (DRAFT, 1)})):
            listed = (await ns['setup_request'](f, 'GET', path)).json()['definitions']
            assert {(d['pin']['identity'], d['pin']['version']) for d in listed} == pins
        f.settings = {}
        for body in (ns['dr_save'](), ns['setup_command'](f, 'coding-save')):
            identity = body['definition']['identity']
            saved = f.settings[identity] = (await ns['setup_put'](f, body)).json()['original']
            assert (saved['generation'], saved['snapshot']['admission']) == (1, 'Disabled')
            if identity == DRAFT:
                await ns['dr_compose'](f, error='sequential_settings_disabled')
                direct = dict(format='workflow-sequential-start@2', operation_key='disabled-draft',
                    definition=body['definition'], settings={k: saved[k] for k in ('generation', 'snapshot_digest')},
                    request='Private request', inputs=[], step_overrides=[], lower_limits=body['limits'],
                    role_overrides=[dict(role='author', principal='s3_author'), dict(role='reviewer', principal='s3_review')])
                await ns['dr_post'](f, dict(action='workflow_start', workflows=[direct]), status=409,
                                    code='sequential_admission_pin_conflict')
            allow = ns['setup_admission'](body, body['operation_key'] + '-allow', 1)
            allowed = f.settings[identity] = (await ns['setup_put'](f, allow)).json()['original']
            assert (allowed['generation'], allowed['snapshot']['admission']) == (2, 'Allowed')
        selectors = {CODING + '@3', DRAFT + '@1'}
        assert {d['selector'] for d in (await ns['dr_read'](f)).json()['definitions']} == selectors
        for selector in selectors:
            assert [d['selector'] for d in (await ns['dr_read'](f, selector=selector)).json()['definitions']] == [selector]
        decision = await ns['dr_compose'](f, (DRAFT, CODING))
        bad = deepcopy(decision)
        del bad['workflows'][0]['role_overrides']
        await ns['dr_post'](f, bad, status=409, code='sequential_assignment_role_required')
        batch = await ns['dr_start'](f, (DRAFT, CODING), decision=decision)
        members = f.conn.execute('SELECT run_id,source_result_id FROM workflow_seq_source_memberships')
        assert set(map(tuple, members)) == {(r['id'], f.original_callback[0]['id']) for r in batch}
        assert len({r['id'] for r in batch}) == 2
        for row, owners in zip(batch, (dict(author='s3_author', reviewer='s3_review'),
                dict(developer='s3_author', reviewer='s3_review', qa='s3_alt', final_manager='s3_manager')), strict=True):
            assert parse_generic_start(row['start_bytes']).settings.generation == 2
            roles = json.loads(row['assignment_snapshot_bytes'])['roles']
            assert {r['role']: r['principal'] for r in roles if r['origin'] == 'run'} == owners


def legacy(ns: dict) -> None:
    from cli.commands import workflow_sequential_finalize as final, workflow_sequential_final_journal as journal
    from cli.commands.workflow_sequential_transport import RemoteSelection

    with tempfile.TemporaryDirectory() as private, isolated():
        assert release._RETIRED == {(CODING, 1)}
        for digest in (ns['DR_DIGEST'], ns['EXPECTED_REGISTERED_DEFINITIONS'][1][-1]):
            workspace = Path(private) / digest / 'org/workspaces/manager'
            workspace.mkdir(parents=True)
            selected = ns['s8b_selection'](workspace, digest=digest)
            change = _bytes(selected.change.model_dump(mode='json'))
            transport = httpx.MockTransport(lambda request: httpx.Response(
                200, content=_bytes(selected.model_dump(mode='json'))))
            with httpx.Client(base_url='http://private', transport=transport) as client:
                for uncertain in (False, True):
                    directory = journal.attempt_directory(selected)
                    if uncertain:
                        directory.mkdir(parents=True, exist_ok=True)
                        (directory / 'intent.json').write_bytes(b'prior uncertain intent')
                    def files() -> dict:
                        return {p: p.read_bytes() if p.is_file() else None for p in workspace.rglob('*')}
                    before = files()
                    for label, action in (
                        ('remote', lambda: RemoteSelection(client, ORG, selected.session_id).current(change)),
                        ('journal', lambda: journal.reserve_attempt(selected, reselect=lambda: selected)),
                        ('final', lambda: final.execute_selected_final(
                            selection=SimpleNamespace(select=lambda **kw: selected), task_id=selected.task_id,
                            principal=selected.principal, session_id=selected.session_id, change=change,
                            operation_key='no-final', repository_path=workspace))):
                        refused(action, 'sequential_domain_transport_unavailable')
                        assert files() == before, label
                        print(label, digest[:8], 'uncertain', uncertain, 'no effect')


async def run_case(ns: dict, case: str) -> None:
    if case == 'capture':
        await capture(ns)
    elif case == 'legacy':
        legacy(ns)
    elif case == 'fresh':
        await fresh(ns)
    else:
        await readers(ns, case)


def full(f: Any) -> Any:
    return read_sequential_history(f.conn, expected_org_slug=ORG)


def selected(ns: dict, f: Any, row: dict) -> None:
    from runtime.workflows.sequential_setup_history import read_setup_history

    with ns['s5reopen'](f) as conn:
        history = read_setup_history(conn, expected_org_slug=ORG, deadline=time.monotonic() + 5,
                                     definition_ids=frozenset({row['id']}))
        assert history is not None and row['id'] in history.history.definition_ids


def proof(ns: dict, row: dict) -> None:
    raw = row['definition_bytes']
    assert row['identity'] == DRAFT and type(row['version']) is int and row['version'] == 1
    assert len(raw) == 2470 and len(raw + b'\n') == 2471 and not raw.endswith(b'\n')
    assert sha256(raw).hexdigest() == row['definition_digest'] == ns['DR_DIGEST']
    assert sha256(raw + b'\n').hexdigest() == row['source_digest'] == ns['DR_SOURCE']
    for key in ('compiler', 'validator', 'interpreter', 'capability'):
        name = 'capabilities' if key == 'capability' else key
        assert row[key + '_pin'] == f'workflow-sequential-{name}@2'


async def conflicts(ns: dict, case: str) -> None:
    from scripts.workflow_run_write_cases import _damage
    from runtime.workflows.sequential_task_history import read_write_history

    with restored(ns, fixtures()['held']) as f:
        row = dict(f.conn.execute('SELECT * FROM workflow_seq_definitions WHERE identity=?', (DRAFT,)).fetchone())
        proof(ns, row)
        canonical, raw = row['id'], row['definition_bytes']
        alt = 'alternate-draft'
        conflict = 'sequential_coding_definition_conflict'
        table = 'workflow_seq_definitions'

        def variant(**changes: Any) -> dict:
            changed = _bytes(dict(json.loads(raw), **changes))
            pin = compile_generic_definition(changed, source_digest=sha256(changed + b'\n').hexdigest()).pin
            return dict(row, identity=pin.identity, version=pin.version, definition_bytes=changed,
                        definition_digest=pin.definition_digest, source_digest=pin.source_digest)

        def reject(name: str, target: dict, reason: str) -> None:
            with unchanged(ns, f):
                refused(lambda: full(f), reason)
                refused(lambda: selected(ns, f, target), reason)
            print(case, name, reason, flush=True)

        def change(target: dict) -> None:
            cols = ','.join(k + '=?' for k in target)
            _damage(f.conn, table, f'UPDATE {table} SET {cols} WHERE id=?', (*target.values(), canonical))

        if case == 'pins':
            for name, changes, reason in (
                    ('source', dict(source_digest=ns['DR_DIGEST']), conflict),
                    ('digest', dict(definition_digest='0' * 64), 'digest_invalid'),
                    ('identity', dict(identity='release/synthetic/other'), 'definition_pin_conflict'),
                    ('version', dict(version=2), 'definition_pin_conflict'),
                    ('LF', dict(definition_bytes=raw + b'\n', definition_digest=ns['DR_SOURCE']), 'noncanonical_bytes'),
                    ('short', dict(definition_bytes=raw[:-1], definition_digest=sha256(raw[:-1]).hexdigest()), 'invalid_json'),
                    ('compiler', dict(compiler_pin='workflow-sequential-compiler@1'), 'closed_record'),
                    *((key, {key + '_pin': 'invalid'}, 'definition_pin_conflict')
                      for key in ('validator', 'interpreter', 'capability')),
                    ('id-only', variant(identity='release/synthetic/other'), conflict)):
                change(dict(row, **changes))
                reject(name, row, reason)
                if name == 'source':
                    with unchanged(ns, f):
                        error = await ns['s7read'](f, VIEW + 'runs/' + runs(f)[0]['id'], expected=409)
                        assert error['detail']['code'] == 'history_unverified' and 'workflow_name' not in error
                change(row)
                assert dict(f.conn.execute(f'SELECT * FROM {table} WHERE id=?', (canonical,)).fetchone()) == row
            full(f)
        else:
            for values, expected in ((dict(row, id=alt, definition_digest='1' * 64), 'identity'),
                                     (dict(row, id=alt, version=2), 'definition_digest')):
                refused(lambda: f.conn.execute(f'INSERT INTO {table} VALUES (?,?,?,?,?,?,?,?,?,?)',
                                               tuple(values.values())), 'sequential history collision')
                f.conn.rollback()
                print('duplicate', expected, 'refused by SQLite collision trigger')
            full(f)
            selected(ns, f, row)

        # Move the definition and all its references together in a private copy.
        with closing(sqlite3.connect(':memory:')) as scratch:
            scratch.row_factory = sqlite3.Row
            f.conn.backup(scratch)
            scratch.execute('PRAGMA foreign_keys=ON')
            scratch.execute('BEGIN')
            scratch.execute('PRAGMA defer_foreign_keys=ON')
            for target in (table, 'workflow_seq_settings', 'workflow_seq_runs'):
                triggers = list(scratch.execute("SELECT name,sql FROM sqlite_schema WHERE type='trigger' AND tbl_name=?", (target,)))
                for name, _ in triggers:
                    scratch.execute(f'DROP TRIGGER "{name}"')
                key = 'id' if target == table else 'definition_id'
                scratch.execute(f'UPDATE {target} SET {key}=? WHERE {key}=?', (alt, canonical))
                for _, ddl in triggers:
                    scratch.execute(ddl)
            scratch.commit()
            assert not scratch.execute('PRAGMA foreign_key_check').fetchall()
            scratch.backup(f.conn)
        canonical_id = canonical
        canonical = alt
        alternate = dict(row, id=alt)
        full(f)
        selected(ns, f, alternate)
        if case == 'pins':
            for name, altered in (('tuple-only', variant(description='Changed graph')),
                                  ('alternate-source', dict(row, source_digest='0' * 64))):
                change(dict(altered, id=alt))
                reject(name, alternate, conflict)
                change(alternate)
            return
        from runtime.workflows.sequential_views import _project_v2
        from runtime.workflows.sequential_history import _ReadBudget
        draft, coding = runs(f)
        detail = _project_v2(f.conn, f.org, 'run', draft['id'], None, _ReadBudget(), full(f))
        assert detail.workflow_name == 'Draft → Review'
        assert [n.title for n in detail.nodes] == ['Draft', 'Review']
        occupant = dict(variant(identity='release/synthetic/other'), id=canonical_id)
        f.conn.execute(f'INSERT INTO {table} VALUES (?,?,?,?,?,?,?,?,?,?)', tuple(occupant.values()))
        f.conn.commit()
        reject('occupied', alternate, conflict)
        with ns['s5reopen'](f) as conn:
            # Same-batch headers authenticate both members, even on the narrow path.
            refused(lambda: read_write_history(conn, expected_org_slug=ORG, deadline=time.monotonic() + 5,
                    run_ids=frozenset({coding['id']}), run_write=True), conflict)


async def readers(ns: dict, case: str) -> None:
    if case in ('pins', 'links'):
        await conflicts(ns, case)
        if case == 'links':
            await author_links(ns)
        return
    if case == 'views':
        await other_titles(ns)
    snapshots = fixtures()
    if case == 'replay':
        await old_bindings(ns)
        await incomplete_membership(ns)
    for name in (STATES if case in ('upgrade', 'sweep') else ('complete', 'held')):
        with restored(ns, snapshots[name]) as f:
            if case == 'sweep':
                await sweep(ns, f, name)
                continue
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=f.app), base_url='http://private') as f.client:
                with unchanged(ns, f):
                    if case == 'views':
                        await projections(ns, f, name, snapshots[name])
                    elif case == 'replay':
                        await replay(ns, f, snapshots[name])
                    else:
                        history(ns, f, name)
                        await projections(ns, f, name, snapshots[name])
            print(case, name, 'read', flush=True)


async def projections(ns: dict, f: Any, name: str, snapshot: dict) -> None:
    actual = await responses(f)
    for run in runs(f):
        detail = json.loads(actual[VIEW + 'runs/' + run['id']])
        pin = detail['run']['definition']
        if pin['identity'] == DRAFT:
            assert detail['workflow_name'] == 'Draft → Review', detail['workflow_name']
            assert sha256(detail['definition_json'].encode()).hexdigest() == ns['DR_DIGEST']
            assert [n['title'] for n in detail['nodes']] == ['Draft', 'Review']
            assert [(c['token'], c['destination'], c['name']) for n in detail['nodes'] for c in n['choices']] == [
                ('BLOCK', 'hold', 'hold'), ('produced', 'review', 'Review'),
                ('APPROVE', 'document_approved', 'Complete'), ('BLOCK', 'hold', 'hold'),
                ('REQUEST_CHANGES', 'draft', 'Draft')]
            assert {a['role']: a['principal'] for a in detail['assignments']} == dict(author='s3_author', reviewer='s3_review')
            if name == 'complete':
                assert [o['slot'] for o in detail['outputs']] == ['document', 'document_review']
        else:
            assert pin['identity'] == CODING and detail['workflow_name'] == 'Coding'
    for path, data in actual.items():
        if path.endswith('sequential-workflows'):
            page = json.loads(data)
            assert page['next_cursor'] is None and page['runs']
            assert all((item['abi'], item['history_label']) == ('@2', 'current_v2') for item in page['runs'])
    assert actual == snapshot['views'], name


async def other_titles(ns: dict) -> None:
    from scripts.workflow_author_document_cases import PATH, request, settings
    from runtime.workflows.sequential_author_document import translate
    from scripts.workflow_logical_audit_cases import _page

    async with ns['dr_fixture']() as f:
        cmd = save()
        doc = cmd['document']
        doc['name'] = 'Draft Review'
        doc['nodes'][0]['name'] = 'Private draft'
        identity = (await request(f, PATH + 'save', cmd))['identity']
        f.catalog[identity] = translate(_bytes(doc), identity, 1)
        f.custom_roles = {identity: [dict(role='r_' + n['key'], principal='s3_author') for n in doc['nodes']]}
        initial = await settings(f, identity)
        allow = ns['setup_admission'](initial['snapshot'], 'custom-allow', 1)
        f.settings[identity] = (await ns['setup_put'](f, allow)).json()['original']
        run = (await ns['dr_start'](f, (identity,)))[0]
        del f.compiled, f.catalog
        old = ns['s7legacy'](f)
        with isolated(), unchanged(ns, f):
            full(f)
            refused(lambda: _page(f, 'events'), 'audit_compatibility')
            detail = await ns['s7read'](f, VIEW + 'runs/' + run['id'])
            assert detail['workflow_name'] == 'Draft Review' and detail['nodes'][0]['title'] == 'Private draft'
            previous = await ns['s7read'](f, VIEW + 'runs/' + old.run_id)
            assert (previous['abi'], previous['history_label']) == ('@1', 'historical_v1')
    with ns['s3_fixture']() as f:
        ids = f.admit(f.command)
        del f.compiled
        with isolated():
            detail = await ns['s7read'](f, VIEW + 'runs/' + ids.run_id)
            assert detail['workflow_name'] == 'Private S3 no-launch proof'
            assert [n['title'] for n in detail['nodes']] == ['develop', 'review', 'final']


async def author_links(ns: dict) -> None:
    from scripts.workflow_author_document_cases import PATH, request
    from scripts.workflow_run_write_cases import _damage
    from runtime.workflows.sequential_task_history import read_write_history

    async with ns['dr_fixture'](configured=False) as f:
        body = ns['setup_command'](f, 'only-coding')
        await ns['setup_put'](f, body)
        allow = ns['setup_admission'](body, 'coding-allowed', 1)
        f.settings = {CODING: (await ns['setup_put'](f, allow)).json()['original']}
        run = (await ns['dr_start'](f, (CODING,)))[0]
        await request(f, PATH + 'save', save())
        del f.catalog, f.compiled
        with isolated():
            full(f)
            row = dict(f.conn.execute('SELECT * FROM workflow_seq_definitions WHERE identity=?', (DRAFT,)).fetchone())
            for actual in (row['id'], 'alternate'):
                if actual != row['id']:
                    # A real target for both FKs. Never fabricate a dangling positive.
                    _damage(f.conn, 'workflow_seq_definitions', 'UPDATE workflow_seq_definitions SET id=? WHERE id=?',
                            (actual, row['id']))
                _damage(f.conn, 'workflow_seq_author_versions', 'UPDATE workflow_seq_author_versions SET definition_id=?', (actual,))
                with unchanged(ns, f):
                    refused(lambda: full(f), 'sequential_coding_definition_conflict')
                    refused(lambda: selected(ns, f, dict(row, id=actual)), 'sequential_coding_definition_conflict')
                    with ns['s5reopen'](f) as conn:
                        narrow = read_write_history(conn, expected_org_slug=ORG, deadline=time.monotonic() + 5,
                            run_ids=frozenset({run['id']}), run_write=True)
                        assert narrow.run_owned and narrow.history.run_ids == (run['id'],)
                if actual == row['id']:
                    _damage(f.conn, 'workflow_seq_author_versions', 'UPDATE workflow_seq_author_versions SET definition_id='
                            "(SELECT id FROM workflow_seq_definitions WHERE identity LIKE 'org/%')", ())
            # Corrupt the link alone. The alternate is installed and the
            # derived ID is vacant, so the author FK now dangles.
            with closing(sqlite3.connect(f.db.path)) as broken:
                _damage(broken, 'workflow_seq_author_versions',
                        'UPDATE workflow_seq_author_versions SET definition_id=?', (row['id'],))
            assert f.conn.execute('PRAGMA foreign_key_check').fetchone()[0] == 'workflow_seq_author_versions'
            with unchanged(ns, f):
                refused(lambda: selected(ns, f, dict(row, id='alternate')), 'sequential_coding_definition_conflict')
                # Full history checks all foreign keys before _complete_definitions.
                refused(lambda: full(f), 'workflow_seq_foreign_key_invalid')


async def replay(ns: dict, f: Any, snapshot: dict) -> None:
    async def send(method: str, path: str, body: dict | None = None, code: str | None = None,
                   status: int = 409) -> httpx.Response:
        response = await f.client.request(method, BASE + path, headers=f.auth, json=body)
        assert response.status_code == (status if code else 200), (path, response.status_code, response.text)
        if code:
            assert response.json()['detail']['code'] == code, response.text
        return response

    settings = '/workflows/sequential/settings/'
    commands = snapshot['commands']
    for i, (kind, command) in enumerate(zip(('v2', 'admission'), commands, strict=True), 1):
        key = command['operation_key']
        path = settings + kind
        receipt = snapshot['receipts'][key].encode()
        assert (await send('GET', path + '/operations?operation_key=' + key)).content == receipt
        assert (await send('PUT', path, command)).content == receipt
        original = json.loads(receipt)['original']
        assert (original['generation'], original['snapshot']['admission']) == (i, ('Disabled', 'Allowed')[i-1])
        saved = f.conn.execute('SELECT snapshot_bytes FROM workflow_seq_settings WHERE id=?', (original['id'],)).fetchone()[0]
        assert sha256(saved).hexdigest() == original['snapshot_digest']
        assert 'bindings' not in original['snapshot']
    current = await send('GET', VIEW + 'settings?definition_identity=' + DRAFT)
    assert current.json() == original
    run = runs(f)[0]
    definition = (await send('GET', VIEW + 'definitions/' + run['definition_id'])).json()
    assert definition['pin'] == commands[0]['definition']
    await send('PUT', settings + 'admission', dict(commands[1], admission='Disabled'), 'sequential_settings_operation_conflict')
    await send('GET', settings + 'v2/operations?operation_key=draft-save-allow', code='sequential_settings_operation_conflict')
    await send('GET', settings + 'v2/operations?operation_key=missing', code='sequential_settings_operation_not_found', status=404)
    body = snapshot['callback']
    path = '/tasks/s3-source/completion'
    assert f.org.sessions.get_active(f.source.id, body['agent']) is None
    result = await send('POST', path, body)
    assert [r['run_id'] for r in result.json()['workflow_runs']] == [r['id'] for r in runs(f)]
    await send('POST', path, dict(body, output_summary='changed'), 'workflow_callback_payload_mismatch')
    await send('POST', path, dict(body, agent='s3_other_manager'), 'sequential_task_session_required')
    command = body['decision']['workflows'][0]
    assert run['start_bytes'] == _bytes(command)
    start = parse_generic_start(run['start_bytes'])
    assert start.definition.definition_digest == ns['DR_DIGEST'] and start.settings.generation == 2
    assert start.operation_key == command['operation_key'] and start.request == command['request']
    for visit in f.conn.execute('SELECT * FROM workflow_seq_visits WHERE run_id=?', (run['id'],)):
        row = f.conn.execute('SELECT * FROM task_results WHERE id=?', (visit['result_id'],)).fetchone()
        callback = parse_generic_callback(row['output_summary'].encode(),
            contract='immutable-document@1' if visit['node_id'] == 'draft' else 'canonical-json-object@1')
        accepted = parse_generic_result(visit['result_bytes'])
        assert accepted.outcome == callback.outcome and accepted.visit_id == visit['id']
        assert accepted.outputs[0].result_id == row['id']
        await send('POST', '/tasks/' + visit['task_id'] + '/completion', dict(
            session_id=row['session_id'], agent=row['agent'], status=row['status'],
            confidence=row['confidence_score'], output_summary=row['output_summary']))


def history(ns: dict, f: Any, name: str) -> None:
    from runtime.workflows.sequential_history import _ReadBudget
    from runtime.workflows.sequential_logical_audit import DOMAINS, initial_position
    from runtime.workflows.sequential_source_pages import _page
    from runtime.workflows.sequential_view_history import view_history
    from scripts.workflow_logical_audit_cases import _page as audit_page

    batch = runs(f)
    draft = batch[0]
    assert (draft['state'], draft['progress'], draft['terminal_outcome']) == STATES[name]
    assert draft['engine_version'] == 2 and len(batch) == (2 if name == 'held' else 1)
    ids = {r['id'] for r in batch}
    assert set(full(f).run_ids) == ids
    assert {r[0] for r in f.conn.execute('SELECT run_id FROM workflow_seq_source_memberships')} == ids
    with ns['s5reopen'](f) as conn:
        page = _page(conn, f.org, f.source.id, f.source.assigned_agent, f.source.current_session_id, 0, _ReadBudget())
        assert {r.run_id for r in page.runs} == {r['id'] for r in batch if r['state'] != 'finished'}
        assert page.next_cursor is None
        for run in batch:
            for kind, key, expected in (('task', f.source.id, ids), ('task', run['carrier_task_id'], {run['id']}),
                                        ('run', run['id'], {run['id']})):
                selected_page = view_history(conn, org_slug=ORG, kind=kind, selected=key, after='', budget=_ReadBudget())
                assert selected_page is not None and set(selected_page[1]) == expected and selected_page[2] is None
    for domain in DOMAINS:
        position = initial_position(domain)
        total = 0
        for _ in range(64):
            _, position, count = audit_page(f, domain, position)
            total += count
            if position == initial_position(domain):
                break
        else:
            raise AssertionError(('incomplete audit', name, domain))
        if domain == 'events':
            assert total == sum(r['event_count'] for r in batch)
        if domain == 'runs':
            assert total == len(batch)


def resume(ns: dict, f: Any, visit: dict) -> None:
    from runtime.orchestrator.task_pause import _invocation

    job_owner(f)
    f.sid = visit['session_id']
    assert f.db.get_job('JOB-001').task_id == f.task_id
    assert f.db.get_job('JOB-001').status.value == 'pending'
    assert json.loads(f.db.get_task(f.task_id).blocked_on_job_ids) == ['JOB-001']
    ns['visit_job_finish'](f, 'JOB-001')
    for future in tuple(getattr(f.org, '_sequential_job_wakes', ())):
        future.result(12)
    assert f.db.get_job('JOB-001').status.value == 'completed'
    assert f.db.get_job('JOB-001').exit_code == 0
    f.token = _invocation.set(None)
    try:
        ns['visit_job_resume'](f)
        assert f.sid != visit['session_id']
        from runtime.daemon.routes.tasks import CompletionBody, submit_completion
        summary = _bytes(dict(format='workflow-sequential-callback@2', outcome='produced',
            content_base64=base64.b64encode(b'Original job completed').decode(), findings=[])).decode()
        assert f.call(submit_completion(f.task_id, CompletionBody(session_id=f.sid, agent=f.agent,
            status='completed', confidence=80, output_summary=summary), f.org)) == {'ok': True}
        ns['visit_job_close'](f)
    finally:
        _invocation.reset(f.token)
    assert f.conn.execute("SELECT count(*) FROM audit_log WHERE action='workflow_sequential_job_wait_resumed'").fetchone()[0] == 1
    assert f.db.get_job('JOB-001').exit_code == 0


async def sweep(ns: dict, f: Any, name: str) -> None:
    from runtime.daemon.__main__ import discover_completed_workflow_handoffs
    from runtime.daemon.routes.tasks import pause_task, resume_task, TaskPauseControlRequest
    from runtime.workflows.sequential_settlement import sweep_sequential, _page

    def queue() -> list:
        return ns['s6queue'](f)

    def lose_queue() -> None:
        while not f.queue._queue.empty():
            f.queue._queue.get_nowait()

    def business() -> dict:
        return business_rows(inventory(ns, f)[0])

    before = business()
    run = runs(f)[0]
    visit = dict(f.conn.execute('SELECT * FROM workflow_seq_visits WHERE run_id=? ORDER BY ordinal', (run['id'],)).fetchone())
    task = visit['task_id']
    candidates, more = _page(f.org, '')
    assert not more and {r['run_id'] for r in candidates} == {r['id'] for r in runs(f) if r['state'] == 'running'}
    if name in ('source', 'queued'):
        assert visit['selected'] and visit['session_id'] is None and f.db.get_task(task).status.value == 'pending'
    if name == 'bound':
        assert visit['session_id'] == f.db.get_task(task).current_session_id and visit['session_id']
        assert candidates[0]['result_id'] is None and candidates[0]['terminal'] is None
    if name in ('result', 'cancelling'):
        assert candidates[0]['result_id'] and candidates[0]['terminal'] and not candidates[0]['outer']
    log = io.StringIO()
    handler = logging.StreamHandler(log)
    logger = logging.getLogger('happyranch.workflows.sequential_settlement')
    logger.addHandler(handler)
    try:
        await discover_completed_workflow_handoffs(SimpleNamespace(orgs_snapshot=lambda: {ORG: f.org}, queue=f.queue))
        assert not queue(), (name, queue())
        await asyncio.to_thread(f.org.orchestrator._workflow_continuation.rediscover, queue=f.queue, diagnostics=False)
        if name == 'queued':
            assert queue() == [task], queue()
        lose_queue()
        for _ in range(2):
            await sweep_sequential(f.org, f.queue)
        assert (task in queue()) == (name == 'queued'), (name, queue())
        current = business()
        assert current == before, (name, [k for k in current if current[k] != before[k]])
        if name in ('result', 'cancelling'):
            failures = [line for line in log.getvalue().splitlines() if 'sweep_failed' in line]
            assert len(failures) == 3 and all('task=' + task in line and 'cause=history_invalid' in line
                                              for line in failures), failures
            assert 'publication_failed' not in log.getvalue() and 'observation_incomplete' not in log.getvalue()
            print(name, 'before outer', failures[0])
            log.seek(0)
            log.truncate()
        if name == 'source':
            ns['s5release'](f)
            assert queue() == [task]
        if name == 'queued':
            lose_queue()
            root = f.db._task_pause_store.root_uncommitted(task)['id']
            assert (await pause_task(root, TaskPauseControlRequest(expected_generation=0), f.org))['changed']
            await sweep_sequential(f.org, f.queue)
            from runtime.infrastructure.task_pause_controls import PauseControlError
            try:
                await asyncio.to_thread(f.dispatcher.queue_started, task)
            except PauseControlError as exc:
                assert exc.detail['code'] == 'root_paused'
            else:
                raise AssertionError('paused visit acquired a preparation')
            assert not f.db._task_pause_store.live_for_task(task)
            assert (await resume_task(root, TaskPauseControlRequest(expected_generation=1), f.org))['changed']
            lose_queue()
            await sweep_sequential(f.org, f.queue)
            assert queue() == [task]
        if name == 'held':
            sibling = runs(f)[1]
            active = ns['s4row'](f, 'workflow_seq_visits', sibling['active_visit_id'])
            assert active['node_id'] == 'review' and active['task_id'] in queue()
            assert run['held_event_id'] and f.source.id in queue()
        if name == 'job':
            await asyncio.to_thread(resume, ns, f, visit)
        if name in ('result', 'cancelling'):
            ns['s4outer'](f, visit['id'])
        if name in ('job', 'result', 'cancelling'):
            await sweep_sequential(f.org, f.queue)
            advanced = runs(f)[0]
            assert advanced['id'] == run['id']
            if name == 'cancelling':
                assert advanced['terminal_outcome'] == 'cancelled'
                assert queue().count(f.source.id) == 1
                assert f.conn.execute('SELECT count(*) FROM workflow_seq_inbox WHERE initiator_task_id=?',
                                      (f.source.id,)).fetchone()[0] == 1
            else:
                assert advanced['visit_count'] == 2 and advanced['progress'] == 'queued'
                active = ns['s4row'](f, 'workflow_seq_visits', advanced['active_visit_id'])
                assert active['node_id'] == 'review' and active['task_id'] in queue()
            settled = business()
            await sweep_sequential(f.org, f.queue)
            assert business() == settled
            if name == 'job':
                await asyncio.to_thread(approve, ns, f, active)
                await sweep_sequential(f.org, f.queue)
                assert runs(f)[0]['terminal_outcome'] == 'completed'
                assert f.db.get_job('JOB-001').exit_code == 0
                assert f.conn.execute("SELECT content_bytes FROM workflow_seq_outputs WHERE slot='document'").fetchone()[0] == b'Original job completed'
        if name in ('complete', 'cancelled'):
            assert not f.dispatcher.notify_queued(task, f.queue) and task not in queue()
        full(f)
    finally:
        logger.removeHandler(handler)
        print(name, 'sweep', log.getvalue()[:500], flush=True)
    assert not any(bad in log.getvalue() for bad in ('publication_failed', 'observation_incomplete', 'initiator_unavailable'))
    assert 'sweep_failed' not in log.getvalue()


async def incomplete_membership(ns: dict) -> None:
    from runtime.infrastructure.db.tasks import RetryClaim
    from runtime.workflows.sequential_start import prepare_generic_batch, admit_batch_uncommitted
    from scripts.workflow_run_write_cases import _damage

    async with ns['dr_fixture']() as f:
        batch = await ns['dr_start'](f, (DRAFT, CODING))
        decision = _bytes(f.original_callback[2])
        source = RetryClaim.from_task(f.source, result_row_id=batch[0]['source_result_id'])
        del f.compiled, f.catalog
        with isolated():
            captures = prepare_generic_batch(f.org, decision=decision, source=source)
            authority = f.org.workflow_authority

            def replay_batch() -> tuple:
                before = inventory(ns, f)
                try:
                    # Lease acquisition and release flank the replay transaction.
                    with authority.admission_writer(captures[0].authority) as writer, unchanged(ns, f):
                        return admit_batch_uncommitted(writer, f.db, org_slug=ORG, source=source, decision=decision,
                            captures=captures, authority=authority, remaining=0)
                finally:
                    assert inventory(ns, f) == before

            assert [ids.run_id for ids in replay_batch()] == [r['id'] for r in batch]
            # A private corrupt reference leaves only one member under the
            # original result. Do not remove a run, membership or audit row.
            with closing(sqlite3.connect(f.db.path)) as broken:
                _damage(broken, 'workflow_seq_source_memberships',
                    'UPDATE workflow_seq_source_memberships SET source_result_id=999 WHERE run_id=?', (batch[1]['id'],))
            refused(replay_batch, 'workflow_seq_start_operation_conflict')


def approve(ns: dict, f: Any, visit: dict) -> None:
    from runtime.daemon.routes.tasks import CompletionBody, submit_completion
    from runtime.orchestrator.task_pause import _invocation

    f.task_id, f.agent = visit['task_id'], visit['principal']
    f.owner = f.dispatcher.queue_started(f.task_id)
    inv = f.invocation = f.owner['invocation']
    f.sid = inv.session_id
    inv.publish_binding = lambda: f.org.sessions._set_active_locked(
        f.task_id, f.agent, f.sid, org_slug=ORG, recovery=False)
    assert inv.commit()
    token = _invocation.set(inv)
    try:
        summary = _bytes(dict(format='workflow-sequential-callback@2', outcome='APPROVE',
            content_base64=base64.b64encode(b'{"verdict":"reported"}').decode(), findings=[])).decode()
        assert f.call(submit_completion(f.task_id, CompletionBody(session_id=f.sid, agent=f.agent,
            status='completed', confidence=80, output_summary=summary), f.org)) == {'ok': True}
        ns['visit_job_close'](f)
    finally:
        _invocation.reset(token)


async def old_bindings(ns: dict) -> None:
    for _, raw in ns['pinned_assignment_exports']():
        with closing(sqlite3.connect(':memory:')) as frozen:
            frozen.executescript(raw.decode())
            db = frozen.serialize()
        with restored(ns, dict(db=base64.b64encode(db), digest=sha256(db).hexdigest())) as f:
            # The old SQL authority differs from this fixture. Publish
            # this private home's authority before measuring read-only GETs.
            f.org.workflow_authority.publish_current(publisher='private-pinned-bindings')
            with unchanged(ns, f):
                assert len(full(f).run_ids) == 2
                for identity in (DRAFT, CODING):
                    saved = f.conn.execute('SELECT * FROM workflow_seq_settings WHERE definition_identity=? '
                                           'ORDER BY generation', (identity,)).fetchall()
                    assert [s['generation'] for s in saved] == [1, 2]
                    for row in saved:
                        assert json.loads(row['snapshot_bytes'])['bindings']
                        assert sha256(row['snapshot_bytes']).hexdigest() == row['snapshot_digest']
                    path = VIEW + 'settings?definition_identity=' + identity
                    latest = (await ns['setup_request'](f, 'GET', path)).json()
                    assert 'bindings' not in latest['snapshot'] and latest['generation'] == 2
                    assert latest['snapshot_digest'] == saved[1]['snapshot_digest']
