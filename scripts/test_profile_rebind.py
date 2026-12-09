"""Standalone synthetic-org profile recovery checks; no lifespan or providers."""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
import hashlib
import json
import shutil
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from scripts.test_agent_retirement import fixture
from runtime.config import Settings
from runtime.daemon.org_state import OrgState
from runtime.daemon.direct_connect_binding import bind_direct_connect_adapter
from runtime.infrastructure.producer_admission import NativeWriterStore, native_owner_uncommitted
from runtime.orchestrator import executor_registry, prompt_loader
from runtime.orchestrator.producer_move import native_writer
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.adapter_store import AdapterEntry
from runtime.orchestrator.agent_def import render_agent_text
from runtime.orchestrator.runtime_executor_store import remove_runtime_profile
from runtime.workflows.authority import WorkflowAuthorityError
from runtime.workflows.profile_coordinator import (
    ProfileCoordinator, ProfileCoordinatorError, startup_forward_remove_profile,
)


def operation(org: OrgState) -> dict:
    rows = org.db.execute("SELECT * FROM workflow_profile_operations WHERE profile_name='dsh'").fetchall()
    assert len(rows) == 1, "adoption must never allocate another profile operation"
    return dict(rows[0])


def fence(org: OrgState) -> tuple:
    return (tuple(org.db.execute("SELECT * FROM workflow_authority_pointers").fetchone()),
            tuple(tuple(row) for row in org.db.execute("SELECT * FROM workflow_publication_journals ORDER BY id")))


async def move(org: OrgState, consumer: str, executor: str) -> None:
    async with org._profile_coordinator.consumer_writer(
        org=org, publisher="standalone-executor-update", consumer=consumer, executor=executor,
    ) as writer:
        with writer.canonical_change():
            old = prompt_loader.load_agent(OrgPaths(org.root), consumer)
            (org.root / 'org/agents' / (consumer + '.md')).write_text(render_agent_text(replace(old, executor=executor)))


def ready(org: OrgState, executors: dict[str, str]) -> None:
    snapshot = json.loads(org.workflow_authority.verify_admission_ready().snapshot_bytes)
    actual = {agent['name']: agent['executor'] for agent in snapshot['agents']}
    assert all(actual[name] == executor for name, executor in executors.items()), actual
    assert not org.db.execute("SELECT * FROM workflow_profile_leases").fetchall()
    assert not org.db.execute("SELECT * FROM workflow_publication_leases").fetchall()


@asynccontextmanager
async def removed(tmp_path: Path, *, consumers: tuple[str, ...] = ('worker',), paired: bool = False,
                  publisher: str = 'standalone-remove') -> AsyncIterator[SimpleNamespace]:
    with patch.object(executor_registry, '_registry', executor_registry.ExecutorRegistry()):
        async with fixture(tmp_path / 'org', workers=consumers) as (org, _):
            coordinator = org._profile_coordinator
            peer = None
            if paired:
                root = org.root.parent / 'beta'
                shutil.copytree(org.root / 'org', root / 'org')
                # The first fixture has already consumed its seed config.
                (root / 'org/config.yaml').write_text('reviewer_agents: [other]\n')
                from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
                initialize_fresh_org_database(root / 'happyranch.db', expected_org_slug='beta').close()
                peer = OrgState.load(slug='beta', root=root, settings=Settings())
                coordinator = ProfileCoordinator(daemon_home=coordinator._daemon_home, orgs={'alpha': org, 'beta': peer})
                for member in (org, peer):
                    member._profile_coordinator = member.workflow_authority._profile_coordinator = coordinator
                coordinator.reconcile_startup()
            executable = tmp_path / 'synthetic-adapter'
            executable.write_text('#!/bin/sh\nexit 0\n')
            executable.chmod(0o700)
            entry = AdapterEntry(id='synthetic-dsh', name='dsh', executable=str(executable),
                executable_hash=hashlib.sha256(executable.read_bytes()).hexdigest(), version='1.0.0',
                workspace_adapter='claude', intended_profile_name='dsh', status='approved',
                registered_by='synthetic', dependency_manifest_version=1)
            bind_direct_connect_adapter(entry, operation_id='synthetic-setup', via='direct_connect')
            for member in (org,) if peer is None else (org, peer):
                for consumer in consumers:
                    await move(member, consumer, 'dsh')
            with coordinator.operation(['dsh'], operation_kind='remove', publisher=publisher):
                remove_runtime_profile('dsh')
                executor_registry.get_registry().unregister_custom_profile('dsh')
            assert operation(org)['state'] == 'forward_recovery_required'
            with pytest.raises(WorkflowAuthorityError, match='authority_pointer_not_ready'):
                org.workflow_authority.verify_admission_ready()
            try:
                yield SimpleNamespace(org=org, peer=peer, coordinator=coordinator, entry=entry)
            finally:
                if peer is not None:
                    peer.close()


@asynccontextmanager
async def restarted(f: SimpleNamespace) -> AsyncIterator[SimpleNamespace]:
    members = [org for org in (f.org, f.peer) if org is not None]
    for org in members:
        org.close()
    loaded = {}
    try:
        for org in members:
            loaded[org.slug] = OrgState.load(slug=org.slug, root=org.root, settings=org.settings)
        coordinator = ProfileCoordinator(daemon_home=f.coordinator._daemon_home, orgs=loaded)
        for org in loaded.values():
            org._profile_coordinator = org.workflow_authority._profile_coordinator = coordinator
        coordinator.reconcile_startup()
        yield SimpleNamespace(org=loaded[f.org.slug], orgs=loaded, coordinator=coordinator, entry=f.entry)
    finally:
        for org in loaded.values():
            org.close()


@pytest.mark.parametrize('action', ['register', 'claimed', 'consumer', 'paired-adapter-remove'])
async def test_restart_forward_remove_allows_explicit_rebind(tmp_path: Path, action: str) -> None:
    publisher = 'remove_adapter_entry' if action == 'paired-adapter-remove' else 'remove_runtime_executor_profile'
    async with removed(tmp_path, paired=action == 'paired-adapter-remove', publisher=publisher) as f:
        before = operation(f.org)
        unknown = {key: row for key, row in NativeWriterStore(f.org.db, f.org.slug).history_uncommitted().items()
                   if row.state == 'unknown'}
        assert len(unknown) == 1
        assert next(iter(unknown.values())).publisher == f'profile:{publisher}'
        async with restarted(f) as fresh:
            assert not fresh.org._startup_publication_held, 'the remove must not latch an org startup hold'
            assert not fresh.coordinator._startup_holds and not fresh.coordinator._startup_hold_profiles
            assert operation(fresh.org) == before
            with pytest.raises(WorkflowAuthorityError, match='authority_pointer_not_ready'):
                fresh.org.workflow_authority.verify_admission_ready()
            if action == 'consumer':
                await move(fresh.org, 'worker', 'codex')
            else:
                span = (fresh.coordinator.claimed_operation(['dsh'], operation_kind='register',
                            publisher='direct_connect_projection', terminal_check=lambda: False) if action == 'claimed' else
                        fresh.coordinator.operation(['dsh'], operation_kind='register', publisher='ordinary-reconnect'))
                with span:
                    bind_direct_connect_adapter(fresh.entry, operation_id='synthetic-restart', via='direct_connect')
            after = operation(fresh.org)
            assert after['state'] == 'published'
            assert {k: v for k, v in after.items() if k not in ('state', 'profile_digest')} == {
                k: v for k, v in before.items() if k not in ('state', 'profile_digest')}
            ready(fresh.org, {'worker': 'codex' if action == 'consumer' else 'dsh'})
            for org in fresh.orgs.values():
                assert operation(org)['state'] == 'published'
                ready(org, {'worker': 'codex' if action == 'consumer' else 'dsh'})
            history = NativeWriterStore(fresh.org.db, fresh.org.slug).history_uncommitted()
            assert {key: history[key] for key in unknown} == unknown, 'no native settlement may be inferred'


@pytest.mark.parametrize('publisher', ['remove_runtime_executor_profile', 'remove_adapter_entry'])
@pytest.mark.parametrize('later_publication', [False, True], ids=['latest-remove', 'later-ordinary'])
async def test_restart_finalized_remove_loads_without_adoption(
        tmp_path: Path, publisher: str, later_publication: bool) -> None:
    async with removed(tmp_path, publisher=publisher) as f:
        with f.coordinator.operation(['dsh'], operation_kind='register', publisher='direct_connect_projection'):
            bind_direct_connect_adapter(f.entry, operation_id='synthetic-finalized', via='direct_connect')
        if later_publication:
            f.org.workflow_authority.publish_current(publisher='founder_create_agent')
            latest = f.org.db._conn.execute(
                'SELECT publisher_invocation,state FROM workflow_publication_journals ORDER BY rowid DESC LIMIT 1',
            ).fetchone()
            assert latest['state'] == 'cache_installed'
            assert latest['publisher_invocation'].startswith('workflow-writer:founder_create_agent:')
        before, old_fence = operation(f.org), fence(f.org)
        assert before['state'] == 'published'
        history = NativeWriterStore(f.org.db, f.org.slug).history_uncommitted()
        assert any(row.state == 'unknown' for row in history.values())
        async with restarted(f) as fresh:
            assert not fresh.org._startup_publication_held, 'finalized removal must survive another startup'
            assert not fresh.coordinator._startup_holds and not fresh.coordinator._startup_hold_profiles
            assert not fresh.coordinator._startup_unknown
            assert operation(fresh.org) == before and fence(fresh.org) == old_fence
            ready(fresh.org, {'worker': 'dsh'})
            assert NativeWriterStore(fresh.org.db, fresh.org.slug).history_uncommitted() == history


@pytest.mark.parametrize('case', ['other-invocation', 'not-published', 'ordinary-journal',
                                  'missing-installed', 'duplicate-installed', 'scoped-agent', 'scoped-team', 'active',
                                  'unrelated', 'ambiguous-remove', 'mixed-profile', 'not-remove',
                                  'failed-insertion', 'settled-remove-attempt', 'writer-time-tie',
                                  'writer-time-outside', 'writer-time-naive'])
async def test_restart_ineligible_finalized_remove_stays_held(tmp_path: Path, case: str) -> None:
    async with removed(tmp_path, publisher='remove_runtime_executor_profile') as f:
        with f.coordinator.operation(['dsh'], operation_kind='register', publisher='direct_connect_projection'):
            bind_direct_connect_adapter(f.entry, operation_id='synthetic-finalized', via='direct_connect')
        conn = f.org.db._conn
        if case == 'failed-insertion':
            prior_history = NativeWriterStore(f.org.db, f.org.slug).history_uncommitted()
            prior_operation, prior_fence = operation(f.org), fence(f.org)
            with patch.object(f.coordinator, '_insert_operation_rows',
                              side_effect=sqlite3.OperationalError('synthetic operation insert failure')):
                with pytest.raises(sqlite3.OperationalError, match='synthetic operation insert failure'):
                    with f.coordinator.operation(['dsh'], operation_kind='remove',
                                                 publisher='remove_runtime_executor_profile'):
                        pytest.fail('failed operation insertion entered mutation')
            history = NativeWriterStore(f.org.db, f.org.slug).history_uncommitted()
            added = history.keys() - prior_history.keys()
            assert len(added) == 1
            writer = history[next(iter(added))]
            assert writer.state == 'unknown' and not writer.agents and not writer.teams
            assert writer.writer_id not in native_owner_uncommitted(f.org.db).writers
            assert sum(row.state == 'unknown' for row in history.values()) == 2
            assert conn.execute("SELECT COUNT(*) FROM workflow_profile_operations WHERE operation_kind='remove'").fetchone()[0] == 1
            assert operation(f.org) == prior_operation and fence(f.org) == prior_fence
        elif case == 'settled-remove-attempt':
            with native_writer(f.org.db, publisher='profile:remove_adapter_entry'):
                pass
        elif case.startswith('writer-time-'):
            created_at = operation(f.org)['created_at']
            conn.execute("UPDATE audit_log SET timestamp=? WHERE action='team_move_native_writer' "
                         "AND json_extract(payload,'$.publisher')='profile:remove_runtime_executor_profile' "
                         "AND json_extract(payload,'$.state')='active'",
                         (created_at if case == 'writer-time-tie' else
                          '9999-01-01T00:00:00+00:00' if case == 'writer-time-outside' else
                          created_at.removesuffix('+00:00'),))
        elif case == 'other-invocation':
            conn.execute("UPDATE workflow_profile_operations SET coordinator_invocation='other'")
        elif case == 'not-published':
            conn.execute("UPDATE workflow_profile_operations SET state='store_committed'")
        elif case == 'missing-installed':
            conn.execute("UPDATE workflow_publication_journals SET publisher_invocation='profile-coordinator:other' "
                         "WHERE publisher_invocation=?", ('profile-coordinator:' + operation(f.org)['coordinator_invocation'],))
        elif case in ('ordinary-journal', 'duplicate-installed'):
            row = dict(conn.execute('SELECT * FROM workflow_publication_journals ORDER BY rowid DESC LIMIT 1').fetchone())
            row.update(id='WAJ-synthetic-extra',
                       expected_generation=row['generation'], generation=row['generation'] + 1,
                       state='prepared' if case == 'ordinary-journal' else 'cache_installed')
            if case == 'ordinary-journal':
                row.update(publisher='ordinary', publisher_invocation='workflow-writer:ordinary')
            conn.execute('INSERT INTO workflow_publication_journals VALUES (' + ','.join('?' for _ in row) + ')',
                         tuple(row.values()))
            if case == 'duplicate-installed':
                conn.execute('UPDATE workflow_authority_pointers SET current_generation=?,journal_id=?',
                             (row['generation'], row['id']))
        elif case in ('ambiguous-remove', 'mixed-profile'):
            row = operation(f.org)
            row.update(id='WPO-synthetic-other', profile_name='other')
            if case == 'ambiguous-remove':
                row['coordinator_invocation'] = 'other'
            conn.execute('INSERT INTO workflow_profile_operations VALUES (' + ','.join('?' for _ in row) + ')',
                         tuple(row.values()))
        elif case == 'not-remove':
            conn.execute("UPDATE workflow_profile_operations SET operation_kind='register'")
        elif case == 'active':
            from runtime.infrastructure.producer_admission import NativeWriterLifecycle
            native_owner_uncommitted(f.org.db).write_writer(NativeWriterLifecycle(
                org_slug=f.org.slug, writer_id='synthetic-active', publisher='profile:remove_runtime_executor_profile'))
        else:
            with native_writer(f.org.db, publisher='unrelated' if case == 'unrelated' else 'profile:remove_runtime_executor_profile',
                               agents=('worker',) if case == 'scoped-agent' else (),
                               teams=('retiring',) if case == 'scoped-team' else ()) as disposition:
                disposition.uncertain = True
        conn.commit()
        before, old_fence = operation(f.org), fence(f.org)
        history = NativeWriterStore(f.org.db, f.org.slug).history_uncommitted()
        with f.org.db._lock:
            owner = native_owner_uncommitted(f.org.db)
            row = (history['synthetic-active'] if case == 'active' else
                   next(row for row in reversed(tuple(history.values())) if row.state == 'unknown'))
            assert startup_forward_remove_profile(f.org, row, owner.writers) is None
        async with restarted(f) as fresh:
            assert fresh.org._startup_publication_held
            assert fresh.coordinator._startup_holds and 'dsh' in fresh.coordinator._startup_hold_profiles
            assert operation(fresh.org) == before and fence(fresh.org) == old_fence
            assert NativeWriterStore(fresh.org.db, fresh.org.slug).history_uncommitted() == history


@pytest.mark.parametrize('case', ['unrelated', 'active', 'scoped-agent', 'scoped-team', 'ordinary-journal',
                                  'other-invocation', 'mixed-profile', 'not-forward'])
async def test_restart_ineligible_native_owner_stays_held(tmp_path: Path, case: str) -> None:
    async with removed(tmp_path, publisher='remove_runtime_executor_profile') as f:
        if case == 'active':
            from runtime.infrastructure.producer_admission import NativeWriterLifecycle, native_owner_uncommitted
            native_owner_uncommitted(f.org.db).write_writer(NativeWriterLifecycle(
                org_slug=f.org.slug, writer_id='synthetic-active', publisher='profile:remove_runtime_executor_profile'))
        elif case in ('unrelated', 'scoped-agent', 'scoped-team'):
            with native_writer(f.org.db, publisher='unrelated' if case == 'unrelated' else 'profile:remove_runtime_executor_profile',
                               agents=('worker',) if case == 'scoped-agent' else (),
                               teams=('retiring',) if case == 'scoped-team' else ()) as disposition:
                disposition.uncertain = True
        elif case in ('ordinary-journal', 'other-invocation'):
            invocation = 'workflow-writer:ordinary' if case == 'ordinary-journal' else 'profile-coordinator:other'
            f.org.db._conn.execute("UPDATE workflow_publication_journals SET publisher_invocation=? WHERE state='prepared'",
                                   (invocation,))
        elif case == 'mixed-profile':
            row = operation(f.org)
            row.update(id='WPO-synthetic-other', profile_name='other')
            f.org.db._conn.execute('INSERT INTO workflow_profile_operations VALUES (' + ','.join('?' for _ in row) + ')',
                                  tuple(row.values()))
        else:
            f.org.db._conn.execute("UPDATE workflow_profile_operations SET state='store_committed'")
        f.org.db._conn.commit()
        before, old_fence = operation(f.org), fence(f.org)
        async with restarted(f) as fresh:
            assert fresh.org._startup_publication_held
            assert fresh.coordinator._startup_holds and 'dsh' in fresh.coordinator._startup_hold_profiles
            assert operation(fresh.org) == before and fence(fresh.org) == old_fence
            with pytest.raises(ProfileCoordinatorError, match='profile_consumer_changed'):
                with fresh.coordinator.claimed_operation(['dsh'], operation_kind='register',
                        publisher='direct_connect_projection', terminal_check=lambda: False):
                    pytest.fail('ineligible startup entered rebind mutation')
            assert operation(fresh.org) == before and fence(fresh.org) == old_fence


@pytest.mark.parametrize('peer_state', ['store_committed', 'published', 'aborted'])
async def test_restart_partially_forward_group_stays_held(tmp_path: Path, peer_state: str) -> None:
    async with removed(tmp_path, paired=True, publisher='remove_runtime_executor_profile') as f:
        f.peer.db._conn.execute('UPDATE workflow_profile_operations SET state=?', (peer_state,))
        f.peer.db._conn.commit()
        before = {org.slug: (operation(org), fence(org)) for org in (f.org, f.peer)}
        async with restarted(f) as fresh:
            assert set(fresh.coordinator._startup_holds) == set(fresh.orgs)
            assert 'dsh' in fresh.coordinator._startup_hold_profiles
            assert {slug: (operation(org), fence(org)) for slug, org in fresh.orgs.items()} == before
            with pytest.raises(ProfileCoordinatorError, match='profile_consumer_changed'):
                await move(fresh.org, 'worker', 'codex')


@pytest.mark.parametrize('claimed', [False, True], ids=['ordinary-register', 'claimed-direct-connect'])
async def test_same_profile_reconnect_finalizes_original_remove(tmp_path: Path, claimed: bool) -> None:
    async with removed(tmp_path) as f:
        before, old_fence = operation(f.org), fence(f.org)
        span = (f.coordinator.claimed_operation(['dsh'], operation_kind='register', publisher='direct_connect_projection',
                    terminal_check=lambda: False) if claimed else
                f.coordinator.operation(['dsh'], operation_kind='register', publisher='ordinary-reconnect'))
        with span:
            assert operation(f.org) == before
            assert fence(f.org) == old_fence
            bind_direct_connect_adapter(f.entry, operation_id='synthetic-reconnect', via='direct_connect')
        after = operation(f.org)
        assert after['state'] == 'published'
        assert {k: v for k, v in after.items() if k not in ('state', 'profile_digest')} == {
            k: v for k, v in before.items() if k not in ('state', 'profile_digest')}
        ready(f.org, {'worker': 'dsh'})


@pytest.mark.parametrize('target', ['codex', 'another-cli'])
async def test_consumer_move_publishes_changed_canonical_roster(tmp_path: Path, target: str) -> None:
    async with removed(tmp_path) as f:
        before = operation(f.org)
        if target == 'another-cli':
            with f.coordinator.operation([target], operation_kind='register', publisher='new-target'):
                bind_direct_connect_adapter(replace(f.entry, id='synthetic-target', intended_profile_name=target),
                                            operation_id='synthetic-target', via='direct_connect')
        await move(f.org, 'worker', target)
        assert operation(f.org) == dict(before, state='published')
        ready(f.org, {'worker': target})
        assert f.org.db.execute("SELECT state FROM workflow_profile_dependencies WHERE profile_name='dsh'").fetchone()[0] == 'removed'


@pytest.mark.parametrize('finish', ['move', 'reconnect'])
async def test_partial_move_keeps_fence_until_closure_coherent(tmp_path: Path, finish: str) -> None:
    async with removed(tmp_path, consumers=('worker', 'second')) as f:
        before, old_fence = operation(f.org), fence(f.org)
        await move(f.org, 'worker', 'codex')
        assert operation(f.org) == before
        assert fence(f.org) == old_fence
        # Reconstruct the profile coordinator without claiming a whole daemon
        # restart: native writer recovery has its own independent startup gate.
        fresh = ProfileCoordinator(daemon_home=f.coordinator._daemon_home, orgs={f.org.slug: f.org})
        f.org._profile_coordinator = f.org.workflow_authority._profile_coordinator = fresh
        if finish == 'reconnect':
            with fresh.operation(['dsh'], operation_kind='rebind', publisher='ordinary-reconnect'):
                bind_direct_connect_adapter(f.entry, operation_id='synthetic-reconnect', via='direct_connect')
            ready(f.org, {'worker': 'codex', 'second': 'dsh'})
        else:
            await move(f.org, 'second', 'codex')
            ready(f.org, {'worker': 'codex', 'second': 'codex'})
        assert operation(f.org)['state'] == 'published'
        assert operation(f.org)['id'] == before['id']


@pytest.mark.parametrize('case', ['captured', 'fenced', 'store_committed', 'kind', 'other-profile', 'mixed-profile', 'missing-member', 'binding'])
async def test_ineligible_rebind_retains_original_owner(tmp_path: Path, case: str) -> None:
    async with removed(tmp_path) as f:
        conn = f.org.db._conn
        if case in ('captured', 'fenced', 'store_committed'):
            conn.execute('UPDATE workflow_profile_operations SET state=?', (case,))
        elif case == 'kind':
            conn.execute("UPDATE workflow_profile_operations SET operation_kind='register'")
        elif case == 'mixed-profile':
            row = operation(f.org)
            row.update(id='WPO-synthetic-other', profile_name='other')
            conn.execute('INSERT INTO workflow_profile_operations VALUES (' + ','.join('?' for _ in row) + ')', tuple(row.values()))
        elif case == 'missing-member':
            conn.execute("UPDATE workflow_profile_operations SET captured_members='[\"alpha\",\"unloaded\"]'")
        elif case == 'binding':
            conn.execute("UPDATE workflow_publication_journals SET publisher_invocation='profile-coordinator:other' WHERE state='prepared'")
        conn.commit()
        before, old_fence = operation(f.org), fence(f.org)
        if case == 'other-profile':
            with pytest.raises(ProfileCoordinatorError, match='profile_operation_in_progress'):
                await move(f.org, 'other', 'dsh')
        else:
            with pytest.raises(ProfileCoordinatorError, match='profile_operation_in_progress'):
                with f.coordinator.operation(['dsh'], operation_kind='register', publisher='invalid'):
                    pytest.fail('ineligible rebind entered mutation')
        assert operation(f.org) == before and fence(f.org) == old_fence


async def test_invalid_rebind_preserves_forward_owner(tmp_path: Path) -> None:
    async with removed(tmp_path) as f:
        before, old_fence = operation(f.org), fence(f.org)
        with pytest.raises(ValueError, match='hash'):
            with f.coordinator.operation(['dsh'], operation_kind='register', publisher='invalid'):
                bind_direct_connect_adapter(replace(f.entry, executable_hash='0' * 64),
                                            operation_id='invalid', via='direct_connect')
        assert operation(f.org) == before and fence(f.org) == old_fence
        with pytest.raises(ProfileCoordinatorError, match='profile_target_not_published'):
            await move(f.org, 'worker', 'missing')
        assert operation(f.org) == before and fence(f.org) == old_fence
        with pytest.raises(ProfileCoordinatorError, match='profile_operation_in_progress'):
            with f.coordinator.operation(['dsh'], operation_kind='remove', publisher='not-rebind'):
                pytest.fail('second remove entered mutation')
        assert operation(f.org) == before and fence(f.org) == old_fence


async def test_terminal_projection_loser_acquires_no_durable_owner(tmp_path: Path) -> None:
    async with removed(tmp_path) as f:
        before, old_fence = operation(f.org), fence(f.org)
        with patch.object(f.coordinator, '_insert_operation_rows', side_effect=AssertionError('claimed operation')):
            with f.coordinator.claimed_operation(['dsh'], operation_kind='register', publisher='direct_connect_projection',
                                                terminal_check=lambda: True) as owns:
                assert owns is False
        assert operation(f.org) == before and fence(f.org) == old_fence
        assert not f.org.db.execute('SELECT * FROM workflow_profile_leases').fetchall()


async def test_incoherent_remove_warns_with_dependency_identity(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    async with removed(tmp_path) as f:
        messages = [record.getMessage() for record in caplog.records
                    if record.name == 'runtime.workflows.profile_coordinator' and record.levelname == 'WARNING']
        assert any('forward_recovery_required' in message for message in messages), messages
        warning = next(message for message in messages if 'forward_recovery_required' in message)
        assert f'org={f.org.slug}' in warning and 'profile=dsh' in warning and operation(f.org)['id'] in warning
        assert all(field in warning for field in ('worker', 'unbound', 'bound_generation', 'published_generation', 'removed'))
        assert f.entry.executable not in warning and f.entry.executable_hash not in warning


async def test_startup_native_uncertainty_retains_independent_hold(tmp_path: Path) -> None:
    async with removed(tmp_path, consumers=('worker', 'second')) as f:
        await move(f.org, 'worker', 'codex')
        before, old_fence = operation(f.org), fence(f.org)
        fresh = ProfileCoordinator(daemon_home=f.coordinator._daemon_home, orgs={f.org.slug: f.org})
        fresh.reconcile_startup()
        assert fresh._startup_holds, 'uncertain native writer history must retain its existing startup hold'
        assert operation(f.org) == before and fence(f.org) == old_fence
        f.org._profile_coordinator = f.org.workflow_authority._profile_coordinator = fresh
        with pytest.raises(ProfileCoordinatorError, match='profile_consumer_changed'):
            await move(f.org, 'second', 'codex')
        assert operation(f.org) == before and fence(f.org) == old_fence


async def test_cross_org_partial_move_retains_every_original_binding(tmp_path: Path) -> None:
    async with removed(tmp_path, paired=True) as f:
        before = [operation(org) for org in (f.org, f.peer)]
        old_fences = [fence(org) for org in (f.org, f.peer)]
        assert before[0] == before[1]
        assert json.loads(before[0]['captured_members']) == ['alpha', 'beta']
        await move(f.org, 'worker', 'codex')
        assert [operation(org) for org in (f.org, f.peer)] == before
        assert [fence(org) for org in (f.org, f.peer)] == old_fences
        await move(f.peer, 'worker', 'codex')
        for org in (f.org, f.peer):
            assert operation(org) == dict(before[0], state='published')
            ready(org, {'worker': 'codex'})


async def test_invalid_canonical_capture_never_reuses_stale_predecessor(tmp_path: Path) -> None:
    async with removed(tmp_path) as f:
        f.org.db._conn.execute("UPDATE org_settings SET value_json=? WHERE section='reviewer_agents'",
                               ('["unknown-reviewer"]',))
        f.org.db._conn.commit()
        before, old_fence = operation(f.org), fence(f.org)
        with pytest.raises(WorkflowAuthorityError, match='authority_reviewer_incoherent'):
            with f.coordinator.operation(['dsh'], operation_kind='register', publisher='invalid-canonical'):
                pytest.fail('invalid canonical capture entered mutation')
        assert operation(f.org) == before and fence(f.org) == old_fence


@asynccontextmanager
async def unloaded(tmp_path: Path, *, group: str | None = None, custom: bool = False) -> AsyncIterator[SimpleNamespace]:
    """Extend the existing private fixture through real failed-load startup."""
    from runtime.daemon.state import DaemonState
    from runtime.runtime import RuntimeDir
    from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
    with patch.object(executor_registry, '_registry', executor_registry.ExecutorRegistry()):
        async with fixture(tmp_path / 'seed') as (alpha, _):
            runtime = RuntimeDir(alpha.root.parent.parent)
            executable = tmp_path / 'private-adapter'
            executable.write_text('#!/bin/sh\nexit 0\n'); executable.chmod(0o700)
            entry = AdapterEntry(id='private-dsh', name='dsh', executable=str(executable),
                executable_hash=hashlib.sha256(executable.read_bytes()).hexdigest(), version='1.0.0',
                workspace_adapter='claude', intended_profile_name='dsh', status='approved',
                registered_by='synthetic', dependency_manifest_version=1)
            bind_direct_connect_adapter(entry, operation_id='private-seed', via='direct_connect')
            for slug in ('beta', 'gamma') if group else ('beta',):
                root = runtime.orgs_dir / slug
                shutil.copytree(alpha.root / 'org', root / 'org')
                (root / 'org/config.yaml').write_text('reviewer_agents: [other]\n')
                db = initialize_fresh_org_database(root / 'happyranch.db', expected_org_slug=slug)
                if custom:
                    worker = prompt_loader.load_agent(OrgPaths(root), 'worker')
                    (root / 'org/agents/worker.md').write_text(render_agent_text(replace(worker, executor='dsh')))
                if slug == 'gamma':
                    db.close()
                    OrgState.load(slug=slug, root=root, settings=Settings()).close()
                    from runtime.infrastructure.database import Database
                    db = Database(root / 'happyranch.db')
                    members = {'missing': ['alpha', 'gamma'], 'loaded': ['gamma'], 'malformed': ['unknown-org'], 'omitted': ['alpha']}[group]
                    db.execute("INSERT INTO workflow_profile_operations VALUES (?,?,?,?,?,'captured',?,?,0,?)",
                        ('private-operation', 'dsh', 'register', json.dumps(members), 1, '0'*64,
                         'private-invocation', '2026-12-07T00:00:00+00:00'))
                    db._conn.commit()
                db.close()
            alpha.close()
            original = (alpha.root / 'happyranch.db').read_bytes()
            (alpha.root / 'happyranch.db').write_bytes(b'not a SQLite database')
            state = DaemonState.from_runtime(runtime, Settings())
            try:
                assert state.profile_coordinator._startup_missing_orgs == {'alpha': alpha.root}
                yield SimpleNamespace(state=state, coordinator=state.profile_coordinator,
                    beta=state._all_orgs_snapshot()['beta'], alpha=alpha.root, original=original, runtime=runtime, entry=entry)
            finally:
                await state.close_all()


def unloaded_stores(f: SimpleNamespace) -> tuple:
    from runtime.orchestrator.runtime_executor_store import _store_path
    path = _store_path()
    return (tuple(f.beta.db._conn.iterdump()), path.read_bytes() if path.exists() else None,
            dict(executor_registry.get_registry()._profiles))


@pytest.mark.parametrize('kind', ['register', 'rebind', 'remove'])
@pytest.mark.parametrize('claimed', [False, True], ids=['ordinary', 'direct-connect'])
@pytest.mark.parametrize('names', [('dsh',), ('future-profile',), ()], ids=['known', 'future', 'empty'])
async def test_unloaded_profile_mutations_refused(tmp_path: Path, kind: str, claimed: bool, names: tuple) -> None:
    async with unloaded(tmp_path) as f:
        refused_bytes = (f.alpha / 'happyranch.db').read_bytes()
        # Keep absence on disk from masking a missing process-lifetime veto.
        shutil.rmtree(f.alpha)
        before = unloaded_stores(f)
        span = (f.coordinator.claimed_operation(names, operation_kind=kind, publisher='direct_connect_projection',
                    terminal_check=lambda: False) if claimed else
                f.coordinator.operation(names, operation_kind=kind, publisher='ordinary-profile'))
        with pytest.raises(ProfileCoordinatorError, match='^profile_consumer_unloaded$'):
            with span:
                if kind == 'remove':
                    remove_runtime_profile('dsh')
                    executor_registry.get_registry().unregister_custom_profile('dsh')
                else:
                    bind_direct_connect_adapter(f.entry, operation_id='private-refused', via='direct_connect')
        assert unloaded_stores(f) == before
        assert refused_bytes == b'not a SQLite database' and not f.alpha.exists()
        f.beta.workflow_authority.verify_admission_ready()


async def test_unloaded_consumer_and_attachment_refused(tmp_path: Path) -> None:
    async with unloaded(tmp_path) as f:
        shutil.rmtree(f.alpha)
        before = unloaded_stores(f)
        with pytest.raises(ProfileCoordinatorError, match='^profile_consumer_unloaded$'):
            await move(f.beta, 'worker', 'codex')
        with pytest.raises(ProfileCoordinatorError, match='^profile_consumer_unloaded$'):
            with f.coordinator.dependency_writer([]):
                raise AssertionError('empty consumer writer entered')
        with pytest.raises(ProfileCoordinatorError, match='^profile_consumer_unloaded$'):
            with f.coordinator.dynamic_org_attachment(f.beta):
                raise AssertionError('dynamic attachment entered')
        assert unloaded_stores(f) == before  # includes native-writer history and audits


@pytest.mark.parametrize('group', ['missing', 'loaded', 'malformed', 'omitted'])
async def test_unloaded_pending_group_isolation(tmp_path: Path, group: str) -> None:
    async with unloaded(tmp_path, group=group) as f:
        gamma = f.state._all_orgs_snapshot()['gamma']
        row = dict(gamma.db.execute('SELECT * FROM workflow_profile_operations').fetchone())
        assert row['state'] == 'captured' and row['id'] == 'private-operation'
        assert f.state._startup_held_orgs['gamma'] is gamma
        assert f.coordinator._startup_unknown is (group in ('malformed', 'omitted'))
        if group in ('malformed', 'omitted'):
            assert not f.state.orgs
        else:
            assert f.state.orgs == {'beta': f.beta}
            capture = f.beta.workflow_authority.capture_admission()
            with f.beta.workflow_authority.admission_writer(capture):
                pass
        assert dict(gamma.db.execute('SELECT * FROM workflow_profile_operations').fetchone()) == row
        assert (f.alpha / 'happyranch.db').read_bytes() == b'not a SQLite database'


async def test_unloaded_retry_restart(tmp_path: Path) -> None:
    from runtime.daemon.state import DaemonState
    from runtime.orchestrator.runtime_executor_store import load_runtime_profiles
    async with unloaded(tmp_path, custom=True) as f:
        # A failed reload and a successful private repair cannot clear the map.
        with pytest.raises(sqlite3.DatabaseError):
            await f.state.add_org('alpha')
        assert f.coordinator._startup_missing_orgs == {'alpha': f.alpha}
        (f.alpha / 'happyranch.db').write_bytes(f.original)
        before = unloaded_stores(f)
        with pytest.raises(ProfileCoordinatorError, match='^profile_consumer_unloaded$'):
            await f.state.add_org('alpha')
        assert unloaded_stores(f) == before and f.coordinator._startup_missing_orgs == {'alpha': f.alpha}
        await f.state.close_all()
        fresh = DaemonState.from_runtime(f.runtime, Settings())
        try:
            assert not fresh.profile_coordinator._startup_missing_orgs and set(fresh.orgs) == {'alpha', 'beta'}
            with fresh.profile_coordinator.operation(['dsh'], operation_kind='rebind', publisher='fresh-restart'):
                bind_direct_connect_adapter(replace(f.entry, workspace_adapter='codex'),
                                            operation_id='private-restart', via='direct_connect')
            assert load_runtime_profiles()['dsh']['workspace_adapter_id'] == 'codex'
            ready(fresh.orgs['beta'], {'worker': 'dsh'})
            for org in fresh.orgs.values():
                org.workflow_authority.verify_admission_ready()
        finally:
            await fresh.close_all()


@pytest.mark.parametrize('order', ['writer-first', 'sync-first', 'discovery-moved', 'effective-moved'])
async def test_unloaded_publication_order(tmp_path: Path, order: str) -> None:
    from runtime.orchestrator.runtime_executor_store import load_runtime_profiles
    async with unloaded(tmp_path, custom=True) as f:
        coordinator = f.coordinator
        capture = coordinator._capture_org_dependencies(f.beta)
        captured = [('beta', f.beta, capture)]
        before = unloaded_stores(f)
        # This original writer uses the real operation/binder/flock boundary.
        # Its empty attachment inventory isolates the machine-global contention.
        writer = ProfileCoordinator(daemon_home=coordinator._daemon_home, orgs={})
        def sync():
            return coordinator._synchronize_captured(captured, publish=True, startup_local_sync=True)
        if order == 'writer-first':
            with writer.operation(['dsh'], operation_kind='rebind', publisher='private-writer'):
                with pytest.raises(ProfileCoordinatorError, match='^profile_coordinator_busy$'):
                    sync()
            assert unloaded_stores(f) == before
        elif order == 'sync-first':
            actual = coordinator._sync_org_dependencies
            events = []
            def observed(*args, **kwargs):
                with pytest.raises(ProfileCoordinatorError, match='^profile_coordinator_busy$'):
                    with writer.operation(['dsh'], operation_kind='rebind', publisher='private-writer'):
                        raise AssertionError('writer crossed startup sync flock')
                events.append('writer-refused-inside-sync')
                return actual(*args, **kwargs)
            with patch.object(coordinator, '_sync_org_dependencies', observed):
                sync()
            assert events == ['writer-refused-inside-sync'] and unloaded_stores(f) == before
        elif order == 'discovery-moved':
            roots = dict(f.runtime.iter_org_roots())
            actual = coordinator._org_roots
            # Membership changes after sorted fences, before any local write.
            with patch.object(coordinator, '_org_roots', side_effect=[roots, dict(roots, alpha=f.alpha / 'replaced')]):
                with pytest.raises(ProfileCoordinatorError, match='^profile_consumer_changed$'):
                    sync()
            assert coordinator._org_roots == actual and unloaded_stores(f) == before
        else:
            with writer.operation(['dsh'], operation_kind='rebind', publisher='private-writer'):
                bind_direct_connect_adapter(replace(f.entry, workspace_adapter='codex'),
                                            operation_id='private-change', via='direct_connect')
            changed = unloaded_stores(f)
            with pytest.raises(ProfileCoordinatorError, match='^profile_consumer_changed$'):
                sync()
            assert unloaded_stores(f) == changed  # no stale mirror/publication write
            captured[:] = [('beta', f.beta, coordinator._capture_org_dependencies(f.beta))]
            sync()
            assert load_runtime_profiles()['dsh']['workspace_adapter_id'] == 'codex'
        ready(f.beta, {'worker': 'dsh'})
        assert not f.beta.db.execute('SELECT * FROM workflow_profile_leases').fetchall()


async def test_unloaded_adoption_refused(tmp_path: Path) -> None:
    async with removed(tmp_path) as f:
        assert f.coordinator._rebind_adoption(['dsh']) is not None
        before = tuple(f.org.db._conn.iterdump())
        f.coordinator._startup_missing_orgs['absent'] = tmp_path / 'absent'
        assert f.coordinator._rebind_adoption(['dsh']) is None
        assert tuple(f.org.db._conn.iterdump()) == before
