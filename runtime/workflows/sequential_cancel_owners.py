"""One mixed stop's original native owners and one original root-tail batch.

This in-memory handoff is neither a receipt nor recovery authority. Lost originals
stay unsettled. Only the original settle_live finally supplies observations.
"""
from __future__ import annotations

import hashlib
import logging
import sqlite3
from concurrent.futures import Future
from dataclasses import dataclass, field
from functools import partial
from typing import Any

from runtime.infrastructure.task_pause_controls import decode_journal
from runtime.workflows.coding_authority_history import _Budget
from runtime.workflows.sequential_cancel import _check
from runtime.workflows.sequential_cancel_clock import InitialStop, _digest
from runtime.workflows.sequential_engine import SequentialRefusal, _engine_rows
from runtime.workflows.sequential_history import _ReadBudget, _bytes, _sql_budget


def capture_member_cancel(org: Any, conn: sqlite3.Connection, run_id: str, captures: Any) -> dict:
    """Reuse native opaque delivery/aggregation for exactly one @2 member.

    The caller owns the control writer and its postcommit handoff. The source
    and sibling native owners never belong to this cancellation.
    """
    from runtime.orchestrator.run_step import _RootWorktreeTransitions
    from runtime.workflows.sequential_cancel import _controls
    from runtime.workflows.sequential_cancel_selection import planning_scope, select_cancel
    from runtime.workflows.sequential_mixed_history import read_mixed_write_history_uncommitted

    budget = _ReadBudget()
    with _sql_budget(conn, budget):
        run = _engine_rows(conn, 'workflow_seq_runs', budget, 'id=?', (run_id,))[0]

        def active_controls(owners: CancelOwners, history: Any, tasks: dict, root: str, *, targeted: bool) -> tuple[list, bool]:
            # Preserve the full member for reconciliation, but only its
            # selected live step can receive Stop or block a pristine finish.
            if run['active_visit_id'] is None:
                return [], False
            for key, kind, owner, instance in history.owners:
                budget.step()
                if (kind, owner, instance) != ('seq_visit', run['active_visit_id'], run_id):
                    continue
                task = tasks[key]
                if task['status'] not in ('pending', 'in_progress'):
                    return [], False
                controls, pending = _controls(org, conn, root, {key: task}, budget, targeted=targeted)
                for _, invocation in owners.originals.values():
                    budget.step()
                    pending |= invocation.task.id == key
                for job in owners.jobs.values():
                    budget.step()
                    pending |= job['task_id'] == key
                return controls, pending
            raise SequentialRefusal('sequential_cancellation_reconciliation_required')

        with planning_scope(conn, budget):
            selection = select_cancel(conn, org_slug=org.slug,
                task_id=run['carrier_task_id'], cascade=True, budget=budget)
            if selection is not None:
                history = selection.history
                keys = {key for key, kind, _, instance in history.owners
                    if instance == run_id and kind in ('seq_carrier', 'seq_visit')}
                tasks = {key: row for key, row in selection.tasks.items() if key in keys}
                owners = CancelOwners.capture(org, conn, tasks, history, budget, saved=None,
                    retained_cancelled=False, targeted=True)
                controls, pending = active_controls(owners, history, tasks,
                    selection.roots[run['carrier_task_id']], targeted=True)
        if selection is None:
            history = read_mixed_write_history_uncommitted(conn, org_slug=org.slug,
                task_id=run['carrier_task_id'], budget=_ReadBudget(deadline=budget.deadline),
                retained_budget=_Budget()).task_history
            keys = {key for key, kind, _, instance in history.owners
                if instance == run_id and kind in ('seq_carrier', 'seq_visit')}
            tasks = {row[0]: dict(zip(history.task_columns, row, strict=True)) for row in history.tasks if row[0] in keys}
            owners = CancelOwners.capture(org, conn, tasks, history, budget, saved=None, retained_cancelled=False)
            controls, pending = active_controls(owners, history, tasks,
                run['carrier_task_id'], targeted=False)
        # Capture owns uncertainty; a known live original awaits observation.
        owners.plan_stops(conn, controls, history, budget)
        owners.attach(_RootWorktreeTransitions(), captures)
        budget.check()
        return dict(controls=controls, owners=owners, native_pending=pending)


def _custody(org: Any, entries: list[dict], budget: _ReadBudget) -> dict:
    """Snapshot committed preparation under the cancellation writer, including pre-registration."""
    from runtime.orchestrator.task_pause import TaskInvocation, fingerprint

    digests = []
    for entry in entries:
        budget.step()
        raw = _bytes(entry)
        budget.reserve(2 * len(raw) + 256)
        digests.append(hashlib.sha256(raw).hexdigest())
    census = dict(version=1, count=len(entries), journal=_digest(sorted(digests)))
    if len(entries) != 1:
        return census
    entry = entries[0]
    task, identity = entry['task_id'], entry['id']
    dispatcher = org.workflow_sequential_dispatch
    if dispatcher is None:
        return census
    owners = dispatcher._queue_live.get(task, {})
    if len(owners) != 1:
        return census
    owner = next(iter(owners.values()))
    inv = owner['invocation']
    if (not isinstance(inv, TaskInvocation) or owners.get(id(owner)) is not owner
            or inv.orch is not org.orchestrator or inv.workflow_dispatcher is not dispatcher
            or inv.store is not org.db._task_pause_store or inv.task.id != task or inv.identity != identity
            or entry['owner'] != 'sequential' or inv.owner != entry['owner'] or entry['org'] != org.slug
            or entry['agent'] != inv.agent or entry['session_id'] != inv.session_id
            or entry['fingerprint'] != fingerprint(inv.task) or not inv.reserve_entered or not inv.journal_entered):
        return census
    moves = inv.orch._team_moves
    reservation = inv.move_reservation
    if (reservation is None or moves._reservations.get(identity) is not reservation
            or reservation.coordinator is not moves or not reservation.owner_live
            or reservation.owner_id != identity or reservation.task_id != task
            or reservation.session_id != inv.session_id or reservation.identity.org_slug != org.slug
            or reservation.identity.agent_id != inv.agent):
        return census
    binding = owner['binding']
    live = inv.store._live.get(identity)
    if binding is None:
        if live is not None or inv.prepare_complete:
            return census
    elif (live is not inv or binding['owner_id'] != identity or binding['claim_identity'] != identity
          or binding['queue_generation'] != entry['generation']
          or any(binding['native'][k] != entry[k] for k in ('id', 'agent', 'task_id', 'root_task_id',
              'owner', 'session_id', 'fingerprint', 'generation'))):
        return census
    obligations = reservation.repository_obligations
    for key in obligations:
        budget.step()
        budget.reserve(256 + 8 * len(key))
    return dict(census, owner=_digest([identity, inv.session_id]), generation=entry['generation'],
                queue='registered' if binding is not None else 'journal',
                repositories=dict(count=len(obligations), digest=_digest(obligations)))


@dataclass
class CancelOwners:
    org: Any
    originals: dict[str, tuple[str, Any]]
    unknown: bool
    observations: dict[str, bool] = field(default_factory=dict)
    transitions: Any = None
    committed: bool = False
    sealed: bool = False
    consumed: bool = False
    # A retained/engine-1 member can select compatibility outside the original's
    # narrower ancestry. Never let its later tail silently switch readers.
    targeted: bool = False
    jobs: dict = field(default_factory=dict)
    job_drain_future: Any = None
    pending_stops: int = 0
    dispatched: bool = False
    stops: dict[str, InitialStop] = field(default_factory=dict)
    rotating: dict[str, str] = field(default_factory=dict)
    custody: dict[str, dict] = field(default_factory=dict)
    prepared: list[tuple] = field(default_factory=list, repr=False)

    def plan_stops(self, conn: sqlite3.Connection, controls: list, history: Any, budget: _ReadBudget) -> None:
        """Only deferred engine-2 fences consume these transaction-local plans."""
        if not controls and not self.custody:
            return
        from runtime.workflows.sequential_run_read_set import cancellation_clock
        clock = cancellation_clock(conn)
        for key, census in self.custody.items():
            _check(key not in clock.custody)
            clock.custody[key] = census
        if not controls:
            return
        budget.reserve(128 * len(history.owners))
        visits = set()
        for key, kind, _, _ in history.owners:
            budget.step()
            if kind == 'seq_visit':
                visits.add(key)
        bound = {}
        for identity, (kind, inv) in self.originals.items():
            budget.step()
            if kind == 'seq_visit' and getattr(inv, 'cancel_control', None) is not None:
                budget.reserve(512)
                bound[inv.task.id, inv.agent, id(inv.cancel_control)] = (identity, inv.session_id)
        for key, principal, control in controls:
            budget.step()
            if key in visits:
                budget.reserve(1024)
                _check(key not in clock.stops)
                original = bound.get((key, principal, id(control)))
                if original is None:
                    tracker = self.org.sessions
                    sid = tracker.get_active(key, principal)
                    if tracker.get_cancel_control(key, principal) is not control:
                        sid = None
                    original = (None, sid)
                clock.stops[key] = self.stops[key] = InitialStop(key, principal, control, *original,
                    previous_session=self.rotating.get(original[0]))

    @classmethod
    def capture(cls, org: Any, conn: sqlite3.Connection, tasks: dict, history: Any,
                budget: _ReadBudget, *, saved: Any, retained_cancelled: bool,
                targeted: bool = False) -> CancelOwners:
        """Capture actual objects and journals; absence never creates an object."""
        from runtime.orchestrator.task_pause import TaskInvocation

        store = getattr(org.db, '_task_pause_store', None)
        bindings = {key: (kind, owner, instance) for key, kind, owner, instance in history.owners}
        kinds = {key: binding[0] for key, binding in bindings.items()}
        originals, journals = {}, {}
        preparations: dict[str, list[dict]] = {}
        roots = history.root_task_ids
        if store is not None:
            for root in roots:
                from runtime.infrastructure.task_pause_journal import read_journal, sharing_journal
                if sharing_journal(conn, budget):
                    acquired = read_journal(conn, root, budget)
                    decoded = [] if acquired is None else [acquired[1]]
                else:
                    decoded = []
                    for pause in _engine_rows(conn, 'task_pause_controls', budget, 'root_task_id=?', (root,)):
                        from runtime.workflows._read_exhaustion import journal_charge
                        with journal_charge(budget):
                            budget.reserve(24 * len(pause['admission_journal_json'].encode('utf8')) + 512)
                        decoded.append(decode_journal(pause['admission_journal_json']))
                for journal in decoded:
                    for entry in journal['entries']:
                        budget.step()
                        if entry['task_id'] in tasks:
                            _check(entry['id'] not in journals and (targeted or len(journals) < 512))
                            journals[entry['id']] = entry
                            key = entry['task_id']
                            if kinds[key] == 'seq_visit' and tasks[key]['current_session_id'] is None and entry['owner'] != 'job':
                                preparations.setdefault(key, []).append(entry)
            candidates = ((identity, invocation) for key in tasks
                for identity, invocation in store.live_for_task(key)) if targeted else store._live.items()
            for identity, invocation in candidates:
                budget.step()
                if invocation.task.id in tasks:
                    _check(isinstance(invocation, TaskInvocation) and invocation.identity == identity
                           and invocation.orch is org.orchestrator and invocation.store is store
                           and identity not in originals and store._live.get(identity) is invocation
                           and (targeted or len(originals) < 512))
                    originals[identity] = (kinds[invocation.task.id], invocation)
        from runtime.workflows.sequential_jobs import capture_jobs
        visit_tasks = {key: task for key, task in tasks.items() if kinds[key] == 'seq_visit'}
        jobs, jobs_unknown = capture_jobs(org, conn, visit_tasks, journals, budget, cancelling=True)
        unknown = jobs_unknown or any(identity not in originals for identity, entry in journals.items()
            if entry['owner'] != 'job' or entry['task_id'] not in visit_tasks)
        bound_tasks = {inv.task.id for _, inv in originals.values()}
        for identity, (_, invocation) in originals.items():
            entry = journals.get(identity)
            unknown |= (entry is None or (entry['task_id'], entry['agent'], entry['session_id'], entry['owner']) !=
                        (invocation.task.id, invocation.agent, invocation.session_id, invocation.owner))
        for key, task in tasks.items():
            budget.step()
            # Structural parked rows have no executor. Running, prepared and
            # tracked originals require a genuine original invocation instead.
            controls = tuple(org.sessions.iter_task_cancel_controls(key))
            pids = tuple(org.sessions.iter_task_pids(key))
            required = bool(controls or pids) or (task['status'] == 'in_progress'
                        and task['block_kind'] is None and kinds[key] != 'seq_carrier')
            unknown |= required and key not in bound_tasks
            if kinds[key] in ('seq_source_waiting', 'seq_visit') and key not in bound_tasks:
                kind, owner, run = bindings[key]
                # The full oracle already authenticates these original positive
                # outers. An original queued/unbound engine visit has no native
                # invocation; any captured preparation/journal still controls.
                # Otherwise a parked/terminal task is not settlement.
                queued = False
                if (kind == 'seq_visit' and task['status'] == 'pending'
                        and task['current_session_id'] is None and task['orchestration_step_count'] == 0):
                    visits = _engine_rows(conn, 'workflow_seq_visits', budget, 'id=?', (owner,))
                    queued = (len(visits) == 1 and visits[0]['state'] == 'queued'
                              and visits[0]['session_id'] is None)
                if not queued:
                    evidence = _engine_rows(conn, 'workflow_seq_evidence', budget,
                        "run_id=? AND visit_id IS ? AND kind='outer'",
                        (run, owner if kind == 'seq_visit' else None))
                    if not evidence and kind == 'seq_visit':
                        visits = _engine_rows(conn, 'workflow_seq_visits', budget, 'id=?', (owner,))
                        runs = _engine_rows(conn, 'workflow_seq_runs', budget, 'id=?', (run,))
                        from runtime.workflows.sequential_jobs import no_launch_closure
                        evidence = no_launch_closure(conn, runs[0], visits[0], budget)
                    unknown |= not evidence
            if kinds[key] == 'seq_source_wait_set' and key not in bound_tasks:
                # A parked source is not proof that its original native owner
                # closed. S5's positive original source evidence is the keeper.
                if targeted:
                    current = _engine_rows(conn, 'workflow_seq_runs', budget,
                        'source_task_id=? AND source_result_id=(SELECT id FROM task_results '
                        'WHERE task_id=? AND agent=? ORDER BY id DESC LIMIT 1) '
                        'AND source_session_id=?', (key, key, task['assigned_agent'], task['current_session_id']))
                else:
                    members = _engine_rows(conn, 'workflow_seq_runs', budget, 'source_task_id=?', (key,))
                    current = [run for run in members if run['source_session_id'] == task['current_session_id']]
                from runtime.workflows.sequential_initiator import source_released
                unknown |= not current or any(not source_released(conn, run) for run in current)
            for agent, _ in (*controls, *pids):
                unknown |= not any(inv.task.id == key and inv.agent == agent for _, inv in originals.values())
        # Retained cancellation has no durable positive sequential-cancellation
        # outer receipt. Without its original owners it cannot gain clearance.
        unknown |= retained_cancelled and not originals
        if saved is not None:
            for key in tasks:
                budget.step()
                owner = saved.owners.get(key)
                if owner is None:
                    continue
                entry = saved.runs[owner[1]]
                native = entry['native']
                if key == entry['source']['task_id']:
                    unknown |= not native['source_settled'] and key not in bound_tasks
                else:
                    for attempt in entry['attempts'].values():
                        if attempt['task_id'] == key:
                            state = native['stages'].get(attempt['id'])
                            if state is not None:
                                owned = state['claim'] is not None or state.get('queue_owner') is not None or state['host'] is not None
                                unknown |= owned and not (state['cleanup_recorded'] and state['cleanup']) and key not in bound_tasks
        budget.reserve(1024 * (len(originals) + len(journals)))
        custody = {key: _custody(org, entries, budget) for key, entries in preparations.items()}
        capture = cls(org, originals, bool(unknown), targeted=targeted, jobs=jobs, custody=custody)
        # A parked visit still names its charged session until bind. Require
        # the same registered reservation and the original unconsumed wait
        # before allowing its new control to stand for that visit.
        for identity, (kind, inv) in originals.items():
            budget.step()
            if kind != 'seq_visit' or getattr(inv, 'cancel_control', None) is None:
                continue
            key = inv.task.id
            task = tasks[key]
            sid = task['current_session_id']
            if sid is None or sid == inv.session_id:
                continue
            from runtime.workflows.sequential_jobs import closed_wait, accepted_wait
            entry = journals.get(identity)
            context = getattr(inv, 'sequential_job_wait', None)
            _check(entry is not None and entry['phase'] == 'prepared' and not inv.admitted
                   and inv.prepare_complete and not inv.attempt_committed and not inv.launch_observed
                   and task['status'] == 'in_progress' and task['block_kind'] == 'blocked_on_job'
                   and task['assigned_agent'] == inv.agent and inv.task.current_session_id == sid
                   and _custody(org, [entry], budget).get('queue') == 'registered')
            request = getattr(inv, 'coding_request', None)
            if request is not None:
                _check(request.cancellation.cancel == inv.cancel_control
                       and request.move_reservation is inv.move_reservation
                       and request.logical_id == inv.draft_request_key and request.agent_id == inv.agent
                       and request.org == org.slug and request.retry_attempt == 0)
            _, visit_id, run_id = bindings[key]
            visits = _engine_rows(conn, 'workflow_seq_visits', budget,
                "id=? AND run_id=? AND task_id=? AND principal=? AND session_id=? "
                "AND engine_version=2 AND selected=1 AND state='running' AND result_id IS NULL",
                (visit_id, run_id, key, inv.agent, sid))
            runs = _engine_rows(conn, 'workflow_seq_runs', budget,
                "id=? AND org_slug=? AND engine_version=2 AND active_visit_id=? AND progress='executing'",
                (run_id, org.slug, visit_id), columns=('id', 'org_slug'))
            _check(len(visits) == len(runs) == 1)
            wait = closed_wait(conn, runs[0], visits[0], budget)
            _check(wait is not None and wait[2]['receipt']['terminal_reason'] == 'success'
                   and context == dict(wait_result_id=wait[0]['id'], closed_id=wait[1],
                       closed_digest=_digest(wait[2]), origin_session_id=sid,
                       native_fingerprint=entry['fingerprint']))
            accepted = accepted_wait(conn, runs[0], visits[0], wait[0], budget)
            _check(accepted is not None and accepted[1]['origin_count'] == task['orchestration_step_count']
                   == entry['fingerprint']['count'] and task['blocked_on_job_ids'] == wait[0]['waiting_on_job_ids'])
            capture.rotating[identity] = sid
        for key, census in custody.items():
            if 'owner' in census:
                owner, = org.workflow_sequential_dispatch._queue_live[key].values()
                inv = owner['invocation']
                capture.prepared.append((owner, inv, inv.move_reservation, preparations[key][0]))
        return capture

    @property
    def incomplete(self) -> bool:
        from runtime.workflows.sequential_jobs import jobs_drained
        return (self.unknown or bool(self.pending_stops) or len(self.observations) != len(self.originals) or not all(self.observations.values())
            or not jobs_drained(self.org, self.jobs))

    def attach(self, transitions: Any, captures: Any) -> None:
        """Publish only to the captured originals; rollback removes this handoff."""
        self.transitions = transitions
        captures.callback(self._rollback)
        for original in self.prepared:
            # An equal-looking replacement is not the original live producer.
            original[0].setdefault('cancelled_original', original)
        from runtime.daemon.jobs_runner import _REGISTRATION_LOCK, _RUNNER_TASKS
        for saved in self.jobs.values():
            original = saved['registration']
            if saved['valid'] and original is not None:
                with _REGISTRATION_LOCK:
                    if _RUNNER_TASKS.get(original.key) is original and original.cancel_owner is None:
                        original.cancel_owner = self
        for _, invocation in self.originals.values():
            owners = getattr(invocation, '_sequential_cancel_owners', ())
            _check(len(owners) < 16)
            invocation._sequential_cancel_owners = (*owners, self)

    def _rollback(self) -> None:
        if not self.committed:
            for original in self.prepared:
                if original[0].get('cancelled_original') is original:
                    del original[0]['cancelled_original']
            from runtime.daemon.jobs_runner import _REGISTRATION_LOCK, _RUNNER_TASKS
            for saved in self.jobs.values():
                original = saved['registration']
                if not saved['valid'] or original is None:
                    continue
                with _REGISTRATION_LOCK:
                    if original.cancel_owner is self:
                        original.cancel_owner = None
                        # The completion callback may already have handed off
                        # retirement to this now rolled-back cancellation.
                        pending = getattr(original.db, '_cancelled_job_retirements', {})
                        if pending.get(original) is self:
                            del pending[original]
                            if _RUNNER_TASKS.get(original.key) is original:
                                del _RUNNER_TASKS[original.key]
            for _, invocation in self.originals.values():
                invocation._sequential_cancel_owners = tuple(owner for owner in
                    getattr(invocation, '_sequential_cancel_owners', ()) if owner is not self)

    def observe(self, invocation: Any, *, failed: bool, cleanup: Any, native_entry: dict | None,
                close_disposition: dict | None, release_disposition: dict | None) -> None:
        """Compose proof owners after their original native/family finally work."""
        db = self.org.db
        with db._lock:
            original = self.originals.get(invocation.identity)
            _check(original is not None and original[1] is invocation)
            _check(invocation.identity not in self.observations)
            kind = original[0]
            positive = False
            if kind in ('seq_source_waiting', 'seq_visit'):
                from runtime.workflows.sequential_cancellation_tail import cancelled_owner_disposition_uncommitted
                budget, retained = _ReadBudget(), _Budget()
                with db.coherent_read_view() as conn:
                    positive = cancelled_owner_disposition_uncommitted(conn, self.org, invocation,
                        failed=failed, cleanup=cleanup, native_entry=native_entry,
                        close_disposition=close_disposition, release_disposition=release_disposition,
                        budget=budget, retained_budget=retained, targeted=self.targeted).settled
            # Ordinary/document families expose no existing positive family
            # cancellation outer owner. The manager's Option B fallback keeps
            # these captured invocations UNSETTLED rather than inventing one.
            self.observations[invocation.identity] = positive
        self._drain()

    def dispatch_stops(self, controls: list) -> list[Future]:
        """Dispatch only the originals from this committed capture, once."""
        from runtime.orchestrator.host_supervisor import CancellationToken
        from runtime.workflows.sequential_jobs import start_job_drain

        with self.org.db._lock:
            _check(self.committed and not self.sealed and not self.dispatched)
            for key, principal, control in controls:
                stop = self.stops.get(key)
                if stop is not None:
                    _check(stop.principal == principal and stop.control is control)
            self.dispatched = True
            self.pending_stops = len(controls)
        # Latch every wired token before a saturated pool can delay delivery
        # past a contained launch or retry gate. signal() performs no I/O.
        for _, _, control in controls:
            token = getattr(control, '__self__', None)
            if isinstance(token, CancellationToken) and control == token.cancel:
                token.signal()
        futures = []
        for key, _, control in controls:
            try:
                stop = self.stops.get(key)
                future = self.org._workflow_stops.submit(partial(self._stop, stop), control)
            except Exception as exc:
                logging.getLogger(__name__).warning('workflow_stop_unavailable reason=%s', type(exc).__name__)
                self._stop_returned(False)
                future = Future()
                future.set_result(False)
            futures.append(future)
        # Job retirement must progress even while a host Stop is blocked.
        start_job_drain(self)
        return futures

    def _stop(self, stop: InitialStop | None, control: Any) -> bool:
        delivered = False
        try:
            control()
            delivered = True
        except Exception as exc:
            logging.getLogger(__name__).warning('workflow_stop_uncertain reason=%s', type(exc).__name__)
        finally:
            try:
                if stop is not None and stop.receipt is not None:
                    stop.returned(self.org.workflow_sequential_dispatch, delivered)
            except Exception as exc:
                # Lost receipt leaves a spent take with unknown retirement.
                logging.getLogger(__name__).warning('workflow_stop_return_unavailable reason=%s', type(exc).__name__)
                with self.org.db._lock:
                    self.unknown = True
            finally:
                self._stop_returned(delivered)
        return delivered

    def _stop_returned(self, delivered: bool) -> None:
        with self.org.db._lock:
            self.unknown |= not delivered
            self.pending_stops -= 1
        self._drain()

    def seal(self, *, failed: bool) -> None:
        with self.org.db._lock:
            _check(self.committed and not self.sealed)
            self.unknown |= failed
            self.sealed = True
        from runtime.workflows.sequential_jobs import start_job_drain
        if not self.dispatched:
            start_job_drain(self)
        self._drain()

    def _drain(self) -> None:
        with self.org.db._lock:
            if self.consumed or not self.sealed or self.pending_stops:
                return
            if not self.unknown and all(self.observations.values()) and len(self.observations) < len(self.originals):
                return  # The original invocation, not a retry, retains delivery.
            incomplete = self.incomplete
            if self.jobs and not self.unknown:
                from runtime.workflows.sequential_jobs import jobs_drained
                if not jobs_drained(self.org, self.jobs):
                    return
            self.consumed = True
        from runtime.orchestrator.run_step import _root_worktree_batch
        _root_worktree_batch(self.org.orchestrator, self.transitions, teardown_incomplete=incomplete)


def observe_cancel_owners(invocation: Any, **observations: Any) -> None:
    for owner in getattr(invocation, '_sequential_cancel_owners', ()):
        try:
            owner.observe(invocation, **observations)
        except BaseException:
            # Preserve original native errors and retained ownership. No failed
            # reader can promote any owner, and there is no cleanup retry.
            with owner.org.db._lock:
                owner.unknown = True
                owner.observations[invocation.identity] = False
            owner._drain()
            raise
