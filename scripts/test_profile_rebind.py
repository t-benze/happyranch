"""Standalone synthetic-org profile recovery checks; no lifespan or providers."""
from __future__ import annotations

import asyncio
import os
import threading
import uuid
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, closing, contextmanager, ExitStack
from dataclasses import replace
import hashlib
import json
import shutil
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx
import pytest
import yaml

from scripts.test_agent_retirement import fixture
from runtime.config import Settings
from runtime.daemon import paths, runtimes
from runtime.daemon.app import create_app
from runtime.daemon.state import DaemonState
from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
from runtime.orchestrator import custom_adapter_registry as adapters
from runtime.org_secrets.keyring import OSKeyring
from runtime.org_secrets.store import store_for
from runtime.platform.passthrough_backend import PassthroughBackend
from runtime.runtime import RuntimeDir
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


# Direct Connect ownership during replacement (DC1–DC8). One home, two
# independently seeded roots. Never execute a path supplied by a response.
DC = '/api/v1/runtime/custom-cli'
MINT = '/api/v1/auth/registration-token/runtime'
REGISTER, USE = '/api/v1/runtime', '/api/v1/runtime/use'


def bearer(value: str) -> dict[str, str]:
    return {'Authorization': 'Bearer ' + value}


def rows(path: Path, table: str) -> list[dict]:
    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        return [dict(row) for row in db.execute(f'SELECT * FROM "{table}" ORDER BY rowid')]


def ledger(root: Path, table: str) -> list[dict]:
    return rows(root / 'direct_connect_authority.db', 'direct_connect_' + table)


def wrapper(root: Path, name: str = 'dsh') -> Path:
    return root / 'adapters' / (name + '-adapter')


def material(root: Path, version: str, workspace: str = 'codex', name: str = 'dsh') -> dict:
    executable = wrapper(root, name)
    executable.parent.mkdir(exist_ok=True)
    child = executable.parent / ('child-' + version)
    child.write_text(f'''#!/usr/bin/env python3
# {version}
import pathlib, sys
here = pathlib.Path(__file__).parent
with (here / "calls").open("a") as calls:
    calls.write("x")
prompt = sys.stdin.read()
print("missing" if (here / "omit").exists() else prompt)
''')
    executable.write_text(f'''#!/usr/bin/env python3
import json, subprocess, sys
request = json.load(sys.stdin)
result = subprocess.run([{str(child)!r}], input=request["prompt"], capture_output=True, text=True, check=True)
print(json.dumps(dict(success=True, duration_seconds=0, returncode=0, stdout_tail="", stderr_tail="",
    result=dict(text=result.stdout), session_id=request["invocation"]["invocation_id"],
    adapter_metadata=dict(adapter="{name}-adapter", adapter_version="1.0.0", contract_version=1))))
''')
    for path in (executable, child):
        path.chmod(0o700)
    return dict(manifest_version=2, workspace_adapter_id=workspace,
                wrapper_sha256=hashlib.sha256(executable.read_bytes()).hexdigest(),
                upgradeable_children=[dict(slot='s' + uuid.uuid4().hex, executable=str(child),
                                           version_probe_argv=[str(child), '--version'])])


def seed_org(root: Path, slug: str) -> None:
    folder = root / 'orgs' / slug
    agents = folder / 'org/agents'
    agents.mkdir(parents=True)
    (folder / 'org/teams.yaml').write_text(yaml.safe_dump({
        'default_team': 'default', 'task_default_team': 'engineering',
        'teams': {'default': {'manager': {'kind': 'human', 'principal': 'founder'}, 'workers': []},
                  'engineering': {'manager': 'keeper', 'workers': ['other', 'worker']}}}))
    (folder / 'org/config.yaml').write_text('reviewer_agents: [other]\n')
    for name in ('keeper', 'other', 'worker'):
        role = 'manager' if name == 'keeper' else 'worker'
        (agents / (name + '.md')).write_text(
            f'---\nname: {name}\nteam: engineering\nrole: {role}\nexecutor: claude\n---\nSynthetic role.\n')
        (folder / 'workspaces' / name / 'memory').mkdir(parents=True)
    initialize_fresh_org_database(folder / 'happyranch.db', expected_org_slug=slug).close()


@pytest.fixture
def roots(tmp_path: Path) -> Iterator[tuple[Path, Path]]:
    home = tmp_path / 'home'
    home.mkdir()
    keys = {}
    probe = adapters.build_probe_input
    with ExitStack() as stack:
        stack.enter_context(patch.dict(os.environ, dict(HOME=str(home), TMPDIR=str(tmp_path),
            HAPPYRANCH_DAEMON_HOME=str(home), PATH=os.environ['PATH']), clear=True))
        stack.enter_context(patch.object(OSKeyring, 'read', lambda obj: keys.get(obj.account)))
        stack.enter_context(patch.object(OSKeyring, 'create', lambda obj: keys.setdefault(obj.account, os.urandom(32))))
        stack.enter_context(patch('runtime.org_secrets.store._STORES', {}))
        stack.enter_context(patch('runtime.platform.backend_factory.select_session_backend',
                                  return_value=PassthroughBackend()))
        stack.enter_context(patch('runtime.daemon.app.ensure_workers_started'))
        stack.enter_context(patch.object(executor_registry, '_registry', executor_registry.ExecutorRegistry()))
        stack.enter_context(patch.object(adapters, 'build_probe_input',
            lambda *args, **kw: probe(*args, workspace=tmp_path / 'probe', **kw)))
        assert paths.ensure_daemon_home() == home
        paths.token_file().write_text('synthetic-test-master')
        a, b = tmp_path / 'A', tmp_path / 'B'
        for root in (a, b):
            RuntimeDir.init(root)
        yield a, b


@asynccontextmanager
async def serving(root: Path | None) -> AsyncIterator[SimpleNamespace]:
    state = (DaemonState.from_runtime(RuntimeDir.load(root), Settings()) if root else DaemonState.idle(Settings()))
    try:
        assert not state.broken_orgs and not state._startup_held_orgs
        transport = httpx.ASGITransport(app=create_app(state))
        async with httpx.AsyncClient(transport=transport, base_url='http://synthetic.test',
                                     headers=bearer(paths.read_token())) as client:
            assert (await client.get(REGISTER)).json() == {'runtime': str(root) if root else None}
            yield SimpleNamespace(state=state, client=client)
    finally:
        if not state._shutdown_complete and not state._attachment_swap_failed:
            await state.close_all()
        if state.metrics_store is not None:
            state.metrics_store.close()


async def mint(f: SimpleNamespace, name: str = 'dsh', *, direct: bool = True) -> str:
    body = dict(name=name, intended_profile_name=name, purpose='adapter')
    if direct:
        body['workspace_adapter_id'] = 'pi'
    response = await f.client.post(MINT, json=body)
    assert response.status_code == 200
    value = response.json()
    record = f.state.registration_token_store.validate_runtime(value['token'])
    assert record and record.expires_at == value['expires_at']
    return value['token']


async def receive(f: SimpleNamespace, token: str, manifest: dict, metadata: str = '') -> str:
    response = await f.client.post(DC + '/connect', headers=bearer(token),
                                   json=dict(metadata={'label': metadata}, manifest=manifest))
    assert response.status_code == 201
    value = response.json()
    assert set(value) == {'operation_id', 'state'} and value['state'] == 'received_nonlaunchable'
    return value['operation_id']


async def commit_dc(f: SimpleNamespace, op: str, action: str = 'commit') -> None:
    response = await f.client.post(f'{DC}/{op}/{action}')
    assert response.status_code == 200
    assert response.json() == dict(operation_id=op, profile_name='dsh', profile_state='committed')


async def seed_dc(root: Path, *, waiting: bool = False, workspace: str = 'codex') -> tuple[str, dict]:
    async with serving(root) as f:
        manifest = material(root, root.name + ('1' if waiting else '0'), workspace)
        op = await receive(f, await mint(f), manifest)
        if not waiting:
            await commit_dc(f, op)
        return op, manifest


async def status_dc(f: SimpleNamespace, name: str = 'dsh') -> dict:
    response = await f.client.get(DC + '/status', params={'intended_profile_name': name})
    assert response.status_code == 200
    return response.json()


async def switch(f: SimpleNamespace, route: str, root: Path) -> None:
    old = f.state.orgs_snapshot()
    queue, lock = f.state.queue, f.state.orgs_lock
    result = await f.client.post(route, json={'path': str(root)})
    assert result.status_code == 200 and result.json() == {'runtime': str(root)}
    assert (await f.client.get(REGISTER)).json() == result.json()
    registry = runtimes.load()
    assert registry.active == root and registry.registered.count(root) == 1
    assert f.state.queue is queue and f.state.orgs_lock is lock
    assert f.state.metrics_store._db_path == str(root / 'metrics.db')
    assert all(org._runner_admission_closed and f.state.orgs.get(key) is not org for key, org in old.items())


@pytest.mark.parametrize('probe', ['status', 'mint'])
@pytest.mark.parametrize('route', [REGISTER, USE], ids=['register', 'use'])
async def test_dc1_selection(roots: tuple[Path, Path], route: str, probe: str) -> None:
    a, b = roots
    b_id, _ = await seed_dc(b)
    a_id, _ = await seed_dc(a)
    if route == USE:
        runtimes.register(b)
    runtimes.register(a)
    async with serving(a) as f:
        await switch(f, route, b)
        if probe == 'status':
            view = await status_dc(f)
            assert (view['wrapper_destination'] == str(wrapper(b)), view['operation_id'] == b_id,
                    view['operation_id'] == a_id, view['wrapper_destination'] == str(wrapper(a))) == (
                    True, True, False, False)
        else:
            before = [len(ledger(root, 'authorities')) for root in roots]
            await mint(f)
            assert [len(ledger(root, 'authorities')) - n for root, n in zip(roots, before)] == [0, 1]


def frozen(root: Path) -> tuple:
    """Independent logical state, including WAL; never render sensitive cells."""
    data = []
    for db in [root / 'direct_connect_authority.db', *sorted(root.glob('orgs/*/happyranch.db'))]:
        if db.exists():
            with closing(sqlite3.connect(db.as_uri() + '?mode=ro', uri=True)) as conn:
                for name, in conn.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
                    if name.startswith(('direct_connect_', 'workflow_profile_', 'workflow_publication_',
                                        'workflow_authority_pointers')):
                        data.append((name, conn.execute(f'SELECT * FROM "{name}" ORDER BY rowid').fetchall()))
    files = [(p.name, p.stat().st_mode, p.read_bytes()) for p in sorted(root.glob('adapters/*'))]
    return data, files


def unchanged(before: object, after: object) -> None:
    if before != after:
        pytest.fail('unexpected durable or artifact delta')


def private_value(root: Path, name: str, value: str) -> None:
    store = store_for(root / 'orgs/alpha')
    store.mutate('create', name, value, str(uuid.uuid4()))
    assert store.content_snapshot().contains([value.encode()])


async def veto(f: SimpleNamespace, route: str, target: Path, code: str) -> None:
    state = f.state
    old = (state.runtime, state.profile_coordinator, state.direct_connect_authority_store, state.orgs)
    registry = paths.runtimes_file().read_bytes()
    with patch.object(runtimes, '_save', wraps=runtimes._save) as save, \
            patch.object(RuntimeDir, 'init', wraps=RuntimeDir.init) as init, \
            patch.object(DaemonState, 'from_runtime', wraps=DaemonState.from_runtime) as load, \
            patch.object(old[2], 'close', wraps=old[2].close) as retire, \
            patch.object(state, '_begin_attachment_close', wraps=state._begin_attachment_close) as close:
        response = await asyncio.wait_for(f.client.post(route, json={'path': str(target)}), 5)
        assert response.status_code == 409 and response.json()['detail']['code'] == code
        if code in ('native_tasks_in_flight', 'active_runners_in_flight', 'active_tasks_in_flight'):
            assert response.json()['detail']['org'] == 'beta'
        if code == 'active_tasks_in_flight':
            assert response.json()['detail']['task_ids'] == ['TASK-inflight']
        assert not any(m.called for m in (init, save, load, retire, close))
    assert paths.runtimes_file().read_bytes() == registry
    assert all(x is y for x, y in zip(old, (state.runtime, state.profile_coordinator,
                                          state.direct_connect_authority_store, state.orgs)))
    assert not state._attachment_swap_pending
    assert (await f.client.get(REGISTER)).json() == {'runtime': str(state.runtime.root)}


async def delayed(f: SimpleNamespace, token: str, manifest: dict, label: str, *,
                  target: Path | None = None, outcome: str = 'receive') -> httpx.Response | None:
    entered, release, exited = asyncio.Event(), asyncio.Event(), asyncio.Event()
    store = f.state.direct_connect_authority_store
    found = []
    lookup = store.get_for_token

    def observe(value: str) -> object:
        result = lookup(value)
        found.append(result.wrapper_destination)
        return result

    async def body() -> AsyncIterator[bytes]:
        entered.set()
        try:
            await asyncio.wait_for(release.wait(), 10)
            yield b'{' if outcome == 'invalid' else json.dumps(
                dict(manifest=manifest, metadata={'label': label})).encode()
        finally:
            exited.set()

    with patch.object(store, 'get_for_token', observe):
        task = asyncio.create_task(f.client.post(DC + '/connect', content=body(), headers=bearer(token)))
        try:
            await asyncio.wait_for(entered.wait(), 5)
            assert found == [wrapper(f.state.runtime.root)]
            if target:
                before = frozen(f.state.runtime.root)
                await veto(f, USE, target, 'attachment_readers_in_flight')
                unchanged(before, frozen(f.state.runtime.root))
                assert not exited.is_set() and not release.is_set()
            if outcome == 'cancel':
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
                assert exited.is_set()
                return None
            release.set()
            return await asyncio.wait_for(task, 5)
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            release.set()


@pytest.mark.parametrize('outcome', ['receive', 'refuse', 'cancel', 'invalid'])
async def test_dc7_body(roots: tuple[Path, Path], outcome: str) -> None:
    a, b = roots
    labels = [uuid.uuid4().hex for _ in roots]
    for root, label in zip(roots, labels):
        seed_org(root, 'alpha')
        private_value(root, 'SYNTH_LABEL', label)
    runtimes.register(b)
    runtimes.register(a)
    async with serving(a) as f:
        token = await mint(f)
        manifest = material(a, 'A1')
        before = frozen(a)
        label = labels[0] if outcome == 'refuse' else labels[1]
        result = await delayed(f, token, manifest, label, target=b, outcome=outcome)
        if outcome in ('cancel', 'refuse'):
            if result is not None:
                assert result.status_code == 409 and result.json()['detail']['code'] == 'org_secret_content_refused'
            unchanged(before, frozen(a))
            assert f.state.registration_token_store.validate_runtime(token)
        else:
            assert not f.state.registration_token_store.validate_runtime(token)
            if outcome == 'receive':
                assert result.status_code == 201
                assert ledger(a, 'receipts')[0]['operation_id'] == result.json()['operation_id']
            else:
                assert result.status_code == 422 and ledger(a, 'reservations')[0]['reason'] == 'invalid_manifest'
        inactive = frozen(a)
        old = f.state.direct_connect_authority_store
        await switch(f, USE, b)
        check_closed(old)
        await local_status(f, b, None, None)
        await tick(f)
        unchanged(inactive, frozen(a))


def generic(name: str) -> dict:
    home = paths.daemon_home()
    spec = material(home, name, name=name)
    child = Path(spec['upgradeable_children'][0]['executable'])
    return dict(executable=str(wrapper(home, name)), version='1.0.0', dependency_manifest_version=1,
                dependencies=[dict(executable=str(child), sha256=hashlib.sha256(child.read_bytes()).hexdigest())])


SUBMIT = '/api/v1/runtime/adapters/submit'


async def denied(f: SimpleNamespace, token: str, body: dict) -> None:
    result = await f.client.post(SUBMIT, json=body, headers=bearer(token))
    assert result.status_code == 409 and 'minted for direct-connect' in result.json()['detail']
    assert f.state.registration_token_store.validate_runtime(token)


@pytest.mark.parametrize('idle', [False, True])
async def test_dc4_challenges(roots: tuple[Path, Path], idle: bool) -> None:
    a, b = roots
    if not idle:
        runtimes.register(a)
    async with serving(None if idle else a) as f:
        direct = await mint(f)
        legacy = await mint(f, 'legacy', direct=False)
        first, second = generic('dsh'), generic('legacy')
        await denied(f, direct, first)
        result = await f.client.post(SUBMIT, json=second, headers=bearer(legacy))
        assert result.status_code == 422 and result.json()['detail']['code'] == 'challenge_incomplete'
        for token in (direct, legacy):
            for step in ('workspace_access', 'loopback_reachable', 'cli_callback', 'emit_envelope'):
                body = {'step_id': step}
                if step == 'emit_envelope':
                    body['envelope'] = {'envelope_version': 1}
                result = await f.client.post('/api/v1/executors/runtime/conformance-checkin',
                                             headers=bearer(token), json=body)
                assert result.status_code == 200 and result.json()['arrived']
            assert result.json()['all_complete']
        await denied(f, direct, first)
        await switch(f, REGISTER, b)
        before = [frozen(root) for root in roots]
        await denied(f, direct, first)
        for token in (direct, legacy):
            result = await f.client.post(DC + '/connect', json={}, headers=bearer(token))
            assert result.status_code == 401
        unchanged(before, [frozen(root) for root in roots])
        result = await f.client.post(SUBMIT, json=second, headers=bearer(legacy))
        assert result.status_code == 200 and result.json()['status'] == 'pending'
        assert (await f.client.post(SUBMIT, json=second, headers=bearer(legacy))).status_code == 401
        if not idle:
            await switch(f, USE, a)
            manifest = material(a, 'A1')
            op = await receive(f, direct, manifest)
            repeat = await f.client.post(DC + '/connect', headers=bearer(direct), json={'manifest': manifest})
            assert repeat.status_code == 409
            assert [r['operation_id'] for r in ledger(a, 'receipts')] == [op]
        from runtime.orchestrator.adapter_store import get_adapter
        assert get_adapter('legacy-adapter').status == 'pending'
        assert executor_registry.get_registry().get_profile('legacy') is None


async def members(root: Path, *, paired: bool = False) -> None:
    for slug in ('alpha', 'beta', 'otherorg') if paired else ('alpha',):
        seed_org(root, slug)
    async with serving(root) as f:
        for slug, org in f.state.orgs.items():
            if slug != 'otherorg':
                await move(org, 'worker', 'dsh')
                ready(org, {'worker': 'dsh'})


async def tick(f: SimpleNamespace) -> None:
    from runtime.daemon.direct_connect_projection_sweep import direct_connect_projection_sweep_loop
    done = asyncio.Event()
    original = f.state.metrics_registry.record_loop_tick

    def recorded(*args: object) -> None:
        original(*args)
        done.set()

    with patch.object(f.state.metrics_registry, 'record_loop_tick', recorded):
        task = asyncio.create_task(direct_connect_projection_sweep_loop(f.state, interval_seconds=3600))
        try:
            await asyncio.wait_for(done.wait(), 35)
        finally:
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task


def check_closed(store: object) -> None:
    with pytest.raises(sqlite3.ProgrammingError, match='closed'):
        store._conn.execute('SELECT 1')


def audit() -> list[dict]:
    return rows(paths.daemon_home() / 'runtime-audit.db', 'audit_log')


def profile(workspace: str) -> dict:
    return dict(command_adapter_id='custom-adapter:dsh-adapter', workspace_adapter_id=workspace)


def binding(root: Path, workspace: str) -> tuple:
    from runtime.orchestrator.runtime_executor_store import load_runtime_profiles
    assert load_runtime_profiles()['dsh'] == profile(workspace)
    registry = executor_registry.get_registry()
    live = registry.get_profile('dsh')
    assert live.workspace_adapter_id == workspace and live.command_adapter_id == 'custom-adapter:dsh-adapter'
    resolved = registry._resolve_custom_adapter_eligibility(live)
    assert resolved and resolved['executable'] == str(wrapper(root))
    assert resolved['hash'] == hashlib.sha256(wrapper(root).read_bytes()).hexdigest()
    assert resolved['dependency_manifest_version'] == 1
    child, = resolved['dependencies']
    path = Path(child['executable'])
    assert path.parent == wrapper(root).parent and child['sha256'] == hashlib.sha256(path.read_bytes()).hexdigest()
    return resolved['hash'], resolved['dependencies']


def publication(f: SimpleNamespace, workspace: str) -> dict:
    digest = hashlib.sha256(json.dumps(profile(workspace), sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    observations = {}
    assert not f.state._startup_held_orgs and not f.state.broken_orgs
    for slug, org in f.state.orgs.items():
        if slug == 'otherorg':
            assert not rows(org.db.db_path, 'workflow_profile_operations')
            assert not rows(org.db.db_path, 'workflow_profile_dependencies')
            continue
        ready(org, {'worker': 'dsh'})
        snapshot = json.loads(org.workflow_authority.verify_admission_ready().snapshot_bytes)
        store, = rows(org.db.db_path, 'workflow_profile_store')
        dep, = rows(org.db.db_path, 'workflow_profile_dependencies')
        registry, = rows(org.db.db_path, 'workflow_profile_registry')
        generation = store['generation']
        assert store['state'] == dep['state'] == 'active'
        assert store['profile_digest'] == digest and dep['consumer_identity'] == 'worker'
        assert generation == dep['bound_generation'] == registry['published_generation']
        assert snapshot['machine_global_profiles'] == [dict(consumers=['worker'], generation=generation,
            profile_digest=digest, profile_name='dsh')]
        pointers, = rows(org.db.db_path, 'workflow_authority_pointers')
        observations[slug] = generation, pointers['current_generation'], len(rows(org.db.db_path, 'workflow_profile_operations'))
    assert 'alpha' in observations
    return observations


def baseline(f: SimpleNamespace, prior: Path, workspace: str = 'codex') -> tuple:
    return binding(prior, workspace), publication(f, workspace), workspace, audit()


def published(f: SimpleNamespace, before: tuple, op: str, workspace: str, *, retry: bool = False) -> None:
    previous, members_before, old_workspace, log = before
    root = f.state.runtime.root
    current = binding(root, workspace)
    members_after = publication(f, workspace)
    target = 1 + max(value[0] for value in members_before.values())
    changed = old_workspace != workspace
    identities = set()
    assert members_before.keys() == members_after.keys()
    for slug, (generation, pointer, count) in members_before.items():
        now, next_pointer, total = members_after[slug]
        assert now == (target if changed else generation) and next_pointer > pointer and total == count + 1
        db = f.state.orgs[slug].db.db_path
        change = rows(db, 'workflow_profile_operations')[-1]
        assert change['operation_kind'] == 'rebind' and change['id'] != op
        assert json.loads(change['captured_members']) == sorted(members_before)
        assert change['target_generation'] == target
        assert change['profile_digest'] == rows(db, 'workflow_profile_store')[0]['profile_digest']
        assert change['state'] == ('published' if changed else 'aborted')
        identities.add((change['id'], change['coordinator_invocation']))
        journal = rows(db, 'workflow_publication_journals')[-1]
        assert journal['state'] == 'cache_installed'
        assert journal['publisher_invocation'] == 'profile-coordinator:' + change['coordinator_invocation']
        assert rows(db, 'workflow_authority_pointers')[0]['journal_id'] == journal['id']
    assert len(identities) == 1
    delta = audit()[len(log):]
    assert [r['action'] for r in delta] == ['executor_registered'] + ['executor_adapter_updated'] * (previous != current)
    assert all(r['task_id'] == 'executor:dsh' for r in delta)
    assert json.loads(delta[0]['payload']) == dict(profile(workspace), adapter_id='dsh-adapter', bound_via='approve_and_bind')
    if previous != current:
        assert json.loads(delta[1]['payload']) == dict(adapter_id='dsh-adapter', operation_id=op,
            before_wrapper_sha256=previous[0], before_dependencies=previous[1],
            after_wrapper_sha256=current[0], after_dependencies=current[1],
            via='direct_connect_retry' if retry else 'direct_connect')
    if not retry:
        assert ledger(root, 'projections')[-1]['state'] == 'committed'
        assert ledger(root, 'candidates')[-1]['state'] == ledger(root, 'parent_lifecycles')[-1]['state'] == 'committed'
        assert [e['event_type'] for e in ledger(root, 'events') if e['operation_id'] == op].count('committed') == 1
    for table in ('receipts', 'operations'):
        assert ledger(root, table)[-1]['state'] == 'received_nonlaunchable'


async def local_status(f: SimpleNamespace, root: Path, op: str | None, state: str | None = 'connected',
                       name: str = 'dsh') -> None:
    view = await status_dc(f, name)
    expected = dict(wrapper_destination=str(wrapper(root, name)), operation_id=op, state=state,
                    profile_state={'connected': 'committed', 'active': 'planned'}.get(state), reason=None,
                    retry_eligible=False, historical_projection_state=None, historical_projection_reason=None,
                    retry_state=None)
    unchanged(view, expected)


async def fresh_dc(f: SimpleNamespace, root: Path, workspace: str, labels: dict | None = None) -> str:
    before = ledger(root, 'authorities')
    token = await mint(f)
    after = ledger(root, 'authorities')
    unchanged(before, after[:-1])
    row = after[-1]
    fingerprint = hashlib.sha256(b'happyranch/direct-connect-authority/v1\0' + token.encode()).hexdigest()
    store = f.state.registration_token_store
    record = store.validate_runtime(token)
    unchanged(row, dict(name='dsh', intended_profile_name='dsh', workspace_adapter_id='pi',
        issued_at=record.issued_at, expires_at=record.expires_at, token_fingerprint=fingerprint,
        wrapper_destination=str(wrapper(root)), provenance='runtime-master-mint', state='minted_nonlaunchable'))
    await local_status(f, root, None, None)
    manifest = material(root, root.name + '1', workspace)
    authority = f.state.direct_connect_authority_store
    calls = root / 'adapters/calls'
    call_count = calls.stat().st_size if calls.exists() else 0
    original_audit = audit()
    if labels:
        original = frozen(root)
        with patch.object(authority, 'evaluate_admission', wraps=authority.evaluate_admission) as admission, \
                patch.object(authority, 'reserve', wraps=authority.reserve) as durable, \
                patch.object(store, 'reserve_runtime', wraps=store.reserve_runtime) as reserve:
            refused = await delayed(f, token, manifest, labels[root])
            assert refused.status_code == 409 and refused.json()['detail']['code'] == 'org_secret_content_refused'
            assert not admission.called and not durable.called and not reserve.called
        assert not record.reserved and not record.consumed
        unchanged(original, frozen(root))
        result = await delayed(f, token, manifest, next(v for k, v in labels.items() if k != root))
        assert result.status_code == 201 and result.json()['state'] == 'received_nonlaunchable'
        op = result.json()['operation_id']
    else:
        op = await receive(f, token, manifest)
    assert record.consumed and not record.reserved
    assert (calls.stat().st_size if calls.exists() else 0) == call_count and audit() == original_audit
    assert not any(r['operation_id'] == op for r in ledger(root, 'projections'))
    for table in ('reservations', 'operations', 'receipts', 'candidates'):
        item = ledger(root, table)[-1]
        assert item['operation_id'] == op and item['state'] == 'received_nonlaunchable'
        unchanged(item['token_fingerprint'], fingerprint)
    candidate = ledger(root, 'candidates')[-1]
    assert candidate['attempt_ordinal'] == 1
    assert ledger(root, 'parent_lifecycles')[-1]['latest_accepted_candidate_id'] == candidate['candidate_id']
    assert ledger(root, 'identity_history')[-1]['candidate_id'] == candidate['candidate_id']
    assert ledger(root, 'operations')[-1]['workspace_adapter_id'] == workspace
    event = ledger(root, 'events')[-1]
    assert event['event_type'] == 'received_nonlaunchable' and event['operation_id'] == op
    receipt = authority.get_receipt_artifacts(op)
    assert receipt.wrapper_path == wrapper(root)
    assert receipt.wrapper_sha256 == manifest['wrapper_sha256']
    child = manifest['upgradeable_children'][0]
    unchanged(receipt.children[0]['slot'], child['slot'])
    assert receipt.children[0]['executable'] == child['executable']
    assert receipt.children[0]['sha256'] == hashlib.sha256(Path(child['executable']).read_bytes()).hexdigest()
    await local_status(f, root, op, 'waiting')
    return op


async def success(f: SimpleNamespace, prior: Path, old: str, op: str, workspace: str, sweep: bool) -> None:
    root = f.state.runtime.root
    before = baseline(f, prior, old)
    with patch.object(adapters, 'run_conformance_probe', wraps=adapters.run_conformance_probe) as probe:
        if sweep:
            await tick(f)
        else:
            await commit_dc(f, op)
        assert probe.call_count == 1
        published(f, before, op, workspace)
        await local_status(f, root, op)
        done = frozen(root), audit()
        await commit_dc(f, op)
        await tick(f)
        assert probe.call_count == 1
        unchanged(done, (frozen(root), audit()))


@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('waiting', [False, True])
async def test_dc12_crossed(roots: tuple[Path, Path], reverse: bool, waiting: bool) -> None:
    a, b = roots
    routes = (USE, REGISTER) if reverse else (REGISTER, USE)
    next_b = 'opencode' if reverse else 'codex'
    if waiting:
        a0, _ = await seed_dc(a)
        b0, _ = await seed_dc(b, waiting=True, workspace=next_b)
    else:
        b0, _ = await seed_dc(b)
        a0, _ = await seed_dc(a)
    labels = {r: uuid.uuid4().hex for r in roots}
    for root in roots:
        await members(root, paired=True)
        private_value(root, 'SYNTH_METADATA', labels[root])
        snapshot = store_for(root / 'orgs/alpha').content_snapshot()
        for peer, label in labels.items():
            if snapshot.contains([label.encode()]) != (root == peer):
                pytest.fail('same-slug content isolation failed')
    if reverse:
        runtimes.register(b)
    runtimes.register(a)
    async with serving(a) as f:
        await local_status(f, a, a0)
        for route, root, prior, local, foreign, old, new in (
                (routes[0], b, a, b0, a0, 'codex', next_b), (routes[1], a, b, a0, b0, next_b, 'opencode')):
            inactive = frozen(prior)
            original = f.state.direct_connect_authority_store
            destination_before = frozen(root)
            with patch.object(original, 'close', wraps=original.close) as close:
                await switch(f, route, root)
                assert close.call_count == 1
            check_closed(original)
            current = frozen(root)
            unchanged([row for row in destination_before[0] if row[0].startswith('direct_connect_')],
                      [row for row in current[0] if row[0].startswith('direct_connect_')])
            unchanged(destination_before[1], current[1])
            pending = waiting and root == b
            await local_status(f, root, local, 'waiting' if pending else 'connected')
            await local_status(f, root, None, None, 'unknown')
            if not pending:
                peer = ProfileCoordinator(daemon_home=paths.daemon_home(), orgs={})
                with peer.profile_read('dsh'):
                    busy = await f.client.get(DC + '/status', params={'intended_profile_name': 'dsh'})
                    assert busy.status_code == 409 and busy.json()['detail']['code'] == 'profile_coordinator_busy'
                await local_status(f, root, local)
            for action in ('commit', 'retry', 'forget'):
                assert (await f.client.post(f'{DC}/{foreign}/{action}')).status_code == 404
            unchanged(current, frozen(root))
            op = local if pending else await fresh_dc(f, root, new, labels)
            await success(f, prior, old, op, new, route == USE)
            unchanged(inactive, frozen(prior))
        last = f.state.direct_connect_authority_store
    check_closed(last)


@pytest.mark.parametrize('arrival', ['initial', 'idle', 'same-register', 'same-use'])
async def test_dc1_local(roots: tuple[Path, Path], arrival: str) -> None:
    a, b = roots
    local, _ = await seed_dc(a)
    await seed_dc(b)
    await members(a)
    if arrival != 'idle':
        runtimes.register(a)
    async with serving(None if arrival == 'idle' else a) as f:
        if arrival != 'initial':
            old = f.state.direct_connect_authority_store
            await switch(f, USE if arrival == 'same-use' else REGISTER, a)
            check_closed(old)
        await local_status(f, a, local)
        await success(f, b, 'codex', await fresh_dc(f, a, 'codex'), 'codex', False)


async def refusal(f: SimpleNamespace, op: str, sweep: bool, caplog: pytest.LogCaptureFixture) -> None:
    root = f.state.runtime.root
    before = frozen(root), audit()
    store = f.state.direct_connect_authority_store
    with patch.object(store, 'plan_projection', wraps=store.plan_projection) as plan, \
            patch.object(adapters, 'run_conformance_probe', wraps=adapters.run_conformance_probe) as probe:
        if sweep:
            assert store.list_latest_operations_pending_projection() == [op]
            caplog.clear()
            await tick(f)
            assert [r.message for r in caplog.records if r.name.endswith('direct_connect_projection_sweep')] == [
                'direct-connect content admission refused']
        else:
            result = await f.client.post(f'{DC}/{op}/commit')
            assert result.status_code == 409 and result.json()['detail']['code'] == 'org_secret_content_refused'
        assert not plan.called and not probe.called
    unchanged(before, (frozen(root), audit()))
    await local_status(f, root, op, 'waiting')


@pytest.mark.parametrize('reverse', [True, False])
@pytest.mark.parametrize('returning', [True, False])
@pytest.mark.parametrize('sweep', [True, False])
@pytest.mark.parametrize('active', [True, False])
async def test_dc2_retained(roots: tuple[Path, Path], caplog: pytest.LogCaptureFixture,
                            reverse: bool, returning: bool, sweep: bool, active: bool) -> None:
    a, b = roots
    x, y = roots if returning else (b, a)
    routes = (USE, REGISTER) if reverse else (REGISTER, USE)
    workspace = 'opencode' if routes[int(returning)] == USE else 'codex'
    prior, _ = await seed_dc(y)
    op, spec = await seed_dc(x, waiting=True, workspace=workspace)
    for root in roots:
        await members(root)
    slot = spec['upgradeable_children'][0]['slot']
    match = x if active else y
    private_value(match, 'SYNTH_SLOT', slot)
    for root in roots:
        if store_for(root / 'orgs/alpha').content_snapshot().contains([slot.encode()]) != (root == match):
            pytest.fail('retained slot not isolated to the selected fixture')
    child, = [r for r in ledger(x, 'artifacts') if r['operation_id'] == op and r['kind'] != 'immutable_wrapper']
    unchanged(child['slot'], slot)
    if reverse:
        runtimes.register(b)
    runtimes.register(a)
    async with serving(a) as f:
        if returning:
            await local_status(f, a, op, 'waiting')
        original = frozen(a)
        await switch(f, routes[0], b)
        unchanged(original, frozen(a))
        if returning:
            await local_status(f, b, prior)
            await switch(f, routes[1], a)
        inactive = frozen(y)
        await local_status(f, x, op, 'waiting')
        binding(y, 'codex')
        if active:
            await refusal(f, op, sweep, caplog)
        else:
            await success(f, y, 'codex', op, workspace, sweep)
        unchanged(inactive, frozen(y))
        if not returning:
            inactive = frozen(b)
            await switch(f, routes[1], a)
            await local_status(f, a, prior)
            unchanged(inactive, frozen(b))


@pytest.mark.parametrize('action', ['correct', 'retry', 'forget', 'supersede', 'expire'])
async def test_dc3_recovery(roots: tuple[Path, Path], action: str) -> None:
    a, b = roots
    await seed_dc(a)
    await members(b)
    runtimes.register(a)
    async with serving(a) as f:
        await switch(f, REGISTER, b)
        token = await mint(f)
        assert len(ledger(b, 'authorities')) == 1
        workspace = 'opencode' if action == 'retry' else 'codex'
        spec = material(b, 'B1', workspace)
        op = await receive(f, token, spec)
        endpoint = f'{DC}/{op}'
        control = b / 'adapters/omit'
        control.touch()
        before = baseline(f, a)
        result = await f.client.post(endpoint + '/commit')
        assert result.status_code == 200 and result.json()['profile_state'] == 'failed'
        assert (b / 'adapters/calls').read_text() == 'x'
        assert baseline(f, a) == before
        failed, = ledger(b, 'projections')
        assert failed['state'] == 'failed' and failed['reason'].startswith('conformance_probe_failed')
        assert ledger(b, 'candidates')[0]['state'] == 'failed'
        assert ledger(b, 'parent_lifecycles')[0]['state'] == 'open'
        assert ledger(b, 'events')[-1]['event_type'] == 'projection_failed'
        status = await status_dc(f)
        assert status['state'] == 'failed_retryable' and status['retry_eligible']
        control.unlink()
        await switch(f, USE, a)
        inactive = frozen(a)
        await switch(f, USE, b)
        unchanged(status, await status_dc(f))
        before = baseline(f, a)
        if action == 'expire':
            expiry = ledger(b, 'authorities')[0]['expires_at']
            with patch('runtime.daemon.direct_connect_store.time.time', return_value=expiry + 1):
                assert (await status_dc(f))['state'] == 'expired'
                response = await f.client.post(DC + '/connect', headers=bearer(token), json={'manifest': spec})
                assert response.status_code == 422 and response.json()['detail'] == 'direct registration terminal'
            assert len(ledger(b, 'receipts')) == 1
        if action in ('correct', 'supersede'):
            response = await f.client.post(DC + '/connect', headers=bearer(token), json={'manifest': spec})
            assert response.status_code == 409 and len(ledger(b, 'candidates')) == 1
            corrected = material(b, 'B2')
            next_id = await receive(f, token, corrected)
            assert [r['attempt_ordinal'] for r in ledger(b, 'candidates')] == [1, 2]
            assert (await f.client.post(endpoint + '/retry')).status_code == 409
            assert not ledger(b, 'retry_attempts')
            assert (b / 'adapters/calls').read_text() == 'x'
            if action == 'correct':
                await success(f, a, 'codex', next_id, 'codex', False)
                unchanged(ledger(b, 'projections')[0], failed)
                assert (await f.client.post(f'{DC}/{next_id}/forget')).status_code == 409
                response = await f.client.post(DC + '/connect', headers=bearer(token), json={'manifest': corrected})
                assert response.status_code == 409 and len(ledger(b, 'candidates')) == 2
        if action == 'retry':
            binary = wrapper(b)
            original = binary.read_bytes()
            child = Path(spec['upgradeable_children'][0]['executable'])
            history = [ledger(b, t) for t in ('parent_lifecycles', 'candidates', 'events')]
            artifacts = [(p.stat().st_mode, p.read_bytes()) for p in (binary, child)]
            binary.write_bytes(original + b'\n')
            try:
                result = await f.client.post(endpoint + '/retry')
                assert result.json()['reason'] == 'artifact_validation_failed'
                assert ledger(b, 'retry_attempts')[0]['state'] == 'failed'
                assert (b / 'adapters/calls').read_text() == 'x'
            finally:
                binary.write_bytes(original)
            assert hashlib.sha256(binary.read_bytes()).hexdigest() == spec['wrapper_sha256']
            unchanged(artifacts, [(p.stat().st_mode, p.read_bytes()) for p in (binary, child)])
            assert baseline(f, a) == before
            await commit_dc(f, op, 'retry')
            published(f, before, op, workspace, retry=True)
            assert (b / 'adapters/calls').read_text() == 'xx'
            unchanged(history, [ledger(b, 'parent_lifecycles'), ledger(b, 'candidates'), ledger(b, 'events')[:-4]])
            unchanged(ledger(b, 'projections'), [failed])
            assert [r['state'] for r in ledger(b, 'retry_attempts')] == ['failed', 'succeeded']
            assert [r['event_type'] for r in ledger(b, 'events')][-4:] == [
                'retry_validation_started', 'retry_validation_failed', 'retry_validation_started', 'retry_validation_succeeded']
            assert ledger(b, 'candidates')[0]['state'] == 'failed'
            view = await status_dc(f)
            assert view['state'] == 'connected' and view['retry_state'] == 'succeeded' and not view['retry_eligible']
            assert view['historical_projection_state'] == 'failed' and view['historical_projection_reason'] == failed['reason']
            done = frozen(b), audit()
            await commit_dc(f, op, 'retry')
            assert (await f.client.post(endpoint + '/forget')).status_code == 409
            unchanged(done, (frozen(b), audit()))
        if action in ('forget', 'supersede'):
            kept = ('parent_lifecycles', 'candidates', 'identity_history', 'operations', 'receipts')
            history = [ledger(b, t) for t in kept]
            result = await f.client.post(endpoint + '/forget')
            assert result.status_code == 200 and result.json()['status'] == 'forgotten'
            unchanged(history, [ledger(b, t) for t in kept])
            assert ledger(b, 'events')[-1]['event_type'] == 'forgotten'
            assert not ledger(b, 'projections')
            assert all(r['operation_id'] != op for r in ledger(b, 'artifacts'))
            if action == 'forget':
                assert result.json()['wrapper_status'] == 'preserved_unsafe' and wrapper(b).exists()
                view = await status_dc(f)
                assert view['operation_id'] == op and view['state'] == 'failed_nonretryable' and view['reason'] is None
            else:
                await local_status(f, b, next_id, 'waiting')
        unchanged(inactive, frozen(a))


async def test_dc4_controls(roots: tuple[Path, Path]) -> None:
    a, b = roots
    async with serving(a) as f:
        store = f.state.registration_token_store
        token = await mint(f)
        old = ledger(a, 'authorities')
        newer = await mint(f)
        assert store.validate_runtime(token) is None and store.validate_runtime(newer)
        unchanged(old, ledger(a, 'authorities')[:1])
        response = await f.client.post('/api/v1/executors/runtime/register-binary',
                                       json={'path': str(wrapper(a))}, headers=bearer(newer))
        assert response.status_code == 403 and response.json()['detail']['code'] == 'token_purpose_mismatch'
        body = dict(name='fresh', intended_profile_name='fresh', purpose='adapter', workspace_adapter_id='pi')
        before = frozen(a), len(store._tokens), len(store._challenges)
        with patch.object(f.state.direct_connect_authority_store, 'mint_authority', side_effect=OSError('private')):
            result = await f.client.post(MINT, json=body)
            assert result.status_code == 500 and result.json()['detail'] == 'unable to mint registration token'
        unchanged(before, (frozen(a), len(store._tokens), len(store._challenges)))
        for headers in ({}, bearer('wrong')):
            async with httpx.AsyncClient(transport=f.client._transport, base_url=f.client.base_url,
                                         headers=headers) as client:
                assert (await client.get(REGISTER)).status_code == 401
                assert (await client.post(MINT, json=body)).status_code == 401
                assert (await client.get(DC + '/status', params={'intended_profile_name': 'dsh'})).status_code == 401
                for route in (REGISTER, USE, *(f'{DC}/test/{act}' for act in ('commit', 'retry', 'forget'))):
                    assert (await client.post(route, json={'path': str(b)})).status_code == 401
        assert (await f.client.post(DC + '/connect', json={})).status_code == 401
        transport = httpx.ASGITransport(app=create_app(f.state), client=('192.0.2.1', 1234))
        async with httpx.AsyncClient(transport=transport, base_url=f.client.base_url) as remote:
            assert (await remote.post(MINT, json=body, headers=bearer(paths.read_token()))).status_code == 403
            assert (await remote.post(DC + '/connect', headers=bearer(newer), json={})).status_code == 403
        unchanged(before, (frozen(a), len(store._tokens), len(store._challenges)))
        manifest = material(a, 'A1')
        with patch('runtime.daemon.registration_token.time.time', return_value=old[0]['expires_at'] + 100):
            result = await f.client.post(DC + '/connect', json={'manifest': manifest}, headers=bearer(newer))
            assert result.status_code == 422 and result.json()['detail'] == 'direct registration terminal'
        assert not ledger(a, 'receipts')
        inactive = frozen(a)
        await switch(f, REGISTER, b)
        await mint(f, 'fresh')
        assert len(ledger(b, 'authorities')) == 1
        unchanged(inactive, frozen(a))


async def test_dc5_preflight(roots: tuple[Path, Path]) -> None:
    from runtime.models import TaskRecord, TaskStatus
    a, b = roots
    await seed_dc(a)
    winner, _ = await seed_dc(b)
    await members(a, paired=True)
    runtimes.register(b)
    runtimes.register(a)
    absent = a.parent / 'absent'
    async with serving(a) as f:
        state = f.state
        later = state.orgs['beta']

        async def refused(code: str) -> None:
            for route, target in ((REGISTER, absent), (REGISTER, b), (USE, b), (REGISTER, a), (USE, a)):
                await veto(f, route, target, code)
                assert not absent.exists()
                ready(state.orgs['alpha'], {'worker': 'dsh'})
                assert (await status_dc(f))['state'] == 'connected'

        with later._runner_lifetime() as admitted:
            assert admitted
            await refused('active_runners_in_flight')
        native = object()
        assert later._acquire_native_task(native)
        try:
            await refused('native_tasks_in_flight')
        finally:
            later._release_native_task(native)
        later.db.insert_task(TaskRecord(id='TASK-inflight', assigned_agent='worker', team='engineering',
                                        brief='Synthetic busy task', status=TaskStatus.IN_PROGRESS))
        try:
            await refused('active_tasks_in_flight')
        finally:
            later.db.update_task('TASK-inflight', status=TaskStatus.COMPLETED)
        with state.capture_orgs(('beta',)):
            await refused('attachment_readers_in_flight')
        drain = state._drain_cleanup_diagnostics
        with ExitStack() as stack:
            async def capture() -> None:
                await drain()
                stack.enter_context(state.capture_orgs(('beta',)))
            with patch.object(state, '_drain_cleanup_diagnostics', capture):
                await veto(f, USE, b, 'attachment_readers_in_flight')
        await success(f, b, 'codex', await fresh_dc(f, a, 'codex'), 'codex', False)
        async def competitor() -> None:
            with patch.object(state, '_drain_cleanup_diagnostics', drain):
                await switch(f, USE, b)
        with patch.object(state, '_drain_cleanup_diagnostics', competitor):
            response = await f.client.post(REGISTER, json={'path': str(absent)})
        assert response.status_code == 409 and response.json()['detail']['code'] == 'attachment_changed_during_diagnostic_drain'
        assert not absent.exists() and state.runtime.root == runtimes.load().active == b
        await local_status(f, b, winner)
        state._stop_runner_admission()
        await veto(f, REGISTER, a, 'daemon_shutting_down')


@pytest.mark.parametrize('missing', [True, False])
async def test_dc5_held(roots: tuple[Path, Path], missing: bool) -> None:
    a, b = roots
    for slug in ('alpha', 'beta'):
        seed_org(b, slug)
    bad = b / 'orgs/beta/happyranch.db'
    valid = bad.read_bytes()
    if missing:
        bad.write_bytes(b'invalid database')
    runtimes.register(a)
    async with serving(a) as f:
        from runtime.daemon.host_cleanup_recovery import HostCleanupRecovery
        bind = HostCleanupRecovery.bind_orgs
        held = []

        def observe(service: object, state: DaemonState, proof: object) -> None:
            bind(service, state, proof)
            if not missing:
                held.append(state.orgs['beta'])
                state._hold_startup_orgs({'beta': 'synthetic_hold'})

        with patch.object(HostCleanupRecovery, 'bind_orgs', observe):
            await switch(f, REGISTER, b)
        state = f.state
        assert set(state.orgs_snapshot()) == {'alpha'}
        await local_status(f, b, None, None)
        if missing:
            assert state.profile_coordinator._startup_missing_orgs == {'beta': bad.parent}
            bad.write_bytes(valid)
            with pytest.raises(ProfileCoordinatorError, match='profile_consumer_unloaded'):
                with state.profile_coordinator.operation(['dsh'], operation_kind='register', publisher='direct_connect_projection'):
                    pytest.fail('unexpected write admission')
        else:
            assert state._startup_held_orgs['beta'] is held[0]
            with state.profile_coordinator._capture_orgs() as orgs:
                assert orgs['beta'] is held[0]
        for route, target in ((REGISTER, a), (USE, a), (REGISTER, b), (USE, b), (REGISTER, a.parent / 'absent')):
            await veto(f, route, target, 'profile_consumer_unloaded' if missing else 'attachment_retiring')
        assert state.get_org('alpha').db.execute('SELECT 1').fetchone()[0] == 1
        if not missing:
            state.profile_coordinator._hold_startup({'alpha': 'synthetic_hold'})
            assert not state.orgs_snapshot() and set(state._startup_held_orgs) == {'alpha', 'beta'}


@pytest.mark.parametrize(('route', 'cut'), [
    (REGISTER, 'marker'), (USE, 'marker'), (REGISTER, 'registry'), (USE, 'registry'), (USE, 'unregistered'),
])
async def test_dc6_before_close(roots: tuple[Path, Path], route: str, cut: str) -> None:
    a, b = roots
    await seed_dc(a)
    await seed_dc(b)
    await members(a)
    runtimes.register(b)
    runtimes.register(a)
    async with serving(a) as f:
        original = f.state.direct_connect_authority_store
        registry = paths.runtimes_file().read_bytes()
        target = b
        with ExitStack() as stack:
            if cut == 'marker':
                marker = RuntimeDir.load(b).marker_file
                previous = marker.read_bytes()
                marker.write_text('schema_version: 99\n')
                stack.callback(marker.write_bytes, previous)
            elif cut == 'registry':
                save = stack.enter_context(patch.object(runtimes, '_save', side_effect=OSError('before save')))
            else:
                target = RuntimeDir.init(a.parent / 'other').root
            with patch.object(original, 'close', wraps=original.close) as close:
                with pytest.raises(OSError if cut == 'registry' else ValueError):
                    await f.client.post(route, json={'path': str(target)})
                assert not close.called
            if cut == 'registry':
                assert save.call_count == 1
        assert not f.state._attachment_swap_pending and paths.runtimes_file().read_bytes() == registry
        await success(f, b, 'codex', await fresh_dc(f, a, 'codex'), 'codex', False)
        await switch(f, route, b)
        check_closed(original)


@pytest.mark.parametrize('route', [REGISTER, USE], ids=['register', 'use'])
@pytest.mark.parametrize('cut', ['old-org', 'old-store', 'init', 'init-secondary', 'load', 'load-secondary',
                                 'adopt', 'adopt-secondary'])
async def test_dc6_retirement(roots: tuple[Path, Path], route: str, cut: str) -> None:
    from runtime.daemon.direct_connect_store import DirectConnectAuthorityStore
    from runtime.daemon.host_cleanup_recovery import HostCleanupRecovery
    from runtime.daemon.metrics_store import MetricsStore
    a, b = roots
    for root in roots:
        for slug in ('alpha', 'beta'):
            seed_org(root, slug)
    runtimes.register(b)
    runtimes.register(a)
    async with serving(a) as f:
        state = f.state
        pending = await mint(f, 'pending')
        manifest = material(a, 'pending', name='pending')
        op = await receive(f, await mint(f), material(a, 'A1'))
        old = state.direct_connect_authority_store
        originals = list(state.orgs.values())
        primary, secondary = OSError('primary'), OSError('secondary')
        metrics_error = OSError('metrics close')
        opened = [old, state.metrics_store]
        attempted = []
        orgs = list(originals)
        init = DirectConnectAuthorityStore._init_schema
        close = DirectConnectAuthorityStore.close
        metrics_init, metrics_close = MetricsStore._init_schema, MetricsStore.close
        org_close, bind = OrgState.close, HostCleanupRecovery.bind_orgs

        def initialize(store: DirectConnectAuthorityStore) -> None:
            opened.append(store)
            assert store._conn.execute('PRAGMA database_list').fetchone()[2] == str(b / 'direct_connect_authority.db')
            if cut.startswith('init'):
                raise primary
            init(store)

        def retire(store: DirectConnectAuthorityStore) -> None:
            attempted.append(store)
            close(store)
            if store is old and cut == 'old-store':
                raise primary
            if store is not old and cut.endswith('secondary'):
                raise secondary

        def track_metrics(store: MetricsStore) -> None:
            opened.append(store)
            assert store._conn.execute('PRAGMA database_list').fetchone()[2] == str(b / 'metrics.db')
            metrics_init(store)

        def retire_metrics(store: MetricsStore) -> None:
            attempted.append(store)
            metrics_close(store)
            if cut == 'init-secondary' and store is not opened[1]:
                raise metrics_error

        def retire_org(org: OrgState) -> None:
            attempted.append(org)
            org_close(org)
            if org is originals[1] and cut == 'old-org':
                raise primary

        def late(service: HostCleanupRecovery, candidate: DaemonState, proof: object) -> None:
            orgs.extend(candidate.orgs.values())
            if cut.startswith('load'):
                raise primary
            bind(service, candidate, proof)
            # One-shot fault at enumeration before adoption. The real
            # inventory must remain available to construction unwind.
            capture = candidate._all_orgs_snapshot

            def fault() -> dict:
                candidate._all_orgs_snapshot = capture
                raise primary
            candidate._all_orgs_snapshot = fault

        with patch.object(DirectConnectAuthorityStore, '_init_schema', initialize), \
                patch.object(DirectConnectAuthorityStore, 'close', retire), \
                patch.object(MetricsStore, '_init_schema', track_metrics), \
                patch.object(MetricsStore, 'close', retire_metrics), \
                patch.object(OrgState, 'close', retire_org), patch.object(HostCleanupRecovery, 'bind_orgs', late):
            with pytest.raises(OSError) as raised:
                await f.client.post(route, json={'path': str(b)})
            assert raised.value is primary
            owner, = state._attachment_owners.values()
            assert owner['primary'] is primary and runtimes.load().active == b
            assert sorted(map(id, attempted)) == sorted(map(id, opened + orgs))
            if cut == 'init-secondary':
                assert primary._direct_store_close == (opened[-1], secondary)
                assert owner.get('store_errors') == [(opened[2], metrics_error)]
                assert primary._attachment_owner is owner
            elif cut.endswith('secondary'):
                assert owner['store_errors'][0][1] is secondary
            if cut == 'old-org':
                assert owner['old_closes'][id(originals[1])]['error'] is primary
            if cut == 'old-store':
                assert owner['store_errors'][0][1] is primary
            assert len(opened) == (2 if cut.startswith('old') else 4)
            assert len(orgs) == (4 if cut.startswith(('load', 'adopt')) else 2)
            assert state._attachment_swap_failed and state._attachment_swap_pending and not state.orgs_snapshot()
            with pytest.raises(KeyError):
                state.get_org('alpha')
            for org in orgs:
                with org._runner_lifetime() as admitted:
                    assert not admitted
                check_closed(org.db)
            for store in opened:
                check_closed(store)
            before = [frozen(r) for r in roots]
            for retry in (REGISTER, USE):
                result = await f.client.post(retry, json={'path': str(a)})
                assert result.status_code == 409 and result.json()['detail']['code'] == 'attachment_retiring'
            body = dict(name='fresh', purpose='adapter', intended_profile_name='fresh', workspace_adapter_id='pi')
            assert (await f.client.post(MINT, json=body)).status_code == 409
            assert (await f.client.post(SUBMIT, json=generic('pending'), headers=bearer(pending))).status_code == 409
            assert (await f.client.post(DC + '/connect', json={'manifest': manifest},
                                        headers=bearer(pending))).status_code == 409
            assert (await f.client.get(DC + '/status', params={'intended_profile_name': 'dsh'})).status_code == 409
            for action in ('commit', 'retry', 'forget'):
                assert (await f.client.post(f'{DC}/{op}/{action}')).status_code == 409
            await tick(f)
            unchanged(before, [frozen(r) for r in roots])
            with pytest.raises(RuntimeError, match='attachment_native_in_flight_or_unsafe'):
                await state.close_all()
            assert sorted(map(id, attempted)) == sorted(map(id, opened + orgs))


class WorkerGate:
    """Signal the serving loop from one real, independently bounded worker."""
    def __init__(self) -> None:
        self.loop = asyncio.get_running_loop()
        self.entered = asyncio.Event()
        self.release = threading.Event()
        self.returned = asyncio.Event()
        self.trace = []

    def hold(self) -> None:
        self.trace.append('entered')
        self.loop.call_soon_threadsafe(self.entered.set)
        if not self.release.wait(15):
            self.trace.append('timeout')
            raise TimeoutError('worker gate timed out')

    def finish(self) -> None:
        self.trace.append('returned')
        self.loop.call_soon_threadsafe(self.returned.set)

    async def decide(self, f: SimpleNamespace, b: Path, route: str, caller: asyncio.Task, cancel: bool) -> None:
        await asyncio.wait_for(self.entered.wait(), 5)
        root = f.state.runtime.root
        store = f.state.direct_connect_authority_store
        original = frozen(root)
        home = paths.daemon_home()
        machine = [home / name for name in ('adapters.yaml', 'executor_profiles.yaml')]
        files = [p.read_bytes() if p.exists() else None for p in machine]
        log = audit() if (home / 'runtime-audit.db').exists() else []
        for step in range(1 + cancel):
            if step:
                assert caller.cancel()
                self.trace.append('cancel')
                resumed = asyncio.Event()
                self.loop.call_soon(resumed.set)
                await resumed.wait()
                assert caller.cancelling() or caller.cancelled()
            assert not self.returned.is_set()
            await veto(f, route, b, 'attachment_readers_in_flight')
            assert len(f.state._direct_readers) == 1
            assert store is f.state.direct_connect_authority_store and not self.release.is_set()
            assert not self.returned.is_set()
            unchanged(original, frozen(root))
            unchanged(files, [p.read_bytes() if p.exists() else None for p in machine])
            unchanged(log, audit() if (home / 'runtime-audit.db').exists() else [])
            self.trace.append('veto')
        self.trace.append('release')
        self.release.set()
        await asyncio.wait_for(self.returned.wait(), 35)
        assert self.trace == ['entered', 'veto'] + ['cancel', 'veto'] * cancel + ['release', 'returned']


@pytest.mark.parametrize('cancel', [True, False])
@pytest.mark.parametrize('kind', ['mint', 'submit'])
async def test_dc7_sync(roots: tuple[Path, Path], kind: str, cancel: bool) -> None:
    import anyio
    from fastapi import HTTPException
    a, b = roots
    runtimes.register(a)
    async with serving(a) as f:
        gate = WorkerGate()
        store = f.state.direct_connect_authority_store
        minting = kind == 'mint'
        token = None if minting else await mint(f)
        body = (dict(name='dsh', purpose='adapter', intended_profile_name='dsh', workspace_adapter_id='pi')
                if minting else generic('dsh'))
        target = 'mint_authority' if minting else 'get_for_token'
        original = getattr(store, target)
        run = anyio.to_thread.run_sync
        outcomes = []

        def hold(*args: object, **kw: object) -> object:
            gate.hold()
            return original(*args, **kw)

        async def dispatch(func: object, *args: object, **kw: object) -> object:
            name = getattr(getattr(func, 'func', func), '__name__', '')
            if name != ('mint_runtime_registration_token' if minting else '_check_direct_connect_fence'):
                return await run(func, *args, **kw)

            def observed(*values: object) -> object:
                try:
                    result = func(*values)
                    outcomes.append(result)
                    return result
                except BaseException as error:
                    outcomes.append(error)
                    raise
                finally:
                    gate.finish()
            return await run(observed, *args, **kw)

        with patch.object(store, target, hold), patch.object(anyio.to_thread, 'run_sync', dispatch):
            caller = asyncio.create_task(f.client.post(MINT if minting else SUBMIT, json=body,
                                                       headers={} if minting else bearer(token)))
            try:
                await gate.decide(f, b, REGISTER, caller, cancel)
            finally:
                gate.release.set()
                result, = await asyncio.gather(caller, return_exceptions=True)
        if not cancel:
            assert result.status_code == (200 if minting else 409)
        else:
            assert isinstance(result, asyncio.CancelledError)
        outcome, = outcomes
        if minting:
            token = outcome.token
        else:
            assert isinstance(outcome, HTTPException) and outcome.status_code == 409
            assert 'minted for direct-connect' in outcome.detail
            assert not (paths.daemon_home() / 'adapters.yaml').exists()
        assert f.state.registration_token_store.validate_runtime(token)
        assert len(ledger(a, 'authorities')) == 1
        before = frozen(a)
        await switch(f, REGISTER, b)
        check_closed(store)
        await local_status(f, b, None, None)
        await tick(f)
        unchanged(before, frozen(a))


async def test_dc7_after_barrier(roots: tuple[Path, Path]) -> None:
    from fastapi import HTTPException, Request
    from runtime.daemon.routes.adapters import _check_direct_connect_fence
    a, b = roots
    runtimes.register(a)
    async with serving(a) as f:
        gate = WorkerGate()
        enter = f.state._begin_attachment_swap
        old = f.state.direct_connect_authority_store
        token = await mint(f)
        request = Request({'type': 'http', 'app': f.client._transport.app,
                           'headers': [(b'authorization', ('Bearer ' + token).encode())]})

        def late_reader() -> None:
            gate.hold()
            with pytest.raises(HTTPException) as denied:
                _check_direct_connect_fence(request)
            assert denied.value.status_code == 409
            detail = denied.value.detail
            if detail != {'code': 'attachment_retiring'}:
                # Scheduled after publication. Only the complete B generation
                # can have supplied the non-consuming denial here.
                assert 'minted for direct-connect' in detail
                assert f.state.runtime.root == f.state.direct_connect_authority_store._runtime_root == b
                assert f.state.profile_coordinator.orgs is f.state.orgs

        def barrier() -> None:
            enter()
            gate.release.set()

        with patch.object(old, 'get_for_token', wraps=old.get_for_token) as lookup:
            worker = asyncio.create_task(asyncio.to_thread(late_reader))
            try:
                await asyncio.wait_for(gate.entered.wait(), 5)
                with patch.object(f.state, '_begin_attachment_swap', barrier):
                    await switch(f, REGISTER, b)
            finally:
                gate.release.set()
                await asyncio.wait_for(worker, 5)
            assert not lookup.called
        assert f.state.registration_token_store.validate_runtime(token)
        await local_status(f, b, None, None)


async def test_dc5_native_load(roots: tuple[Path, Path]) -> None:
    a, b = roots
    runtimes.register(a)
    async with serving(a) as f:
        seed_org(a, 'beta')
        gate = WorkerGate()
        owner = dict(slug='beta', root=a / 'orgs/beta', profiles=f.state.profile_coordinator)

        def load() -> None:
            f.state._load_attachment(owner)
            gate.hold()

        task = asyncio.create_task(f.state._attachment_native(owner, load))
        try:
            await asyncio.wait_for(gate.entered.wait(), 5)
            await veto(f, REGISTER, b, 'attachment_native_in_flight_or_unsafe')
        finally:
            gate.release.set()
            await task
            owner['org'].close()
        await switch(f, REGISTER, b)
        await local_status(f, b, None, None)


@contextmanager
def sweep_gate(f: SimpleNamespace, op: str, *remaining: str, planned: bool = False) -> Iterator[WorkerGate]:
    from concurrent.futures import ThreadPoolExecutor
    from runtime.daemon.direct_connect_projection_sweep import _sweep_once
    gate = WorkerGate()
    store = f.state.direct_connect_authority_store
    submit = ThreadPoolExecutor.submit
    query = store.list_latest_operations_pending_projection
    probe = adapters.run_conformance_probe
    workers = []

    def submitted(pool: ThreadPoolExecutor, fn: object, *args: object, **kw: object) -> object:
        future = submit(pool, fn, *args, **kw)
        if _sweep_once in getattr(fn, 'args', ()):
            workers.append(future)
            future.add_done_callback(lambda _: gate.finish())
        return future

    def hold_query() -> list[str]:
        pending = query()
        assert pending == [op, *remaining]
        if not planned:
            gate.hold()
        return pending

    def hold_probe(*args: object, **kw: object) -> object:
        if planned:
            gate.hold()
        return probe(*args, **kw)

    with patch.object(ThreadPoolExecutor, 'submit', submitted), \
            patch.object(store, 'list_latest_operations_pending_projection', hold_query), \
            patch.object(adapters, 'run_conformance_probe', hold_probe):
        try:
            yield gate
        finally:
            gate.release.set()
        worker, = workers
        assert worker.done() and worker.result() is None and 'timeout' not in gate.trace


@pytest.mark.parametrize('route', [REGISTER, USE], ids=['register', 'use'])
@pytest.mark.parametrize('cancel', [False, True])
@pytest.mark.parametrize('cut', ['capture', 'plan', 'content', 'probe-failure'])
async def test_dc8_sweep(roots: tuple[Path, Path], route: str, cancel: bool, cut: str,
                         caplog: pytest.LogCaptureFixture) -> None:
    from runtime.daemon.direct_connect_projection_sweep import direct_connect_projection_sweep_loop
    a, b = roots
    planned = cut in ('plan', 'probe-failure')
    workspace = 'opencode' if planned else 'codex'
    _, prior = await seed_dc(b)
    async with serving(b) as seed:
        prior['upgradeable_children'][0]['slot'] = 's' + uuid.uuid4().hex
        second = await receive(seed, await mint(seed), prior)
    op, spec = await seed_dc(a, waiting=True, workspace=workspace)
    for root in roots:
        await members(root)
    private_value(a if cut == 'content' else b, 'SYNTH_FIRST', spec['upgradeable_children'][0]['slot'])
    private_value(a, 'SYNTH_NEXT', prior['upgradeable_children'][0]['slot'])
    if cut == 'probe-failure':
        (a / 'adapters/omit').touch()
    if route == USE:
        runtimes.register(b)
    runtimes.register(a)
    async with serving(a) as f:
        before = baseline(f, b)
        old = f.state.direct_connect_authority_store
        initial = frozen(a)
        caplog.clear()
        ticked = asyncio.Event()
        record = f.state.metrics_registry.record_loop_tick

        def recorded(*args: object) -> None:
            record(*args)
            ticked.set()

        with sweep_gate(f, op, planned=planned) as gate, patch.object(
                f.state.metrics_registry, 'record_loop_tick', recorded):
            caller = asyncio.create_task(direct_connect_projection_sweep_loop(f.state, interval_seconds=3600))
            try:
                await asyncio.wait_for(gate.entered.wait(), 5)
                if planned:
                    await local_status(f, a, op, 'active')
                    assert ledger(a, 'projections')[0]['state'] == 'planned'
                    loser = await f.client.post(f'{DC}/{op}/commit')
                    assert loser.status_code == 200 and loser.json()['profile_state'] == 'planned'
                    assert not (a / 'adapters/calls').exists()
                await gate.decide(f, b, route, caller, cancel)
                if not cancel:
                    await asyncio.wait_for(ticked.wait(), 5)
            finally:
                gate.release.set()
                if not caller.cancelling():
                    caller.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await caller
        assert not any(r.exc_info for r in caplog.records)
        if cut == 'content':
            assert 'direct-connect content admission refused' in caplog.messages
            unchanged(initial, frozen(a))
            await local_status(f, a, op, 'waiting')
        elif cut == 'probe-failure':
            assert (await status_dc(f))['state'] == 'failed_retryable'
            assert ledger(a, 'projections')[0]['reason'].startswith('conformance_probe_failed')
            assert (a / 'adapters/calls').read_text() == 'x'
        else:
            published(f, before, op, workspace)
            assert (a / 'adapters/calls').read_text() == 'x'
        unchanged_prior = cut in ('probe-failure', 'content')
        if unchanged_prior:
            assert before == baseline(f, b)
        inactive = frozen(a)
        await switch(f, route, b)
        check_closed(old)
        await local_status(f, b, second, 'waiting')
        await success(f, b if unchanged_prior else a, 'codex' if unchanged_prior else workspace, second, 'codex', True)
        unchanged(inactive, frozen(a))


async def test_dc8_contention(roots: tuple[Path, Path]) -> None:
    a, b = roots
    prior, _ = await seed_dc(b)
    op, _ = await seed_dc(a, waiting=True, workspace='opencode')
    await members(a)
    runtimes.register(b)
    runtimes.register(a)
    async with serving(a) as f:
        before = baseline(f, b)
        peer = ProfileCoordinator(daemon_home=paths.daemon_home(), orgs={})
        with peer.profile_read('dsh'):
            result = await f.client.post(f'{DC}/{op}/commit')
            assert result.status_code == 409 and result.json()['detail']['code'] == 'profile_coordinator_busy'
            assert ledger(a, 'projections')[0]['state'] == 'planned'
        assert baseline(f, b) == before
        assert (a / 'adapters/calls').read_text() == 'x'
        # A durable plan may resume only once its own root serves again.
        planned = frozen(a)
        await switch(f, USE, b)
        await local_status(f, b, prior)
        await tick(f)
        unchanged(planned, frozen(a))
        await switch(f, REGISTER, a)
        await local_status(f, a, op, 'active')
        await success(f, b, 'codex', op, 'opencode', True)
        assert (a / 'adapters/calls').read_text() == 'xx'


async def test_dc8_final_close(roots: tuple[Path, Path], caplog: pytest.LogCaptureFixture) -> None:
    from runtime.daemon.direct_connect_projection_sweep import direct_connect_projection_sweep_loop
    a, b = roots
    await seed_dc(a)
    op, spec = await seed_dc(b, waiting=True, workspace='opencode')
    await members(a)
    await members(b)
    private_value(a, 'SYNTH_SLOT', spec['upgradeable_children'][0]['slot'])
    runtimes.register(a)
    async with serving(a) as f:
        state = f.state
        original = state.direct_connect_authority_store
        await switch(f, REGISTER, b)
        check_closed(original)
        await local_status(f, b, op, 'waiting')
        inactive = frozen(a)
        before = baseline(f, a)
        store, org = state.direct_connect_authority_store, state.orgs['alpha']
        waiting = asyncio.Event()
        drain, close_org = state._drain_direct_connect, org.close

        async def observe_drain() -> None:
            assert state._runner_shutdown and len(state._direct_readers) == 1
            waiting.set()
            await drain()

        def verified_close() -> None:
            assert 'returned' in gate.trace
            published(f, before, op, 'opencode')
            close_org()

        caplog.clear()
        with sweep_gate(f, op) as gate, patch.object(state, '_drain_direct_connect', observe_drain), \
                patch.object(org, 'close', side_effect=verified_close) as retired, \
                patch.object(store, 'close', wraps=store.close) as closed:
            caller = asyncio.create_task(direct_connect_projection_sweep_loop(state))
            shutdown = None
            try:
                await asyncio.wait_for(gate.entered.wait(), 5)
                assert caller.cancel()
                shutdown = asyncio.create_task(state.close_all())
                await asyncio.wait_for(waiting.wait(), 5)
                assert caller.cancelling() and not gate.returned.is_set()
                assert (await f.client.get(REGISTER)).json() == {'runtime': str(b)}
                assert not shutdown.done() and not closed.called and not retired.called
                assert state.orgs['alpha'] is org and state.direct_connect_authority_store is store
                assert not ledger(b, 'projections') and not (b / 'adapters/calls').exists()
            finally:
                gate.release.set()
                if shutdown:
                    await asyncio.wait_for(shutdown, 35)
                done = frozen(b), audit()
                with pytest.raises(asyncio.CancelledError):
                    await caller
            assert state._shutdown_complete and closed.call_count == retired.call_count == 1
            check_closed(store)
            check_closed(org.db)
        assert not any(r.exc_info for r in caplog.records)
        unchanged(done, (frozen(b), audit()))
        unchanged(inactive, frozen(a))


@pytest.mark.parametrize('early_failure', [False, True], ids=['drain', 'fence-before-cancel'])
async def test_dc8_shutdown_backlog(roots: tuple[Path, Path], early_failure: bool,
                                    caplog: pytest.LogCaptureFixture) -> None:
    from runtime.daemon import direct_connect_projection as projection
    from runtime.daemon.direct_connect_projection_sweep import direct_connect_projection_sweep_loop
    from runtime.orchestrator.runtime_executor_store import load_runtime_profiles

    a, b = roots
    await seed_dc(a)
    await members(a)
    await members(b)
    runtimes.register(a)
    async with serving(a) as f:
        state = f.state
        original = state.direct_connect_authority_store
        await switch(f, REGISTER, b)
        check_closed(original)
        inactive = frozen(a)
        names = ['dsh', 'bsh', 'csh', 'esh']
        ops = []
        for name in names:
            spec = material(b, name, 'opencode', name)
            ops.append(await receive(f, await mint(f, name), spec))
            await local_status(f, b, ops[-1], 'waiting', name)
        assert len(ledger(b, 'parent_lifecycles')) == 4
        before = baseline(f, a)
        store, org = state.direct_connect_authority_store, state.orgs['alpha']
        drain, close_org = state._drain_direct_connect, org.close
        waiting = asyncio.Event()
        omit = b / 'adapters/omit'
        if early_failure:
            omit.touch()

        async def draining() -> None:
            if early_failure:
                assert gate.returned.is_set()
            else:
                assert state._runner_shutdown and len(state._direct_readers) == 1
                waiting.set()
            await drain()

        def retiring() -> None:
            assert 'returned' in gate.trace
            assert store.get_projection(ops[0]).state == ('failed' if early_failure else 'committed')
            if not early_failure:
                binding(b, 'opencode')
                generation, pointer, count = publication(f, 'opencode')['alpha']
                old, previous, prior = before[1]['alpha']
                assert generation == old + 1 and pointer > previous and count == prior + 1
            close_org()

        caplog.clear()
        with patch.object(adapters, 'run_conformance_probe', wraps=adapters.run_conformance_probe) as probes, \
                sweep_gate(f, *ops, planned=True) as gate, \
                patch.object(store, 'plan_projection', wraps=store.plan_projection) as plans, \
                patch.object(projection, 'bind_direct_connect_adapter',
                             wraps=projection.bind_direct_connect_adapter) as binds, \
                patch.object(state, '_drain_direct_connect', draining), \
                patch.object(org, 'close', side_effect=retiring) as retired, \
                patch.object(store, 'close', wraps=store.close) as closed:
            caller = asyncio.create_task(direct_connect_projection_sweep_loop(state, interval_seconds=3600))
            shutdown = None
            try:
                await asyncio.wait_for(gate.entered.wait(), 5)
                if early_failure:
                    # Lifespan closes admission well before cancelling the sweep.
                    state._stop_runner_admission()
                else:
                    assert caller.cancel()
                    shutdown = asyncio.create_task(state.close_all())
                    await asyncio.wait_for(waiting.wait(), 5)
                    assert caller.cancelling() and not shutdown.done()
                assert state._runner_shutdown and not gate.returned.is_set()
                assert not retired.called and not closed.called and not caller.done()
                response = await asyncio.wait_for(f.client.get(REGISTER), 5)
                assert response.status_code == 200 and response.json() == {'runtime': str(b)}
                assert state.orgs['alpha'] is org and state.direct_connect_authority_store is store
                assert baseline(f, a) == before and not binds.called
                assert store.get_projection(ops[0]).state == 'planned'
                assert [(p['operation_id'], p['state']) for p in ledger(b, 'projections')] == [(ops[0], 'planned')]
                assert not (b / 'adapters/calls').exists()
            finally:
                gate.release.set()
                if shutdown is None:
                    await asyncio.wait_for(gate.returned.wait(), 35)
                    caller.cancel()
                    shutdown = asyncio.create_task(state.close_all())
                await asyncio.wait_for(shutdown, 35)
                done = frozen(b), audit()
                with pytest.raises(asyncio.CancelledError):
                    await asyncio.wait_for(caller, 5)
            assert state._shutdown_complete and retired.call_count == closed.call_count == 1
            check_closed(store)
            check_closed(org.db)
            assert (plans.call_count, probes.call_count, binds.call_count) == (1, 1, int(not early_failure))
        unchanged(done, (frozen(b), audit()))
        unchanged(inactive, frozen(a))
        first, = ledger(b, 'projections')
        assert first['operation_id'] == ops[0] and first['state'] == ('failed' if early_failure else 'committed')
        if early_failure:
            assert first['reason'].startswith('conformance_probe_failed')
            omit.unlink()
        assert (b / 'adapters/calls').read_text() == 'x'
        actions = [(r['task_id'], r['action']) for r in audit()[len(before[3]):]]
        assert actions == ([] if early_failure else [
            ('executor:dsh', 'executor_registered'), ('executor:dsh', 'executor_adapter_updated')])
        assert not set(names[1:]).intersection(load_runtime_profiles())
        assert [c['state'] for c in ledger(b, 'candidates')[1:]] == ['received_nonlaunchable'] * 3
        assert [p['state'] for p in ledger(b, 'parent_lifecycles')[1:]] == ['open'] * 3

    async with serving(b) as reopened:
        store = reopened.state.direct_connect_authority_store
        assert store.list_latest_operations_pending_projection() == ops[1:]
        for name, op in zip(names[1:], ops[1:]):
            await local_status(reopened, b, op, 'waiting', name)
        prior_log = audit()
        with patch.object(adapters, 'run_conformance_probe', wraps=adapters.run_conformance_probe) as recovered:
            await tick(reopened)
            assert [c.args[0] for c in recovered.call_args_list] == [str(wrapper(b, n)) for n in names[1:]]
            assert not store.list_latest_operations_pending_projection()
            unchanged(first, ledger(b, 'projections')[0])
            assert [(r['task_id'], r['action']) for r in audit()[len(prior_log):]] == [
                ('executor:' + n, 'executor_registered') for n in names[1:]]
            for name, op in zip(names[1:], ops[1:]):
                await local_status(reopened, b, op, name=name)
                assert load_runtime_profiles()[name]['command_adapter_id'] == 'custom-adapter:' + name + '-adapter'
            committed = [e['operation_id'] for e in ledger(b, 'events') if e['event_type'] == 'committed']
            assert committed == (ops[1:] if early_failure else ops)
            settled = frozen(b), audit()
            await tick(reopened)
            assert recovered.call_count == 3 and (b / 'adapters/calls').read_text() == 'xxxx'
            unchanged(settled, (frozen(b), audit()))
    unchanged(inactive, frozen(a))
    assert not any(r.exc_info for r in caplog.records)
