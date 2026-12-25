"""D37 observations through real private SQLite, checkpoint and audit writers."""
from __future__ import annotations

import asyncio
from copy import deepcopy
from contextlib import nullcontext
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import sqlite3
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch

from runtime.daemon import workflow_logical_audit as worker
from runtime.workflows import sequential_logical_audit as pages
from scripts.workflow_run_baseline import _batch, _finish
from scripts.workflow_run_write_cases import _control, _damage

CASES = ('pending', 'rows', 'cas', 'checkpoint', 'retry', 'read_only', 'unavailable', 'cadence', 'attach',
         'semantic', 'semantic_resume', 'auxiliary', 'receipts', 'receipts_resume', 'settings', 'settings_resume',
         'ownership', 'ownership_resume', 'foreign', 'compatibility', 'sources', 'deliveries', 'sources_resume', 'sources_singleton', 'partition', 'partition_notification', 'partition_rescan', 'partition_sink', 'retry_bound')


def _root(f: object) -> Path:
    return Path(f.conn.execute('PRAGMA database_list').fetchone()[2]).parent


def _page(f: object, domain: str, position: dict | None = None, job: dict | None = None) -> tuple:
    return worker._page(_root(f), 'scratch', domain,
                        position or pages.initial_position(domain), job, time.monotonic() + 5)


def _fails(f: object, domain: str) -> None:
    try:
        _page(f, domain)
    except pages.PageFailure as exc:
        assert exc.job['kind'] == domain
    else:
        raise AssertionError('damaged ' + domain + ' page accepted')


def _table_digest(conn: sqlite3.Connection) -> str:
    tables = sorted(row[0] for row in conn.execute(
        "SELECT name FROM sqlite_schema WHERE type='table' AND name GLOB 'workflow_*'"))
    body = [(table, sorted(repr(tuple(row)) for row in conn.execute('SELECT * FROM ' + table))) for table in tables]
    return hashlib.sha256(repr(body).encode()).hexdigest()


def _replay_all(f: object, *, restart: bool = False) -> list[dict]:
    position = pages.initial_position('events')
    marks = []
    with tempfile.TemporaryDirectory(prefix='audit-semantic-restart-') as scratch:
        parent = os.open(scratch, os.O_RDONLY | os.O_DIRECTORY)
        try:
            for _ in range(128):
                _, position, _ = _page(f, 'events', position)
                marks.extend(deepcopy(position['marks']))
                if restart:
                    state = worker._initial()
                    state['positions']['events'] = position
                    worker._save(parent, state)
                    position = worker._load(parent)['positions']['events']
                    raw = Path(scratch, 'logical-checkpoint.json').read_bytes()
                    assert b'private' not in raw and b'output_summary' not in raw and b'findings' not in json.dumps(position).encode()
                if position == pages.initial_position('events'):
                    return marks
            raise AssertionError('semantic replay failed to finish finite captured history')
        finally:
            os.close(parent)


SEMANTIC = ('projection', 'transition', 'hold', 'control', 'assignment', 'counter', 'output')
AUXILIARY = ('wake_missing', 'wake_extra', 'visit_notification_missing', 'visit_notification_extra', 'output_native', 'control_receipt')


def _semantic(ns: dict, only: str | None = None) -> None:
    for damage in ((only,) if only else SEMANTIC):
        with ns['s5fixture'](admitted=False, recoveries=2) as f:
            _batch(ns, f, 'audit-semantic-' + damage)
            if damage in ('hold', 'control'):
                ns['s5release'](f)
                ns['s5hold'](f)
                if damage == 'control':
                    _control(ns, f, 'retry')
            else:
                _finish(ns, f)
            with patch.object(pages, 'PAGE_ROWS', 1):
                assert _replay_all(f, restart=True), 'healthy multi-page run was not replayed'
            if damage == 'projection':
                _damage(f.conn, 'workflow_seq_runs', 'UPDATE workflow_seq_runs SET recovery_count=recovery_count+1', ())
            elif damage in ('transition', 'hold', 'control'):
                event = f.conn.execute('SELECT id,event_bytes FROM workflow_seq_events ORDER BY sequence DESC LIMIT 1').fetchone()
                body = json.loads(event[1])
                if damage == 'transition':
                    body['decision']['reason'] = 'undeclared_outcome'
                elif damage == 'hold':
                    body['cause'] = 'assignee_unavailable'
                else:
                    body['before_counters']['events'] += 1
                raw = ns['s4bytes'](body)
                _damage(f.conn, 'workflow_seq_events', 'UPDATE workflow_seq_events SET event_bytes=?,event_digest=? WHERE id=?',
                    (raw, hashlib.sha256(raw).hexdigest(), event[0]))
            elif damage == 'assignment':
                _damage(f.conn, 'workflow_seq_assignments', 'UPDATE workflow_seq_assignments SET principal=? WHERE node_id=?',
                        ('s3_alt', 'develop'))
            elif damage == 'counter':
                _damage(f.conn, 'workflow_seq_node_counters', 'DELETE FROM workflow_seq_node_counters WHERE node_id=?', ('develop',))
            else:
                _damage(f.conn, 'workflow_seq_outputs', 'UPDATE workflow_seq_outputs SET recipients_bytes=?', (ns['s4bytes'](dict(roles=['manager'])),))
            try:
                with patch.object(pages, 'PAGE_ROWS', 1):
                    _replay_all(f, restart=True)
            except pages.PageFailure:
                pass
            else:
                raise AssertionError('semantic ' + damage + ' damage was accepted')
            print('PASS audit semantic damage', damage, 'healthy keeper + multi-page rejection', flush=True)


def _semantic_resume(ns: dict) -> None:
    from runtime.workflows import sequential_logical_replay as replay
    with ns['s4fixture'](events=16, recovery=True) as f:
        # Six genuine transitions, including a revision and a held replacement.
        for index, outcome in enumerate(('ready', 'revise', 'pause')):
            visit = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['active_visit_id']
            summary = json.loads(ns['s4bsummary'](outcome))
            if index == 0:
                summary['findings'] = ['private checkpoint finding']
            ns['s4closed'](f, visit, summary=ns['s4bytes'](summary).decode(), terminal='success')
            ns['s4baccept'](f, visit)
        ns['s4apply'](f, ns['s4command'](f))
        for _ in range(3):
            visit = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)['active_visit_id']
            ns['s4closed'](f, visit, summary=ns['s4bsummary'](), terminal='success')
            ns['s4baccept'](f, visit)
        expected = f.conn.execute('SELECT event_count FROM workflow_seq_runs').fetchone()[0]
        results = []
        original = replay._generic_control_replay
        for width, restart in ((16, False), (1, True), (2, True)):
            calls = []
            def observed(*args: object, **kwargs: object) -> dict:
                result = original(*args, **kwargs)
                calls.append((kwargs['complete'], len(kwargs['data']['workflow_seq_events']), result))
                return result
            with patch.object(pages, 'PAGE_ROWS', width), patch.object(replay, '_generic_control_replay', side_effect=observed):
                try:
                    _replay_all(f, restart=restart)
                except pages.PageFailure as exc:
                    raise AssertionError('healthy semantic replay failed width=' + str(width)) from exc
            assert sum(size for _, size, _ in calls) == expected, 'replayed prefix or omitted page'
            assert sum(complete for complete, _, _ in calls) == 1, 'partial page finalized'
            assert calls[-1][0], 'last page never checked projections'
            results.append(calls[-1][2])
        assert results[0] == results[1] == results[2], 'restarted reducer differs from scratch'
        with patch.object(pages, 'PAGE_ROWS', 1):
            _, legacy, _ = _page(f, 'events')
            legacy['marks'][0].pop('replay')
            legacy['marks'][0].pop('closure')
            try:
                _, restarted, _ = _page(f, 'events', legacy)
            except pages.PageFailure as exc:
                raise AssertionError('legacy chain-only continuation did not restart') from exc
            assert restarted['marks'][0]['sequence'] == 1, 'inherited chain-only semantic coverage'
        # A changed dependency without a new event must also remain incomplete.
        with patch.object(pages, 'PAGE_ROWS', 1):
            _, position, _ = _page(f, 'events')
            _damage(f.conn, 'workflow_seq_visits', 'UPDATE workflow_seq_visits SET input_selection_digest=? WHERE ordinal=1', ('0' * 64,))
            try:
                _page(f, 'events', position)
            except pages.PageFailure as exc:
                assert exc.reason == 'incomplete_run_changed'
            else:
                raise AssertionError('changed closure was spliced into semantic replay')
        print('PASS audit semantic restart equals scratch, exactly-once event reduction, final-only projection, closure change incomplete', flush=True)
    for phase in ('queued', 'held', 'cancel_pristine', 'cancel_launched', 'cancel_finished', 'native_cancel'):
        with ns['s4fixture'](recovery=True) as f:
            if phase in ('held', 'cancel_launched', 'cancel_finished'):
                ns['s4closed'](f, f.ids.visit_id)
            if phase == 'held':
                ns['s4hold'](f)
            elif phase.startswith('cancel_'):
                ns['s4apply'](f, ns['s4command'](f, 'cancel'))
                if phase == 'cancel_finished':
                    from runtime.workflows.sequential_control import finish_cancellation_uncommitted
                    run = ns['s4row'](f, 'workflow_seq_runs', f.ids.run_id)
                    capture = f.org.workflow_authority.capture_admission()
                    with f.org.workflow_authority.admission_writer(capture) as conn:
                        finish_cancellation_uncommitted(conn, f.db, org_slug='scratch',
                            run_id=f.ids.run_id, expected_cas=run['cas'], compiled=f.compiled,
                            authority=f.org.workflow_authority, capture=capture)
            elif phase == 'native_cancel':
                from runtime.workflows.sequential_control import native_cancel_fence_uncommitted
                capture = f.org.workflow_authority.capture_admission()
                with f.org.workflow_authority.admission_writer(capture) as conn:
                    native_cancel_fence_uncommitted(conn, f.db, org_slug='scratch',
                        run_id=f.ids.run_id, compiled=f.compiled, authority=f.org.workflow_authority,
                        capture=capture, origin='founder_cancel', deadline=time.monotonic() + 5)
            results = []
            original = replay._generic_control_replay
            for width in (16, 1):
                calls = []
                def captured(*args: object, **kwargs: object) -> dict:
                    state = original(*args, **kwargs)
                    if kwargs['complete']:
                        calls.append(state)
                    return state
                with patch.object(pages, 'PAGE_ROWS', width), patch.object(replay, '_generic_control_replay', side_effect=captured):
                    _replay_all(f, restart=True)
                assert len(calls) == 1, (phase, 'partial replay was finalized')
                results.append(calls[0])
            assert results[0] == results[1], (phase, 'restart projection differs from scratch')
            print('PASS audit lifecycle checkpoint equivalence', phase, flush=True)


def _auxiliary(ns: dict, only: str | None = None) -> None:
    for damage in ((only,) if only else AUXILIARY):
        with ns['s5fixture'](admitted=False, recoveries=1) as f:
            _batch(ns, f, 'audit-aux-' + damage)
            if damage == 'control_receipt':
                ns['s5release'](f)
                ns['s5hold'](f)
                _control(ns, f, 'retry')
            else:
                _finish(ns, f)
            _replay_all(f)
            if damage == 'wake_missing':
                f.conn.execute('PRAGMA foreign_keys=OFF')
                try:
                    _damage(f.conn, 'workflow_seq_inbox', 'DELETE FROM workflow_seq_inbox', ())
                finally:
                    f.conn.execute('PRAGMA foreign_keys=ON')
            elif damage == 'wake_extra':
                row = f.conn.execute('SELECT * FROM workflow_seq_inbox').fetchone()
                admitted = f.conn.execute("SELECT id FROM workflow_seq_events WHERE kind='admitted'").fetchone()[0]
                f.conn.execute('INSERT INTO workflow_seq_inbox VALUES (?,?,?,?,?,?,?)',
                    (row[0], 'extra-wake', row[2], row[3], admitted, row[5], row[6]))
                f.conn.commit()
            elif damage == 'visit_notification_missing':
                _damage(f.conn, 'workflow_seq_outbox', "DELETE FROM workflow_seq_outbox WHERE kind='visit_queued'", ())
            elif damage == 'visit_notification_extra':
                row = f.conn.execute('SELECT * FROM workflow_seq_outbox').fetchone()
                raw = ns['s4bytes'](dict(format='workflow-sequential-notification-storage@1', notification_id='extra-return',
                    event_id=row[2], run_id=row[1], visit_id=None, task_id=f.source.id, kind='run_return'))
                f.conn.execute('INSERT INTO workflow_seq_outbox VALUES (?,?,?,?,?,?,?,?)',
                    ('extra-return', row[1], row[2], 'run_return', None, f.source.id, raw, hashlib.sha256(raw).hexdigest()))
                f.conn.commit()
            elif damage == 'output_native':
                _damage(f.conn, 'workflow_seq_outputs', 'UPDATE workflow_seq_outputs SET task_id=?', (f.source.id,))
            else:
                raw = ns['s4bytes'](dict(format='workflow-sequential-control-receipt@2', run_id=f.ids.run_id,
                    event_id='foreign', new_visit_id=None, new_task_id=None))
                _damage(f.conn, 'workflow_seq_controls', 'UPDATE workflow_seq_controls SET receipt_bytes=?,receipt_digest=?',
                        (raw, hashlib.sha256(raw).hexdigest()))
            try:
                _replay_all(f)
            except pages.PageFailure:
                pass
            else:
                raise AssertionError('auxiliary ' + damage + ' damage was accepted')
            print('PASS audit auxiliary', damage, 'healthy keeper + rejection', flush=True)


RECEIPTS = ('missing', 'extra', 'outside_page', 'substitution', 'identity', 'native', 'page', 'orphan')


def _receipts(ns: dict, only: str | None = None) -> None:
    for damage in ((only,) if only else RECEIPTS):
        with ns['s5fixture'](admitted=False) as f:
            _batch(ns, f, 'audit-receipts')
            _finish(ns, f)
            _batch(ns, f, 'audit-receipts-second')
            _finish(ns, f)
            sid = 'audit-receipt-session'
            ns['s5newsession'](f, sid)
            page = ns['s5page'](f, sid, write=True)
            keys = [row['notification_id'] for row in page['notifications']]
            assert len(keys) == 2
            result, _ = ns['s5consume'](f, sid, dict(action='workflow_wait', consume_notifications=keys[:1]), lambda: dict(wait=True))
            assert _page(f, 'consumption_receipts')[2] == 1
            assert _page(f, 'consumed_notifications')[2] == 1
            receipt = f.conn.execute('SELECT id FROM workflow_seq_consumption_receipts').fetchone()[0]
            domain = 'consumption_receipts'
            if damage == 'missing':
                _damage(f.conn, 'workflow_seq_consumed_notifications', 'DELETE FROM workflow_seq_consumed_notifications', ())
            elif damage == 'extra':
                _damage(f.conn, 'workflow_seq_consumed_notifications', 'INSERT INTO workflow_seq_consumed_notifications VALUES (?,?,?,?)',
                    (f.source.id, keys[1], sid, receipt))
            elif damage == 'outside_page':
                # A later genuine wake never appeared in this immutable SID page.
                _batch(ns, f, 'audit-receipt-undelivered')
                _finish(ns, f)
                extra = f.conn.execute('SELECT notification_id FROM workflow_seq_inbox WHERE notification_id NOT IN (?,?)', tuple(keys)).fetchone()[0]
                f.conn.execute('PRAGMA foreign_keys=OFF')
                try:
                    _damage(f.conn, 'workflow_seq_consumed_notifications', 'INSERT INTO workflow_seq_consumed_notifications VALUES (?,?,?,?)',
                        (f.source.id, extra, sid, receipt))
                finally:
                    f.conn.execute('PRAGMA foreign_keys=ON')
            elif damage == 'identity':
                body = json.loads(f.conn.execute('SELECT receipt_bytes FROM workflow_seq_consumption_receipts').fetchone()[0])
                body['result_id'] += 1
                raw = ns['s4bytes'](body)
                _damage(f.conn, 'workflow_seq_consumption_receipts', 'UPDATE workflow_seq_consumption_receipts SET receipt_bytes=?,receipt_digest=?',
                    (raw, hashlib.sha256(raw).hexdigest()))
            elif damage == 'substitution':
                _damage(f.conn, 'workflow_seq_consumed_notifications', 'UPDATE workflow_seq_consumed_notifications SET notification_id=?', (keys[1],))
            elif damage == 'native':
                _damage(f.conn, 'task_results', 'UPDATE task_results SET decision_json=? WHERE id=?',
                    (ns['s4bytes'](dict(action='workflow_wait', consume_notifications=[])).decode(), result))
            elif damage == 'page':
                f.conn.execute('PRAGMA foreign_keys=OFF')
                try:
                    _damage(f.conn, 'workflow_seq_inbox_deliveries', 'DELETE FROM workflow_seq_inbox_deliveries WHERE notification_id=?', (keys[0],))
                finally:
                    f.conn.execute('PRAGMA foreign_keys=ON')
            else:
                domain = 'consumed_notifications'
                f.conn.execute('PRAGMA foreign_keys=OFF')
                try:
                    _damage(f.conn, 'workflow_seq_consumption_receipts', 'DELETE FROM workflow_seq_consumption_receipts', ())
                finally:
                    f.conn.execute('PRAGMA foreign_keys=ON')
            _fails(f, domain)
            print('PASS audit receipt complete-set damage', damage, domain, flush=True)


def _scan_rows(f: object, domain: str, *, restart: bool) -> list[dict]:
    position = pages.initial_position(domain)
    observed = []
    with tempfile.TemporaryDirectory(prefix='audit-relations-restart-') as scratch:
        parent = os.open(scratch, os.O_RDONLY | os.O_DIRECTORY)
        try:
            for _ in range(128):
                job, position, _ = _page(f, domain, position)
                observed.append(job)
                if restart:
                    state = worker._initial()
                    state['positions'][domain] = position
                    worker._save(parent, state)
                    position = worker._load(parent)['positions'][domain]
                if position == pages.initial_position(domain):
                    return observed
            raise AssertionError('finite relation sweep did not finish')
        finally:
            os.close(parent)


def _receipts_resume(ns: dict) -> None:
    with ns['s5fixture'](admitted=False) as f:
        _batch(ns, f, 'audit-receipt-resume')
        _finish(ns, f)
        _batch(ns, f, 'audit-receipt-resume-second')
        _finish(ns, f)
        for index in range(3):
            sid = 'audit-receipt-%d' % index
            ns['s5newsession'](f, sid)
            ns['s5page'](f, sid, write=True)
            ns['s5consume'](f, sid, dict(action='workflow_wait', **(dict(consume_notifications=[]) if index < 2 else {})), lambda: dict(wait=True))
        before = _table_digest(f.conn)
        with patch.object(pages, 'PAGE_ROWS', 1):
            for domain in ('consumption_receipts', 'consumed_notifications'):
                scratch = _scan_rows(f, domain, restart=False)
                resumed = _scan_rows(f, domain, restart=True)
                expected = 3 if domain == 'consumption_receipts' else 2
                assert resumed == scratch and len(resumed) == expected, (domain, resumed)
                assert all(job['count'] == 1 for job in resumed)
        assert before == _table_digest(f.conn)
        # A pre-extension checkpoint resumes its original positions and gives
        # new domains fresh positions and zero historical coverage.
        with tempfile.TemporaryDirectory(prefix='audit-additive-domains-') as scratch:
            parent = os.open(scratch, os.O_RDONLY | os.O_DIRECTORY)
            try:
                old = worker._initial()
                for domain in ('consumption_receipts', 'consumed_notifications', 'settings', 'settings_operations'):
                    del old['positions'][domain]
                    del old['coverage'][domain]
                worker._save(parent, old)
                loaded = worker._load(parent)
                for domain in ('consumption_receipts', 'consumed_notifications', 'settings', 'settings_operations'):
                    assert loaded['positions'][domain] == pages.initial_position(domain) and loaded['coverage'][domain] == 0
                assert loaded['positions']['events'] == old['positions']['events']
            finally:
                os.close(parent)
        print('PASS audit receipts multi-page restart equality, read-only and additive checkpoint', flush=True)


SETTINGS = ('gap', 'operation_missing', 'operation_orphan', 'request', 'receipt', 'definition', 'org')


async def _settings_seed(f: object) -> None:
    from runtime.workflows.sequential_settings import GenericSettingsCommand, settings_operation
    for generation in range(1, 4):
        key = 'audit-setting-%d' % generation
        command = GenericSettingsCommand(format='workflow-sequential-settings-put@2', operation_key=key,
            expected_generation=generation, definition=f.compiled.pin, limits=f.compiled.definition.limits)
        await settings_operation(f.org, key=key, command=command, revalidate=lambda: None, kind=command.format)


async def _settings(ns: dict, only: str | None = None) -> None:
    for damage in ((only,) if only else SETTINGS):
        with ns['s5fixture'](admitted=False) as f:
            await _settings_seed(f)
            assert _page(f, 'settings')[2] == 4 and _page(f, 'settings_operations')[2] == 4
            setting = f.conn.execute('SELECT id FROM workflow_seq_settings WHERE generation=2').fetchone()[0]
            operation = f.conn.execute('SELECT id FROM workflow_seq_settings_operations WHERE settings_id=?', (setting,)).fetchone()[0]
            domain = 'settings'
            if damage == 'gap':
                # Remove both old rows: exact pin checks alone cannot see the gap.
                f.conn.execute('PRAGMA foreign_keys=OFF')
                try:
                    _damage(f.conn, 'workflow_seq_settings_operations', 'DELETE FROM workflow_seq_settings_operations WHERE id=?', (operation,))
                    _damage(f.conn, 'workflow_seq_settings', 'DELETE FROM workflow_seq_settings WHERE id=?', (setting,))
                finally:
                    f.conn.execute('PRAGMA foreign_keys=ON')
            elif damage == 'operation_missing':
                _damage(f.conn, 'workflow_seq_settings_operations', 'DELETE FROM workflow_seq_settings_operations WHERE id=?', (operation,))
            elif damage == 'operation_orphan':
                domain = 'settings_operations'
                f.conn.execute('PRAGMA foreign_keys=OFF')
                try:
                    _damage(f.conn, 'workflow_seq_settings', 'DELETE FROM workflow_seq_settings WHERE id=?', (setting,))
                finally:
                    f.conn.execute('PRAGMA foreign_keys=ON')
            elif damage in ('request', 'receipt'):
                # Preserve hash/canonical encoding so semantic exactness owns it.
                col = damage + '_bytes'
                body = json.loads(f.conn.execute('SELECT '+col+' FROM workflow_seq_settings_operations WHERE id=?', (operation,)).fetchone()[0])
                body['expected_generation' if damage == 'request' else 'generation'] += 1
                raw = ns['s4bytes'](body)
                _damage(f.conn, 'workflow_seq_settings_operations', 'UPDATE workflow_seq_settings_operations SET '+col+'=?,'+damage+'_digest=? WHERE id=?',
                    (raw, hashlib.sha256(raw).hexdigest(), operation))
            else:
                _damage(f.conn, 'workflow_seq_settings', 'UPDATE workflow_seq_settings SET '+('definition_identity' if damage == 'definition' else 'org_slug')+'=? WHERE id=?',
                    ('foreign', setting))
            _fails(f, domain)
            print('PASS audit settings historical damage', damage, domain, flush=True)


async def _settings_resume(ns: dict) -> None:
    with ns['s5fixture'](admitted=False) as f:
        await _settings_seed(f)
        before = _table_digest(f.conn)
        with patch.object(pages, 'PAGE_ROWS', 1):
            for domain in ('settings', 'settings_operations'):
                scratch = _scan_rows(f, domain, restart=False)
                resumed = _scan_rows(f, domain, restart=True)
                assert resumed == scratch and len(resumed) == 4, (domain, resumed)
        assert before == _table_digest(f.conn)
        print('PASS audit settings four unpinned generations both ways, restart equality, read-only', flush=True)

    # Real page width and checkpoint reload. A plausible late orphan must
    # reach each reverse reader, even though its request and receipt agree.
    from scripts.workflow_authoring_cases import publication_fixture, setting_fixture, target_fixture
    from scripts.workflow_startup_light_cases import _reload

    with ns['s5fixture'](admitted=False) as f:
        identity = 'org/scratch/' + 'a' * 32
        limits = dict(max_visits=64, max_events=4096, max_recoveries=4)
        with f.conn:
            target_fixture(f.conn)
            for version in range(1, 19):
                receipt, snapshot = publication_fixture(f.conn, identity, version, 2, 'editor',
                    90+version, version, 'Allowed', limits)
        loaded, owner = _reload(f)
        try:
            assert owner.light_reads and loaded._workflow_light_audit_pending
            fixture = SimpleNamespace(conn=loaded.db._conn)
            before = _table_digest(fixture.conn)
            for domain in (*pages.AUTHOR_DOMAINS, 'settings', 'settings_operations'):
                plain = _scan_rows(fixture, domain, restart=False)
                assert _scan_rows(fixture, domain, restart=True) == plain
                count = fixture.conn.execute('SELECT count(*) FROM workflow_seq_'+domain).fetchone()[0]
                assert sum(j['count'] for j in plain) == count
            assert _table_digest(fixture.conn) == before
            with fixture.conn:
                setting_fixture(fixture.conn, 'agent:editor', 'author-save/'+'b'*64,
                                receipt['definition_id'], snapshot, 19)
            for domain in ('settings', 'settings_operations'):
                try:
                    _scan_rows(fixture, domain, restart=True)
                except pages.PageFailure as exc:
                    assert exc.job['after'] > 0 and exc.reason == 'logical_page_invalid'
                else:
                    raise AssertionError(f'{domain} resumed past orphan publication')
            print('PASS target OrgState.load, checkpoint wrap and late orphan in both directions')
        finally:
            loaded.close()


OWNERSHIP = ('mark_missing', 'native_missing', 'org', 'owner', 'parent', 'principal', 'sid', 'hidden_binding')


def _ownership(ns: dict, only: str | None = None) -> None:
    for damage in ((only,) if only else OWNERSHIP):
        with ns['s5fixture'](admitted=False) as f:
            _batch(ns, f, 'audit-owner')
            assert _page(f, 'ownership')[2] > 0 and _page(f, 'native')[2] > 0
            carrier = f.conn.execute('SELECT carrier_task_id FROM workflow_seq_runs').fetchone()[0]
            task = f.ids.task_id if hasattr(f.ids, 'task_id') else f.conn.execute('SELECT task_id FROM workflow_seq_visits').fetchone()[0]
            domain = 'ownership'
            f.conn.execute('PRAGMA foreign_keys=OFF')
            try:
                if damage == 'mark_missing':
                    domain = 'native'
                    _damage(f.conn, 'tasks', 'UPDATE tasks SET rowid=-9223372036854775808 WHERE id=?', (task,))
                    _damage(f.conn, 'workflow_task_ownership', 'DELETE FROM workflow_task_ownership WHERE task_id=?', (task,))
                elif damage == 'native_missing':
                    _damage(f.conn, 'tasks', 'DELETE FROM tasks WHERE id=?', (task,))
                elif damage in ('org', 'owner'):
                    column = 'org_slug' if damage == 'org' else 'owner_id'
                    _damage(f.conn, 'workflow_task_ownership', 'UPDATE workflow_task_ownership SET '+column+'=? WHERE task_id=?', ('foreign', task))
                elif damage == 'hidden_binding':
                    # A foreign relation on an ordinary ancestor lies outside
                    # every selected run closure. No corresponding owner exists.
                    _damage(f.conn, 'workflow_instance_tasks', 'INSERT INTO workflow_instance_tasks VALUES (?,?,?,?,?,?)',
                        ('hidden-instance', f.source.parent_task_id, 'hidden-sid', 'author', 1, 'queued'))
                else:
                    column, value, victim = (('parent_task_id', f.source.id, task) if damage == 'parent' else
                        ('assigned_agent', 's3_alt', task) if damage == 'principal' else
                        ('current_session_id', 'forbidden-carrier-sid', carrier))
                    _damage(f.conn, 'tasks', 'UPDATE tasks SET '+column+'=? WHERE id=?', (value, victim))
            finally:
                f.conn.execute('PRAGMA foreign_keys=ON')
            _fails(f, domain)
            print('PASS audit ownership/native damage', damage, domain, flush=True)


def _ownership_resume(ns: dict) -> None:
    with ns['s5fixture'](admitted=False) as f:
        _batch(ns, f, 'audit-owner-resume')
        _finish(ns, f)
        before = _table_digest(f.conn)
        with patch.object(pages, 'PAGE_ROWS', 1):
            for domain, table in (('ownership', 'workflow_task_ownership'), ('native', 'tasks')):
                expected = f.conn.execute('SELECT count(*) FROM '+table).fetchone()[0]
                scratch = _scan_rows(f, domain, restart=False)
                resumed = _scan_rows(f, domain, restart=True)
                assert resumed == scratch and len(resumed) == expected and expected > 1
                assert all(job['count'] == 1 for job in resumed)
        assert before == _table_digest(f.conn)
        print('PASS audit ownership/native healthy multi-page restart equals scratch, read-only', flush=True)


def _foreign(ns: dict) -> None:
    from runtime.workflows.sequential_logical_inventory import INVENTORY_TABLES
    with ns['s5fixture'](admitted=False) as f:
        _batch(ns, f, 'audit-foreign')
        for domain in INVENTORY_TABLES:
            if domain.startswith('foreign_'):
                assert _page(f, domain)[2] == 0, domain
        f.conn.execute('PRAGMA foreign_keys=OFF')
        try:
            _damage(f.conn, 'workflow_events', 'INSERT INTO workflow_events VALUES (?,?,?,?,?,?,?)',
                ('hidden-event', 'no-instance', 1, 'submitted', b'{}', '0'*64, '2031-01-01'))
        finally:
            f.conn.execute('PRAGMA foreign_keys=ON')
        _fails(f, 'foreign_workflow_events')
        assert not worker._eligible(_root(f), time.monotonic()+5), 'positive foreign row must keep compatibility'
        assert _page(f, 'native')[2] > 0, 'foreign inventory must not disable native inventory'
        print('PASS audit hidden foreign orphan reported outside run closure, compatibility unchanged', flush=True)


def _compatibility(ns: dict) -> None:
    for cause in ('engine1', 'retained_owner', 'workflow_coding_mappings', 'old_layout'):
        _compatibility_case(ns, cause)


def _compatibility_case(ns: dict, cause: str) -> None:
    from scripts.workflow_pending_layout_cases import _classic_fixture
    creation = patch.dict(ns, initialize_fresh_org_database=_classic_fixture) if cause == 'old_layout' else nullcontext()
    with creation, ns['s5fixture'](admitted=False) as f, tempfile.TemporaryDirectory(prefix='audit-compatible-') as scratch:
        _batch(ns, f, 'audit-compatible')
        if cause == 'engine1':
            ns['s7legacy'](f)
        elif cause == 'retained_owner':
            _damage(f.conn, 'workflow_task_ownership', "UPDATE workflow_task_ownership SET kind='document',owner_id='hidden-instance' WHERE task_id=?", (f.source.parent_task_id,))
        elif cause == 'workflow_coding_mappings':
            f.conn.execute('INSERT INTO workflow_coding_mappings VALUES (?,?,?,?,?,?,?,?,?,?)',
                ('hidden-mapping', 'scratch', 'release/happyranch/coding', 1, 'founder',
                 'hidden-op', 'a'*64, b'{}', 'b'*64, '2031-01-01'))
            f.conn.commit()
        expected = [row[0] for row in f.conn.execute('SELECT id FROM workflow_seq_runs ORDER BY rowid')]
        assert not worker._eligible(_root(f), time.monotonic()+5)
        before = _table_digest(f.conn)
        request = dict(home=scratch, runtime_root=str(_root(f)), root=str(_root(f)), org='scratch')
        result = worker.run_cycle(request, time.monotonic()+20)
        assert result['outcome'] == 'incomplete', result
        category = result.get('not_audited_compatibility', {}).get('events')
        assert category is not None, ('missing not-audited category', cause, result)
        assert category['count'] == len(expected) and category['keys'] == expected and category['causes'] == [cause], result
        entries = [json.loads(row[0]) for row in f.conn.execute('SELECT payload FROM audit_log WHERE action=?', (worker.FINDING_ACTION,))]
        assert entries and entries[0]['outcome'] == 'not_audited_compatibility'
        assert entries[0]['range']['keys'] == expected and entries[0]['range']['causes'] == [cause]
        path = Path(scratch, 'workflow-integrity', worker.runtime_key(_root(f)), 'scratch', 'logical-checkpoint.json')
        saved = json.loads(path.read_bytes())
        assert saved['not_audited_compatibility']['events'] == category and saved['outcome'] == 'incomplete'
        assert saved['coverage']['events'] == 0 and saved['retries'], saved
        assert before == _table_digest(f.conn)
        print('PASS audit not audited compatibility counted/listed', cause, 'durable incomplete, no workflow writes', flush=True)


SOURCES = ('member_missing', 'member_orphan', 'wait_empty', 'wait_missing', 'wait_principal',
           'batch_missing', 'batch_extra', 'native_decision')
DELIVERIES = ('wake', 'orphan', 'membership', 'principal')


def _sources(ns: dict, only: str | None = None) -> None:
    for damage in ((only,) if only else SOURCES):
        with ns['s5fixture'](admitted=False) as f:
            _batch(ns, f, 'audit-source', count=2)
            assert _page(f, 'runs')[2] == 2 and _page(f, 'source_wait_sets')[2] == 1
            assert _page(f, 'source_memberships')[2] == 2
            runs = [row[0] for row in f.conn.execute('SELECT id FROM workflow_seq_runs ORDER BY rowid')]
            domain = 'runs'
            f.conn.execute('PRAGMA foreign_keys=OFF')
            try:
                if damage == 'member_missing':
                    _damage(f.conn, 'workflow_seq_source_memberships', 'DELETE FROM workflow_seq_source_memberships WHERE run_id=?', (runs[1],))
                elif damage == 'member_orphan':
                    domain = 'source_memberships'
                    _damage(f.conn, 'workflow_seq_source_memberships', 'UPDATE workflow_seq_source_memberships SET run_id=? WHERE run_id=?', ('no-run', runs[1]))
                elif damage == 'wait_empty':
                    domain = 'source_wait_sets'
                    _damage(f.conn, 'workflow_seq_source_memberships', 'DELETE FROM workflow_seq_source_memberships', ())
                elif damage == 'wait_missing':
                    domain = 'source_memberships'
                    _damage(f.conn, 'workflow_seq_source_wait_sets', 'DELETE FROM workflow_seq_source_wait_sets', ())
                elif damage == 'wait_principal':
                    domain = 'source_wait_sets'
                    _damage(f.conn, 'workflow_seq_source_wait_sets', 'UPDATE workflow_seq_source_wait_sets SET source_principal=?', ('s3_alt',))
                elif damage == 'batch_missing':
                    _damage(f.conn, 'workflow_seq_source_memberships', 'DELETE FROM workflow_seq_source_memberships WHERE run_id=?', (runs[1],))
                    _damage(f.conn, 'workflow_seq_runs', 'DELETE FROM workflow_seq_runs WHERE id=?', (runs[1],))
                elif damage == 'batch_extra':
                    member = tuple(f.conn.execute('SELECT * FROM workflow_seq_source_memberships LIMIT 1').fetchone())
                    _damage(f.conn, 'workflow_seq_source_memberships', 'INSERT INTO workflow_seq_source_memberships VALUES (?,?,?,?,?)',
                        (*member[:2], 'extra-run', member[3], 'extra-operation'))
                else:
                    result = f.conn.execute('SELECT source_result_id FROM workflow_seq_runs LIMIT 1').fetchone()[0]
                    body = json.loads(f.conn.execute('SELECT decision_json FROM task_results WHERE id=?', (result,)).fetchone()[0])
                    body['workflows'][0]['operation_key'] = 'different-original-command'
                    _damage(f.conn, 'task_results', 'UPDATE task_results SET decision_json=? WHERE id=?', (ns['s4bytes'](body).decode(), result))
            finally:
                f.conn.execute('PRAGMA foreign_keys=ON')
            _fails(f, domain)
            print('PASS audit complete original source/batch damage', damage, domain, flush=True)


def _deliveries(ns: dict, only: str | None = None) -> None:
    for damage in ((only,) if only else DELIVERIES):
        with ns['s5fixture'](admitted=False) as f:
            _batch(ns, f, 'audit-delivery')
            _finish(ns, f)
            for index in range(3):
                sid = 'unconsumed-sid-%d' % index
                ns['s5newsession'](f, sid)
                ns['s5page'](f, sid, write=True)
            assert not f.conn.execute('SELECT 1 FROM workflow_seq_consumption_receipts').fetchone()
            assert _page(f, 'inbox_deliveries')[2] == 3
            f.conn.execute('PRAGMA foreign_keys=OFF')
            try:
                if damage == 'wake':
                    body = json.loads(f.conn.execute('SELECT notification_bytes FROM workflow_seq_inbox').fetchone()[0])
                    body['kind'] = 'failed'
                    raw = ns['s4bytes'](body)
                    _damage(f.conn, 'workflow_seq_inbox', 'UPDATE workflow_seq_inbox SET notification_bytes=?,notification_digest=?',
                            (raw, hashlib.sha256(raw).hexdigest()))
                elif damage == 'orphan':
                    _damage(f.conn, 'workflow_seq_inbox', 'DELETE FROM workflow_seq_inbox', ())
                elif damage == 'membership':
                    _damage(f.conn, 'workflow_seq_source_memberships', 'DELETE FROM workflow_seq_source_memberships', ())
                else:
                    _damage(f.conn, 'workflow_seq_inbox', 'UPDATE workflow_seq_inbox SET initiator_principal=?', ('s3_alt',))
            finally:
                f.conn.execute('PRAGMA foreign_keys=ON')
            _fails(f, 'inbox_deliveries')
            print('PASS audit lifetime SID delivery without receipt', damage, flush=True)


def _sources_resume(ns: dict) -> None:
    from scripts.workflow_run_baseline import _source
    with ns['s5fixture'](admitted=False) as f:
        for source in range(2):
            if source:
                _source(f, 'audit-other-source')
            _batch(ns, f, 'audit-source-resume-%d' % source)
            _finish(ns, f)
            for index in range(3):
                sid = 'audit-source-%d-sid-%d' % (source, index)
                ns['s5newsession'](f, sid)
                ns['s5page'](f, sid, write=True)
        before = _table_digest(f.conn)
        assert not f.conn.execute('SELECT 1 FROM workflow_seq_consumption_receipts').fetchone()
        with patch.object(pages, 'PAGE_ROWS', 1):
            for domain, expected in (('source_wait_sets', 2), ('source_memberships', 2), ('inbox_deliveries', 6)):
                scratch = _scan_rows(f, domain, restart=False)
                resumed = _scan_rows(f, domain, restart=True)
                assert scratch == resumed and len(resumed) == expected, (domain, resumed)
                assert all(job['count'] == 1 for job in resumed)
        assert before == _table_digest(f.conn)
        # Checkpoint indexes predate first the source and then the author domains.
        pre_source = ('events', 'runs', 'visits', 'evidence', 'outputs', 'outbox',
                      'assignments', 'controls', 'node_counters', 'inbox', 'pending',
                      'consumption_receipts', 'consumed_notifications', 'settings',
                      'settings_operations', *pages.INVENTORY_TABLES)
        pre_author = (*pre_source, 'source_wait_sets', 'source_memberships', 'inbox_deliveries')
        assert pages.DOMAINS == (*pre_author, *pages.AUTHOR_DOMAINS), 'new domains shifted persisted indexes'
        with tempfile.TemporaryDirectory(prefix='audit-source-additive-') as scratch:
            parent = os.open(scratch, os.O_RDONLY | os.O_DIRECTORY)
            try:
                for previous, current in ((pre_source, 'native'), (pre_author, 'source_memberships')):
                    old = worker._initial()
                    old['next_domain'] = previous.index(current)
                    old['positions']['native'] = dict(after=2, high=7)
                    old['coverage']['native'] = 2
                    if previous == pre_source:
                        old['remaining'] = ['source_memberships_deliveries']
                    else:
                        for index, domain in enumerate(pages.SOURCE_DOMAINS, 1):
                            old['positions'][domain] = dict(after=index, high=6)
                            old['coverage'][domain] = index
                    added = pages.DOMAINS[len(previous):]
                    for domain in added:
                        del old['positions'][domain]
                        del old['coverage'][domain]
                    worker._save(parent, old)
                    resumed = worker._load(parent)
                    assert resumed['next_domain'] == old['next_domain']
                    for domain in previous:
                        assert resumed['positions'][domain] == old['positions'][domain]
                        assert resumed['coverage'][domain] == old['coverage'][domain]
                    for domain in added:
                        assert resumed['positions'][domain] == pages.initial_position(domain) and resumed['coverage'][domain] == 0
            finally:
                os.close(parent)
        print('PASS audit sources/memberships/unconsumed deliveries multi-page restart equality, read-only', flush=True)


def _sources_singleton(ns: dict) -> None:
    with ns['s4fixture'](recovery=True) as f:
        assert not f.conn.execute('SELECT 1 FROM workflow_seq_source_wait_sets').fetchone()
        assert not f.conn.execute('SELECT 1 FROM workflow_seq_source_memberships').fetchone()
        assert _page(f, 'runs')[2] == 1
        _replay_all(f)
        print('PASS audit explicit legacy unmounted singleton retains complete-reader boundary', flush=True)


def _pending(ns: dict) -> None:
    with ns['s5fixture'](admitted=False) as f:
        _batch(ns, f, 'audit-pending')
        _finish(ns, f)
        key = tuple(f.conn.execute('SELECT initiator_task_id,notification_id FROM workflow_seq_pending LIMIT 1').fetchone())
        assert key
        assert _page(f, 'inbox')[2] > 0 and _page(f, 'pending')[2] > 0
        f.conn.execute('DELETE FROM workflow_seq_pending WHERE initiator_task_id=? AND notification_id=?', key)
        f.conn.commit()
        _fails(f, 'inbox')
        f.conn.execute('INSERT INTO workflow_seq_pending VALUES (?,?)', key)
        f.conn.commit()
        ns['s5newsession'](f, 'audit-consume')
        ns['s5page'](f, 'audit-consume', write=True)
        ns['s5consume'](f, 'audit-consume', dict(action='workflow_wait'), lambda: dict(wait=True))
        assert not f.conn.execute('SELECT 1 FROM workflow_seq_pending').fetchone()
        f.conn.execute('INSERT INTO workflow_seq_pending VALUES (?,?)', key)
        f.conn.commit()
        _fails(f, 'pending')
        print('PASS audit missing and extra pending keys', flush=True)


def _rows(ns: dict) -> None:
    for domain, table, sql, args in (
        ('events', 'workflow_seq_events', 'UPDATE workflow_seq_events SET event_digest=?', ('0' * 64,)),
        ('visits', 'workflow_seq_visits', 'UPDATE workflow_seq_visits SET input_selection_digest=?', ('0' * 64,)),
        ('events', 'workflow_seq_events', 'UPDATE workflow_seq_events SET event_bytes=?', (b'x' * 1048577,)),
    ):
        with ns['s5fixture'](admitted=False) as f:
            _batch(ns, f, 'audit-row')
            _finish(ns, f)
            assert _page(f, domain)[2] > 0
            _damage(f.conn, table, sql, args)
            _fails(f, domain)
            print('PASS audit row damage', domain, 'oversized' if len(args[0]) > 64 else 'digest', flush=True)


def _cas(ns: dict) -> None:
    with ns['s5fixture'](admitted=False) as f:
        _batch(ns, f, 'audit-cas')
        # A genuine run has two events after finish; PAGE_ROWS=1 is test-side
        # scheduling only, leaving every production read allowance unchanged.
        _finish(ns, f)
        with patch.object(pages, 'PAGE_ROWS', 1):
            _, position, count = _page(f, 'events')
            assert count == 1 and position['marks'][0]['sequence'] == 1
            _damage(f.conn, 'workflow_seq_runs', 'UPDATE workflow_seq_runs SET cas=cas+1', ())
            try:
                _page(f, 'events', position)
            except pages.PageFailure as exc:
                assert exc.reason == 'incomplete_run_changed'
            else:
                raise AssertionError('changed CAS received clean observation')
        print('PASS audit changed CAS incomplete retry', flush=True)


def _checkpoint(ns: dict) -> None:
    with tempfile.TemporaryDirectory(prefix='audit-checkpoint-') as scratch:
        parent = os.open(scratch, os.O_RDONLY | os.O_DIRECTORY)
        try:
            state = worker._initial()
            state['positions']['runs'] = dict(after=16, high=40)
            worker._save(parent, state)
            old = Path(scratch, 'logical-checkpoint.json').read_bytes()
            changed = deepcopy(state)
            changed['positions']['runs']['after'] = 32
            with patch.object(worker.os, 'replace', side_effect=OSError('synthetic interruption')):
                try:
                    worker._save(parent, changed)
                except OSError:
                    pass
                else:
                    raise AssertionError('write interruption did not execute')
            assert Path(scratch, 'logical-checkpoint.json').read_bytes() == old
            assert worker._load(parent) == state
            worker._save(parent, changed)
            assert worker._load(parent) == changed
            assert Path(scratch, 'logical-checkpoint.json').stat().st_mode & 0o777 == 0o600
            print('PASS audit interrupted checkpoint, exact old bytes, restart resumes cursor', flush=True)
        finally:
            os.close(parent)
    # Real sequence continuation must not replay an already checked prefix.
    with ns['s5fixture'](admitted=False) as f:
        _batch(ns, f, 'audit-resume')
        _finish(ns, f)
        with patch.object(pages, 'PAGE_ROWS', 1):
            _, position, _ = _page(f, 'events')
            _damage(f.conn, 'workflow_seq_events',
                    'UPDATE workflow_seq_events SET event_digest=? WHERE sequence=1', ('0' * 64,))
            with tempfile.TemporaryDirectory(prefix='audit-sequence-restart-') as scratch:
                parent = os.open(scratch, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    state = worker._initial()
                    state['positions']['events'] = position
                    worker._save(parent, state)
                    resumed = worker._load(parent)
                    worker._cycle(_root(f), 'scratch', parent, resumed, time.monotonic() + 20)
                    persisted = worker._load(parent)
                    assert persisted['coverage']['events'] == 1 and persisted['findings'] == 0, 'continuation replayed checked prefix'
                    assert not persisted['positions']['events']['marks']
                finally:
                    os.close(parent)
        print('PASS audit incremental sequence restart skips checked prefix', flush=True)


def _retry(ns: dict) -> None:
    with ns['s5fixture'](admitted=False) as f, tempfile.TemporaryDirectory(prefix='audit-retry-') as scratch:
        _batch(ns, f, 'audit-bad')
        _finish(ns, f)
        _batch(ns, f, 'audit-healthy')
        _finish(ns, f)
        bad = f.conn.execute('SELECT rowid FROM workflow_seq_runs ORDER BY rowid LIMIT 1').fetchone()[0]
        _damage(f.conn, 'workflow_seq_runs', 'UPDATE workflow_seq_runs SET start_digest=? WHERE rowid=?', ('0' * 64, bad))
        state = worker._initial()
        state['next_domain'] = pages.DOMAINS.index('runs')
        parent = os.open(scratch, os.O_RDONLY | os.O_DIRECTORY)
        calls = []
        original = worker._page
        def observed(*args: object, **kwargs: object) -> tuple:
            calls.append(args[2])
            return original(*args, **kwargs)
        try:
            with patch.object(pages, 'PAGE_ROWS', 1), patch.object(worker, '_page', side_effect=observed):
                result = worker._cycle(_root(f), 'scratch', parent, state, time.monotonic() + 20)
            assert calls.count('runs') == 2, calls
            entries = list(f.conn.execute('SELECT task_id,payload FROM audit_log WHERE action=?', (worker.FINDING_ACTION,)))
            assert len(entries) == 1 and entries[0][0] == '', 'failed range advanced before durable finding'
            finding = json.loads(entries[0][1])
            assert finding['domain'] == 'runs' and finding['range'] == dict(after_key=0, through_key=bad)
            assert finding['reason'] == 'logical_page_invalid' and finding['outcome'] == 'finding', finding
            saved = worker._load(parent)
            assert saved['retries'] and saved['positions']['runs']['after'] == bad
            assert 'visits' in result['visited'], 'one bad range starved later healthy domain'
            # Resume ordinary scanning at the healthy run, while keeping retry.
            saved['next_domain'] = pages.DOMAINS.index('runs')
            with patch.object(pages, 'PAGE_ROWS', 1):
                resumed = worker._cycle(_root(f), 'scratch', parent, saved, time.monotonic() + 20)
            assert saved['coverage']['runs'] == 1, 'later healthy range never visited'
            assert saved['retries'] and resumed['outcome'] == 'incomplete'
            # A writer failure cannot advance this range; other domains continue.
            refused = worker._initial()
            refused['next_domain'] = pages.DOMAINS.index('runs')
            before = deepcopy(refused['positions'])
            with patch.object(pages, 'PAGE_ROWS', 1), patch.object(worker, '_finding', side_effect=OSError('sink unavailable')):
                unavailable = worker._cycle(_root(f), 'scratch', parent, refused, time.monotonic() + 20)
            assert refused['positions']['runs'] == before['runs'], 'unrecorded range was skipped'
            assert unavailable['unrecorded_ranges'] == 1 and 'visits' in unavailable['visited']
            # Add a second unresolved domain to the real retry ring. Repeated
            # failures rotate, rather than growing duplicates or starving it.
            _damage(f.conn, 'workflow_seq_visits', 'UPDATE workflow_seq_visits SET input_selection_digest=?', ('0' * 64,))
            saved['next_domain'] = pages.DOMAINS.index('visits')
            saved['positions']['visits'] = pages.initial_position('visits')
            with patch.object(pages, 'PAGE_ROWS', 1):
                worker._cycle(_root(f), 'scratch', parent, saved, time.monotonic() + 20)
                assert [entry['domain'] for entry in saved['retries']] == ['runs', 'visits']
                worker._cycle(_root(f), 'scratch', parent, saved, time.monotonic() + 20)
                assert saved['retries'][0]['domain'] == 'visits', 'first bad retry monopolized the ring'
            print('PASS audit retry once, durable empty-task finding, skip, later healthy range, sink ordering', flush=True)
        finally:
            os.close(parent)

    # Both row checks and event replay can be interrupted before _sql_budget
    # attaches its cause. Execute real bounded SQL, without replacing a meter.
    from runtime.workflows import sequential_logical_replay as replay
    from runtime.workflows._read_exhaustion import ReadExhaustion
    failures = []
    for domain, owner, name in (('runs', pages, '_row'), ('events', replay, 'replay_page')):
        with ns['s5fixture'](admitted=False) as f:
            _batch(ns, f, 'audit-sql-' + domain)
            before = _table_digest(f.conn)
            original = getattr(owner, name)
            def interrupt(conn: sqlite3.Connection, *args: object, **kwargs: object) -> object:
                result = original(conn, *args, **kwargs)
                conn.execute('WITH RECURSIVE tally(n) AS (VALUES(0) UNION ALL '
                    'SELECT n+1 FROM tally WHERE n<200000) SELECT sum(n) FROM tally').fetchone()
                return result
            with patch.object(owner, name, side_effect=interrupt):
                try:
                    _page(f, domain)
                except pages.PageFailure as exc:
                    if exc.reason != 'incomplete_page_exhausted':
                        failures.append((domain, exc.reason))
                    assert isinstance(exc.__cause__, ReadExhaustion) and exc.__cause__.dimension == 'sql'
                    assert exc.__cause__.requested == 1000 and exc.__cause__.remaining == 0
                else:
                    raise AssertionError(domain + ' SQL page did not exhaust its original meter')
            assert before == _table_digest(f.conn)
            print('AUDIT_SQL_EXHAUSTION', domain, 'failures', failures, flush=True)
    assert not failures, ('SQL exhaustion reported as integrity damage', failures)
    print('PASS audit real SQL progress exhaustion incomplete runs/events', flush=True)

    # D61: a healthy 16-run page can exhaust its original meter while
    # authenticating original native batches. That is incomplete, not damage.
    with ns['s5fixture'](admitted=False) as f, tempfile.TemporaryDirectory(prefix='audit-exhaustion-') as scratch:
        remaining = f.remaining
        f.remaining = tuple(remaining for _ in range(8))
        for index in range(2):
            _batch(ns, f, 'audit-exhaustion-' + str(index), count=8)
            ns['s5release'](f)
        f.remaining = remaining
        before = _table_digest(f.conn)
        try:
            _page(f, 'runs')
        except pages.PageFailure as exc:
            assert exc.reason == 'incomplete_page_exhausted', ('healthy page exhaustion reported damage', exc.reason)
            cause = exc
            while not isinstance(cause, ReadExhaustion):
                cause = cause.__cause__ or cause.__context__
                assert cause is not None, 'missing causal work-meter refusal'
            assert (cause.dimension, cause.requested, cause.remaining) == ('work', 1, 0)
            assert cause.allowance.traversed == 65536
            job = exc.job
            assert (job['after'], job['end'], job['count']) == (0, 16, 16), job
        else:
            raise AssertionError('16-run page did not reach its original meter bound')
        state = worker._initial()
        state['next_domain'] = pages.DOMAINS.index('runs')
        parent = os.open(scratch, os.O_RDONLY | os.O_DIRECTORY)
        try:
            result = worker._cycle(_root(f), 'scratch', parent, state, time.monotonic() + 20)
            saved = worker._load(parent)
            retry = next(entry for entry in saved['retries'] if entry['domain'] == 'runs')
            assert retry == dict(domain='runs', job=job, reason='incomplete_page_exhausted', recorded=False), retry
            assert saved['coverage']['runs'] == 0 and result['outcome'] == 'incomplete'
            assert saved['positions']['runs'] == pages.initial_position('runs')
            entries = [json.loads(row[0]) for row in f.conn.execute(
                'SELECT payload FROM audit_log WHERE action=?', (worker.FINDING_ACTION,))]
            assert not entries and saved['findings'] == 0, ('exhaustion emitted an integrity finding', entries)
            assert result['unrecorded_ranges'] >= 1
            assert before == _table_digest(f.conn), 'audit exhaustion changed workflow rows'
            print('PASS audit real 16-run work exhaustion remains incomplete; exact retry range, zero coverage and workflow writes', flush=True)
        finally:
            os.close(parent)


def _read_only(ns: dict) -> None:
    with ns['s5fixture'](admitted=False) as f, tempfile.TemporaryDirectory(prefix='audit-read-only-') as scratch:
        _batch(ns, f, 'audit-read-only')
        _finish(ns, f)
        before = _table_digest(f.conn)
        db_bytes = (_root(f) / 'happyranch.db').read_bytes()
        parent = os.open(scratch, os.O_RDONLY | os.O_DIRECTORY)
        try:
            state = worker._initial()
            for _ in range(3):
                report = worker._cycle(_root(f), 'scratch', parent, state, time.monotonic() + 20)
            assert before == _table_digest(f.conn), 'logical cycle wrote workflow rows'
            assert db_bytes == (_root(f) / 'happyranch.db').read_bytes(), 'healthy logical cycle wrote DB bytes'
            assert state['findings'] == 0, state
            assert set(report['coverage']) == set(pages.DOMAINS) and report['remaining'] == []
            assert report['outcome'] == 'incomplete', 'partial domains reported PASS'
            saved = worker._load(parent)
            assert saved['outcome'] == 'incomplete' and saved['remaining'] == report['remaining']
            print('PASS audit cycle workflow rows and DB bytes unchanged, explicit incomplete coverage', flush=True)
        finally:
            os.close(parent)


async def _cadence(ns: dict) -> None:
    from runtime.daemon import org_integrity_monitor as monitor
    from runtime.runtime import RuntimeDir
    with ns['s5fixture'](admitted=False) as f, tempfile.TemporaryDirectory(prefix='audit-cadence-') as scratch:
        _batch(ns, f, 'audit-cadence')
        _finish(ns, f)
        request = dict(home=scratch, runtime_root=str(_root(f)), root=str(_root(f)),
                       org='scratch', scheduled_date='2031-02-03')
        result = worker.run_cycle(request, time.monotonic() + 20)
        assert result['outcome'] == 'incomplete' and result['attempted_pages'] <= worker.PAGE_BUDGET, result
        checkpoint = Path(scratch, 'workflow-integrity', monitor.runtime_key(_root(f)), 'scratch', 'logical-checkpoint.json')
        old = checkpoint.read_bytes()
        assert worker.run_cycle(request, time.monotonic() + 20)['outcome'] == 'already_attempted'
        assert checkpoint.read_bytes() == old
        assert worker.run_cycle(dict(request, scheduled_date='2031-02-04'), time.monotonic() + 20)['outcome'] == 'incomplete'
        assert json.loads(checkpoint.read_bytes())['pages'] > json.loads(old)['pages']
        unscheduled = dict(request)
        unscheduled.pop('scheduled_date')
        assert worker.run_cycle(unscheduled, time.monotonic() + 20)['outcome'] == 'incomplete'
        assert json.loads(checkpoint.read_bytes())['scheduled_date'] == '2031-02-04'
        owner = monitor.OrgIntegrityMonitor(SimpleNamespace())
        try:
            actual = await owner.invoke('logical', request, time.monotonic() + 10)
            assert actual == dict(outcome='already_attempted'), actual
        finally:
            await owner.close()
        state = SimpleNamespace(runtime=RuntimeDir(Path(scratch)), broken_orgs={}, orgs_snapshot=lambda: {'scratch': None})
        owner = monitor.OrgIntegrityMonitor(state)
        calls = []
        async def invoke(kind: str, body: dict, deadline: float) -> dict:
            calls.append(kind)
            if kind == 'inventory':
                return dict(orgs=['scratch'])
            if kind == 'logical':
                return dict(outcome='incomplete', reason='logical_audit_unavailable')
            return dict(reserved=False)
        with patch.object(owner, 'invoke', side_effect=invoke):
            due = datetime(2031, 2, 3, tzinfo=timezone.utc)
            await owner.run_pass(due)
            await owner.run_pass(due)
        assert calls == ['inventory', 'logical', 'storage', 'inventory'], calls
        await owner.close()
        print('PASS audit daily cadence, repeated date, supervised helper, physical independent of logical failure', flush=True)


async def _attach(ns: dict) -> None:
    from runtime.daemon.org_integrity_monitor import OrgIntegrityMonitor
    from runtime.runtime import RuntimeDir
    with ns['s5fixture'](admitted=False) as f:
        assert f.org._workflow_light_audit_pending, 'real eligible load did not request audit'
        owner = OrgIntegrityMonitor(SimpleNamespace(runtime=RuntimeDir(f.root.parent.parent)))
        calls = []

        async def unavailable(kind, request, deadline):
            calls.append((kind, request))
            return dict(outcome='incomplete', reason='logical_audit_unavailable')

        records = []

        class Capture(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                if record.msg == 'workflow_logical_audit_attached org=%s':
                    assert owner.tasks and not f.org._workflow_light_audit_pending
                records.append(record.getMessage())

        log = logging.getLogger('runtime.daemon.org_integrity_monitor')
        handler, level = Capture(), log.level
        log.addHandler(handler)
        log.setLevel(logging.INFO)
        try:
            with patch.object(owner, 'invoke', side_effect=unavailable):
                owner.launch_light_attach(f.org)
                owner.launch_light_attach(f.org)
                assert not calls, 'attach synchronously awaited audit'
                await asyncio.gather(*tuple(owner.tasks))
                owner.launch_light_attach(f.org)
                owner.launch_light_attach(SimpleNamespace(_workflow_light_audit_pending=False))
        finally:
            log.removeHandler(handler)
            log.setLevel(level)
        assert records.count('workflow_logical_audit_attached org=scratch') == 1, records
        assert len(calls) == 1 and calls[0][0] == 'logical', 'attach audit not scheduled exactly once'
        request = calls[0][1]
        assert request['root'] == str(f.root) and request['org'] == 'scratch'
        assert 'scheduled_date' not in request and not owner.attempted, 'attach consumed daily cadence'
        assert f.org.db.get_task(f.source.id) is not None and not f.org._workflow_light_audit_pending
        assert not owner.closed, 'unavailable report disabled monitor'
        await owner.close()
        print('PASS audit one asynchronous report-only light-attach cycle; duplicate suppressed; daily untouched; failure contained', flush=True)


def _unavailable(ns: dict) -> None:
    with ns['s5fixture'](admitted=False) as f, tempfile.TemporaryDirectory(prefix='audit-unavailable-') as scratch:
        _batch(ns, f, 'audit-unavailable')
        _finish(ns, f)
        # An unreadable WITHOUT ROWID key has no stored skip key. Partition
        # bounds must retain its whole obligation while healthy domains continue.
        f.conn.execute('PRAGMA foreign_keys=OFF')
        try:
            f.conn.execute('INSERT INTO workflow_seq_pending VALUES (?,?)', ('z' * 1048577, 'damaged-key'))
            f.conn.commit()
        finally:
            f.conn.execute('PRAGMA foreign_keys=ON')
        state = worker._initial()
        state['next_domain'] = pages.DOMAINS.index('pending')
        before = deepcopy(state['positions']['pending'])
        parent = os.open(scratch, os.O_RDONLY | os.O_DIRECTORY)
        try:
            try:
                result = worker._cycle(_root(f), 'scratch', parent, state, time.monotonic() + 20)
            except (ValueError, sqlite3.Error):
                raise AssertionError('unlocated bad range disabled later audit domains') from None
            assert result['outcome'] == 'incomplete' and result['attempted_pages'] <= worker.PAGE_BUDGET, result
            assert state['coverage']['settings'] == 1, 'unlocated range starved the next healthy settings page'
            assert state['positions']['pending'] == before, 'invented cursor past unreadable key'
            assert state['retries'] and all(entry['job'].get('partition') for entry in state['retries'])
            assert state['findings'] == 1
            # With additive domains the unchanged eight-attempt allowance ends
            # before runs. Resume the real checkpoint: the old retry must rotate
            # and the healthy run must be reached in the next bounded cycle.
            resumed = worker._load(parent)
            for _ in range(len(pages.DOMAINS)):
                next_result = worker._cycle(_root(f), 'scratch', parent, resumed, time.monotonic() + 20)
                assert next_result['attempted_pages'] <= worker.PAGE_BUDGET
                if 'runs' in next_result['visited']:
                    break
            assert 'runs' in next_result['visited'] and resumed['coverage']['runs'] == 1, next_result
            assert resumed['positions']['pending'] == before and resumed['retries']
            print('PASS audit oversized unlocated key retained, finding committed, healthy domains continue', flush=True)
        finally:
            os.close(parent)


def _bad_pending(f: object, *, notification: bool = False) -> tuple[str, str]:
    key = (f.source.id, 'A' * 1048577) if notification else ('A' * 1048577, 'unreadable')
    f.conn.execute('PRAGMA foreign_keys=OFF')
    try:
        f.conn.execute('INSERT INTO workflow_seq_pending VALUES (?,?)', key)
        f.conn.commit()
    finally:
        f.conn.execute('PRAGMA foreign_keys=ON')
    return key


def _contains(job: dict, key: tuple[str, str]) -> bool:
    return tuple(job['after']) < key and (job['end'] is None or key <= tuple(job['end']))


def _partition(ns: dict, *, notification: bool = False) -> None:
    with ns['s5fixture'](admitted=False) as f:
        for index in range(2):
            _batch(ns, f, 'audit-partition-' + str(index))
            _finish(ns, f)
        healthy = {tuple(row) for row in f.conn.execute('SELECT initiator_task_id,notification_id FROM workflow_seq_pending')}
        bad = _bad_pending(f, notification=notification)
        assert healthy and all(bad < key for key in healthy), 'fixture did not put healthy keys behind damage'
        finals = []
        for restart in (False, True):
            with tempfile.TemporaryDirectory(prefix='audit-partition-') as scratch:
                parent = os.open(scratch, os.O_RDONLY | os.O_DIRECTORY)
                seen = set()
                original = pages._row
                def observe(conn: object, domain: str, row: dict, budget: object) -> None:
                    original(conn, domain, row, budget)
                    if domain == 'pending':
                        seen.add((row['initiator_task_id'], row['notification_id']))
                try:
                    with patch.object(worker, 'DOMAINS', ('pending',)), patch.object(pages, 'PAGE_ROWS', 1), patch.object(pages, '_row', side_effect=observe):
                        state = worker._initial()
                        for _ in range(256):
                            report = worker._cycle(_root(f), 'scratch', parent, state, time.monotonic() + 20)
                            assert report['outcome'] == 'incomplete' and report['attempted_pages'] <= worker.PAGE_BUDGET
                            assert sum(_contains(entry['job'], bad) for entry in state['retries']) == 1, 'lost or duplicated unreadable retry key'
                            for key in healthy - seen:
                                assert sum(_contains(entry['job'], key) for entry in state['retries']) == 1, 'lost unvisited healthy interval'
                            assert Path(scratch, 'logical-checkpoint.json').stat().st_size <= 1048576
                            if restart:
                                state = worker._load(parent)
                            if seen == healthy:
                                break
                        assert seen == healthy, 'healthy keys behind bad range never visited'
                        assert state['findings'] > 0, 'partition cursor moved without durable finding'
                        finals.append(state)
                finally:
                    os.close(parent)
        assert finals[0] == finals[1], 'checkpoint restart differs from scratch'
        findings = [json.loads(row[0]) for row in f.conn.execute('SELECT payload FROM audit_log WHERE action=?', (worker.FINDING_ACTION,))]
        assert findings and all(row['domain'] == 'pending' for row in findings)
        print('PASS audit partition real healthy keys behind unreadable range, exact interval custody and restart equals scratch', 'notification' if notification else 'source', flush=True)


def _partition_notification(ns: dict) -> None:
    _partition(ns, notification=True)


def _partition_rescan(ns: dict) -> None:
    with ns['s5fixture'](admitted=False) as f, tempfile.TemporaryDirectory(prefix='audit-partition-rescan-') as scratch:
        for index in range(3):
            _batch(ns, f, 'audit-rescan-' + str(index))
            _finish(ns, f)
        keys = sorted(tuple(row) for row in f.conn.execute('SELECT initiator_task_id,notification_id FROM workflow_seq_pending'))
        withheld = keys[0]
        f.conn.execute('DELETE FROM workflow_seq_pending WHERE initiator_task_id=? AND notification_id=?', withheld)
        f.conn.commit()
        bad = _bad_pending(f)
        parent = os.open(scratch, os.O_RDONLY | os.O_DIRECTORY)
        seen = set()
        original = pages._row
        def observe(conn: object, domain: str, row: dict, budget: object) -> None:
            original(conn, domain, row, budget)
            if domain == 'pending':
                seen.add((row['initiator_task_id'], row['notification_id']))
        try:
            with patch.object(worker, 'DOMAINS', ('pending',)), patch.object(pages, 'PAGE_ROWS', 1), patch.object(pages, '_row', side_effect=observe):
                state = worker._initial()
                for _ in range(128):
                    worker._cycle(_root(f), 'scratch', parent, state, time.monotonic()+20)
                    state = worker._load(parent)
                    if seen == set(keys[1:]):
                        break
                assert seen == set(keys[1:]), 'initial healthy interval never completed'
                assert all(not _contains(entry['job'], withheld) for entry in state['retries']), 'late key was still inside unfinished retry fixture'
                f.conn.execute('INSERT INTO workflow_seq_pending VALUES (?,?)', withheld)
                f.conn.commit()
                for _ in range(128):
                    worker._cycle(_root(f), 'scratch', parent, state, time.monotonic()+20)
                    state = worker._load(parent)
                    if withheld in seen:
                        break
                assert withheld in seen, 'permanent bad interval starved a late healthy key behind completed cursor'
                assert sum(_contains(entry['job'], bad) for entry in state['retries']) == 1
                print('PASS audit partition resweeps completed healthy ranges for late keys while bad retry remains', flush=True)
        finally:
            os.close(parent)


def _partition_sink(ns: dict) -> None:
    with ns['s5fixture'](admitted=False) as f, tempfile.TemporaryDirectory(prefix='audit-partition-sink-') as scratch:
        _batch(ns, f, 'audit-partition-sink')
        _finish(ns, f)
        bad = _bad_pending(f)
        parent = os.open(scratch, os.O_RDONLY | os.O_DIRECTORY)
        try:
            with patch.object(worker, 'DOMAINS', ('pending',)):
                state = worker._initial()
                before = deepcopy(state['positions'])
                with patch.object(worker, '_finding', side_effect=OSError('synthetic sink interruption')):
                    for _ in range(2):
                        result = worker._cycle(_root(f), 'scratch', parent, state, time.monotonic() + 20)
                        state = worker._load(parent)
                        assert result['unrecorded_ranges'] == 1, 'partition skipped before durable finding'
                        assert len(state['retries']) == 1 and state['retries'][0]['job']['after'] == ['', ''] and state['retries'][0]['job']['end'] is None, 'partition skipped before durable finding'
                        assert state['positions'] == before and state['coverage']['pending'] == 0
                worker._cycle(_root(f), 'scratch', parent, state, time.monotonic() + 20)
                assert f.conn.execute('SELECT count(*) FROM audit_log WHERE action=?', (worker.FINDING_ACTION,)).fetchone()[0] == 1
                retries = state['retries']
                assert len(retries) == 2 and all(entry['recorded'] for entry in retries)
                assert retries[0]['job']['end'] == retries[1]['job']['after'], 'partition left a gap'
                assert retries[0]['job']['after'] == ['', ''] and retries[1]['job']['end'] is None
                assert sum(_contains(entry['job'], bad) for entry in retries) == 1
                print('PASS audit partition sink interruption retains whole retry; durable finding precedes disjoint subdivision', flush=True)
        finally:
            os.close(parent)


def _retry_bound(ns: dict) -> None:
    with ns['s5fixture'](admitted=False) as f, tempfile.TemporaryDirectory(prefix='audit-retry-bound-') as scratch:
        _batch(ns, f, 'audit-retry-bound')
        _finish(ns, f)
        bad = _bad_pending(f)
        parent = os.open(scratch, os.O_RDONLY | os.O_DIRECTORY)
        try:
            with patch.object(worker, 'DOMAINS', ('pending',)):
                state = worker._initial()
                state['database_identity'] = hashlib.sha256(worker._json(worker._db_identity(_root(f), time.monotonic()+5))).hexdigest()
                root = dict(kind='pending', partition=True, after=['', ''], end=['M', ''], high=['M', ''])
                state['retries'] = [dict(domain='pending', job=root, reason='incomplete_pending_interval', recorded=True)]
                # An existing population of distinct key obligations, close to the
                # real file ceiling. No production limits or page owner mocked.
                for index in range(1000):
                    job = dict(kind='pending', partition=True, after=['z' + str(index), ''],
                               end=['z' + str(index), 'z'], high=['z' + str(index), 'z'])
                    state['retries'].append(dict(domain='pending', job=job, reason=None, recorded=True))
                free = 1048576 - len(worker._json(state, 1048576)) - 16
                state['retries'][-1]['job']['after'][1] += 'k' * free
                worker._save(parent, state)
                before = Path(scratch, 'logical-checkpoint.json').read_bytes()
                expected = deepcopy(state)
                result = worker._cycle(_root(f), 'scratch', parent, state, time.monotonic()+20)
                assert result['outcome'] == 'incomplete' and result['reason'] == 'incomplete_retry_metadata_exhausted', 'metadata exhaustion was hidden'
                assert state == expected and worker._load(parent) == expected, 'metadata exhaustion dropped a retry key/cursor'
                assert Path(scratch, 'logical-checkpoint.json').read_bytes() == before and len(before) <= 1048576
                assert _contains(state['retries'][0]['job'], bad)
                assert f.conn.execute('SELECT count(*) FROM audit_log WHERE action=?', (worker.FINDING_ACTION,)).fetchone()[0] == 1
                print('PASS audit retry population 1001 fits 1MiB; unrepresentable split preserves exact saved obligations and reports incomplete', flush=True)
        finally:
            os.close(parent)


async def audit_cases(ns: dict, case: str) -> None:
    if case.startswith('audit_compatibility_') and case.removeprefix('audit_compatibility_') in ('engine1', 'retained_owner', 'workflow_coding_mappings', 'old_layout'):
        _compatibility_case(ns, case.removeprefix('audit_compatibility_'))
        return
    if case.startswith('audit_settings_') and case[len('audit_settings_'):] in SETTINGS:
        await _settings(ns, case[len('audit_settings_'):])
        return
    for prefix, names, check in (('audit_sources_', SOURCES, _sources), ('audit_deliveries_', DELIVERIES, _deliveries), ('audit_ownership_', OWNERSHIP, _ownership), ('audit_semantic_', SEMANTIC, _semantic), ('audit_auxiliary_', AUXILIARY, _auxiliary), ('audit_receipts_', RECEIPTS, _receipts)):
        if case.startswith(prefix) and case[len(prefix):] in names:
            check(ns, case[len(prefix):])
            return
    selected = CASES if case == 'audit' else (case.removeprefix('audit_'),)
    for name in selected:
        if name in ('cadence', 'attach', 'settings', 'settings_resume'):
            await globals()['_' + name](ns)
        else:
            globals()['_' + name](ns)
