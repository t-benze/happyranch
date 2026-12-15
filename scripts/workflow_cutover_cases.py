"""THR-436 fresh admission and installed work in the private schema venue."""
from __future__ import annotations

import asyncio
import base64
from contextlib import closing
from hashlib import sha256
import json
import lzma
from pathlib import Path
import sqlite3
import tempfile
import time
from typing import Any
from unittest.mock import patch

from runtime.daemon.coding_startup_validation import CodingStartupValidation, require_ready
from runtime.daemon.workflow_setup_status import _current_layout
from runtime.infrastructure.db.tasks import RetryClaim
from runtime.models import TaskRecord
from runtime.workflows.sequential_assignments import AssignmentCapture, parse_assignment_start, resolve_assignments
from runtime.workflows.sequential_definition import SequentialContractError
from runtime.workflows.sequential_engine import admit_uncommitted, _prepare_generic_admission
from runtime.workflows.sequential_history import _ReadBudget, _bytes, read_sequential_history
from runtime.workflows.sequential_run_validation import _original_pins, _selected_layout
from runtime.workflows.sequential_settings import AdmissionCommand, GenericSettingsCommand, _inspect
from runtime.workflows.sequential_settlement import sweep_sequential
from runtime.workflows.sequential_start import admit_batch_uncommitted, prepare_generic_batch, _policy
from runtime.workflows.sequential_views import _project
from scripts.workflow_author_document_cases import PATH, request
from scripts.workflow_authoring_cases import ORG, historical, refused, retire
from scripts.workflow_pending_layout_cases import _classic_fixture
from scripts.workflow_pin_history_cases import CODING, DRAFT, VIEW, inventory, runs, unchanged, business_rows, rows

MISSING = 'sequential_release_unavailable'
CONFLICT = 'sequential_definition_conflict'


def original() -> dict:
    raw = lzma.decompress(Path('scripts/fixtures/workflow-cutover.json.xz').read_bytes())
    assert sha256(raw).hexdigest() == 'ba1c4fb26613e2865f673f154513b02efe9f7a150ab64c31e83d166492eeaf59'
    data = json.loads(raw)
    assert data['writer'] == '4765757aff0c389fb4bb13313bcedc0af538e62a'
    return data


def checkpoint(name: str) -> bytes:
    return base64.b64decode(original()['samples'][name])


def installed_definition() -> tuple:
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / 'unsaved.db'
        path.write_bytes(checkpoint('unsaved'))
        with closing(sqlite3.connect(path)) as conn:
            row, = conn.execute('SELECT * FROM workflow_seq_definitions WHERE identity=?', (DRAFT,))
            return row


async def cutover(ns: dict) -> None:
    pins = [(CODING, 2), (CODING, 3)]
    # Earlier marker-2 layouts lack retirement storage. Validate the
    # exact historical definition at a compatible alternate ID.
    for installer in (_classic_fixture, historical):
        with patch.dict(ns, initialize_fresh_org_database=installer):
            async with ns['seq_fixture'](configured=False) as f:
                assert not f.conn.execute("SELECT 1 FROM sqlite_schema WHERE name='workflow_seq_retirements'").fetchone()
                assert not f.conn.execute('SELECT 1 FROM workflow_seq_definitions WHERE identity=?', (DRAFT,)).fetchone()
                row = list(installed_definition())
                columns = [r[1] for r in f.conn.execute('PRAGMA table_info(workflow_seq_definitions)')]
                row[columns.index('id')] = 'alternate-draft'
                f.conn.execute('INSERT INTO workflow_seq_definitions VALUES ('+','.join('?' for _ in row)+')', row)
                f.conn.commit()
                for _ in range(2):
                    info = Path(f.db.path).stat()
                    owner = CodingStartupValidation(Path(f.db.path), ORG, (info.st_dev, info.st_ino))
                    with unchanged(ns, f):
                        owner.validate()
                        owner.finish(f.org)
                        status = _current_layout(f.root.parent.parent, ORG, time.monotonic()+1)
                        assert status == dict(state='installed_verified', reason='registered')
                        public = (await ns['setup_request'](f, 'GET', VIEW+'definitions')).json()
                        assert [(d['pin']['identity'], d['pin']['version']) for d in public['definitions']] == pins
                        direct = (await ns['setup_request'](f, 'GET', VIEW+'definitions/alternate-draft')).json()
                        assert direct['pin']['definition_digest'] == ns['DR_DIGEST']
                        await ns['dr_read'](f, selector=DRAFT+'@1', status=409, code=MISSING)
                        member = original()['decision']['workflows'][0]
                        save = dict(format='workflow-sequential-settings-put@2', operation_key='no-retirement',
                                    expected_generation=0, definition=member['definition'], limits=member['lower_limits'])
                        await ns['setup_put'](f, save, expected=409, code=CONFLICT)
                print('repeat recovery alternate ID', installer.__name__, flush=True)
    for name in ('unsaved', 'disabled', 'allowed', 'mixed'):
        raw = checkpoint(name)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'prior.db'
            path.write_bytes(raw)
            with closing(sqlite3.connect(path)) as prior:
                expected = business_rows(rows(prior))
        for _ in range(2):
            async with ns['seq_fixture'](cutover=raw) as f:
                require_ready(f.db)
                assert business_rows(rows(f.conn)) == expected
                info = Path(f.db.path).stat()
                owner = CodingStartupValidation(Path(f.db.path), ORG, (info.st_dev, info.st_ino))
                with unchanged(ns, f):
                    owner.validate()
                    owner.finish(f.org)
                    status = _current_layout(f.root.parent.parent, ORG, time.monotonic()+1)
                    assert status == dict(state='installed_verified', reason='registered')
                    history = read_sequential_history(f.conn, expected_org_slug=ORG)
                    complete = _project(f.conn, f.org, 'setup-definitions', None, None, _ReadBudget(), history)
                    public = (await ns['setup_request'](f, 'GET', VIEW+'definitions')).json()
                    assert [(d.pin.identity, d.pin.version) for d in complete.definitions] == pins
                    assert [(d['pin']['identity'], d['pin']['version']) for d in public['definitions']] == pins
                    key = f.conn.execute('SELECT id FROM workflow_seq_definitions WHERE identity=?', (DRAFT,)).fetchone()[0]
                    direct = (await ns['setup_request'](f, 'GET', VIEW+'definitions/'+key)).json()
                    assert direct['pin']['definition_digest'] == ns['DR_DIGEST']
                    await request(f, PATH+'workflows/'+key, status=404, code='workflow_not_found')
                    page = await request(f, PATH+'workflows')
                    coding, = page['workflows']
                    assert coding['identity'] == CODING and page['next_after'] is None
                raw = f.conn.serialize()
        print('repeat load and recovery', name, flush=True)

    async with ns['seq_fixture'](cutover=checkpoint('allowed')) as f:
        sid = f.source.current_session_id
        old = original()['context']
        current = (await ns['dr_read'](f)).json()
        assert current == dict(old, definitions=[d for d in old['definitions'] if d['selector'] == CODING+'@3'])
        await ns['dr_read'](f, selector=DRAFT+'@1', status=409, code=MISSING)
        await ns['dr_read'](f, params=[('session_id', sid), ('definitions', CODING+'@3'),
                            ('definitions', DRAFT+'@1')], status=409, code=MISSING)
        await ns['dr_compose'](f, (DRAFT, CODING), error='sequential_start_context_refused:409:'+MISSING)
        await ns['dr_compose'](f, (DRAFT, CODING), old_context=old, error='sequential_compose_unavailable')
        await request(f, PATH+'retire', retire(coding))
        assert (await ns['dr_read'](f)).json()['definitions'] == []
        page = (await ns['dr_read'](f, params={'session_id': sid, 'index': '1'})).json()
        assert page['entries'] == [] and page['next_after'] is None
        assert (await request(f, PATH+'workflows'))['workflows'] == []


async def settings(ns: dict) -> None:
    member = original()['decision']['workflows'][0]
    for name, generation in (('absent', 0), ('unsaved', 0), ('disabled', 1), ('allowed', 2)):
        raw = None if name == 'absent' else checkpoint(name)
        async with ns['seq_fixture'](configured=False, cutover=raw) as f:
            save = dict(format='workflow-sequential-settings-put@2', operation_key='fresh-save',
                        expected_generation=generation, definition=member['definition'], limits=member['lower_limits'])
            for body in (save, ns['setup_admission'](save, 'fresh-allow', generation),
                         ns['setup_admission'](save, 'fresh-disable', generation, 'Disabled')):
                before = inventory(ns, f)
                response = await ns['setup_put'](f, body, expected=409, code=CONFLICT)
                assert response.json() == {'detail': {'code': CONFLICT}}
                assert inventory(ns, f) == before
                # Enter the real writer independently of the HTTP read precheck.
                model = GenericSettingsCommand if body is save else AdmissionCommand
                command = model.model_validate_json(_bytes(body))
                authority = f.org.workflow_authority
                capture = authority.capture_admission()
                with authority.admission_writer(capture) as conn, unchanged(ns, f):
                    refused(lambda: _inspect(conn, f.org, capture, _ReadBudget(), time.monotonic()+5,
                        command.operation_key, command, command.format), CONFLICT)
                assert inventory(ns, f) == before
                print(name, body['operation_key'], response.status_code, response.text, 'and writer', flush=True)


def inner(ns: dict, f: Any, decision: dict) -> None:
    # Model a prior native result without membership. No public command is
    # retried as a new admission and the original result must remain unchanged.
    key = f.source.current_session_id
    result = f.conn.execute('INSERT INTO task_results(task_id,agent,session_id,status,created_at,decision_json) '
        'VALUES (?,?,?,?,?,?)', (f.source.id, f.source.assigned_agent, key, 'completed',
                                 f.source.created_at.isoformat(), _bytes(decision).decode())).lastrowid
    f.conn.commit()
    claim = RetryClaim.from_task(f.source, result_row_id=result)
    authority = f.org.workflow_authority
    capture = authority.capture_admission()
    remaining = _policy(f.org, claim)
    assignments = []
    for item in decision['workflows']:
        start = _bytes(item)
        command = parse_assignment_start(start)
        compiled = f.catalog[command.definition.identity]
        resolved = resolve_assignments(compiled, command, capture=capture, org_slug=ORG, team=claim.team)
        assignments.append(AssignmentCapture(capture, start, _bytes(resolved)))
    before = inventory(ns, f)
    refused(lambda: prepare_generic_batch(f.org, decision=_bytes(decision), source=claim), MISSING)
    with authority.admission_writer(capture) as conn, unchanged(ns, f):
        saved = f.settings[DRAFT]
        pins = _original_pins(conn, _selected_layout(conn, _ReadBudget()), org_slug=ORG,
            definition_id=saved['definition_id'], settings_id=saved['id'], budget=_ReadBudget())
        compiled, setting, snapshot = pins
        assert snapshot.admission == 'Allowed' and setting['generation'] == 2
        carrier = TaskRecord(id='TASK-001', parent_task_id=claim.task_id, assigned_agent=claim.assigned_agent,
                             team=claim.team, task_type='subtask', brief='Private carrier')
        visit = TaskRecord(id='TASK-002', parent_task_id=carrier.id, assigned_agent='s3_author',
                           team=claim.team, task_type='subtask', brief='Private visit')
        draft = assignments[-1]
        params = dict(org_slug=ORG, compiled=compiled, settings_row=setting, start=draft.start_bytes,
                      source=claim, carrier_task=carrier, visit_task=visit, original_limits=snapshot.limits,
                      authority=authority)
        refused(lambda: admit_uncommitted(conn, f.db, capture=draft, **params), MISSING)
        refused(lambda: _prepare_generic_admission(conn, f.db, capture=capture, assignments=draft,
                budget=_ReadBudget(), pins=pins, **params), MISSING)
        refused(lambda: admit_batch_uncommitted(conn, f.db, org_slug=ORG, source=claim,
                decision=_bytes(decision), captures=tuple(assignments), authority=authority, remaining=remaining), MISSING)
    assert inventory(ns, f) == before
    print('unadmitted result, preparation, single, preselected and batch writers refused', flush=True)


async def writers(ns: dict) -> None:
    stale = original()['decision']
    draft, coding = stale['workflows']
    supported = [dict(coding, operation_key=f'fresh-{i}') for i in range(8)]
    async with ns['seq_fixture'](cutover=checkpoint('allowed')) as f:
        assert not runs(f)
        before = inventory(ns, f)
        await ns['dr_post'](f, stale, status=409, code=MISSING)
        await ns['dr_post'](f, dict(stale, workflows=[dict(draft, operation_key='single')]), status=409, code=MISSING)
        for i in (0, 3, 7):
            members = supported.copy()
            members[i] = dict(draft, operation_key=f'fresh-{i}')
            await ns['dr_post'](f, dict(stale, workflows=members), status=409, code=MISSING)
            await sweep_sequential(f.org, f.queue)
            assert inventory(ns, f) == before
            print('refused member', i+1, 'of 8, unchanged after sweep', flush=True)
        await ns['dr_start'](f, (CODING,)*8, decision=dict(stale, workflows=supported))
    async with ns['seq_fixture'](cutover=checkpoint('allowed')) as f:
        inner(ns, f, dict(stale, workflows=[coding, draft]))


async def mixed(ns: dict) -> None:
    async with ns['installed_run']() as f:
        visit, _ = await ns['dr_visit'](f, f.admitted['id'], 'BLOCK', positive=False)
        await f.sid('await-outer')
        before = inventory(ns, f)
        # The existing ASGI control path propagates the reducer refusal.
        # Assert the exact cause and rollback separately from Start's wire code.
        try:
            await ns['dr_post'](f, dict(action='workflow_control', workflow=ns['s4command'](f, 'retry')))
        except SequentialContractError as exc:
            assert str(exc) == 'run_not_held'
        else:
            raise AssertionError('replaced an unsettled original visit')
        assert inventory(ns, f) == before
        ns['s4outer'](f, visit['id'])
        await sweep_sequential(f.org, f.queue)
        assert runs(f)[0]['state'] == 'held'
        await ns['dr_post'](f, dict(action='workflow_control', workflow=ns['s4command'](f, 'retry')))
        assert runs(f)[0]['recovery_count'] == 1
        print('retry refused before original settlement and accepted after hold', flush=True)
    for first in (0, 1):
        async with ns['seq_fixture'](cutover=checkpoint('mixed')) as f:
            batch = runs(f)
            draft, coding = batch
            assert [json.loads(r['start_bytes']) for r in batch] == original()['decision']['workflows']
            await ns['dr_visit'](f, draft['id'], 'BLOCK', findings=['Original issue'])
            assert ns['dr_select'](f, draft['id'])['state'] == 'held'
            await f.sid('after-cutover')
            f.ids = ns['dr_ids_for_stopped'](f, draft['id'])
            await ns['dr_post'](f, dict(action='workflow_control', workflow=ns['s4command'](f, 'retry')))
            assert ns['dr_select'](f, draft['id'])['recovery_count'] == 1
            await ns['dr_finish'](f, batch[first]['id'])
            assert f.db.get_task(f.source.id).status == 'in_progress' and 's5-parent' not in ns['s6queue'](f)
            await f.sid('one-finished')
            page = ns['s5page'](f, f.source.current_session_id)
            notice, = page['notifications']
            before = inventory(ns, f)
            later = [dict(item, operation_key='new-'+str(i)) for i, item in enumerate(original()['decision']['workflows'])]
            await ns['dr_post'](f, dict(action='workflow_start', workflows=later,
                consume_notifications=[notice['notification_id']]), status=409, code=MISSING)
            assert inventory(ns, f) == before
            await ns['dr_post'](f, dict(action='workflow_wait', run_ids=[batch[1-first]['id']],
                consume_notifications=[notice['notification_id']]))
            # The harness invokes visits directly. Drop their stale volatile
            # queue entries, then verify publication after the final return.
            while not f.queue._queue.empty():
                f.queue._queue.get_nowait()
            await ns['dr_finish'](f, batch[1-first]['id'])
            assert all(r['terminal_outcome'] == 'completed' for r in runs(f))
            await asyncio.to_thread(f.org.orchestrator._workflow_continuation.rediscover, queue=f.queue, diagnostics=False)
            assert ns['s6queue'](f) == [f.source.id], ns['s6queue'](f)
            assert [r[0] for r in f.conn.execute('SELECT DISTINCT initiator_task_id FROM workflow_seq_inbox')] == [f.source.id]
            await ns['dr_done'](f)
            print('installed mixed return, first', first, flush=True)


async def run_cutover(ns: dict, case: str) -> None:
    await dict(cutover=cutover, settings=settings, writers=writers, mixed=mixed)[case](ns)
