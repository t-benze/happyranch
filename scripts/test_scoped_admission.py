"""D2 standalone production-boundary evidence; private DB/spool, native I/O only synthetic.

Run: PYTHONPATH=$PWD uv run --frozen pytest scripts/test_scoped_admission.py -v --tb=short
Not part of required CI, retired units or Product E2E.
"""
from __future__ import annotations

from dataclasses import replace
import json
import threading
import time
from types import SimpleNamespace

import pytest

from runtime.config import Settings
from runtime.daemon.host_cleanup_recovery import HostCleanupRecovery
from runtime.daemon.host_session_store import compose_host_sessions_block
from runtime.daemon.runtime_health import RuntimeHealthMonitor
from runtime.daemon.metrics_store import MetricsStore
from runtime.daemon.state import DaemonState
from runtime.infrastructure.host_cleanup_store import (
    CleanupCause, CleanupOwner, HostCleanupError, HostCleanupRecord, HostCleanupStore,
)
from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
from runtime.models import ThreadInvocationPurpose, ThreadRecord
from runtime.orchestrator.host_supervisor import (
    AdmissionController, AdmissionRequest, AdmissionScope, AdmissionTimeout, _QueuedRequest,
    HostSessionSupervisor, ResidueAccountant, ScopeProof, _AttemptContext, canary_policy, cleanup_scope,
)
from runtime.orchestrator.team_move import DeferredTeamMove
from runtime.orchestrator.thread_move import ThreadMoveAdmission
from runtime.platform.linux_systemd import LinuxSystemdBackend
from runtime.platform.session_backend import (
    Capability, CapabilityReport, CleanupIdentity, CleanupObservation, CleanupProcessCheck,
    CleanupStatus, CleanupTarget, PendingHandle, Receipt, SurvivorRecord,
)


def request(org='A', agent='x', logical='one', **kwargs):
    return AdmissionRequest(org=org, agent_id=agent, logical_id=logical,
                            invocation_kind='task', executor_profile='synthetic', **kwargs)


def wait_for(predicate):
    until = time.monotonic() + 3
    while not predicate() and time.monotonic() < until:
        time.sleep(.002)
    assert predicate(), 'real admission transition did not arrive within 3s'


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr('runtime.infrastructure.org_access_fence.original_org_fence', lambda _: None)
    monkeypatch.setattr('runtime.daemon.sessions.OrgFenceGuardian', lambda _: SimpleNamespace(close_confirmed=lambda: None))
    db = initialize_fresh_org_database(tmp_path / 'happyranch.db', expected_org_slug='A')
    home = tmp_path / 'home'
    home.mkdir(mode=0o700)
    clock = [100.0]
    policy = canary_policy()
    accountant = ResidueAccountant(policy=policy, monotonic=lambda: clock[0])
    controller = AdmissionController(cap=4, gates=(accountant,))
    backend = LinuxSystemdBackend(monotonic=lambda: clock[0])
    monkeypatch.setattr(backend, 'probe', lambda: CapabilityReport(backend.name, '0.1'))
    supervisor = HostSessionSupervisor(backend=backend, policy=policy, publisher=lambda _: None,
                                       admission=controller, residue=accountant)
    store = HostCleanupStore(home, tmp_path)
    recovery = HostCleanupRecovery(store, supervisor, monotonic=lambda: clock[0], publish_evidence=lambda *_: False)
    value = SimpleNamespace(db=db, home=home, clock=clock, accountant=accountant, controller=controller,
                            backend=backend, supervisor=supervisor, store=store, recovery=recovery,
                            status='dead', serial=0)

    def target(unit='happyranch-session-synthetic.scope', *, bound=True):
        return CleanupTarget(unit=unit, boot_id='12345678-1234-1234-1234-123456789abc',
            cgroup_root='/synthetic', root_device=1, root_inode=1, parent_cgroup='/slice',
            parent_device=1, parent_inode=2, expected_cgroup='/slice/' + unit, prelaunch_absent=True,
            invocation_id='a' * 32 if bound else None, cgroup_device=1 if bound else None,
            cgroup_inode=3 if bound else None,
            original_processes=(CleanupIdentity(pid=123, start_identity='original'),) if bound else ())

    def inspect(target, *, remembered_processes=(), **_):
        unknown, live = value.status == 'unknown', value.status == 'live'
        def check(identity):
            return CleanupProcessCheck(original=identity, result='unreadable' if unknown else 'live' if live else 'absent',
                observed_start=identity.start_identity if live else None, observed_state='S' if live else None)
        return CleanupObservation(unit=target.unit, boot_id=target.boot_id, started_at=clock[0], finished_at=clock[0],
            active_state='active' if live or unknown else 'inactive', sub_state='running' if live or unknown else 'dead',
            unit_result='ok', unit_terminal=not live and not unknown,
            membership='unreadable' if unknown else 'present' if live else 'empty',
            cgroup_result='unknown' if unknown else 'present', identity_matches=not unknown,
            members=target.original_processes if live else (), original_checks=tuple(map(check, target.original_processes)),
            survivor_checks=tuple(map(check, remembered_processes)), invocation_id=target.invocation_id or '')

    monkeypatch.setattr(backend, 'prepare_cleanup_target', lambda pending: target(pending.token, bound=False))
    monkeypatch.setattr(backend, 'cleanup_target', lambda _: target())
    monkeypatch.setattr(backend, 'inspect_cleanup', inspect)
    value.target, value.inspect = target, inspect

    def record(org='A', agent='x', *, publish=True, complete=True):
        value.serial += 1
        owner = CleanupOwner(runtime=str(tmp_path), database=str(tmp_path / 'happyranch.db'), org=org,
            agent_id=agent, session_id='native-sid', preparation_id='prep', attempt_id=str(value.serial))
        item = HostCleanupRecord(record_id=f'{value.serial:032x}', generation=1, phase='unresolved', owner=owner,
            target=target(), remembered_complete=complete, causes=(CleanupCause(code='launch_uncertain', generation=1),))
        if publish:
            armed = item.model_copy(update={'phase': 'armed', 'target': target(bound=False), 'causes': (), 'remembered_complete': True})
            store.publish(armed)
            bound = armed.model_copy(update={'generation': 2, 'phase': 'bound', 'target': target()})
            store.publish(bound, expected=armed)
            item = item.model_copy(update={'generation': 3})
            store.publish(item, expected=bound)
        return item

    def turn():
        clock[0] += 100
        recovery.turn()
    value.record, value.turn = record, turn
    value.turn()  # Real bounded empty-spool discovery.
    assert accountant.evaluate().admit
    try:
        yield value
    finally:
        controller.shutdown()
        db.close()


def assert_agent_only(env):
    with pytest.raises(AdmissionTimeout):
        env.controller.acquire(request(), timeout=.01)
    for candidate in (request(agent='y'), request(org='B')):
        lease = env.controller.acquire(candidate, timeout=.2)
        assert lease is not None and lease.ctx in env.controller.ownerships_snapshot()
        lease.release()


def assert_host(env):
    for candidate in (request(), request(agent='y'), request(org='B')):
        with pytest.raises(AdmissionTimeout):
            env.controller.acquire(candidate, timeout=.01)


def test_bind_2047_retire_exact_generation_agent_only(env, monkeypatch):
    native = SimpleNamespace(orch=True, store=SimpleNamespace(db=env.db, org_slug='A'), identity='prep',
                             refusal_attempt_id='attempt', agent='x', session_id='native-sid')
    record = env.recovery.arm(request(), PendingHandle(env.backend.name, env.target().unit, 'synthetic'), native)
    publish = env.store.publish
    def fail_bound(candidate, **kwargs):
        if candidate.phase == 'bound':
            raise HostCleanupError('synthetic bind write failed before replace')
        return publish(candidate, **kwargs)
    monkeypatch.setattr(env.store, 'publish', fail_bound)
    with pytest.raises(HostCleanupError):
        env.recovery.bind(record, object())
    bind_generation = env.accountant.cause_snapshot(record.record_id).generation
    assert_host(env)
    observation = env.inspect(env.target())
    receipt = Receipt(backend=env.backend.name, terminal_reason='cancelled', cleanup_status=CleanupStatus.CLEAN,
                      cleanup_duration_seconds=0, quiescent=True, wall_time_seconds=0, cleanup_observation=observation)
    env.recovery.finished(record, receipt)
    assert env.accountant.cause_snapshot(record.record_id).generation == bind_generation
    assert_agent_only(env)
    retire = env.store.retire
    monkeypatch.setattr(env.store, 'retire', lambda _: (_ for _ in ()).throw(HostCleanupError('synthetic unlink failure')))
    with pytest.raises(HostCleanupError):
        env.recovery.returned(record)
    newer = env.accountant.cause_snapshot(record.record_id).generation
    assert newer > bind_generation
    assert not env.accountant.handle_successful_reprobe(cause_id=record.record_id, generation=bind_generation).accepted
    assert_host(env)
    monkeypatch.setattr(env.store, 'retire', retire)
    env.turn()
    assert_agent_only(env)
    env.recovery.publish_evidence = lambda *_: True
    env.turn()
    assert env.accountant.cause_snapshot(record.record_id) is None
    lease = env.controller.acquire(request(), timeout=.2)
    lease.release()
    assert env.controller.admitted_total() == env.controller.released_total()


@pytest.mark.parametrize('failure_mode', ('probe', 'store_read'))
def test_bind_2047_post_commit_proof_failure_recovery(env, monkeypatch, failure_mode):
    native = SimpleNamespace(orch=True, store=SimpleNamespace(db=env.db, org_slug='A'), identity='prep',
                             refusal_attempt_id='attempt', agent='x', session_id='native-sid')
    record = env.recovery.arm(request(), PendingHandle(env.backend.name, env.target().unit, 'synthetic'), native)
    publish, read, inspect = env.store.publish, env.store.read, env.recovery._inspect
    remaining, pending_read, observations = [1], [False], []

    def fail_bound(candidate, **kwargs):
        if candidate.phase == 'bound':
            raise HostCleanupError('synthetic bind publication failed')
        result = publish(candidate, **kwargs)
        if failure_mode == 'store_read' and candidate.phase == 'retiring' and remaining[0]:
            pending_read[0] = True
        return result

    def read_once_failed(record_id):
        if pending_read[0] and remaining[0]:
            pending_read[0] = False
            remaining[0] -= 1
            raise HostCleanupError('synthetic transient proof store read failure')
        return read(record_id)

    def inspect_once_failed(candidate):
        if failure_mode == 'probe' and remaining[0]:
            remaining[0] -= 1
            raise OSError('synthetic transient native proof I/O error')
        observation = inspect(candidate)
        observations.append(observation)
        return observation

    monkeypatch.setattr(env.store, 'publish', fail_bound)
    monkeypatch.setattr(env.store, 'read', read_once_failed)
    monkeypatch.setattr(env.recovery, '_inspect', inspect_once_failed)
    with pytest.raises(HostCleanupError):
        env.recovery.bind(record, object())
    bind_generation = env.accountant.cause_snapshot(record.record_id).generation
    receipt = Receipt(backend=env.backend.name, terminal_reason='failure', cleanup_status=CleanupStatus.CLEAN,
        cleanup_duration_seconds=0, quiescent=True, wall_time_seconds=0,
        cleanup_observation=env.inspect(env.target()))
    ctx = _AttemptContext('one', 0, lambda: env.clock[0])
    ctx._cleanup_record = record
    ctx.bind_running(object(), 0)
    monkeypatch.setattr(env.backend, 'finish', lambda *args, **kwargs: receipt)

    # The production wrapper, not the fixture, raises the replacement cause.
    env.supervisor._finish_and_reconcile(ctx)
    cause = env.accountant.cause_snapshot(record.record_id)
    assert remaining[0] == 0
    assert cause.reason == 'cleanup_publication_unavailable' and cause.generation > bind_generation
    committed = read(record.record_id)
    assert committed.phase == 'retiring'
    assert env.recovery._live[record.record_id] == committed
    assert not env.accountant.handle_successful_reprobe(cause_id=record.record_id, generation=bind_generation).accepted
    assert_host(env)

    # Exercise the original terminal tail: it must retain the inode and a due
    # recovery owner, rather than unlink while only a stale clear token exists.
    env.recovery.returned(record)
    assert record.record_id in env.recovery._records, 'post-commit proof failure lost recovery custody'
    assert env.recovery._records[record.record_id] == read(record.record_id) == committed
    assert record.record_id in env.recovery._schedule
    assert env.recovery._due[record.record_id] <= env.clock[0]
    assert record.record_id not in env.recovery._live
    assert_host(env)

    env.turn()  # Fresh native/store proof; original publication still refuses.
    assert observations[-1].started_at > cause.raised_at
    assert env.accountant.cause_snapshot(record.record_id).generation > cause.generation
    assert read(record.record_id).phase == 'retiring'
    assert_agent_only(env)
    env.recovery.publish_evidence = lambda *_: True
    env.turn()
    assert env.accountant.cause_snapshot(record.record_id) is None
    assert record.record_id not in env.recovery._records
    assert record.record_id not in env.recovery._live
    with pytest.raises(HostCleanupError):
        read(record.record_id)
    for candidate in (request(), request(agent='y'), request(org='B')):
        lease = env.controller.acquire(candidate, timeout=.2)
        assert lease is not None and lease.ctx in env.controller.ownerships_snapshot()
        lease.release()
    assert env.controller.admitted_total() == env.controller.released_total()


def test_publication_2034_proven_dead_agent_only(env):
    record = env.record()
    env.status = 'unknown'
    residue = Receipt(backend=env.backend.name, terminal_reason='cancelled', cleanup_status=CleanupStatus.INCOMPLETE,
        cleanup_duration_seconds=0, quiescent=False, wall_time_seconds=0,
        survivors=(SurvivorRecord(pid=123, start_identity='original', backend='synthetic', discovered_at=0, last_seen_at=0),),
        cleanup_observation=env.inspect(record.target))
    env.accountant.account(residue, (Capability.KILLS_TREE_GUARANTEED,), cause_id=record.record_id,
        scope=AdmissionScope(), owner=record.owner, revision=record)
    env.turn()
    assert_host(env)
    env.status = 'dead'
    env.turn()
    assert_agent_only(env)  # The derived survivor block narrows with the same complete proof.
    # A blocked oldest ticket stays retained while unrelated followers grant.
    blocked = request(logical='oldest')
    held = []
    thread = threading.Thread(target=lambda: held.append(env.controller.acquire(blocked, timeout=3)))
    thread.start()
    try:
        wait_for(lambda: env.controller.queue_depth() == 1)
        ticket = env.controller._queue[0].ticket
        for candidate in (request(agent='y'), request(org='B')):
            lease = env.controller.acquire(candidate, timeout=.2)
            lease.release()
        assert env.controller._queue[0].ticket == ticket
        # False publication means missing/duplicate original boundary: never fabricate closure.
        assert env.accountant.cause_snapshot(record.record_id) is not None
        env.recovery.publish_evidence = lambda *_: True
        env.turn()
        thread.join(2)
        assert not thread.is_alive()
        # The returned lease remains observable ownership until its actual owner releases.
        for context in env.controller.ownerships_snapshot():
            assert context._move_identity == ('A', 'x', 'oldest')
        for lease in held:
            lease.release()
    finally:
        blocked.cancellation.cancel()
        thread.join(3)


def test_abort_1944_reprobe_scoped_measurement(env):
    record = env.record()
    env.status = 'unknown'
    sample_generation = env.accountant.note_measurement_failure(cause_id='sample:' + record.record_id,
        scope=AdmissionScope(), owner=record.owner, revision=record)
    env.turn()
    assert_host(env)
    env.status = 'dead'
    env.turn()
    assert_agent_only(env)
    token = env.accountant.cause_snapshot(record.record_id)
    assert env.accountant.handle_successful_reprobe(cause_id=record.record_id, generation=token.generation).accepted
    assert env.accountant.cause_snapshot('sample:' + record.record_id).generation == sample_generation
    assert_agent_only(env)  # A record clear cannot clear the sample's independent obligation.
    # The unchanged real durable predecessor veto is independent of host coverage.
    env.db.insert_thread(ThreadRecord(id='THR-aborted', subject='Synthetic original abort'))
    prior = env.db.mint_thread_invocation(thread_id='THR-aborted', agent_name='x', triggering_seq=1,
                                          purpose=ThreadInvocationPurpose.REPLY)
    env.db._conn.execute("UPDATE thread_invocations SET decline_reason='founder_aborted', started_at=enqueued_at WHERE id=?", (prior.id,))
    env.db._conn.commit()
    successor = env.db.mint_thread_invocation(thread_id='THR-aborted', agent_name='x', triggering_seq=2,
                                              purpose=ThreadInvocationPurpose.REPLY)
    admission = ThreadMoveAdmission(SimpleNamespace(store=SimpleNamespace(db=env.db, org_slug='A')))
    with pytest.raises(DeferredTeamMove, match='thread_abort_predecessor_unsettled'):
        admission._abort_predecessors_uncommitted(SimpleNamespace(inv=successor))
    env.recovery.publish_evidence = lambda *_: True
    env.turn()
    assert env.accountant.cause_snapshot('sample:' + record.record_id) is None
    with pytest.raises(DeferredTeamMove, match='thread_abort_predecessor_unsettled'):
        admission._abort_predecessors_uncommitted(SimpleNamespace(inv=successor))


@pytest.mark.parametrize('reason', ['cleanup_discovery', 'cleanup_identity_unavailable', 'measurement_unhealthy',
                                  'cleanup_pending', 'cleanup_retry_unavailable'])
def test_host_unknown_blocks_every_org(env, reason):
    record = env.record(complete=reason != 'cleanup_identity_unavailable')
    generation = env.accountant.note_measurement_failure(reason, cause_id=record.record_id,
        scope=AdmissionScope(), owner=record.owner, revision=record)
    assert not env.accountant.compare_update_scope(cause_id=record.record_id, generation=generation,
        revision=record, scope=AdmissionScope('agent', 'A', 'x'))
    assert_host(env)
    # Even a quiescent-looking persisted snapshot is too old after the raise.
    stale = env.inspect(record.target).model_copy(update={'started_at': 0.0, 'finished_at': 1.0})
    assert not env.accountant.compare_update_scope(cause_id=record.record_id, generation=generation,
        revision=record, scope=AdmissionScope('agent', 'A', 'x'), proof=ScopeProof(record, stale))
    assert_host(env)


def test_scope_matrix_and_shared_survivors(env, monkeypatch):
    record = env.record()
    observed = env.inspect(record.target)
    for scope, denied in (
        (AdmissionScope('session', 'A', 'x', 'one'), [True, False, False, False]),
        (AdmissionScope('agent', 'A', 'x'), [True, True, False, False]),
        (AdmissionScope('org', 'A'), [True, True, True, False]),
        (AdmissionScope(), [True, True, True, True]),
    ):
        org = scope.kind == 'org'
        token = env.accountant.note_measurement_failure('task_cleanup_capture_pending' if org else 'measurement_unhealthy',
            cause_id='matrix', scope=scope, owner=None if org else record.owner,
            revision=('A', str(env.db.db_path)) if org else record, coverage=observed, request=request())
        for candidate, blocked in zip((request(), request(logical='two'), request(agent='y'), request(org='B')), denied):
            assert env.accountant.evaluate(candidate).admit is not blocked
            if blocked:
                with pytest.raises(AdmissionTimeout):
                    env.controller.acquire(candidate, timeout=.005)
            else:
                lease = env.controller.acquire(candidate, timeout=.2)
                lease.release()
        env.accountant.handle_successful_reprobe(cause_id='matrix', generation=token)
    assert AdmissionScope('agent', 'A', 'x').covers(request(agent=None))
    assert AdmissionScope('agent', 'A', 'x').covers(request(org=''))
    assert AdmissionScope('agent', '', 'x').kind == 'host'
    env.status = 'live'
    observed = env.inspect(record.target)
    survivor = SurvivorRecord(pid=123, start_identity='original', backend='synthetic', last_seen_at=0, discovered_at=0)
    residue = Receipt(backend='synthetic', terminal_reason='cancelled', cleanup_status=CleanupStatus.INCOMPLETE,
        cleanup_duration_seconds=0, quiescent=False, wall_time_seconds=0, survivors=(survivor,), cleanup_observation=observed)
    generations = []
    for org in ('A', 'B'):
        item = env.record(org=org)
        scope = AdmissionScope('agent', org, 'x')
        generations.append(env.accountant.note_measurement_failure(cause_id=item.record_id, scope=scope,
            owner=item.owner, revision=item, coverage=observed))
        env.accountant.account(residue, (Capability.KILLS_TREE_GUARANTEED,), cause_id=item.record_id,
                               scope=scope, owner=item.owner, revision=item)
    assert_host(env)  # Shared cross-org native survivor widens to host.
    first, second = f'{2:032x}', f'{3:032x}'
    env.accountant.handle_successful_reprobe(cause_id=first, generation=generations[0])
    assert len(env.accountant.census()) == 1
    lease = env.controller.acquire(request(), timeout=.2)
    lease.release()
    with pytest.raises(AdmissionTimeout):
        env.controller.acquire(request(org='B'), timeout=.01)
    env.accountant.handle_successful_reprobe(cause_id=second, generation=generations[1])
    assert not env.accountant.census()
    # An ownerless guaranteed survivor is host-wide even below the threshold.
    env.accountant.account(residue, (Capability.KILLS_TREE_GUARANTEED,), scope=AdmissionScope())
    assert_host(env)
    env.accountant.handle_survivor_exit(survivor.pid, survivor.start_identity)
    env.accountant.account(residue, (), scope=AdmissionScope())
    assert_host(env)  # Missing ownership is measurement uncertainty, even below the leak budget.
    env.accountant.handle_survivor_exit(survivor.pid, survivor.start_identity)
    # The global threshold is unchanged and cannot be scoped to contributors.
    many = replace(residue, survivors=tuple(replace(survivor, pid=pid) for pid in range(10, 14)))
    env.accountant.account(many, (), cause_id='ownerless', scope=AdmissionScope())
    assert_host(env)
    assert env.accountant.evaluate().reason == 'survivor_threshold_exceeded'
    for sv in env.accountant.census():
        env.accountant.handle_survivor_exit(sv.pid, sv.start_identity)
    # Exercise the actual startup publisher custody: failed A capture blocks A
    # only, while an incomplete org inventory retains a separate host token.
    from runtime.daemon.task_cleanup_recovery import TaskCleanupPublisher
    from runtime.daemon.lifetime_lock import LockProof
    thread_admission = ThreadMoveAdmission(SimpleNamespace(store=SimpleNamespace(db=env.db, org_slug='A')))
    env.db._team_move_coordinator = SimpleNamespace(threads=thread_admission)
    org = SimpleNamespace(slug='A', db=env.db)
    state = SimpleNamespace(orgs_snapshot=lambda: {'A': org}, broken_orgs={},
                            workflow_setup_roots={'A': env.home})
    capture = TaskCleanupPublisher.capture_boundary
    monkeypatch.setattr(TaskCleanupPublisher, 'capture_boundary', lambda _: (_ for _ in ()).throw(OSError('synthetic capture failure')))
    env.recovery.bind_orgs(state, LockProof(True, False, 'earlier_lock_holders_gone', None))
    with pytest.raises(AdmissionTimeout):
        env.controller.acquire(request(agent='y'), timeout=.01)
    lease = env.controller.acquire(request(org='B'), timeout=.2)
    lease.release()
    monkeypatch.setattr(TaskCleanupPublisher, 'capture_boundary', capture)
    env.recovery._capture_task_boundaries()
    assert env.accountant.evaluate().admit
    state.broken_orgs['missing'] = 'unreadable'
    env.recovery.bind_orgs(state, LockProof(True, False, 'earlier_lock_holders_gone', None))
    assert_host(env)


def test_known_held_org_and_retained_observation_do_not_block_other_orgs(env):
    from runtime.daemon.lifetime_lock import LockProof
    thread_admission = ThreadMoveAdmission(SimpleNamespace(store=SimpleNamespace(db=env.db, org_slug='A')))
    env.db._team_move_coordinator = SimpleNamespace(threads=thread_admission)
    org = SimpleNamespace(slug='A', db=env.db, _runner_admission_closed=False)
    state = DaemonState(runtime=None, settings=Settings(), orgs={'A': org},
        broken_orgs={'held': 'org_database_interrupted'}, host_supervisor=env.supervisor,
        workflow_setup_roots={'A': env.home, 'held': env.home / 'held'})
    # Real-shaped retained residue: a known owner with a stale, mismatched
    # observation. Only the new native observation may narrow its own cause.
    record = env.record(org='held')
    stale = env.inspect(record.target).model_copy(update={'identity_matches': False})
    retained = record.model_copy(update={'generation': record.generation + 1,
                                        'latest_observation': stale})
    env.store.publish(retained, expected=record)
    env.recovery.bind_orgs(state, LockProof(False, True, 'previous_pid_unavailable', None))
    env.turn()
    cause = env.accountant.cause_snapshot(record.record_id)
    assert cause is not None and cause.scope == AdmissionScope('agent', 'held', 'x')
    assert env.accountant.cause_snapshot('task_cleanup_capture') is None
    assert state.admission_health_snapshot()['blocks']['org_admission:held']['cause'] == 'org_database_interrupted'
    for candidate in (request(), request(agent='y'), request(org='B')):
        lease = env.controller.acquire(candidate, timeout=.2)
        assert lease is not None and lease.ctx in env.controller.ownerships_snapshot()
        lease.release()
    assert not state.admission_health_snapshot()['host_blocked']
    # The held org does not excuse genuinely unknown native identity.
    unknown = env.accountant.note_measurement_failure('cleanup_identity_unavailable',
        cause_id='unknown', scope=AdmissionScope())
    assert_host(env)
    assert env.accountant.handle_successful_reprobe(cause_id='unknown', generation=unknown).accepted
    # A root with no loaded or held owner still means incomplete inventory.
    state.workflow_setup_roots['unaccounted'] = env.home / 'unaccounted'
    env.recovery.bind_orgs(state, LockProof(False, True, 'previous_pid_unavailable', None))
    assert_host(env)


def test_runtime_copy_scope_export_redacts_identities():
    from scripts.qa.runtime_copy import redacted_scope_blocks
    facts = {'scope_blocks': {'by_kind': {'host': 1, 'org': 0, 'agent': 1, 'session': 0},
        'details': [
            {'kind': 'host', 'cause': 'cleanup_identity_unavailable', 'cause_id': 'private-record', 'generation': 3},
            {'kind': 'agent', 'cause': 'cleanup_pending', 'org': 'private-org', 'agent_id': 'private-agent',
             'logical_id': 'private-session', 'cause_id': 'private-record', 'generation': 4},
            {'kind': 'agent', 'cause': 'private-unregistered-reason'}],
        'truncated': True, 'unavailable': False}}
    exported = redacted_scope_blocks(facts)
    assert exported == {'by_kind': {'host': 1, 'org': 0, 'agent': 1, 'session': 0},
        'reason_codes': {'host': ['cleanup_identity_unavailable'], 'org': [], 'agent': ['cleanup_pending'], 'session': []},
        'truncated': True, 'unavailable': False}
    assert 'private-' not in json.dumps(exported)
    for unavailable in (None, {}, {'scope_blocks': {'unavailable': True}}):
        assert redacted_scope_blocks(unavailable) == {'by_kind': None, 'reason_codes': {}, 'unavailable': True}


def test_eligible_fifo_cancel_shutdown_grant_race(env):
    record = env.record()
    generation = env.accountant.note_measurement_failure(cause_id=record.record_id,
        scope=AdmissionScope('agent', 'A', 'x'), owner=record.owner, revision=record,
        coverage=env.inspect(record.target))
    cancelled = request(logical='blocked', enqueued_at=time.monotonic() - 100)
    outcomes, leases, errors = [], [], []
    def acquire(candidate):
        try:
            lease = env.controller.acquire(candidate, timeout=3)
            outcomes.append((candidate.logical_id, lease))
            if lease is not None:
                assert lease.ctx in env.controller.ownerships_snapshot()
                leases.append(lease)
        except BaseException as exc:
            errors.append(exc)
    head = threading.Thread(target=acquire, args=(cancelled,))
    head.start()
    wait_for(lambda: env.controller.queue_depth() == 1)
    ticket, age = env.controller._queue[0].ticket, env.controller._queue[0].enqueued_at
    for logical in ('first', 'second'):
        thread = threading.Thread(target=acquire, args=(request(agent='y', logical=logical),))
        thread.start()
        thread.join(2)
        assert not thread.is_alive()
    assert env.controller._queue[0].ticket == ticket and env.controller._queue[0].enqueued_at == age
    # An older retry age never jumps its new insertion ticket; cancelled and
    # expired followers leave the blocked head's ticket untouched.
    retry = request(logical='retry', enqueued_at=age - 100).with_retry_attempt(1)
    follower = threading.Thread(target=acquire, args=(retry,))
    follower.start()
    wait_for(lambda: env.controller.queue_depth() == 2)
    assert env.controller._queue[-1].ticket > ticket and env.controller._queue[-1].enqueued_at == retry.enqueued_at
    retry.cancellation.cancel()
    follower.join(2)
    with pytest.raises(AdmissionTimeout):
        env.controller.acquire(request(logical='expired-follower'), timeout=.01)
    assert env.controller._queue[0].ticket == ticket
    cancelled.cancellation.cancel()
    head.join(2)
    assert ('blocked', None) in outcomes
    for lease in leases:
        lease.release()
        with pytest.raises(RuntimeError, match='more than once'):
            lease.release()
    assert env.controller.cancelled_queued_total() == 2
    # Exact generation wins or loses atomically against grant; once raised, every new grant denies.
    env.accountant.handle_successful_reprobe(cause_id=record.record_id, generation=generation)
    class ObservedOwnerships(dict):
        def __setitem__(self, key, context):
            assert not any(c.scope.kind == 'host' for c in env.accountant._blocks), 'host cause visible at grant'
            super().__setitem__(key, context)
    env.controller._ownerships = ObservedOwnerships(env.controller._ownerships)
    barrier = threading.Barrier(2)
    lease = []
    def race():
        barrier.wait()
        try:
            lease.append(env.controller.acquire(request(), timeout=.05))
        except AdmissionTimeout:
            pass
    thread = threading.Thread(target=race)
    thread.start()
    barrier.wait()
    env.accountant.note_measurement_failure('cleanup_discovery', cause_id='host', scope=AdmissionScope())
    thread.join(2)
    assert_host(env)
    for held in lease:
        held.release()
    assert not errors
    # A grant is already ownership when shutdown begins, including before launch.
    token = env.accountant.cause_snapshot('host')
    env.accountant.handle_successful_reprobe(cause_id='host', generation=token.generation)
    held = env.controller.acquire(request(), timeout=.2)
    env.supervisor.shutdown()
    assert held.ctx.terminal_reason().value == 'shutdown'
    assert env.controller.acquire(request()) is None
    held.release()
    assert env.controller.admitted_total() == env.controller.released_total()
    assert not env.controller.ownerships_snapshot()
    # Production selection cost for a large queue, without creating 5,000 OS threads.
    bench = AdmissionController(cap=4, gates=(env.accountant,))
    started = time.monotonic()
    with bench._cv:
        bench._queue.extend(_QueuedRequest(request(agent='y', logical=str(n)), started, ticket=n) for n in range(5000))
        selected = bench._refresh_locked()
        assert selected is bench._queue[0]
    print(f'eligible FIFO scan: queue=5000 seconds={time.monotonic() - started:.6f}')


def test_scoped_health_alert_redaction(env, monkeypatch, caplog):
    record = env.record()
    generation = env.accountant.note_measurement_failure(cause_id=record.record_id,
        scope=AdmissionScope('agent', 'A', 'x'), owner=record.owner, revision=record,
        coverage=env.inspect(record.target))
    state = DaemonState(runtime=None, settings=Settings(), host_supervisor=env.supervisor)
    monitor = RuntimeHealthMonitor(boot_origin=0)
    monitor._boot_complete = True
    monitor.bind(state)
    clock = [1000.0]
    monkeypatch.setattr('runtime.daemon.runtime_health.time.monotonic', lambda: clock[0])
    monitor.sample()
    clock[0] += 61
    monitor.sample()
    notice = monitor.snapshot()['notices'][0]
    assert (notice['kind'], notice['org'], notice['agent_id']) == ('agent_admission', 'A', 'x')
    assert 'agent_admission:' in caplog.text
    episode = next(iter(monitor._episodes.values()))
    since = episode.since
    env.accountant.note_measurement_failure(cause_id=record.record_id, scope=AdmissionScope('agent', 'A', 'x'),
        owner=record.owner, revision=record, coverage=env.inspect(record.target))
    lease = env.controller.acquire(request(org='B'), timeout=.2)
    lease.release()
    monitor.sample()
    assert next(iter(monitor._episodes.values())).since == since
    public = compose_host_sessions_block(state, public=True)['residue']['scope_blocks']
    assert public == {'by_kind': {'host': 0, 'org': 0, 'agent': 1, 'session': 0}, 'unavailable': False}
    assert 'native-sid' not in json.dumps(monitor.snapshot(public=True))
    assert 'scope_blocks' in state.admission_health_snapshot()
    # Widening ends agent episode, narrowing starts it without stale host attribution.
    cause = env.accountant.cause_snapshot(record.record_id)
    assert env.accountant.compare_update_scope(cause_id=record.record_id, generation=cause.generation,
        revision=record, scope=AdmissionScope())
    monitor.sample()
    assert any(key.startswith('host_admission:') for key in monitor._episodes)
    env.clock[0] += 1
    assert env.accountant.compare_update_scope(cause_id=record.record_id, generation=cause.generation,
        revision=record, scope=AdmissionScope('agent', 'A', 'x'), proof=ScopeProof(record, env.inspect(record.target)))
    monitor.sample()
    assert not any(key.startswith('host_admission:') for key in monitor._episodes)
    for number in range(70):
        env.accountant.note_measurement_failure('task_cleanup_capture_pending', cause_id=f'org:{number}',
            scope=AdmissionScope('org', f'org-{number}'), revision=(f'org-{number}', str(env.db.db_path)))
    projection = env.supervisor.admission_observation()['scope_blocks']
    assert projection['by_kind']['org'] == 70 and len(projection['details']) == 64 and projection['truncated']
    monitor.sample()
    # Churning capped identities cannot grow the observer's identity map without bound.
    for number in range(70):
        env.accountant.note_measurement_failure('task_cleanup_capture_pending', cause_id=f'new:{number}',
            scope=AdmissionScope('org', f'new-{number}'), revision=(f'new-{number}', str(env.db.db_path)))
        old = env.accountant.cause_snapshot(f'org:{number}')
        env.accountant.handle_successful_reprobe(cause_id=old.cause_id, generation=old.generation)
    monitor.sample()
    assert len([key for key in monitor._episodes if '_admission:' in key]) <= 68
    store = MetricsStore(env.home.parent / 'metrics.db')
    try:
        payload = {'host_sessions': compose_host_sessions_block(state), 'http': {}, 'uptime_seconds': 10}
        store.append_snapshot('2026-12-08T00:00:00+00:00', payload)
        saved = json.loads(store._conn.execute('SELECT snapshot_json FROM metrics_snapshots').fetchone()[0])
        assert 'scope_blocks' not in saved['host_sessions']['residue']
        assert saved['host_sessions']['residue']['admission_blocked'] is True
    finally:
        store.close()
    before = set(monitor._episodes)
    monkeypatch.setattr(env.accountant, 'evaluate', lambda *_: pytest.fail('watchdog evaluated a gate'))
    monkeypatch.setattr(env.backend, 'inspect_cleanup', lambda *_: pytest.fail('watchdog probed native state'))
    monkeypatch.setattr(env.store, 'read', lambda *_: pytest.fail('watchdog read a recovery file'))
    monitor.sample()
    with env.controller._cv:
        assert env.supervisor.admission_observation() is None
        monitor.sample()
    assert before <= set(monitor._episodes)
    assert generation > 0
