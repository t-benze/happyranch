"""Slice A private ASGI/SQLite/filesystem exercises; no lifespan or live org.

Run: uv run --frozen python scripts/test_shared_artifacts.py [--case metadata]
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
from contextlib import ExitStack, redirect_stdout, redirect_stderr
from io import StringIO
from types import SimpleNamespace
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from runtime.infrastructure.artifact_store import ArtifactStore
from runtime.infrastructure.database import Database
from runtime.infrastructure.shared_artifact_service import QUOTA_BYTES, SharedArtifactError, SharedArtifactService
from runtime.models import ThreadRecord, TaskRecord, TaskStatus
from scripts.test_agent_retirement import PREFIX, fixture

NOW = datetime(2026,11,23,tzinfo=timezone.utc)


def snapshot(org: object) -> tuple:
    tables = ('shared_artifacts','shared_artifact_generations','shared_artifact_operations')
    rows = tuple(tuple(tuple(r) for r in org.db._conn.execute(f'SELECT * FROM {t} ORDER BY 1,2')) for t in tables)
    root = org.root/'artifacts'
    blobs = tuple((str(p.relative_to(root)),p.read_bytes()) for p in sorted(root.rglob('*')) if p.is_file())
    return rows,blobs


def seed_preview(db: object, now: datetime) -> None:
    """Synthetic persisted receipts, followed by the real production activation."""
    with db.shared_artifact_transaction() as conn:
        conn.execute('UPDATE shared_artifact_org_state SET rollout_started_at=? WHERE id=1',
                     ((now-timedelta(days=8)).isoformat(),))
        for day in range(8):
            instant = now-timedelta(days=7-day)
            conn.execute('INSERT INTO audit_log(task_id,agent,action,payload,timestamp) VALUES(?,?,?,?,?)',
                ('config:shared_artifacts','daemon','artifact_sweep_finished',json.dumps(dict(
                    effective_mode='preview',outcome='complete',window_id=instant.isoformat(),q3_deferred=3)),
                 instant.isoformat()))


def activate_fixture(db: object, now: datetime) -> None:
    """Establish first ON, then receipts; exercise the real automatic latch."""
    from runtime.infrastructure.shared_artifact_policy import evaluate
    org = SimpleNamespace(db=db, root=db._shared_artifact_service.store.root.parent)
    with db.shared_artifact_transaction() as conn:
        evaluate(org, conn, now-timedelta(days=8))
    seed_preview(db, now)
    with db.shared_artifact_transaction() as conn:
        assert evaluate(org, conn, now) == ('enforce', None)


async def activation_case(root: Path) -> None:
    from runtime.infrastructure.shared_artifact_policy import activation_record, preview_evidence, settings_view
    from runtime.infrastructure.shared_artifact_references import effective_mode, install_reference_seams
    from runtime.daemon.shared_artifacts_notices import SharedArtifactNotices
    from runtime.daemon.shared_artifacts_scheduler import sweep, finish_delete
    from runtime.daemon.routes.artifacts import artifact_service
    from cli.commands import artifacts as cli_artifacts, runtime as cli_runtime
    when = [NOW]
    class AuditClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return when[0]
    with patch('runtime.infrastructure.shared_artifact_service._utc', side_effect=lambda: when[0]), patch('runtime.infrastructure.db.audit.datetime', AuditClock):
        async with fixture(root) as (org, client):
            db = org.db
            svc = artifact_service(org)
            install_reference_seams(org)
            config = org.root/'org'/'config.yaml'
            # Retired control is ignored, including old YAML's boolean off spelling.
            config.write_text('reviewer_agents: [other]\nshared_artifacts: {cleanup_mode: false}\n')
            svc.store.put('old.bin', b'old source')
            # Nineteen old complete windows cannot satisfy the new first-ON wait.
            seed_preview(db, NOW-timedelta(days=20))
            response = await client.get(PREFIX+'/settings')
            assert response.status_code == 200, response.text
            view = response.json()['org']['shared_artifacts']
            assert view['automatic_cleanup'] and view['effective_status'] == 'on_waiting_for_safety_checks', view
            assert view['visibility'] == {'available':True,'reason':None}, view
            assert view['safety_checks']['complete_preview_windows'] == 0, view
            assert view['safety_checks']['required_preview_windows'] == 7
            assert view['first_effective_on_at'] == NOW.isoformat()
            assert view['legacy_file_count'] == 1 and view['legacy_bytes'] == 10
            deadline = (NOW+timedelta(days=180)).isoformat()
            assert view['legacy_deadline'] == deadline and not view['legacy_deadline_projected']
            assert view['earliest_possible_permanent_deletion_at'] == (NOW+timedelta(days=187)).isoformat()
            row = db.get_shared_artifact('old.bin')
            assert row['state'] == 'active' and row['retention_class'] == 'legacy_grace'
            assert row['expires_at'] == deadline and row['owner'] is None
            record = activation_record(db._conn)
            assert record['actor'] == 'system'
            event = db._conn.execute("SELECT agent,payload FROM audit_log WHERE action='artifact_legacy_policy_activated'").fetchone()
            assert event['agent'] == 'system' and json.loads(event['payload'])['source'] == 'default_on'
            # Failure to audit a transition leaves lifecycle state and config intact.
            before = tuple(db._conn.iterdump()), config.read_bytes()
            from runtime.infrastructure.shared_artifact_policy import write_setting
            with patch.object(db, 'insert_audit_log_uncommitted', side_effect=RuntimeError('synthetic audit failure')):
                try:
                    write_setting(org, False)
                    raise AssertionError('audit failure ignored')
                except RuntimeError:
                    pass
            assert (tuple(db._conn.iterdump()), config.read_bytes()) == before
            for value in (False, True):
                result = await client.put(PREFIX+'/settings/org', json={'shared_artifacts':{'automatic_cleanup':value}})
                assert result.status_code == 200, result.text
                assert db.get_shared_artifact('old.bin')['expires_at'] == deadline
                assert activation_record(db._conn) == record
            malformed = await client.put(PREFIX+'/settings/org', json={'shared_artifacts':{'automatic_cleanup':'off'}})
            assert malformed.status_code == 422
            # Actual list/download and reconstructed service never renew fixed grace.
            assert (await client.get(PREFIX+'/artifacts/old.bin')).content == b'old source'
            listed = (await client.get(PREFIX+'/artifacts')).json()['artifacts'][0]
            assert listed['expires_at'] == deadline and '7 full days' in listed['recovery_explanation']
            reopened = Database(org.root/'happyranch.db')
            try:
                restarted = SharedArtifactService(reopened, svc.store, clock=lambda: NOW+timedelta(days=2))
                stream, metadata = restarted.open_download('old.bin')
                stream.close()
                assert metadata['expires_at'] == deadline
            finally:
                reopened.close()
            assert activation_record(db._conn) == record
            # Real sweep receipts after first ON: six days refuse, seventh elapsed
            # day and seventh complete distinct window latch once automatically.
            for day in range(1, 8):
                when[0] = NOW+timedelta(days=day)
                result = sweep(org, when[0].isoformat())
                assert result['complete'] and result['effective_mode'] == 'preview', result
                current = settings_view(org, now=when[0])
                assert current['safety_checks']['complete_preview_windows'] == min(day,7), current
                assert current['effective_status'] == ('active' if day == 7 else 'on_waiting_for_safety_checks'), current
            accepted = db._conn.execute("SELECT agent,payload FROM audit_log WHERE action='artifact_safety_checks_accepted'").fetchall()
            assert len(accepted) == 1 and accepted[0]['agent'] == 'system'
            assert json.loads(accepted[0]['payload'])['evidence']['receipt_count'] == 7
            assert db._conn.execute('SELECT source_protection_verified FROM shared_artifact_org_state').fetchone()[0] == 1
            # Predicate refuses duplicate daily windows, reference-incomplete,
            # stale/latest-incomplete and malformed receipts, without re-latching.
            cases = (
                ('seven_complete_preview_windows_required', "UPDATE audit_log SET payload=json_set(payload,'$.window_id',?) WHERE action='artifact_sweep_finished'", (NOW.isoformat(),)),
                ('preview_reference_incomplete', "UPDATE audit_log SET payload=json_set(payload,'$.reference_incomplete',1) WHERE action='artifact_sweep_finished'", ()),
                ('latest_complete_preview_within_48h_required', "UPDATE audit_log SET timestamp=? WHERE action='artifact_sweep_finished'", (NOW.isoformat(),)),
                ('latest_complete_preview_within_48h_required', "UPDATE audit_log SET payload=json_set(payload,'$.outcome','incomplete') WHERE action='artifact_sweep_finished'", ()),
                ('preview_evidence_invalid', "UPDATE audit_log SET payload='[]' WHERE action='artifact_sweep_finished'", ()),
                ('preview_evidence_invalid', "UPDATE audit_log SET timestamp='invalid' WHERE action='artifact_sweep_finished'", ()),
            )
            with db.shared_artifact_transaction() as conn:
                for code, sql, args in cases:
                    conn.execute('SAVEPOINT safety')
                    conn.execute(sql,args)
                    evidence = preview_evidence(conn,when[0])
                    assert not evidence['accepted'] and code in evidence['failures'], (code,evidence)
                    conn.execute('ROLLBACK TO safety')
                    conn.execute('RELEASE safety')
            # OFF blocks direct expiry/retirement even when the caller passes an
            # obsolete enforce value. Quota and explicit renewal still work.
            when[0] = NOW+timedelta(days=181)
            result = await client.put(PREFIX+'/settings/org', json={'shared_artifacts':{'automatic_cleanup':False}})
            assert result.status_code == 200, result.text
            svc = db._shared_artifact_service
            with patch.object(db, '_shared_artifact_reference_checker', return_value='indeterminate'):
                download = await client.get(PREFIX+'/artifacts/old.bin')
                assert download.status_code == 200 and download.content == b'old source', download.text
            with db.shared_artifact_transaction() as conn:
                row = db._shared_artifact_uncommitted(conn,'old.bin')
                transition = svc.lifecycle_transition_uncommitted(conn,name='old.bin',generation=1,
                    expected_revision=row['revision'],action='expire',reason='retention_expired',
                    reference_outcome='absent',effective_mode='enforce',operation_id=str(uuid.uuid4()))
                assert not transition['mutated'] and transition['effective_mode'] == 'off'
                assert svc.reconcile_usage_uncommitted(conn)[0] == 10
                # Previously recoverable item with an issued pre-OFF intent.
                conn.execute("UPDATE shared_artifact_generations SET state='recoverable',recoverable_until=? WHERE name='old.bin'", ((when[0]-timedelta(days=1)).isoformat(),))
                svc._insert(conn,'shared_artifact_operations',dict(operation_id='pre-off',name='old.bin',generation=1,
                    expected_revision=row['revision'],operation='delete',phase='issued',created_at=NOW.isoformat(),updated_at=NOW.isoformat()))
            assert not finish_delete(org,'pre-off',deadline=time.monotonic()+30)
            off = settings_view(org,now=when[0])
            assert off['effective_status'] == 'off' and off['earliest_possible_permanent_deletion_at'] is None
            projected = svc.projection(db.get_shared_artifact('old.bin'))
            assert projected['can_restore'] and 'cleanup is off' in projected['cleanup_notice']
            notice = SharedArtifactNotices(org)._file_payload(db.get_shared_artifact('old.bin'),'worker',when[0])
            assert notice['expiry_date'] is None and notice['recovery_deadline'] is None
            output = StringIO()
            with redirect_stdout(output):
                cli_artifacts._legacy_notice(projected, 'alpha')
            assert 'cleanup is off' in output.getvalue() and 'expires=' not in output.getvalue()
            with db.shared_artifact_transaction() as conn:
                # Preserve test's synthetic issued intent separately from restores.
                conn.execute("DELETE FROM shared_artifact_operations WHERE operation_id='pre-off'")
            restored = await client.post(PREFIX+'/artifacts/old.bin/restore',json=dict(agent='worker',continuing_use='Still needed',expires_at=(when[0]+timedelta(days=90)).isoformat()))
            assert restored.status_code == 200, restored.text
            reopened = Database(org.root/'happyranch.db')
            try:
                restarted = SharedArtifactService(reopened,svc.store,clock=lambda: when[0])
                assert restarted.automatic_cleanup() is False, 'restart reset the saved OFF preference from unchanged YAML'
            finally:
                reopened.close()
            # Two overdue generations cover both resume rules and audited counts.
            svc = db._shared_artifact_service
            svc.store.put('recover.bin',b'recover')
            with db.shared_artifact_transaction() as conn:
                svc.reconcile_usage_uncommitted(conn)
                conn.execute("UPDATE shared_artifact_generations SET expires_at=? WHERE name='old.bin'", ((when[0]-timedelta(days=1)).isoformat(),))
                conn.execute("UPDATE shared_artifact_generations SET state='recoverable',recoverable_until=? WHERE name='recover.bin'", ((when[0]+timedelta(days=1)).isoformat(),))
            with db.shared_artifact_transaction() as conn:
                recover = db._shared_artifact_uncommitted(conn,'recover.bin')
                svc._insert(conn,'shared_artifact_operations',dict(operation_id='resume-issued',name='recover.bin',generation=1,
                    expected_revision=recover['revision'],operation='delete',phase='issued',created_at=NOW.isoformat(),
                    updated_at=NOW.isoformat(),filesystem_identity=json.dumps(svc.identity(svc.store.path_for('recover.bin')))))
            resumed = await client.put(PREFIX+'/settings/org',json={'shared_artifacts':{'automatic_cleanup':True}})
            assert resumed.status_code == 200, resumed.text
            resume = (when[0]+timedelta(days=7)).isoformat()
            assert db.get_shared_artifact('old.bin')['expires_at'] == resume
            assert db.get_shared_artifact('recover.bin')['recoverable_until'] == resume
            assert db._conn.execute("SELECT phase FROM shared_artifact_operations WHERE operation_id='resume-issued'").fetchone()[0] == 'aborted'
            assert not finish_delete(org,'resume-issued',deadline=time.monotonic()+30)
            assert (await client.put(PREFIX+'/settings/org',json={'shared_artifacts':{'automatic_cleanup':False}})).status_code == 200
            with db.shared_artifact_transaction() as conn:
                conn.execute("UPDATE shared_artifact_generations SET expires_at=? WHERE name='old.bin'", ((when[0]-timedelta(days=1)).isoformat(),))
                conn.execute("UPDATE shared_artifact_generations SET recoverable_until=? WHERE name='recover.bin'", ((when[0]+timedelta(days=1)).isoformat(),))
            # Hand edit is observed with config_file source, without restart.
            config.write_text('reviewer_agents: [other]\nshared_artifacts: {automatic_cleanup: true}\n')
            with db.shared_artifact_transaction() as conn:
                assert effective_mode(org,conn,now=when[0]) == ('enforce',None)
            resume = (when[0]+timedelta(days=7)).isoformat()
            assert db.get_shared_artifact('old.bin')['expires_at'] == resume
            assert db.get_shared_artifact('recover.bin')['recoverable_until'] == resume
            assert activation_record(db._conn) == record
            changes = [(r['agent'],json.loads(r['payload'])) for r in db._conn.execute("SELECT agent,payload FROM audit_log WHERE action='artifact_automatic_cleanup_changed'")]
            assert any(actor == 'founder' and event['source'] == 'settings' and event['old_value'] is True and event['new_value'] is False for actor,event in changes)
            assert changes[-1][0] == 'system' and changes[-1][1]['source'] == 'config_file'
            assert changes[-1][1]['active_rebased'] == 1 and changes[-1][1]['recoverable_rebased'] == 1
            assert db._conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='artifact_safety_checks_accepted'").fetchone()[0] == 1
            # Shipping CLI parser and ASGI route no longer expose manual activation.
            parser = argparse.ArgumentParser()
            sub = parser.add_subparsers()
            cli_artifacts.register(sub)
            with redirect_stderr(StringIO()):
                try:
                    parser.parse_args(['artifacts','activate-legacy-policy'])
                    raise AssertionError('retired CLI accepted')
                except SystemExit as exc:
                    assert exc.code == 2
            retired = await client.post(PREFIX+'/artifacts/activate-legacy-policy',json={})
            assert retired.status_code in (404,405), retired.text
            # Execute the org config CLI against the real ASGI settings endpoints.
            loop = asyncio.get_running_loop()
            from cli.client.client import OpcClient
            def invoke_cli() -> str:
                def request(method: str, url: str, **kwargs: object) -> object:
                    return asyncio.run_coroutine_threadsafe(client.request(method,url,**kwargs),loop).result()
                opc = OpcClient('http://synthetic','synthetic')
                opc._client.close()
                opc._client = SimpleNamespace(request=request,get=lambda url:request('GET',url))
                output = StringIO()
                with patch.object(cli_runtime.OpcClient,'from_env',return_value=opc), redirect_stdout(output):
                    cli_runtime.cmd_orgs_config(argparse.Namespace(slug='alpha',automatic_cleanup='off'))
                    cli_runtime.cmd_orgs_config(argparse.Namespace(slug='alpha',automatic_cleanup=None))
                return output.getvalue()
            cli_output = await asyncio.to_thread(invoke_cli)
            assert cli_output.count('"automatic_cleanup": false') == 2, cli_output
            print('PASS automatic cleanup: default ON/fixed180d/restart/download; post-ON seven-day receipts/one-time system latch; OFF blocks direct expire/purge; restore/quota; overdue rebase/audit actors; API shape/CLI toggle/retired activation')
    # Explicit first OFF defers activation; first API ON attributes it to founder.
    async with fixture(root.parent/'first-off') as (org, client):
        off = await client.put(PREFIX+'/settings/org',json={'shared_artifacts':{'automatic_cleanup':False}})
        assert off.status_code == 200, off.text
        view = off.json()['org']['shared_artifacts']
        assert view['first_effective_on_at'] is None and view['legacy_deadline_projected']
        on = await client.put(PREFIX+'/settings/org',json={'shared_artifacts':{'automatic_cleanup':True}})
        assert on.status_code == 200, on.text
        assert activation_record(org.db._conn)['actor'] == 'founder'
        print('PASS first OFF defers activation; first explicit ON preserves actor')

    await provisional_resume_case(root.parent/'provisional-resume')
    await settings_visibility_case(root.parent)
    await malformed_config_case(root.parent/'malformed-config')


async def provisional_resume_case(root: Path) -> None:
    from runtime.daemon.routes.artifacts import artifact_service
    from runtime.daemon.shared_artifacts_scheduler import sweep
    from runtime.infrastructure.shared_artifact_references import install_reference_seams
    when = [NOW]
    # Review F1: the browser compose path has no stored timeout/expiry while OFF.
    with patch('runtime.infrastructure.shared_artifact_service._utc', side_effect=lambda: when[0]):
        async with fixture(root) as (org, client):
            artifact_service(org)
            install_reference_seams(org)
            activate_fixture(org.db, NOW)
            assert (await client.put(PREFIX+'/settings/org',json={'shared_artifacts':{'automatic_cleanup':False}})).status_code == 200
            uploaded = await client.post(PREFIX+'/artifacts',params={'agent':'founder'},files={'file':('pending.bin',b'pending source')})
            assert uploaded.status_code == 200, uploaded.text
            before = org.db.get_shared_artifact('pending.bin')
            assert before['state'] == 'pending-attribution' and before['expires_at'] is None and before['timeout_at'] is None
            when[0] = NOW+timedelta(days=91)
            resumed = await client.put(PREFIX+'/settings/org',json={'shared_artifacts':{'automatic_cleanup':True}})
            assert resumed.status_code == 200, resumed.text
            expiry = when[0]+timedelta(days=7)
            assert org.db.get_shared_artifact('pending.bin')['expires_at'] == expiry.isoformat(), 'NULL expiry missed resume grace'
            event = json.loads(org.db._conn.execute("SELECT payload FROM audit_log WHERE action='artifact_automatic_cleanup_changed' ORDER BY id DESC LIMIT 1").fetchone()[0])
            assert event['active_rebased'] == 1, event
            sweep(org,when[0].isoformat())
            after = org.db.get_shared_artifact('pending.bin')
            assert after['expires_at'] == expiry.isoformat() and after['recovery_started_at'] is None, after
            # A real GET materializes _timeout, but must preserve the resume grant.
            response = await client.get(PREFIX+'/artifacts/pending.bin')
            assert response.status_code == 200 and response.content == b'pending source'
            assert org.db.get_shared_artifact('pending.bin')['timeout_at'] is not None
            assert org.db.get_shared_artifact('pending.bin')['expires_at'] == expiry.isoformat()
            when[0] = expiry
            sweep(org,when[0].isoformat())
            after = org.db.get_shared_artifact('pending.bin')
            assert after['state'] == 'recoverable' and after['recovery_started_at'] == expiry.isoformat(), after
            assert after['recoverable_until'] == (expiry+timedelta(days=7)).isoformat(), after
            print('PASS review provisional-resume: 2027-02-22 enable; expiry 2027-03-01; recovery through 2027-03-08; audited count=1; timeout preserves grace')


async def settings_visibility_case(root: Path) -> None:
    from runtime.daemon.routes.artifacts import artifact_service
    from runtime.infrastructure.shared_artifact_policy import activation_record
    from runtime.infrastructure.shared_artifact_references import effective_mode, install_reference_seams
    # Review F2: real inventory failures and exhausted scan budget stay local to
    # the artifact block, including first ON and unrelated Settings writes.
    for failure in ('root-unavailable','changed','missing','unsafe','budget'):
        async with fixture(root/('visibility-'+failure)) as (org, client):
            if failure == 'root-unavailable':
                artifact_root = org.root/'artifacts'
                if artifact_root.exists():
                    artifact_root.rmdir()
                artifact_root.symlink_to(org.root/'unavailable-artifact-volume',target_is_directory=True)
                assert not getattr(org.db,'_shared_artifact_service',None)
            else:
                svc = artifact_service(org)
                install_reference_seams(org)
                svc.store.put('known.bin',b'original')
                assert (await client.put(PREFIX+'/settings/org',json={'shared_artifacts':{'automatic_cleanup':False}})).status_code == 200
                assert org.db.get_shared_artifact('known.bin')['state'] == 'legacy_unclassified'
            if failure == 'changed':
                svc.store.put('known.bin',b'changed outside metadata')
            elif failure == 'missing':
                svc.store.path_for('known.bin').unlink()
            elif failure == 'unsafe':
                svc.store.path_for('unsafe.bin').symlink_to(svc.store.path_for('known.bin'))
            context = patch('runtime.infrastructure.shared_artifact_service.SCAN_SECONDS',0) if failure == 'budget' else ExitStack()
            with context:
                expected_reason = dict(root_unavailable='artifact_store_unavailable',changed='known_bytes_changed',missing='known_bytes_missing',unsafe='symlink',budget='scan_incomplete')[failure.replace('-','_')]
                enabled = failure == 'root-unavailable'
                for method, body in (('GET',None),('PUT',{'shared_artifacts':{'automatic_cleanup':False}}),('GET',None),('PUT',{'session_timeout_seconds':7200}),('PUT',{'shared_artifacts':{'automatic_cleanup':True}})):
                    response = await client.request(method,PREFIX+('/settings' if method == 'GET' else '/settings/org'),**({'json':body} if body else {}))
                    assert response.status_code == 200, (failure,method,response.text)
                    if body and 'shared_artifacts' in body:
                        enabled = body['shared_artifacts']['automatic_cleanup']
                    view = response.json()['org']['shared_artifacts']
                    assert view['visibility'] == {'available':False,'reason':expected_reason}, view
                    assert view['legacy_file_count'] is None and view['legacy_bytes'] is None, view
                    assert view['safety_checks']['complete_preview_windows'] is None, view
                    assert view['safety_checks']['refusal_reason'] == 'artifact_visibility_unavailable', view
                    assert view['earliest_possible_permanent_deletion_at'] is None
                    assert view['automatic_cleanup'] is enabled, view
                    assert view['effective_status'] == ('on_waiting_for_safety_checks' if enabled else 'off'), view
                    if body == {'shared_artifacts':{'automatic_cleanup':False}}:
                        if failure != 'root-unavailable':
                            assert svc.automatic_cleanup() is False
                        assert org.db._conn.execute('SELECT automatic_cleanup FROM shared_artifact_cleanup_state WHERE id=1').fetchone()[0] == 0
                        event = org.db._conn.execute("SELECT task_id,agent,payload FROM audit_log WHERE action='artifact_automatic_cleanup_changed' ORDER BY id DESC LIMIT 1").fetchone()
                        payload = json.loads(event['payload'])
                        assert event['task_id'] == 'config:shared_artifacts' and event['agent'] == 'founder', dict(event)
                        assert payload['source'] == 'settings' and payload['old_value'] is True and payload['new_value'] is False, payload
                    if body == {'session_timeout_seconds':7200}:
                        assert response.json()['org']['session_timeout_seconds'] == 7200
                        assert org.db.get_org_setting('session_timeout_seconds') == '7200'
                assert activation_record(org.db._conn) is None, 'incomplete scan activated cleanup'
                if failure == 'root-unavailable':
                    assert not getattr(org.db,'_shared_artifact_service',None)
                    with org.db.shared_artifact_transaction() as conn:
                        assert effective_mode(org,conn,now=NOW)[0] == 'preview'
                    assert activation_record(org.db._conn) is None, 'missing service activated cleanup'
                    state = org.db._conn.execute('SELECT preview_acceptance,source_protection_verified FROM shared_artifact_org_state WHERE id=1').fetchone()
                    assert not state['preview_acceptance'] and not state['source_protection_verified'], dict(state)
                    assert artifact_root.is_symlink() and not artifact_root.exists()
                else:
                    with org.db.shared_artifact_transaction() as conn:
                        assert effective_mode(org,conn,now=NOW)[0] == 'preview'
                    assert org.db.get_shared_artifact('known.bin')['state'] == 'legacy_unclassified'
            print('PASS review inventory-settings: '+failure+'; GET/OFF/unrelated PUT/ON remain usable, null counts, no activation')


async def malformed_config_case(root: Path) -> None:
    from runtime.daemon.routes.artifacts import artifact_service
    from runtime.infrastructure.shared_artifact_policy import settings_view
    from runtime.infrastructure.shared_artifact_references import effective_mode, install_reference_seams
    # Review F3: use parser-invalid YAML, rather than a parseable wrong value.
    async with fixture(root) as (org, client):
        svc = artifact_service(org)
        install_reference_seams(org)
        svc.store.put('healthy.bin',b'healthy source')
        assert (await client.get(PREFIX+'/settings')).status_code == 200
        config = org.root/'org'/'config.yaml'
        config.write_text('shared_artifacts: [\n')
        from runtime.orchestrator.org_config import OrgConfigError
        from runtime.infrastructure.shared_artifact_policy import configured_cleanup
        try:
            configured_cleanup(org.db,org.root)
            raise AssertionError('malformed YAML accepted')
        except OrgConfigError:
            pass
        with org.db.shared_artifact_transaction() as conn:
            assert effective_mode(org,conn,now=NOW) == ('preview','configuration_unavailable')
        download = await client.get(PREFIX+'/artifacts/healthy.bin')
        assert download.status_code == 200 and download.content == b'healthy source'
        listed = await client.get(PREFIX+'/artifacts')
        assert listed.status_code == 200 and listed.json()['artifacts'][0]['name'] == 'healthy.bin'
        view = settings_view(org,now=NOW)
        assert view['visibility'] == {'available':False,'reason':'configuration_unavailable'}, view
        assert view['effective_status'] == 'on_waiting_for_safety_checks'
        assert view['safety_checks']['refusal_reason'] == 'configuration_unavailable'
        assert svc.automatic_cleanup() is True, 'invalid YAML must not grant OFF restore privileges'
        print('PASS review malformed-config-downloads: normalized OrgConfigError; preview/configuration_unavailable; GET/list bytes preserved')

    # QA F1: exercise the shipping Settings routes before first activation,
    # including a saved OFF, instead of stopping at the artifact projection.
    from runtime.infrastructure.shared_artifact_policy import activation_record
    for prior_off in (False, True):
        label = 'saved-off' if prior_off else 'no-preference'
        async with fixture(root.parent/('malformed-settings-'+label)) as (org, client):
            svc = artifact_service(org)
            install_reference_seams(org)
            svc.store.put('held.bin',b'held source')
            if prior_off:
                saved = await client.put(PREFIX+'/settings/org',json={'shared_artifacts':{'automatic_cleanup':False}})
                assert saved.status_code == 200, saved.text
            config = org.root/'org'/'config.yaml'
            config.write_text('shared_artifacts: [\n')
            response = await client.get(PREFIX+'/settings')
            assert response.status_code == 200, response.text
            view = response.json()['org']['shared_artifacts']
            assert view['automatic_cleanup'] is (not prior_off), view
            assert view['effective_status'] == ('off' if prior_off else 'on_waiting_for_safety_checks'), view

            # Refuse ON before any writes, including a combined DB-backed patch.
            state_before = list(org.db._conn.execute('SELECT * FROM shared_artifact_cleanup_state'))
            audits_before = list(org.db._conn.execute("SELECT * FROM audit_log WHERE task_id IN ('config:shared_artifacts','config:session_timeout_seconds')"))
            timeout_before = org.db.get_org_setting('session_timeout_seconds')
            for body in ({'shared_artifacts':{'automatic_cleanup':True}},
                         {'shared_artifacts':{'automatic_cleanup':True},'session_timeout_seconds':8888}):
                refused = await client.put(PREFIX+'/settings/org',json=body)
                assert refused.status_code == 422 and 'malformed YAML' in refused.text, (label,refused.text)
                assert list(org.db._conn.execute('SELECT * FROM shared_artifact_cleanup_state')) == state_before
                assert list(org.db._conn.execute("SELECT * FROM audit_log WHERE task_id IN ('config:shared_artifacts','config:session_timeout_seconds')")) == audits_before
                assert org.db.get_org_setting('session_timeout_seconds') == timeout_before

            off = await client.put(PREFIX+'/settings/org',json={'shared_artifacts':{'automatic_cleanup':False}})
            assert off.status_code == 200, (label,'OFF must persist under malformed YAML',off.text)
            saved_state = list(org.db._conn.execute('SELECT * FROM shared_artifact_cleanup_state'))
            assert len(saved_state) == 1 and saved_state[0]['automatic_cleanup'] == 0
            events = list(org.db._conn.execute("SELECT task_id,agent,payload FROM audit_log WHERE action='artifact_automatic_cleanup_changed' ORDER BY id"))
            assert len(events) == 1, [dict(row) for row in events]
            event = events[0]
            payload = json.loads(event['payload'])
            assert event['task_id'] == 'config:shared_artifacts' and event['agent'] == 'founder', dict(event)
            assert payload['source'] == 'settings' and payload['old_value'] is True and payload['new_value'] is False, payload
            repeated = await client.put(PREFIX+'/settings/org',json={'shared_artifacts':{'automatic_cleanup':False}})
            assert repeated.status_code == 200, repeated.text
            assert list(org.db._conn.execute('SELECT * FROM shared_artifact_cleanup_state')) == saved_state
            assert list(org.db._conn.execute("SELECT task_id,agent,payload FROM audit_log WHERE action='artifact_automatic_cleanup_changed' ORDER BY id")) == events
            timeout = await client.put(PREFIX+'/settings/org',json={'session_timeout_seconds':7200})
            assert timeout.status_code == 200, (label,timeout.text)
            assert timeout.json()['org']['session_timeout_seconds'] == 7200
            assert org.db.get_org_setting('session_timeout_seconds') == '7200'
            timeout_audit = org.db._conn.execute("SELECT agent,payload FROM audit_log WHERE task_id='config:session_timeout_seconds' ORDER BY id DESC LIMIT 1").fetchone()
            assert timeout_audit['agent'] == 'founder' and json.loads(timeout_audit['payload'])['after'] == {'value':7200}, dict(timeout_audit)
            fetched = await client.get(PREFIX+'/settings')
            for result in (off,repeated,timeout,fetched):
                assert result.status_code == 200, result.text
                view = result.json()['org']['shared_artifacts']
                assert view['automatic_cleanup'] is False and view['effective_status'] == 'off', view
                assert view['visibility'] == {'available':False,'reason':'configuration_unavailable'}, view
                assert view['safety_checks']['refusal_reason'] == 'configuration_unavailable', view
                assert view['safety_checks']['complete_preview_windows'] is None
                assert view['legacy_file_count'] is None and view['legacy_bytes'] is None
                assert view['earliest_possible_permanent_deletion_at'] is None
            assert activation_record(org.db._conn) is None
            state = org.db._conn.execute('SELECT preview_acceptance,source_protection_verified FROM shared_artifact_org_state WHERE id=1').fetchone()
            assert not state['preview_acceptance'] and not state['source_protection_verified'], dict(state)
            with org.db.shared_artifact_transaction() as conn:
                assert effective_mode(org,conn,now=NOW) == ('preview','configuration_unavailable')
            assert svc.automatic_cleanup() is True, 'saved OFF must not grant restore authority under invalid YAML'
            assert svc.store.path_for('held.bin').read_bytes() == b'held source'
            assert config.read_text() == 'shared_artifacts: [\n'
            print('PASS QA malformed-settings: '+label+'; GET/OFF/repeated OFF/timeout 200, saved OFF and actor audit, ON 422 without partial commit, no activation/acceptance/deletion')


async def metadata_case(root: Path) -> None:
    async with fixture(root) as (org,client):
        org.db.insert_thread(ThreadRecord(id='THR-origin',subject='Synthetic origin'))
        valid = dict(agent='worker',thread_id='THR-origin',purpose='Persistent reference',retention='default')
        variants = [dict(valid,purpose=None),dict(valid,agent=''),dict(valid,thread_id=None),
                    dict(valid,task_id='TASK-foreign'),dict(valid,thread_id='THR-foreign'),
                    dict(valid,agent='missing'),dict(valid,retention='forever'),
                    dict(valid,retention='reference',reason=' '),
                    dict(valid,expires_at='2027-05-23T00:00:00Z'),
                    dict(valid,expires_at='2026-12-01'),dict(valid,expires_at='bad')]
        for index,values in enumerate(variants):
            before = snapshot(org)
            response = await client.post(PREFIX+'/artifacts',params={k:v for k,v in values.items() if v is not None},
                                         files={'file':('invalid.bin',b'synthetic')})
            assert response.status_code == 422,(index,response.status_code,response.text)
            assert response.json()['detail']['code'] in ('artifact_metadata_required','artifact_metadata_invalid')
            assert snapshot(org) == before,index
        before = snapshot(org)
        cli_omission = await client.post(PREFIX+'/artifacts',headers={'X-HappyRanch-Surface':'cli'},params={'agent':'founder'},files={'file':('cli.bin',b'CLI')})
        assert cli_omission.status_code == 422,cli_omission.text
        assert snapshot(org) == before
        missing_file = await client.post(PREFIX+'/artifacts',params=valid)
        assert missing_file.status_code == 422,missing_file.text
        assert missing_file.json()['detail']['code'] == 'artifact_metadata_invalid',missing_file.text
        bad_model = await client.post(PREFIX+'/artifacts/missing/renew',json={'agent':None})
        assert bad_model.status_code == 422,bad_model.text
        assert bad_model.json()['detail']['code'] == 'artifact_metadata_invalid',bad_model.text
        for retention,days in [('default',90),('reference',180)]:
            response = await client.post(PREFIX+'/artifacts',params={**valid,'name':retention+'.bin','retention':retention,'reason':'design reference'},files={'file':('source.bin',b'source')})
            assert response.status_code == 200,response.text
            assert datetime.fromisoformat(response.json()['expires_at']) == NOW+timedelta(days=days)
        print('PASS metadata: 11 invalid cases leave zero bytes/rows; exact90/180 grants')


async def provisional_case(root: Path) -> None:
    root.mkdir()
    for boundary in ('stat','identity','peer','cleanup'):
        await compose_custody_case(root/('shared-'+boundary),fault=boundary)
    await compose_custody_case(root/'private-stat',private=True)
    clock = [NOW]
    with patch('runtime.infrastructure.shared_artifact_service._utc',side_effect=lambda:clock[0]):
        async with fixture(root/'normal') as (org,client):
            put = await client.post(PREFIX+'/artifacts',params={'agent':'founder','name':'browser.bin'},files={'file':('browser.bin',b'founder')})
            assert put.status_code == 200,put.text
            pending = put.json()
            assert (pending['state'],pending['owner_kind'],pending['owner'],pending['owner_agent_id']) == ('pending-attribution','human','founder','engineering_manager')
            assert pending['origin_thread_id'] is None and pending['expires_at'] is None
            clock[0] += timedelta(hours=24)
            downloaded = await client.get(PREFIX+'/artifacts/browser.bin')
            assert downloaded.status_code == 200,downloaded.text
            row = org.db.get_shared_artifact('browser.bin')
            assert datetime.fromisoformat(row['expires_at']) == NOW+timedelta(days=90)
            assert org.db._conn.execute("SELECT COUNT(*) FROM shared_artifact_notice_receipts WHERE notice_kind='attribution_timeout'").fetchone()[0] == 1
            compose = await client.post(PREFIX+'/threads',json={'subject':'Private binding','recipients':['worker'],'body_markdown':'hello','attachments':[{'artifact_name':'browser.bin'}]})
            assert compose.status_code == 200,compose.text
            tid = compose.json()['thread_id']
            row = org.db.get_shared_artifact('browser.bin')
            assert row['origin_thread_id'] == tid and row['purpose'] == 'thread attachment'
            assert row['owner_agent_id'] == 'manager',row
            expiry = row['expires_at']
            clock[0] += timedelta(days=1)
            compose2 = await client.post(PREFIX+'/threads',json={'subject':'Another link','recipients':['worker'],'body_markdown':'hello','attachments':[{'artifact_name':'browser.bin'}]})
            assert compose2.status_code == 200,compose2.text
            assert org.db.get_shared_artifact('browser.bin')['expires_at'] == expiry
            detail = await client.get(PREFIX+'/threads/'+tid)
            attachment = detail.json()['messages'][0]['attachments'][0]
            assert attachment['generation'] == 1 and attachment['lifecycle']['owner'] == 'founder'
            # Pre-ID CLI multipart path derives the real thread origin inside its transaction.
            response = await client.post(PREFIX+'/threads',params={'shared_uploads':'true'},
                data={'body':json.dumps({'subject':'Multipart','recipients':['worker'],'body_markdown':'hello'})},files=[('files',('shared.bin',b'multipart'))])
            assert response.status_code == 200,response.text
            tid2 = response.json()['thread_id']
            row = org.db._conn.execute("SELECT * FROM shared_artifact_generations WHERE origin_thread_id=?",(tid2,)).fetchone()
            assert row is not None,'canonical source must have a generation row'
            assert row['owner_kind'] == 'human' and row['owner_agent_id'] == 'manager'
            # Binding audit and final COMMIT failure roll back the entire new thread.
            await client.post(PREFIX+'/artifacts',params={'agent':'founder','name':'rollback.bin'},files={'file':('rollback.bin',b'rollback')})
            def thread_rows() -> tuple:
                return tuple(org.db._conn.execute(f'SELECT COUNT(*) FROM {table}').fetchone()[0]
                             for table in ('threads','thread_participants','thread_messages','shared_artifact_thread_links'))
            counts = thread_rows()
            from runtime.infrastructure.audit_logger import AuditLogger
            original = AuditLogger.log_artifact_transition
            def fail_binding(logger: object, **kwargs: object) -> None:
                if kwargs['action'] == 'artifact_attribution_bound':
                    raise RuntimeError('synthetic_binding_audit_failure')
                original(logger,**kwargs)
            body = {'subject':'Rollback','recipients':['worker'],'body_markdown':'hello','attachments':[{'artifact_name':'rollback.bin'}]}
            with patch.object(AuditLogger,'log_artifact_transition',fail_binding):
                try:
                    await client.post(PREFIX+'/threads',json=body)
                    assert False
                except RuntimeError:
                    pass
            assert thread_rows() == counts
            assert org.db.get_shared_artifact('rollback.bin')['origin_thread_id'] is None
            raw = org.db._conn
            org.db._conn = CommitFailure(raw,2)
            try:
                await client.post(PREFIX+'/threads',json=body)
                assert False
            except sqlite3.OperationalError:
                pass
            finally:
                org.db._conn = raw
            assert thread_rows() == counts
            assert org.db.get_shared_artifact('rollback.bin')['state'] == 'pending-attribution'
            before = snapshot(org)
            org.db._conn = CommitFailure(raw,2)
            try:
                await client.post(PREFIX+'/threads',params={'shared_uploads':'true'},data={'body':json.dumps({'subject':'Compensate','recipients':['worker'],'body_markdown':'hello'})},files=[('files',('new shared.bin',b'compensate'))])
                assert False
            except sqlite3.OperationalError:
                pass
            finally:
                org.db._conn = raw
            assert snapshot(org) == before and thread_rows() == counts
            # Concurrent attaches bind once, retaining first provenance.
            responses = await asyncio.gather(client.post(PREFIX+'/threads',json=body),client.post(PREFIX+'/threads',json=body))
            assert all(response.status_code == 200 for response in responses)
            assert org.db._conn.execute("SELECT COUNT(*) FROM audit_log WHERE action='artifact_attribution_bound' AND task_id='artifact:rollback.bin'").fetchone()[0] == 1
            # Mixed private/shared composition retains the separate private store.
            mixed = await client.post(PREFIX+'/threads',data={'body':json.dumps(body)},files=[('files',('private.bin',b'private'))])
            assert mixed.status_code == 200,mixed.text
            mixed_detail = await client.get(PREFIX+'/threads/'+mixed.json()['thread_id'])
            mixed_attachments = mixed_detail.json()['messages'][0]['attachments']
            assert len(mixed_attachments) == 2 and mixed_attachments[1]['thread_attachment_id']
            # Due provisional attachment cannot grant a silent restore.
            await client.post(PREFIX+'/artifacts',params={'agent':'founder','name':'expired.bin'},files={'file':('expired.bin',b'expired provisional')})
            clock[0] = NOW+timedelta(days=100)
            expired_body = {'subject':'Expired provisional','recipients':['worker'],'body_markdown':'hello','attachments':[{'artifact_name':'expired.bin'}]}
            rejected = await client.post(PREFIX+'/threads',json=expired_body)
            assert rejected.status_code == 409,rejected.text
            assert org.db.get_shared_artifact('expired.bin')['origin_thread_id'] is None
            # Synthetic B proof input drives A's real recovery/restore/bind seam.
            org.db._shared_artifact_reference_checker = lambda conn,row:'absent'
            org.db._shared_artifact_effective_mode = lambda conn:'enforce'
            activate_fixture(org.db, clock[0])
            unavailable = await client.get(PREFIX+'/artifacts/expired.bin')
            assert unavailable.status_code == 410,unavailable.text
            restored = await client.post(PREFIX+'/artifacts/expired.bin/restore',json={'agent':'founder','continuing_use':'Attach current reference','expires_at':(clock[0]+timedelta(days=90)).isoformat()})
            assert restored.status_code == 200 and restored.json()['state'] == 'pending-attribution',restored.text
            rebound = await client.post(PREFIX+'/threads',json=expired_body)
            assert rebound.status_code == 200,rebound.text
            assert org.db.get_shared_artifact('expired.bin')['origin_thread_id'] == rebound.json()['thread_id']
            print('PASS provisional: exact24h timeout once; atomic real-THR bind, replay keeps expiry; shared multipart')


class CommitFailure:
    def __init__(self,conn: object,nth: int) -> None:
        self.conn,self.nth,self.count = conn,nth,0
    def __getattr__(self,name: str) -> object:
        return getattr(self.conn,name)
    def commit(self) -> None:
        self.count += 1
        if self.count == self.nth:
            raise sqlite3.OperationalError('synthetic_commit_failure')
        self.conn.commit()


def service_case(root: Path) -> None:
    root.mkdir()
    db = Database(root/'private.sqlite')
    db.insert_thread(ThreadRecord(id='THR-origin',subject='Synthetic'))
    svc = SharedArtifactService(db,ArtifactStore(root/'artifacts'),clock=lambda:NOW,known_agents={'worker'})
    meta = svc.metadata(agent='worker',thread_id='THR-origin',purpose='Persistent',retention='default')
    db._shared_artifact_reference_checker = lambda conn,row:'absent'
    first = svc.put('exact.bin',b'one',meta)
    operation_id = str(uuid.uuid4())
    second = svc.put('exact.bin',b'two',meta,operation_id=operation_id)
    assert first['generation'] == 1 and second['generation'] == 2
    assert svc.put('exact.bin',b'two',meta,operation_id=operation_id)['generation'] == 2
    try:
        svc.lookup('exact.bin',1)
        assert False,'old generation must be explainable'
    except SharedArtifactError as exc:
        assert exc.status == 410 and exc.detail['reason'] == 'replaced'
    assert svc.store.read('exact.bin') == b'two'
    # Simulate failure after rename, before the final COMMIT: durable intent finalizes once.
    raw = db._conn
    db._conn = CommitFailure(raw,4)
    failed_id = str(uuid.uuid4())
    try:
        svc.put('commit.bin',b'committed bytes',meta,operation_id=failed_id)
        assert False,'forced COMMIT must fail'
    except sqlite3.OperationalError:
        pass
    finally:
        db._conn = raw
    op = raw.execute('SELECT * FROM shared_artifact_operations WHERE operation_id=?',(failed_id,)).fetchone()
    assert op['phase'] == 'prepared' and svc.store.read('commit.bin') == b'committed bytes'
    svc.reconcile_operation(failed_id)
    svc.reconcile_operation(failed_id)
    assert raw.execute("SELECT COUNT(*) FROM audit_log WHERE action='artifact_put' AND json_extract(payload,'$.operation_id')=?",(failed_id,)).fetchone()[0] == 1
    # Rename failure preserves old bytes and releases only positively owned staging.
    failure_id = str(uuid.uuid4())
    with patch('runtime.infrastructure.shared_artifact_service.os.replace',side_effect=OSError('synthetic_rename_failure')):
        try:
            svc.put('exact.bin',b'refused',meta,operation_id=failure_id)
            assert False
        except OSError:
            pass
    assert svc.store.read('exact.bin') == b'two'
    op = raw.execute('SELECT phase,reserved_bytes FROM shared_artifact_operations WHERE operation_id=?',(failure_id,)).fetchone()
    assert tuple(op) == ('aborted',0),tuple(op)
    # Exact failed request retries its original generation/operation.
    assert svc.put('exact.bin',b'refused',meta,operation_id=failure_id)['generation'] == 3
    # Staging failure cannot strand quota reservations or public bytes.
    stage_id = str(uuid.uuid4())
    with patch('runtime.infrastructure.shared_artifact_service.os.fsync',side_effect=OSError('synthetic_stage_failure')):
        try:
            svc.put('stage.bin',b'stage',meta,operation_id=stage_id)
            assert False
        except OSError:
            pass
    assert not svc.store.exists('stage.bin')
    assert tuple(raw.execute('SELECT phase,reserved_bytes FROM shared_artifact_operations WHERE operation_id=?',(stage_id,)).fetchone()) == ('aborted',0)
    before_audit = raw.execute('SELECT COUNT(*) FROM shared_artifact_operations').fetchone()[0]
    with patch.object(svc,'_event',side_effect=RuntimeError('synthetic_audit_failure')):
        try:
            svc.put('audit.bin',b'audit',meta)
            assert False
        except RuntimeError:
            pass
    assert not svc.store.exists('audit.bin')
    assert raw.execute('SELECT COUNT(*) FROM shared_artifact_operations').fetchone()[0] == before_audit
    db._shared_artifact_reference_checker = lambda conn,row:'live'
    try:
        svc.put('exact.bin',b'live refused',meta)
        assert False
    except SharedArtifactError as exc:
        assert exc.detail['code'] == 'artifact_live_dependency'
    assert svc.store.read('exact.bin') == b'refused'
    db._shared_artifact_reference_checker = lambda conn,row:'absent'
    # Old writer bytes are legacy with null expiry, counted and non-overwritable.
    svc.store.put('legacy.bin',b'legacy')
    with db.shared_artifact_transaction() as conn:
        used,reserved = svc.reconcile_usage_uncommitted(conn)
    assert used == sum(p.stat().st_size for p in svc.store.root.rglob('*') if p.is_file()) and reserved == 0
    assert db.get_shared_artifact('legacy.bin')['expires_at'] is None
    try:
        svc.put('legacy.bin',b'new',meta)
        assert False
    except SharedArtifactError as exc:
        assert exc.detail['code'] == 'artifact_name_retained'
    assert svc.store.read('legacy.bin') == b'legacy'
    svc.clock = lambda:NOW-timedelta(days=100)
    oldmeta = svc.metadata(agent='worker',thread_id='THR-origin',purpose='Old reference',retention='default')
    svc.put('late.bin',b'late',oldmeta)
    svc.clock = lambda:NOW
    db._shared_artifact_effective_mode = lambda conn:'enforce'
    activate_fixture(db, NOW)
    try:
        svc.lookup('late.bin')
        assert False
    except SharedArtifactError as exc:
        assert exc.status == 410
    late = db.get_shared_artifact('late.bin')
    assert late['recovery_started_at'] == NOW.isoformat()
    assert late['recoverable_until'] == (NOW+timedelta(days=7)).isoformat()
    db.insert_thread(ThreadRecord(id='THR-notice',subject='Synthetic notice primitive'))
    expiry = db.get_shared_artifact('exact.bin')['expires_at']
    with db.shared_artifact_transaction():
        first_notice = db.shared_artifact_notice_uncommitted(name='exact.bin',generation=3,expires_at=expiry,
            notice_kind='expiry',destination_thread_id='THR-notice',payload={'file':'exact.bin','owner':'worker','expiry':expiry})
        same_notice = db.shared_artifact_notice_uncommitted(name='exact.bin',generation=3,expires_at=expiry,
            notice_kind='expiry',destination_thread_id='THR-notice',payload={'file':'exact.bin','owner':'worker','expiry':expiry})
    assert first_notice == same_notice
    before_messages = raw.execute("SELECT COUNT(*) FROM thread_messages WHERE thread_id='THR-notice'").fetchone()[0]
    with patch.object(db,'insert_audit_log_uncommitted',side_effect=RuntimeError('synthetic_notice_audit_failure')):
        try:
            with db.shared_artifact_transaction():
                db.shared_artifact_notice_uncommitted(name='exact.bin',generation=3,expires_at=expiry,
                    notice_kind='attribution_timeout',destination_thread_id='THR-notice',payload={'file':'exact.bin'})
            assert False
        except RuntimeError:
            pass
    assert raw.execute("SELECT COUNT(*) FROM thread_messages WHERE thread_id='THR-notice'").fetchone()[0] == before_messages
    assert raw.execute("SELECT COUNT(*) FROM shared_artifact_notice_receipts WHERE notice_kind='attribution_timeout'").fetchone()[0] == 0
    db.close()
    reopened = Database(root/'private.sqlite')
    assert reopened.get_shared_artifact('legacy.bin')['expires_at'] == (NOW+timedelta(days=172)).isoformat()
    reopened.close()
    print('PASS journal: exact overwrite/history/replay; forced final COMMIT recovery once; rename compensation/retry; activated legacy fixed180d')


async def concurrent_custom_download(org: object, client: object) -> None:
    """The real caller transaction must fence a GET of committed bytes."""
    from runtime.daemon.routes import custom_skills
    org.db.insert_thread(ThreadRecord(id='THR-concurrent',subject='Synthetic'))
    put = await client.post(PREFIX+'/artifacts',params=dict(agent='worker',thread_id='THR-concurrent',
        purpose='Persistent',retention='default',name='existing.bin'),files={'file':('existing.bin',b'existing')})
    assert put.status_code == 200,put.text
    entered,release = threading.Event(),threading.Event()
    original = custom_skills._write_artifact
    def paused_write(*args: object, **kwargs: object) -> None:
        entered.set()
        if not release.wait(5):
            raise TimeoutError('synthetic writer barrier timed out')
        original(*args,**kwargs)
    payload = dict(slug='concurrent-source',name='Concurrent',skill_md='---\nname: concurrent-source\ndescription: Synthetic source.\n---\n\nSynthetic.')
    with patch.object(custom_skills,'_write_artifact',paused_write):
        creation = asyncio.create_task(client.post(PREFIX+'/custom-skills',json=payload))
        download = None
        try:
            assert await asyncio.to_thread(entered.wait,3)
            assert org.db._conn.in_transaction
            download = asyncio.create_task(client.get(PREFIX+'/artifacts/existing.bin'))
            done,_ = await asyncio.wait({download},timeout=0.1)
        finally:
            release.set()
            outcomes = await asyncio.gather(creation,*([download] if download else []),return_exceptions=True)
        assert not done,('committed artifact GET must wait for caller ownership',outcomes)
        assert outcomes[0].status_code == 201,outcomes
        assert outcomes[1].status_code == 200 and outcomes[1].content == b'existing',outcomes
    print('PASS concurrent custom GET: waited for caller COMMIT; writer201/download200 original bytes')


async def compose_custody_case(root: Path, *, private: bool = False, fault: str = 'stat') -> None:
    """Native post-publication faults must compensate or retain durable custody."""
    async with fixture(root) as (org,client):
        from runtime.daemon.routes.artifacts import artifact_service
        svc = artifact_service(org)
        if private:
            seed = await client.post(PREFIX+'/artifacts',params={'agent':'founder','name':'seed.bin'},files={'file':('seed.bin',b'seed')})
            assert seed.status_code == 200,seed.text
        before_threads = org.db._conn.execute('SELECT COUNT(*) FROM threads').fetchone()[0]
        original_stat,original_identity = Path.stat,SharedArtifactService.identity
        original_os_stat = os.stat
        injected = []
        published = []
        def selected(path: Path) -> bool:
            return (path.parent.name == 'attachments' if private else path.parent == org.root/'artifacts' and path.name.endswith('-shared.bin'))
        def fail_stat(path: Path, *args: object, **kwargs: object) -> object:
            result = original_stat(path,*args,**kwargs)
            if selected(path) and not injected:
                injected.append(path)
                raise OSError('synthetic native post-rename stat failure')
            return result
        def fail_private_stat(path: object, *args: object, **kwargs: object) -> object:
            result = original_os_stat(path, *args, **kwargs)
            if isinstance(path, str) and path.startswith('att-') and kwargs.get('dir_fd') is not None and not injected:
                row = org.db._conn.execute("SELECT metadata_json FROM shared_artifact_operations WHERE operation='compose_private' "
                    "AND json_extract(metadata_json,'$.attachment_id')=?", (path,)).fetchone()
                metadata = json.loads(row[0])
                injected.append(org.root/'threads'/metadata['thread_id']/'attachments'/path)
                raise OSError('synthetic native private publication stat failure')
            return result
        def fail_identity(owner: object, path: Path, **kwargs: object) -> dict:
            if selected(path) and not injected:
                injected.append(path)
                raise OSError('synthetic post-publication identity failure')
            return original_identity(owner,path,**kwargs)
        def fail_after_identity(owner: object, conn: object, operation: object, row: dict) -> None:
            path = svc.store.path_for(row['name'])
            published.append(path)
            if fault == 'peer':
                replacement = path.with_suffix('.peer')
                replacement.write_bytes(b'peer-owned')
                replacement.replace(path)
            raise OSError('synthetic later compose failure')
        body = {'subject':'Failed compose','recipients':['worker'],'body_markdown':'hello'}
        if private:
            body['attachments'] = [{'artifact_name':'seed.bin'}]
        context = (patch.object(os,'stat',fail_private_stat) if private and fault == 'stat' else
                   patch.object(Path,'stat',fail_stat) if fault == 'stat' else
                   patch.object(SharedArtifactService,'identity',fail_identity) if fault == 'identity' else
                   patch.object(SharedArtifactService,'_finalize_put',fail_after_identity))
        try:
            with ExitStack() as stack:
                stack.enter_context(context)
                if fault == 'cleanup':
                    stack.enter_context(patch.object(ArtifactStore,'delete',side_effect=OSError('synthetic cleanup failure')))
                await client.post(PREFIX+'/threads',params={} if private else {'shared_uploads':'true'},
                    data={'body':json.dumps(body)},files=[('files',('shared.bin',b'compose-orphan'))])
            assert False,'expected synthetic publication fault'
        except OSError:
            pass
        assert injected or published,'fault must execute at the native publication boundary'
        assert org.db._conn.execute('SELECT COUNT(*) FROM threads').fetchone()[0] == before_threads
        assert org.db._conn.execute('SELECT COUNT(*) FROM thread_scoped_attachments').fetchone()[0] == 0
        paths = injected or published
        remaining = paths[0].exists()
        if remaining:
            operation = org.db._conn.execute("SELECT * FROM shared_artifact_operations WHERE phase NOT IN ('committed','aborted')").fetchone()
            assert operation is not None,('uncompensated compose bytes need durable custody',private,fault)
            database_path = org.db._conn.execute('PRAGMA database_list').fetchone()[2]
            with sqlite3.connect(database_path) as independent:
                assert independent.execute('SELECT phase FROM shared_artifact_operations WHERE operation_id=?',(operation['operation_id'],)).fetchone() is not None,'custody must survive the caller rollback on disk'
            if not private:
                name = paths[0].relative_to(org.root/'artifacts').as_posix()
                for _ in range(2):
                    response = await client.get(PREFIX+'/artifacts/'+name)
                    assert response.status_code == 503,('failed compose must never become legacy/download200',fault,response.text)
                assert org.db.get_shared_artifact(name) is None,'uncertain bytes must not be legacy-adopted'
                if fault == 'identity':
                    # Real activation and later list discovery must both leave
                    # uncertain compose bytes outside legacy grace.
                    svc.store.put('healthy-before.bin', b'healthy before activation')
                    with org.db.shared_artifact_transaction() as conn:
                        svc.reconcile_usage_uncommitted(conn)
                    activated = await client.get(PREFIX+'/settings')
                    assert activated.status_code == 200, activated.text
                    assert activated.json()['org']['shared_artifacts']['legacy_file_count'] == 1, activated.text
                    assert org.db.get_shared_artifact(name) is None
                    svc.store.put('healthy-after.bin', b'healthy after activation')
                    listed = await client.get(PREFIX+'/artifacts')
                    assert listed.status_code == 200, ('held compose must not abort healthy listing', listed.text)
                    rows = {row['name']:row for row in listed.json()['artifacts']}
                    assert set(rows) == {name, 'healthy-before.bin', 'healthy-after.bin'}, rows
                    for healthy in ('healthy-before.bin', 'healthy-after.bin'):
                        assert rows[healthy]['retention_class'] == 'legacy_grace', rows[healthy]
                        assert rows[healthy]['expires_at'] == (NOW+timedelta(days=180)).isoformat()
                        assert rows[healthy]['renew_command'] and rows[healthy]['download_command']
                        assert (await client.get(PREFIX+'/artifacts/'+healthy)).status_code == 200
                    held = rows[name]
                    assert held['state'] == 'publication_pending' and held['hold_reason'] == 'artifact_operation_pending', held
                    assert held['reason'] == 'compose_compensation_unproven' and held['operation_id'] == operation['operation_id'], held
                    assert held['generation'] is None and held['expires_at'] is None, held
                    available = await client.get(PREFIX+'/artifacts', params={'available_only':'true'})
                    assert available.status_code == 200, available.text
                    assert {row['name'] for row in available.json()['artifacts']} == {'healthy-before.bin', 'healthy-after.bin'}
                    response = await client.get(PREFIX+'/artifacts/'+name)
                    assert response.status_code == 503 and response.json()['detail']['code'] == 'artifact_operation_pending', response.text
                    assert org.db.get_shared_artifact(name) is None
                    assert not org.db._conn.execute('SELECT 1 FROM shared_artifact_generations WHERE name=?', (name,)).fetchone(), 'no generation or legacy deadline for held bytes'
                    assert tuple(org.db._conn.execute('SELECT * FROM shared_artifact_operations WHERE operation_id=?', (operation['operation_id'],)).fetchone()) == tuple(operation), 'listing must preserve the custody receipt'
                    from cli.commands import artifacts as cli_artifacts
                    output = StringIO()
                    with patch.object(cli_artifacts.OpcClient, 'from_env', return_value=SimpleNamespace(list_artifacts=lambda **kwargs:listed.json())), patch.object(cli_artifacts._shared, '_fetch_available_orgs', return_value=['alpha']), redirect_stdout(output):
                        cli_artifacts.cmd_artifacts_list(argparse.Namespace(org='alpha', prefix='', available_only=False))
                    assert name in output.getvalue() and 'publication_pending' in output.getvalue()
                    assert 'artifact_operation_pending' in output.getvalue() and 'compose_compensation_unproven' in output.getvalue(), output.getvalue()
                    print('PASS compose custody identity: activation/list keep healthy guidance, held entry, GET503 and no legacy generation/deadline; CLI explains hold')
            if fault == 'peer':
                assert paths[0].read_bytes() == b'peer-owned','never compensate a replacement inode'
        else:
            assert not org.db._conn.execute("SELECT 1 FROM shared_artifact_operations WHERE phase NOT IN ('committed','aborted')").fetchone()
        print(f'PASS compose custody: private={private} fault={fault}; rollback plus '+('durable hold' if remaining else 'positive compensation'))


async def custom_case(root: Path) -> None:
    from runtime.daemon.routes import custom_skills
    root.mkdir()
    async with fixture(root/'concurrent') as (org,client):
        await concurrent_custom_download(org,client)
    async with fixture(root/'sources') as (org,client):
        def payload(slug: str) -> dict:
            return {'slug':slug,'name':slug,'skill_md':f'---\nname: {slug}\ndescription: Synthetic artifact admission case.\n---\n\nSynthetic bounded instruction.\n'}
        response = await client.post(PREFIX+'/custom-skills',json=payload('artifact-positive'))
        assert response.status_code == 201,response.text
        row = org.db._conn.execute('SELECT * FROM shared_artifact_generations').fetchone()
        assert row is not None,'canonical source must have a generation row'
        assert row['owner_kind'] == 'human' and row['owner_agent_id'] == 'engineering_manager'
        assert row['system_derived'] == 1 and row['protected_source'] == 1
        assert row['origin_task_id'] is None and 'artifact-positive' in row['purpose']
        assert org.db._conn.execute("SELECT COUNT(*) FROM shared_artifact_operations WHERE phase='committed'").fetchone()[0] == 1
        org.db.insert_task(TaskRecord(id='TASK-source',assigned_agent='worker',team='retiring',brief='Synthetic source authoring.',status=TaskStatus.IN_PROGRESS,current_session_id='sess-source'))
        org.sessions.set_active('TASK-source','worker','sess-source',org_slug=org.slug)
        bearer = client.headers.pop('Authorization')
        try:
            agent_response = await client.post(PREFIX+'/custom-skills/agent-create',params={'session_id':'sess-source'},json=payload('artifact-agent'))
        finally:
            client.headers['Authorization'] = bearer
        assert agent_response.status_code == 201,agent_response.text
        agent_row = org.db._conn.execute("SELECT * FROM shared_artifact_generations WHERE owner='worker'").fetchone()
        assert agent_row['owner_kind'] == 'agent' and agent_row['origin_task_id'] == 'TASK-source'
        for kind in ('blob','commit'):
            before = snapshot(org)
            versions = org.db._conn.execute('SELECT COUNT(*) FROM custom_skill_versions').fetchone()[0]
            if kind == 'blob':
                context = patch.object(ArtifactStore,'put',side_effect=OSError('synthetic_blob_failure'))
            else:
                context = patch.object(org.db,'_conn',CommitFailure(org.db._conn,1))
            try:
                with context:
                    await client.post(PREFIX+'/custom-skills',json=payload('artifact-'+kind))
                assert False,kind
            except (OSError,sqlite3.OperationalError):
                pass
            assert snapshot(org) == before,kind
            assert org.db._conn.execute('SELECT COUNT(*) FROM custom_skill_versions').fetchone()[0] == versions
        store = ArtifactStore(org.root/'artifacts')
        store.put('custom-skills/blocked-skill',b'preexisting peer alias')
        before = snapshot(org)
        versions = org.db._conn.execute('SELECT COUNT(*) FROM custom_skill_versions').fetchone()[0]
        collision = await client.post(PREFIX+'/custom-skills',json=payload('blocked-skill'))
        assert collision.status_code == 400 and collision.json()['detail']['code'] == 'invalid_artifact_name',collision.text
        assert snapshot(org) == before and store.read('custom-skills/blocked-skill') == b'preexisting peer alias'
        assert org.db._conn.execute('SELECT COUNT(*) FROM custom_skill_versions').fetchone()[0] == versions
        print('PASS custom sources: version create counted/journaled; forced blob and COMMIT failures leave zero residue')


async def quota_and_history_case(root: Path) -> None:
    async with fixture(root) as (org,client):
        org.db.insert_thread(ThreadRecord(id='THR-origin',subject='Synthetic'))
        put = await client.post(PREFIX+'/artifacts',params={'agent':'worker','thread_id':'THR-origin','purpose':'Persistent','retention':'default','name':'history.bin'},files={'file':('history.bin',b'history')})
        assert put.status_code == 200,put.text
        svc = org.db._shared_artifact_service
        with org.db.shared_artifact_transaction() as conn:
            used,reserved = svc.reconcile_usage_uncommitted(conn)
            remaining = QUOTA_BYTES-used
            # Private synthetic in-flight requests, using the real quota amount.
            index = 0
            while remaining:
                size = min(10*1024*1024,remaining)
                index += 1
                conn.execute("INSERT INTO shared_artifact_operations(operation_id,name,generation,operation,phase,reserved_bytes,created_at,updated_at) VALUES(?,?,1,'put','reserved',?,?,?)",(str(uuid.uuid4()),f'reservation-{index}',size,NOW.isoformat(),NOW.isoformat()))
                remaining -= size
            assert svc.reconcile_usage_uncommitted(conn) == (used,QUOTA_BYTES-used)
        before = snapshot(org)
        refusal = await client.post(PREFIX+'/artifacts',params={'agent':'worker','thread_id':'THR-origin','purpose':'Persistent','retention':'default','name':'full.bin'},files={'file':('full.bin',b'x')})
        assert refusal.status_code == 413,refusal.text
        assert refusal.json()['detail']['quota_bytes'] == 5_000_000_000
        assert snapshot(org) == before
        with org.db.shared_artifact_transaction() as conn:
            conn.execute("UPDATE shared_artifact_operations SET reserved_bytes=reserved_bytes-1 WHERE operation_id=(SELECT operation_id FROM shared_artifact_operations WHERE name LIKE 'reservation-%' LIMIT 1)")
        exact = await client.post(PREFIX+'/artifacts',params={'agent':'worker','thread_id':'THR-origin','purpose':'Persistent','retention':'default','name':'exact-limit.bin'},files={'file':('exact-limit.bin',b'x')})
        assert exact.status_code == 200,exact.text
        with org.db.shared_artifact_transaction() as conn:
            used_now,reserved_now = svc.reconcile_usage_uncommitted(conn)
            assert used_now+reserved_now == QUOTA_BYTES
        assert (await client.get(PREFIX+'/artifacts/history.bin')).content == b'history'
        thread = await client.post(PREFIX+'/threads',json={'subject':'Historical link','recipients':['worker'],'body_markdown':'Synthetic history','attachments':[{'artifact_name':'history.bin'}]})
        assert thread.status_code == 200,thread.text
        historical_id = thread.json()['thread_id']
        with org.db.shared_artifact_transaction() as conn:
            conn.execute("UPDATE threads SET status='archived',archived_at=? WHERE id=?",(NOW.isoformat(),historical_id))
        # Existing counted recovery bytes restore at full quota without reserving again.
        with org.db.shared_artifact_transaction() as conn:
            conn.execute("UPDATE shared_artifact_generations SET state='recoverable',expired_on=?,recovery_started_at=?,recoverable_until=?,reason='retention_expired' WHERE name='history.bin'",(NOW.isoformat(),NOW.isoformat(),(NOW+timedelta(days=7)).isoformat()))
        missing = await client.get(PREFIX+'/artifacts/history.bin')
        assert missing.status_code == 410 and missing.json()['detail']['code'] == 'artifact_unavailable'
        assert missing.json()['detail']['owner'] == 'worker' and missing.json()['detail']['can_restore'] is True
        from cli.client.client import OpcClient
        from cli.commands.artifacts import cmd_artifacts_get
        loop = asyncio.get_running_loop()
        def bridge_get(path: str, **kwargs: object) -> object:
            return asyncio.run_coroutine_threadsafe(client.get(path,**kwargs),loop).result()
        destination = root/'unchanged.bin'
        destination.write_bytes(b'keep destination')
        def cli_get() -> tuple[int,str]:
            opc = OpcClient.__new__(OpcClient)
            opc._client = SimpleNamespace(get=bridge_get)
            output = StringIO()
            with patch.object(OpcClient,'from_env',return_value=opc),redirect_stderr(output):
                try:
                    cmd_artifacts_get(argparse.Namespace(org='alpha',name='history.bin',generation=None,output=destination))
                except SystemExit as exc:
                    return exc.code,output.getvalue()
            return 0,output.getvalue()
        code,message = await asyncio.to_thread(cli_get)
        assert code == 1 and 'worker' in message and 'retention_expired' in message,(code,message)
        assert destination.read_bytes() == b'keep destination'
        from cli.commands.threads import cmd_threads_show
        def cli_show() -> str:
            opc = OpcClient.__new__(OpcClient)
            opc._client = SimpleNamespace(get=bridge_get)
            output = StringIO()
            with patch.object(OpcClient,'from_env',return_value=opc),redirect_stdout(output):
                cmd_threads_show(argparse.Namespace(org='alpha',thread_id=historical_id,json=False))
            return output.getvalue()
        shown = await asyncio.to_thread(cli_show)
        assert 'unavailable:' in shown and 'worker' in shown and 'retention_expired' in shown,shown
        restored = await client.post(PREFIX+'/artifacts/history.bin/restore',json={'agent':'worker','continuing_use':'Needed reference','expires_at':(NOW+timedelta(days=90)).isoformat()})
        assert restored.status_code == 200,restored.text
        renewal = await client.post(PREFIX+'/artifacts/history.bin/renew',json={'agent':'worker','continuing_use':'Needed reference','expires_at':(NOW+timedelta(days=90,microseconds=1)).isoformat()})
        assert renewal.status_code == 422,renewal.text
        previous = org.db.get_shared_artifact('history.bin')['expires_at']
        await client.get(PREFIX+'/artifacts/history.bin')
        assert org.db.get_shared_artifact('history.bin')['expires_at'] == previous
        reference = await client.post(PREFIX+'/artifacts/history.bin/renew',json={'agent':'worker','continuing_use':'Design reference','retention':'reference','reason':'Current design source','expires_at':(NOW+timedelta(days=180)).isoformat()})
        assert reference.status_code == 200,reference.text
        beyond = await client.post(PREFIX+'/artifacts/history.bin/renew',json={'agent':'worker','continuing_use':'Design reference','retention':'reference','reason':'Current design source','expires_at':(NOW+timedelta(days=180,microseconds=1)).isoformat()})
        assert beyond.status_code == 422,beyond.text
        with org.db.shared_artifact_transaction() as conn:
            conn.execute("UPDATE shared_artifact_generations SET state='recoverable',expired_on=?,recovery_started_at=?,recoverable_until=?,reason='retention_expired' WHERE name='history.bin'",(NOW.isoformat(),NOW.isoformat(),(NOW+timedelta(days=7)).isoformat()))
        with patch('runtime.infrastructure.shared_artifact_service._utc',return_value=NOW+timedelta(days=7)):
            boundary = await client.post(PREFIX+'/artifacts/history.bin/restore',json={'agent':'worker','continuing_use':'At boundary','expires_at':(NOW+timedelta(days=97)).isoformat()})
            assert boundary.status_code == 409,boundary.text
            expired = await client.get(PREFIX+'/artifacts/history.bin')
            assert expired.status_code == 410 and expired.json()['detail']['can_restore'] is False
        with org.db.shared_artifact_transaction() as conn:
            conn.execute("UPDATE shared_artifact_generations SET state='deleted',deleted_at=?,reason='retention_expired' WHERE name='history.bin'",(NOW.isoformat(),))
        deleted = await client.get(PREFIX+'/artifacts/history.bin')
        assert deleted.status_code == 410 and deleted.json()['detail']['deleted_at'] == NOW.isoformat()
        unknown = await client.get(PREFIX+'/artifacts/never-known.bin')
        assert unknown.status_code == 404,unknown.text
        # Custom writer must refuse before any blob/version/generation/journal residue.
        from runtime.daemon.routes.custom_skills import _artifact_key
        payload={'slug':'quota-custom','name':'Quota custom','skill_md':'---\nname: quota-custom\ndescription: Synthetic quota case.\n---\n\nSynthetic.'}
        versions = org.db._conn.execute('SELECT COUNT(*) FROM custom_skill_versions').fetchone()[0]
        before_custom = snapshot(org)
        response = await client.post(PREFIX+'/custom-skills',json=payload)
        assert response.status_code == 413,response.text
        assert org.db._conn.execute('SELECT COUNT(*) FROM custom_skill_versions').fetchone()[0] == versions
        assert snapshot(org) == before_custom
        assert not svc.store.exists(_artifact_key('quota-custom',payload['skill_md']))
        with org.db.shared_artifact_transaction() as conn:
            conn.execute("UPDATE shared_artifact_operations SET reserved_bytes=reserved_bytes-2 WHERE operation_id=(SELECT operation_id FROM shared_artifact_operations WHERE name LIKE 'reservation-%' LIMIT 1)")
        metadata = svc.metadata(agent='worker',thread_id='THR-origin',purpose='Concurrent persistent files',retention='default')
        admissions = await asyncio.gather(asyncio.to_thread(svc.put,'concurrent-a.bin',b'aa',metadata),
            asyncio.to_thread(svc.put,'concurrent-b.bin',b'b',metadata),return_exceptions=True)
        assert sum(isinstance(result,dict) for result in admissions) == 1,admissions
        assert sum(isinstance(result,SharedArtifactError) and result.status == 413 for result in admissions) == 1,admissions
        with org.db.shared_artifact_transaction() as conn:
            used,reserved = svc.reconcile_usage_uncommitted(conn)
            assert used+reserved <= QUOTA_BYTES
        print('PASS quota/history: exact5GB reservations counted once; +1 refused zero residue; downloads and restore at limit; renew bound+1; never-known404')


def shape_case(root: Path) -> None:
    """Production file-count/byte shape, sparse private bytes, real hash/SQL pass."""
    root.mkdir()
    db = Database(root/'private.sqlite')
    store = ArtifactStore(root/'artifacts')
    total = 1_700_000_000
    each,remainder = divmod(total,7500)
    for index in range(7500):
        with (store.root/f'legacy-{index}.bin').open('wb') as stream:
            stream.truncate(each+int(index < remainder))
    service = SharedArtifactService(db,store,clock=lambda:NOW)
    started = time.monotonic()
    with db.shared_artifact_transaction() as conn:
        used,reserved = service.reconcile_usage_uncommitted(conn)
    elapsed = time.monotonic()-started
    assert used == 1_700_000_000 and reserved == 0,(used,reserved)
    assert db._conn.execute("SELECT COUNT(*) FROM shared_artifact_generations WHERE state='legacy_unclassified' AND expires_at IS NULL AND owner IS NULL").fetchone()[0] == 7500
    db.close()
    print(f'PASS shape: 7500 sparse legacy files /1700000000 observed bytes; real hash+SQL scan {elapsed:.3f}s; no inferred TTL')


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--boundary',choices=('shared-stat','shared-identity','private-stat','peer','cleanup'))
    parser.add_argument('--case',choices=('all','metadata','provisional','journal','custom','quota','shape','activation'),default='all')
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix='shared-artifact-A-') as directory, patch('runtime.infrastructure.shared_artifact_service._utc',return_value=NOW):
        root = Path(directory)
        if args.boundary:
            await compose_custody_case(root/'boundary',private=args.boundary == 'private-stat',fault=args.boundary.removeprefix('shared-').removeprefix('private-'))
            return
        cases = {'metadata':metadata_case,'provisional':provisional_case,'journal':service_case,'custom':custom_case,'quota':quota_and_history_case,'shape':shape_case,'activation':activation_case}
        for name,case in cases.items():
            if args.case in ('all',name):
                result = case(root/name)
                if asyncio.iscoroutine(result):
                    await result
    print('Slice A selected exercises completed; no live org or lifespan used.')


if __name__ == '__main__':
    asyncio.run(main())
