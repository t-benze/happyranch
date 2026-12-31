"""Private task-producer arbitration; no platform or executor policy API.

The process-local gate assumes one supported daemon per org. Durable possible
launch evidence survives a crash; absence of a PID is never a no-launch proof.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import sys
import uuid
from copy import deepcopy
from contextlib import ExitStack, contextmanager, suppress
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any, Callable, Iterator

from runtime.infrastructure.task_pause_controls import JournalCapacity, PauseControlError, TaskPauseStore, now
from runtime.models import BlockKind, TaskRecord, TaskStatus


class RecoveryRefused(Exception):
    """Fixed diagnostic for the original step's conditional failure writer."""


def check_recovery_selection(orch, task, agent, result):
    from runtime.orchestrator.orchestrator import AgentUnavailableError
    from runtime.orchestrator.task_selection import resolve_task_selection, TaskSelectionError
    from runtime.orchestrator.team_move import DeferredTeamMove
    from runtime.orchestrator.executors import _CodexOrigin
    import time

    origin = result._codex_origin
    if origin is None or origin != _CodexOrigin(
            orch._slug, task.id, agent, result.session_id, origin.requested_model_provider):
        raise RecoveryRefused("original selection unverifiable")
    try:
        with orch._task_selection(agent, time.monotonic() + 5):
            selected = orch._resolve_agent_def(agent)
            if selected.executor != "codex" or selected.model_provider != origin.requested_model_provider:
                raise RecoveryRefused("executor or provider changed")
            resolve_task_selection(selected, task.model_override, task.reasoning_effort_override)
    except TaskSelectionError as exc:
        raise RecoveryRefused("invalid effective model or reasoning effort") from exc
    except (AgentUnavailableError, DeferredTeamMove) as exc:
        raise RecoveryRefused("agent selection unavailable") from exc


class DeferredRootPause(Exception):
    """A hold winner, never an ExecutorResult failure or business claim."""


_queue_work: ContextVar[Any] = ContextVar("task_queue_work", default=None)
_invocation: ContextVar[TaskInvocation | None] = ContextVar("task_pause_invocation", default=None)


def current_invocation() -> TaskInvocation | None:
    return _invocation.get()


@contextmanager
def task_preparation_effects():
    """Attribute native preparation to the already-reserved real task owner."""
    owner = current_invocation()
    if owner is None:
        yield
    else:
        with owner.preparation_effects():
            yield


def fingerprint(task: TaskRecord) -> dict:
    return {"status": task.status.value, "block_kind": task.block_kind.value if task.block_kind else None,
            "count": task.orchestration_step_count, "session_id": task.current_session_id,
            "agent": task.assigned_agent, "fanout": task.active_fanout,
            "jobs": task.blocked_on_job_ids, "parent": task.parent_task_id,
            "brief_digest": hashlib.sha256(task.brief.encode()).hexdigest()}


def eligible(orch: Any, task: TaskRecord, *, manager: Any = None, invocation: Any = None,
             refusal: bool = False) -> bool:
    """Ordinary session admission; chain owners and carriers stay passive."""
    from runtime.orchestrator.run_step import _child_has_landed_terminal_result, TERMINAL_STATES
    from runtime.orchestrator.task_terminal_readers import _owns_passive_chain
    if invocation and ('ordinary_return' in invocation.metadata or invocation.join_owner is not None) and (
            task.status != TaskStatus.IN_PROGRESS or task.block_kind != BlockKind.DELEGATED):
        return False
    if task.cancelled_at is not None or _owns_passive_chain(orch, task, manager=manager):
        return False
    if task.status == TaskStatus.PENDING:
        return True
    if task.status != TaskStatus.IN_PROGRESS:
        return False
    if task.block_kind == BlockKind.DELEGATED:
        from runtime.orchestrator.workflow_continuation import delegated_entry
        event, children = delegated_entry(orch, task, ordinary_return=True, admission=True,
                                          manager=manager, invocation=invocation,
                                          refusal_check=refusal and ('ordinary_return' in invocation.metadata
                                                                     or invocation.join_owner is not None),
                                          compare_event=bool(invocation and invocation.event_owner is not None
                                                             and (refusal or invocation.commit_entered)))
        if event:
            return True
        # An empty active set is a clear ordinary barrier. Historical settled
        # children must neither supply nor veto admission of a queued join.
        if children is None:
            return False
        return all(c is not None and (c.status in TERMINAL_STATES or _child_has_landed_terminal_result(orch, c))
                   for c in children)
    if task.block_kind == BlockKind.BLOCKED_ON_JOB:
        try:
            ids = json.loads(task.blocked_on_job_ids or "[]")
        except (ValueError, TypeError, RecursionError):
            return False
        return (isinstance(ids, list) and bool(ids) and all(isinstance(jid, str) and
                orch._db.get_job_status(jid) in {"completed", "failed", "rejected"} for jid in ids))
    return False


def _observe_settled_producers(store: TaskPauseStore, row: dict) -> None:
    """Observe an already-applied exact result, never consume/replay it.

    Unknown tree evidence survives. A past producer with no live result tail
    must not impersonate the next logical task step after authentic settlement.
    """
    retained = []
    for entry in row["journal"]["entries"]:
        retained.append(entry)
        if (entry["owner"] == "job" or entry["phase"] not in {"unknown", "retry_deferred", "recovery_deferred"}
                or entry["context"].get("producer_settled") or entry["id"] in store._live):
            continue
        task = store.db.get_task(entry["task_id"])
        sid = (entry["context"]["recovery_return"]["origin_session_id"]
               if entry["phase"] == "recovery_deferred" else entry["session_id"])
        result_id = store.db.get_callback_result_id(entry["task_id"], entry["agent"], sid)
        if (task is not None and type(result_id) is int
                and task.orchestration_step_count >= entry["fingerprint"]["count"] + (entry["owner"] != "recovery")
                and (task.status != TaskStatus.IN_PROGRESS or task.block_kind is not None
                     or task.current_session_id != sid)):
            if entry["phase"] != "unknown" and not entry["context"].get("execution_unknown"):
                retained.pop()  # Known no-live-attempt retry, already settled.
            else:
                entry["phase"] = "unknown"
                entry["context"]["execution_unknown"] = True
                entry["context"]["producer_settled"] = True
    row["journal"]["entries"] = retained


def _authenticate_v2_retry(store: TaskPauseStore, entry: dict) -> None:
    """Recheck the complete original generation proof; never admit it again."""
    generation = entry["owner_identity"].get("authority_v2_generation")
    notification = store.db.get_authority_policy_v2_recovery_notification(generation)
    task = store.db.get_task(entry["task_id"])
    if (notification is None or notification.state != "settled"
            or notification.root_task_id != entry["task_id"]
            or notification.manager_agent != entry["agent"]
            or notification.next_session_id != entry["session_id"]
            or task is None or task.cancelled_at is not None
            or task.status != TaskStatus.IN_PROGRESS or task.block_kind is not None
            or task.assigned_agent != entry["agent"] or task.current_session_id != entry["session_id"]
            or task.orchestration_step_count != entry["fingerprint"]["count"] + 1):
        raise DeferredRootPause("v2 retry owner changed")
    outcome = store.db._settle_v2_continuation_generation_uncommitted(
        root_task_id=task.id, manager_agent=notification.manager_agent,
        manager_session_id=notification.manager_session_id, result_id=notification.result_id,
        generation_id=generation, next_session_id=entry["session_id"], now_dt=datetime.now(timezone.utc))
    if outcome.status != "already_settled_exact":
        # Pause admission originally commits claim + settlement together. A
        # missing/changed proof must not be repaired by a retry publisher.
        raise DeferredRootPause("v2 retry proof unavailable")


@dataclass
class TaskInvocation:
    orch: Any
    task: TaskRecord
    agent: str
    session_id: str
    owner: str = "ordinary"
    metadata: dict = field(default_factory=dict)
    identity: str = field(default_factory=lambda: uuid.uuid4().hex)
    unsettled: bool = False
    admitted: bool = False
    attempt_committed: bool = False
    codex_original: bool = False
    reclaim_enabled: bool = False
    recovery_deadline: float | None = None
    recovery_proof: dict | None = field(default=None, repr=False)
    refused_origin: str | None = None
    admission_effects: Callable[[], None] | None = None
    publish_binding: Callable[[], None] | None = None
    final_prompt: Callable[[], Any] | None = None
    last_spec: Any = None
    prompt_reader: Callable[[], str] | None = None
    workflow_dispatcher: Any = None
    move_reservation: Any = None
    refusal_attempt_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    launch_observed: bool = False
    preparation_cause: dict | None = None
    commit_entered: bool = False
    commit_unknown: bool = False
    reserve_entered: bool = False
    journal_entered: bool = False
    prepare_complete: bool = False
    return_reason: str = "claim_lost"
    # Comparison witnesses only. Neither changes the durable refusal key.
    event_owner: tuple | None = None
    join_owner: tuple | None = None
    return_custody: Any = field(default=None, repr=False, compare=False)
    selecting_original: bool = False
    join_overlap: tuple = field(default=(), repr=False)
    join_pending: tuple = field(default=(), repr=False)
    admission_generation: tuple[str, int] | None = None
    preparation_effects_entered: bool = False
    _repository_preparations: dict = field(default_factory=dict, repr=False)
    _repository_effect_intervals: list = field(default_factory=list, repr=False)
    _repository_retained_effects: list = field(default_factory=list, repr=False)
    _repository_worker_active: bool = False
    validate_before_commit: Callable[[], None] | None = None

    def repository_preparation_binding(self):
        from runtime.orchestrator.workspace_adapters import _repo_owner_binding
        return _repo_owner_binding(self)

    def repository_preparation_revalidate(self, evidence):
        from runtime.orchestrator.launch_refusals import _current
        from runtime.orchestrator.workspace_adapters import _repo_preparation_writer
        with _repo_preparation_writer(self, evidence):
            self.store.held_uncommitted(self.task.id)
            self.orch._team_moves.revalidate_uncommitted(self.move_reservation)
            if self.store._live.get(self.identity) is not self or not _current(self) or self.launch_observed:
                raise RuntimeError("repository_preparation_owner_changed")

    def record_repository_preparation(self, evidence, body):
        from runtime.orchestrator.workspace_adapters import _repo_native_record
        return _repo_native_record(self, evidence, body)

    def settle_repository_preparation(self, evidence):
        if evidence.closed:
            return (evidence.owner is self and self._repository_preparations.get(evidence.obligation) is evidence
                and self.move_reservation.repository_obligations.get(evidence.obligation) is True)
        if (evidence.owner is not self or not evidence.worker_returned or evidence.uncertain
                or evidence.pending or self.move_reservation.cleanup_failed):
            return False
        from runtime.orchestrator.workspace_adapters import _repo_effect_inventory
        inventory = _repo_effect_inventory(self)
        evidence.emit("outer_closed", complete=True, inventory=inventory)
        from runtime.orchestrator.workspace_adapters import _repo_close_preparation
        # The original writer owns digest/append and post-COMMIT publication;
        # closing only this obligation needs no later DB reacquisition.
        return _repo_close_preparation(self, evidence)

    @property
    def store(self) -> TaskPauseStore:
        return self.orch._db._task_pause_store

    def prepare(self) -> None:
        try:
            self._prepare()
            self.prepare_complete = True
        except BaseException as exc:
            from runtime.orchestrator.team_move import DeferredTeamMove
            from runtime.workflows.sequential_engine import SequentialRefusal
            deferred = (isinstance(exc, (DeferredRootPause, DeferredTeamMove))
                or isinstance(exc, PauseControlError) and exc.detail['code'] == 'root_paused'
                or isinstance(exc, SequentialRefusal) and not self.reserve_entered and not self.journal_entered)
            if self.owner == 'sequential' and not deferred:
                from runtime.workflows.sequential_launch_failures import observe_failure, settle_failure
                observe_failure(self)
                try:
                    settle_failure(self, cleanup=None, failed=True, prepare_frame=True)
                except BaseException as observation:
                    exc.add_note('sequential original preparation disposition unavailable: ' + type(observation).__name__)
            raise

    def _price_admission(self, row: dict, *, upgrade: dict | None = None) -> None:
        """A live sibling can release capacity. Leave this step rediscoverable."""
        try:
            self.store.price_uncommitted(row, upgrade=upgrade)
        except JournalCapacity as exc:
            # Move ownership spans the gaps before register_live and
            # between release_live and the outer producer's actual close.
            reservations = self.orch._team_moves._reservations
            if self.owner in {"ordinary", "v2"} and any(
                e["id"] != self.identity and e["id"] in reservations
                and reservations[e["id"]].owner_live
                for e in row["journal"]["entries"]
            ):
                raise DeferredRootPause("shared launch capacity busy") from exc
            raise

    def _prepare(self) -> None:
        if self.owner == "sequential":
            if not self.workflow_dispatcher.queue_admission_allowed(self.task.id, invocation=self):
                raise DeferredRootPause("sequential_queue_unavailable")
        from contextlib import nullcontext
        delivery = self.metadata.get('ordinary_return')
        roster = self._manager_view() if self.join_owner is not None or delivery is not None else nullcontext()
        with roster as manager, self.store.writer(self.task.id, admission=True, invocation=self) as (root, row):
            self.store.held_uncommitted(self.task.id)
            if self.join_owner is not None:
                current = self.orch._db.get_task(self.task.id)
                if (manager is None or current is None or fingerprint(current) != fingerprint(self.task)
                        or not eligible(self.orch, current, manager=manager, invocation=self)):
                    raise DeferredRootPause("ordinary join changed")
            if delivery is not None:
                # A second dequeue may have won since eligibility. Do not
                # create a control, journal entry or preparation for its loser.
                current = self.orch._db.get_task(self.task.id)
                if (manager is None or row is None or row['generation'] != delivery.identity[12] or current is None
                        or fingerprint(current) != fingerprint(self.task)
                        or current.revision_count != self.task.revision_count
                        or not eligible(self.orch, current, manager=manager, invocation=self)):
                    raise DeferredRootPause("ordinary return changed")
            from runtime.orchestrator.launch_refusals import check_allowance
            self.admission_generation = (root["id"], row["generation"] if row else 0)
            check_allowance(self)
            if not self.return_current():
                raise DeferredRootPause("ordinary producer changed")
            self.journal_entered = True
            row = row or self.store.ensure_uncommitted(root["id"])
            _observe_settled_producers(self.store, row)
            entries = row["journal"]["entries"]
            if any(e["task_id"] == self.task.id and e["owner"] != "job" and not e["context"].get("producer_settled") for e in entries):
                raise DeferredRootPause("invocation already owned")
            entries.append({"id": self.identity, "org": self.store.org_slug, "root_task_id": root["id"],
                            "task_id": self.task.id, "agent": self.agent, "session_id": self.session_id,
                            "owner": self.owner, "owner_identity": {key: self.metadata[key] for key in
                                ("authority_v2_generation", "trigger", "triggering_job_id") if key in self.metadata},
                            "fingerprint": fingerprint(self.task), "generation": row["generation"],
                            "phase": "prepared", "retry": {}, "context": {}, "started_at": None,
                            "captured_generation": None})
            # A pure capacity loser never entered move reservation. Validate
            # this entry separately even when the prior row is already full.
            from runtime.infrastructure.task_pause_controls import decode_journal
            decode_journal(json.dumps({"version": 1, "entries": entries[-1:]}))
            self._price_admission(row)
            self.reserve_entered = True
            self.move_reservation = self.orch._team_moves.reserve_task_uncommitted(self)
            self.store.save_journal_uncommitted(row)
        with self.store.db._lock:
            self.store.register_live(self)
            if self.owner == "sequential":
                self.workflow_dispatcher.bind_queue_invocation(self)

    def _entry(self, row: dict) -> dict:
        entries = [e for e in row["journal"]["entries"] if e["id"] == self.identity]
        if len(entries) != 1:
            raise PauseControlError("pause_control_unavailable")
        return entries[0]

    def phase(self, phase: str, **facts: Any) -> None:
        with self.store.writer(self.task.id) as (_, row):
            if row is None:
                raise PauseControlError("pause_control_unavailable")
            entry = self._entry(row)
            entry["phase"] = phase
            entry.update(facts)
            self.store.save_journal_uncommitted(row)

    def record_preparation_cause(self, stage: str, exc: BaseException | None = None, **facts: Any) -> None:
        if self.preparation_cause is None:
            from runtime.orchestrator.launch_refusals import safe_cause
            self.preparation_cause = safe_cause(stage, exc, **facts)

    def failed_cleanup(self, *, repository_deadline: float | None = None) -> None:
        if repository_deadline is not None:
            # Latch BEFORE even bounded admission. A refused attribution keeps
            # the original active reservation and cannot look clean locally.
            self.move_reservation.cleanup_failed = True
            from runtime.orchestrator.workspace_adapters import _repo_preparation_cleanup
            with _repo_preparation_cleanup(self, repository_deadline):
                row = self.store.row_uncommitted(self.store.root_uncommitted(self.task.id)["id"])
                entry = self._entry(row)
                entry["context"]["execution_unknown"] = True
                entry["phase"] = "unknown"
                entry["started_at"] = entry["captured_generation"] = None
                self.store.save_journal_uncommitted(row)
            return
        # Sticky local ownership precedes any fallible journal/COMMIT. A caught
        # save failure or rollback must never permit clean terminal release.
        self.move_reservation.failed_cleanup()
        with self.store.writer(self.task.id) as (_, row):
            entry = self._entry(row)
            entry["context"]["execution_unknown"] = True
            entry["phase"] = "unknown"
            entry["started_at"] = entry["captured_generation"] = None
            self.store.save_journal_uncommitted(row)

    @contextmanager
    def preparation_effects(self):
        """Errors after native effects retain this SAME task, agent and SID.

        Successful completion proves only this interval. It cannot clear an
        earlier failed preparation, even if a later host/callback is clean.
        """
        self.preparation_effects_entered = True
        # A retry can be safely deferred only until preparation resumes. Commit
        # that existing prepared state BEFORE effects so restart cannot replay
        # an unproved partial preparation after an interrupted evidence save.
        # Never rewrite an already-unknown/possible-launch/ACTION state.
        with self.store.writer(self.task.id) as (_, row):
            entry = self._entry(row)
            if entry["phase"] in {"retry_deferred", "recovery_deferred"}:
                entry["phase"] = "prepared"
                self.store.save_journal_uncommitted(row)
        from runtime.orchestrator.workspace_adapters import _repo_effect_interval
        try:
            with _repo_effect_interval(self):
                yield
        except BaseException as exc:
            try:
                self.failed_cleanup()
            except BaseException:
                exc.add_note("task preparation evidence persistence unavailable; original error retained")
            try:
                self.record_preparation_cause("native_preparation", exc)
            except BaseException:
                exc.add_note("task preparation cause unavailable; original error retained")
            raise

    @contextmanager
    def _manager_view(self) -> Iterator[tuple[Any, str] | None]:
        """Hold the canonical roster before the root, move and DB writer gates."""
        if (self.admitted or self.owner not in ('ordinary', 'v2') or self.task.task_type != 'task'
                or self.task.block_kind != 'delegated'):
            yield None
            return
        from runtime.workflows.recovery import classify_task
        if self.orch._db._lock._is_owned():
            self.return_reason = "roster"
            raise DeferredRootPause("initiator manager view requires outer ownership")
        if classify_task(self.orch._db, self.task.id, org_slug=self.orch._slug).kind != 'seq_source_wait_set':
            yield None
            return
        from contextlib import ExitStack
        from runtime.orchestrator.canonical_roster import canonical_roster
        from runtime.orchestrator.prompt_loader import load_agent_with_revision
        with ExitStack() as stack:
            try:
                stack.enter_context(canonical_roster(self.orch._paths.root))
                manager = load_agent_with_revision(self.orch._paths, self.agent)
            except (OSError, ValueError, TypeError, KeyError) as exc:
                self.return_reason = "roster"
                raise DeferredRootPause("initiator manager unavailable") from exc
            if manager is None:
                self.return_reason = "roster"
                raise DeferredRootPause("initiator manager missing")
            yield manager

    def return_current(self) -> bool:
        """Order this one action after its DB proof, independent of pending counts."""
        if self.return_custody is None or self.return_custody.current(self.orch._queue):
            return True
        self.return_reason = 'producer'
        return False

    def _business_uncommitted(self, entry: dict, manager: Any = None) -> float | None:
        from runtime.orchestrator.task_terminal_readers import _owns_passive_chain
        db = self.orch._db
        recovery_deadline = None
        audit_ids: list[int] = []
        current = db.get_task(self.task.id)
        if (current is None or fingerprint(current) != entry["fingerprint"]
                or _owns_passive_chain(self.orch, current, manager=manager)
                or (self.owner != "recovery" and not eligible(self.orch, current, manager=manager, invocation=self))):
            raise DeferredRootPause("preparation owner changed")
        if self.owner == "recovery":
            import time
            if "authority_v2_generation" in entry["owner_identity"]:
                _authenticate_deferred_v2(self.store, entry)
            proof = entry["context"]["recovery_return"]
            if proof != self.recovery_proof or "selection_version" not in proof:
                raise PauseControlError("pause_control_unavailable")
            arguments = dict(task_id=self.task.id, agent=self.agent,
                             origin_session_id=proof["origin_session_id"], recovery_session_id=self.session_id)
            claimed_at = datetime.now(timezone.utc)
            recovery_deadline = time.monotonic() + 120.0
            expires_at = (claimed_at + timedelta(seconds=120)).isoformat()
            if not db._claim_task_completion_recovery_uncommitted(
                    **arguments, provider_session_id=proof["provider_session_id"],
                    claimed_at=claimed_at.isoformat(), expires_at=expires_at):
                raise DeferredRootPause("completion recovery no longer eligible")
            if not db._publish_task_completion_recovery_binding_uncommitted(**arguments):
                raise DeferredRootPause("completion recovery owner lost")
            # The claim ledger, binding and launch journal commit together.
            # Held/preclaim waiting has no live deadline; an old unclaimed
            # preparation's timestamp is not evidence of a spent episode.
            proof["deadline_at"] = expires_at
        elif self.owner == "v2":
            generation = self.metadata["authority_v2_generation"]
            notification = db.get_authority_policy_v2_recovery_notification(generation)
            if (notification is None or notification.root_task_id != self.task.id
                    or notification.manager_agent != self.agent):
                raise DeferredRootPause("v2 generation unavailable")
            arguments = dict(root_task_id=self.task.id, manager_agent=notification.manager_agent,
                             manager_session_id=notification.manager_session_id, result_id=notification.result_id,
                             generation_id=generation, next_session_id=self.session_id)
            claim = db._try_claim_v2_continuation_generation_uncommitted(
                **arguments, now_dt=datetime.now(timezone.utc))
            if claim.status != "claimed":
                raise DeferredRootPause("v2 generation refused")
            settled = db._settle_v2_continuation_generation_uncommitted(**arguments, now_dt=datetime.now(timezone.utc))
            if settled.status not in {"settled", "already_settled_exact"}:
                raise DeferredRootPause("v2 settlement refused")
        elif self.owner == "sequential":
            self.workflow_dispatcher._claim_launch_uncommitted(self)
        elif self.owner == "ordinary":
            if not self.return_current() or not db._try_claim_for_step_uncommitted(
                    self.task.id, self.task.status, self.task.block_kind, self.task.orchestration_step_count + 1,
                    expected=self.task, metadata=self.metadata, audit_ids=audit_ids):
                raise DeferredRootPause("ordinary claim refused")
        else:
            raise PauseControlError("pause_control_unavailable")
        db.execute("UPDATE tasks SET assigned_agent=?,current_session_id=? WHERE id=?",
                   (self.agent, self.session_id, self.task.id))
        from runtime.workflows.recovery import classify_task
        if classify_task(db, self.task.id, org_slug=self.orch._slug).kind == 'seq_source_wait_set':
            continuation = getattr(self.orch, '_workflow_continuation', None)
            if continuation is None:
                raise DeferredRootPause('workflow_continuation_unavailable')
            continuation.admitted_uncommitted(self)
        # Only the ordinary claim writes its own receipt. Other launch owners
        # still need the native resume receipt here, before journal binding.
        if self.owner != "ordinary" and self.task.block_kind == BlockKind.BLOCKED_ON_JOB:
            ids = json.loads(self.task.blocked_on_job_ids or "[]")
            audit_ids.append(db.insert_audit_log_uncommitted(
                self.task.id, "orchestrator", "task_resumed_from_jobs",
                {"blocking_job_ids": ids, "trigger": self.metadata.get("trigger", "unknown"),
                 "triggering_job_id": self.metadata.get("triggering_job_id"),
                 "job_outcomes": {jid: db.get_job_status(jid) or "unknown" for jid in ids}}))
        from runtime.orchestrator.workflow_continuation import fanout_join_ready
        if self.task.active_fanout is not None and fanout_join_ready(self.orch, self.task):
            from runtime.orchestrator.run_step import _prepare_fanout_join_payload
            payload = _prepare_fanout_join_payload(self.orch, self.task.id, self.task.active_fanout)
            if payload is not None:
                audit_ids.append(db.insert_audit_log_uncommitted(self.task.id, "orchestrator", "fanout_join", payload))
                db._conn.execute("UPDATE tasks SET active_fanout=NULL WHERE id=? AND active_fanout=?",
                                 (self.task.id, self.task.active_fanout))
        entry["context"]["audit_ids"] = audit_ids
        if self.admission_effects is not None:
            self.admission_effects()
        if self.owner == "sequential":
            self.workflow_dispatcher._session_bound_uncommitted(self)
        return recovery_deadline

    def commit(self, ctx: Any = None) -> bool:
        if self.owner == "sequential":
            return self.workflow_dispatcher._on_loop(self.workflow_dispatcher._commit_pause_launch(self, ctx))
        delivery = self.metadata.get('ordinary_return')
        if delivery is None or self.admitted:
            return self._commit_local(ctx)
        try:
            return self._commit_local(ctx)
        finally:
            delivery.observe('writer', 'claimed' if self.admitted else self.return_reason, committed=self.admitted)

    def _commit_local(self, ctx: Any = None) -> bool:
        """One writer commits with the terminal lock last and still owned."""
        self.commit_entered = True
        if self.owner in {"ordinary", "v2"} and not self.admitted:
            # Move the hook's initial config read before the claim. Its fresh
            # per-target checks still run immediately before each action.
            from runtime.orchestrator.org_config import load_org_config
            self.reclaim_enabled = load_org_config(self.orch._paths).workspace_cleanup_reclamation_actions_enabled
        from contextlib import nullcontext
        sessions = self.orch._sessions
        lease = sessions.binding_lease(self.task.id, self.agent) if sessions else nullcontext()
        won = False
        recovery_deadline = self.recovery_deadline
        upgrade = {}
        def record_commit() -> None:
            if won:
                self.store._promises.update(upgrade)
                self.admitted = self.attempt_committed = self.unsettled = True
                self.move_reservation.possible_launch = True
                self.move_reservation.quiescent = False
                if self.owner == "recovery":
                    # Publish only the original live deadline of this actual
                    # claim after COMMIT. Rollback publishes no budget, and
                    # wall-clock movement cannot extend the live interval.
                    self.recovery_deadline = recovery_deadline
                    self.recovery_proof = deepcopy(entry["context"]["recovery_return"])
                if ctx is not None:
                    ctx._task_pause_launch_committed = True
        cancelled_binding = None
        with lease, self._manager_view() as manager:
            with self.store.writer(self.task.id,
                    commit_guard=ctx._lock if ctx is not None else None, committed=record_commit, admission=True, invocation=self) as (_, row):
                if row is None:
                    raise PauseControlError("pause_control_unavailable")
                try:
                    self.store.held_uncommitted(self.task.id)
                except PauseControlError as exc:
                    if exc.detail["code"] == "root_paused":
                        raise DeferredRootPause("root_paused") from exc
                    raise
                if self.move_reservation is None:
                    from runtime.orchestrator.team_move import DeferredTeamMove
                    raise DeferredTeamMove("team_move_preparation_missing")
                self.orch._team_moves.revalidate_uncommitted(self.move_reservation)
                entry = self._entry(row)
                if ctx is not None and ctx._terminal_reason is not None:
                    return False
                if self.owner in {"ordinary", "v2"}:
                    upgrade[(self.identity, self.session_id)] = (self.codex_original, self.reclaim_enabled, False)
                    self._price_admission(row, upgrade=upgrade)
                if not self.admitted:
                    recovery_deadline = self._business_uncommitted(entry, manager)
                else:
                    current = self.orch._db.get_task(self.task.id)
                    if (current is None or current.cancelled_at is not None
                            or current.current_session_id != self.session_id or current.assigned_agent != self.agent
                            or current.status != TaskStatus.IN_PROGRESS or current.block_kind is not None
                            or current.orchestration_step_count != entry["fingerprint"]["count"] + (self.owner != "recovery")):
                        raise PauseControlError("pause_control_unavailable")
                    if self.owner == "recovery":
                        import time
                        if (self.recovery_deadline is None or time.monotonic() >= self.recovery_deadline
                                or not self.orch._db.task_completion_recovery_launch_allowed(
                                    task_id=self.task.id, agent=self.agent, recovery_session_id=self.session_id)):
                            raise DeferredRootPause("completion recovery ownership/budget lost")
                    if self.owner == "v2":
                        _authenticate_v2_retry(self.store, entry)
                    if self.orch._db.get_callback_result_id(self.task.id, self.agent, self.session_id) is not None:
                        raise DeferredRootPause("callback already landed")
                entry["phase"] = "possible_launch"
                entry["captured_generation"] = None
                self.store.save_journal_uncommitted(row)
                if self.owner == "sequential":
                    from runtime.workflows.sequential_run_validation import validate_selected_run_uncommitted
                    with self.store.db.coherent_read_view() as conn:
                        run, _, _ = self.workflow_dispatcher._entry(conn, self.task.id)
                        validate_selected_run_uncommitted(conn, org_slug=self.store.org_slug,
                                                          run_id=run["id"], scope="session")
                won = True
            if self.publish_binding is not None:
                cancelled_binding = self.publish_binding()
        if cancelled_binding is not None:
            cancelled_binding()
        if getattr(self, "after_binding", None) is not None:
            self.after_binding()
        return True

    def price_launch(self, *, reclaim=False):
        """Reserve action output before effects or the captured split before spawn."""
        key = (self.identity, self.session_id)
        with self.store.writer(self.task.id, admission=True) as (_, row):
            entry = self._entry(row)
            if (not self.attempt_committed or self.store._live.get(self.identity) is not self
                    or entry["session_id"] != self.session_id or key not in self.store._promises
                    or (not reclaim and "cleanup" not in entry["context"])):
                raise PauseControlError("pause_control_unavailable")
            upgrade = {key: (self.codex_original, reclaim, not reclaim)}
            self.store.price_uncommitted(row, upgrade=upgrade)
            # No durable mutation here. A lost read receipt may retain a
            # conservative promise but never authorizes the following effect.
            self.store._promises.update(upgrade)

    def finalize(self) -> Any:
        if self.final_prompt is not None:
            self.last_spec = self.final_prompt()
        return self.last_spec

    def _task_pause_commit(self, ctx: Any) -> Any:
        if self.validate_before_commit is not None:
            self.validate_before_commit()
        if not self.commit(ctx):
            return None
        return self.finalize()

    def __call__(self) -> None:
        """Recognized by the private host integration; no public host API."""

    def recovery_prelaunch(self) -> None:
        """Before commitment, validate the original return's unchanged owner."""
        with self.store.db._lock:
            root = self.store.root_uncommitted(self.task.id)
            row = self.store.row_uncommitted(root["id"])
            proof = self._entry(row)["context"]["recovery_return"]
            current = self.orch._db.get_task(self.task.id)
            if (current is None or current.cancelled_at is not None
                    or current.status != TaskStatus.IN_PROGRESS or current.assigned_agent != self.agent
                    or current.current_session_id != proof["origin_session_id"]):
                raise DeferredRootPause("completion recovery owner changed")

    def recover_return(self, result: Any) -> tuple[bool, Any, Any]:
        """Keep an actual successful missing-callback return until admission.

        This records no result/consumption and spends no recovery opportunity.
        Only the original server-observed return reaches this producer.
        """
        from runtime.orchestrator.team_move import DeferredTeamMove
        if not (self.admitted and self.owner == "recovery"):
            self._begin_launch_attempt()
        def publish():
            swap()
            self.store._promises.pop((self.identity, self.session_id), None)
            self.task, self.owner, self.session_id = current, "recovery", proof["recovery_session_id"]
            self.admitted = self.attempt_committed = self.unsettled = False
            self.recovery_proof = deepcopy(proof)

        with self.store.writer(self.task.id, admission=True, committed=publish, invocation=self) as (_, row):
            entry = self._entry(row)
            proof = entry["context"].get("recovery_return")
            current = self.orch._db.get_task(self.task.id)
            if (current is None or current.cancelled_at is not None
                    or current.status != TaskStatus.IN_PROGRESS or current.assigned_agent != self.agent
                    or current.current_session_id != result.session_id
                    or self.store._live.get(self.identity) is not self):
                raise DeferredRootPause("completion recovery owner changed")
            if self.admitted and self.owner == "recovery":
                # Duplicate delivery must not convert a spent/live recovery
                # back into an unclaimed preparation or erase its attempt.
                raise PauseControlError("pause_control_unavailable")
            unknown_owner = None
            if proof is None:
                if (self.store._promises.get((self.identity, self.session_id)) != (True, False, True)
                        or entry["session_id"] != result.session_id or self.session_id != result.session_id
                        or self.owner not in {"ordinary", "v2"} or not self.admitted
                        or current.orchestration_step_count != entry["fingerprint"]["count"] + 1):
                    raise PauseControlError("pause_control_unavailable")
                if (self.unsettled or entry["phase"] == "unknown" or entry["context"].get("execution_unknown")
                        or (self.move_reservation is not None and self.move_reservation.cleanup_failed)):
                    # This actual return ends the original producer, not its
                    # uncertain execution tree. Keep its original SID, owner,
                    # generation and context in a separate bounded entry. A
                    # recovery receipt can close only the recovery attempt.
                    original = deepcopy(entry)
                    original["id"] = unknown_owner = uuid.uuid4().hex
                    original["phase"] = "unknown"
                    original["started_at"] = original["captured_generation"] = None
                    original["context"].update(execution_unknown=True, producer_settled=True)
                    row["journal"]["entries"].append(original)
                    entry["context"].pop("execution_unknown", None)
                    entry["context"].pop("producer_settled", None)
                proof = dict(origin_session_id=result.session_id, provider_session_id=result.agent_session_id,
                             duration_seconds=result.duration_seconds, recovery_session_id=self.orch._build_session_id(),
                             deadline_at=None, selection_version=2, origin_executor="codex",
                             requested_model_provider=result._codex_origin.requested_model_provider)
                entry["context"]["recovery_return"] = proof
            elif (proof != self.deferred_entry["context"]["recovery_return"]
                    or entry["fingerprint"] != fingerprint(current)):
                raise PauseControlError("pause_control_unavailable")
            swap = self.orch._team_moves.recovery_uncommitted(self, proof["recovery_session_id"], unknown_owner)
            entry["phase"], entry["owner"] = "recovery_deferred", "recovery"
            entry["retry"] = {}
            entry["fingerprint"] = fingerprint(current)
            entry["session_id"] = proof["recovery_session_id"]
            entry["started_at"] = entry["captured_generation"] = None
            self.store.save_journal_uncommitted(row)
        try:
            with self.store.writer(self.task.id) as (_, row):
                if self.store.db.get_callback_result_id(self.task.id, self.agent, result.session_id) is not None:
                    self._entry(row)["phase"] = "result_processing"
                    self.store.save_journal_uncommitted(row)
                    return False, result, None
                self.store.held_uncommitted(self.task.id)
        except PauseControlError as exc:
            if exc.detail["code"] == "root_paused":
                raise DeferredRootPause("root_paused") from exc
            raise
        check_recovery_selection(self.orch, current, self.agent, result)
        prompt = ("Your previous turn ended without a HappyRanch completion callback. "
                  "Submit the required callback now using the current task/session "
                  f"binding task={self.task.id} session={self.session_id} and the "
                  "work already performed. If waiting on a job, report blocked with "
                  "its actual job ID. Do not claim unverified success. Do not continue "
                  "implementation or start new work.")
        try:
            recovery_result, recovery_report = self.orch._run_agent(
                self.task.id, self.agent, prompt, runtime_session_id=self.session_id,
                resume_session_id=proof["provider_session_id"], origin_runtime_session_id=proof["origin_session_id"],
                timeout_seconds_override=120, recovery=True, recovery_origin=result._codex_origin)
            return self.admitted, recovery_result, recovery_report
        except (DeferredRootPause, DeferredTeamMove, PauseControlError, RecoveryRefused):
            raise
        except Exception as exc:
            result.success = False
            result.error = f"completion recovery launch failed: {exc}"
            return self.admitted, result, None

    def _begin_launch_attempt(self) -> None:
        # A returned producer's positive PID belongs to its previous attempt.
        # Reset only local refusal attribution before fallible preparation;
        # durable launch/unknown evidence and live-attempt protection survive.
        self.launch_observed = False
        self.refusal_attempt_id = uuid.uuid4().hex

    def retry_attempt(self, *, boundary: str, ordinal: int, budget: int,
                      backoff: float = 0.0, schedule: tuple[float, ...] | None = None,
                      enqueued_at: str | None = None) -> dict:
        """Retain the original retry budget; every actual retry arbitrates again."""
        if self.owner == "sequential" and ordinal:
            raise PauseControlError("pause_control_unavailable")
        self._begin_launch_attempt()
        if boundary == "host" and ordinal and self.unsettled:
            raise PauseControlError("pause_control_unavailable")
        unknown_owner = None
        def committed() -> None:
            if unknown_owner is not None:
                self.orch._team_moves.retry_uncommitted(self, unknown_owner)
        with self.store.writer(self.task.id, admission=True, committed=committed, invocation=self) as (_, row):
            entry = self._entry(row)
            prior = entry["retry"]
            if prior and prior["boundary"] != boundary:
                raise PauseControlError("pause_control_unavailable")
            reservation = self.move_reservation
            if reservation is not None and reservation.cleanup_failed:
                raise PauseControlError("pause_control_unavailable")
            if ordinal and reservation is not None and reservation.possible_launch and not reservation.quiescent:
                if (self.unsettled or reservation.cleanup_failed or not entry["context"].get("execution_unknown")
                        or self.orch._team_moves._reservations.get(self.identity) is not reservation):
                    raise PauseControlError("pause_control_unavailable")
                # Only the actual returned direct/passthrough attempt reaches
                # this handoff. Its original SID/retry/fingerprint stay durable;
                # a later attempt's receipt cannot erase its unknown tree.
                original = deepcopy(entry)
                original["id"] = unknown_owner = uuid.uuid4().hex
                original["phase"] = "unknown"
                original["started_at"] = original["captured_generation"] = None
                # The copied admitted fields retain attribution. The new id
                # also names the retained reservation after journal COMMIT;
                # no extra context key is part of the strict Pause format.
                original["context"].update(execution_unknown=True, producer_settled=True)
                row["journal"]["entries"].append(original)
                entry["context"].pop("execution_unknown", None)
            entry["retry"] = {"ordinal": ordinal, "budget": budget, "boundary": boundary,
                              "enqueued_at": prior.get("enqueued_at", enqueued_at or now()),
                              "schedule": prior.get("schedule", list(schedule or ())),
                              "not_before": (datetime.now(timezone.utc) + timedelta(seconds=backoff)).isoformat()}
            if not ordinal and self.owner in {"ordinary", "v2"}:
                self._price_admission(row)
            if ordinal:
                entry["phase"] = "retry_deferred"
                entry["started_at"] = entry["captured_generation"] = None
            self.store.save_journal_uncommitted(row)
        self.attempt_committed = False
        return dict(entry["retry"])

    def host_terminal(self, outcome: Any) -> None:
        from runtime.workflows.coding_dispatch import terminal_observation
        # Capture the current receipt before fallible diagnostic encoding. Only
        # these scalar facts feed engine-2 proof predicates; nonempty survivors
        # remain explicitly nonempty without copying their diagnostic payload.
        # Clear both observations first, including on an unobserved terminal.
        self.native_terminal_capture = None
        self.native_terminal_observation = None
        if outcome is not None:
            request, receipt = outcome.request, outcome.receipt
            self.native_terminal_capture = dict(
                request=dict(org=request.org, invocation_kind=request.invocation_kind,
                    logical_id=request.logical_id, agent_id=request.agent_id, retry_attempt=request.retry_attempt),
                terminal_reason=outcome.terminal_reason.value, attempt=outcome.attempt,
                cleanup_error=None if outcome.cleanup_error is None else True,
                receipt=None if receipt is None else dict(backend=receipt.backend,
                    terminal_reason=receipt.terminal_reason, cleanup_status=receipt.cleanup_status.value,
                    quiescent=receipt.quiescent, survivors=[] if not receipt.survivors else [dict(count=len(receipt.survivors))]))
        try:
            self.native_terminal_observation = terminal_observation(outcome)
        except Exception as exc:
            logging.getLogger(__name__).error(
                "task %s session %s terminal observation encoding failed (%s); diagnostic unavailable",
                self.task.id, self.session_id, type(exc).__name__)
        if outcome is not None and outcome.cleanup_error is not None:
            # Failed native backend cleanup can precede first commitment. The
            # current backends' prepare methods only validate/reserve opaque
            # tokens; their pre-effect refusals alone are not cleanup failure.
            self.failed_cleanup()
        if self.move_reservation is not None and self.attempt_committed:
            self.move_reservation.terminal(outcome)
        if not self.attempt_committed:
            return
        receipt = None if outcome is None else outcome.receipt
        if (receipt is not None and receipt.backend != "passthrough" and receipt.quiescent is True
                and receipt.cleanup_status.value != "incomplete" and not receipt.survivors
                and outcome.cleanup_error is None):
            self.unsettled = False
            self.phase("result_processing", started_at=None, captured_generation=None)
        else:
            self.phase("unknown", started_at=None, captured_generation=None)

    def direct_terminal(self) -> None:
        """Actual communicate/wait closes this process, not its descendant tree."""
        self.unsettled = False
        with self.store.writer(self.task.id) as (_, row):
            entry = self._entry(row)
            entry["context"]["execution_unknown"] = True
            entry["phase"] = "result_processing"
            entry["started_at"] = entry["captured_generation"] = None
            self.store.save_journal_uncommitted(row)

    def started(self, pid: int) -> None:
        if pid > 0:
            # Local launch fact precedes fallible storage: an audit/phase save
            # failure after Popen must never be counted as a launch refusal.
            self.launch_observed = True
            from runtime.orchestrator.launch_refusals import record_started
            record_started(self)
            self.phase("running", started_at=now())

    def close(self, *, cleanup: Any = None) -> dict:
        # Read sticky uncertainty and commit its disposition under the SAME
        # native writer. A later read/removal gap cannot erase new uncertainty.
        def closed():
            self.store._promises.pop((self.identity, self.session_id), None)

        with self.store.writer(self.task.id, committed=closed, invocation=self) as (_, row):
            entry = self._entry(row)
            reservation = self.move_reservation
            move_unknown = reservation is not None and (reservation.cleanup_failed
                or (reservation.possible_launch and not reservation.quiescent))
            unknown = (entry["context"].get("execution_unknown", False) or entry["phase"] == "unknown" or move_unknown
                or reservation is not None and not all(reservation.repository_obligations.values()))
            if self.unsettled or unknown:
                if move_unknown:
                    entry["context"]["execution_unknown"] = True
                entry["phase"] = "unknown"
                entry["started_at"] = entry["captured_generation"] = None
                task = self.orch._db.get_task(self.task.id)
                if (not self.unsettled and unknown and task is not None
                        and (task.status != TaskStatus.IN_PROGRESS or task.block_kind is not None
                             or task.current_session_id != self.session_id)):
                    entry["context"]["producer_settled"] = True
                removed = False
                from runtime.daemon.preparation_recovery import refused_task_idle
                if refused_task_idle(self, entry, cleanup):
                    if getattr(self, '_held_preparation_deferred', False):
                        entry['context'].pop('execution_unknown', None)
                    row['journal']['entries'] = [e for e in row['journal']['entries'] if e['id'] != self.identity]
                    removed = True
            else:
                row["journal"]["entries"] = [e for e in row["journal"]["entries"] if e["id"] != self.identity]
                removed = True
            final = deepcopy(entry)
            self.store.save_journal_uncommitted(row)
        return dict(removed=removed, invocation=final)


def assert_origin_unheld(org: Any, task_id: str) -> None:
    store = getattr(org.db, "_task_pause_store", None)
    if store is not None:
        from fastapi import HTTPException
        try:
            with org.db._lock:
                store.held_uncommitted(task_id)
        except PauseControlError as exc:
            raise HTTPException(status_code=404 if exc.detail["code"] == "unknown_task" else 409,
                                detail=exc.detail) from exc


def _authenticate_deferred_v2(store: TaskPauseStore, entry: dict) -> None:
    if entry["owner"] == "recovery":
        proof = entry["context"]["recovery_return"]
        original = {**entry, "session_id": proof["origin_session_id"],
                    "fingerprint": {**entry["fingerprint"], "count": entry["fingerprint"]["count"] - 1}}
        _authenticate_v2_retry(store, original)
    else:
        _authenticate_v2_retry(store, entry)


def _unclaimed_recovery_current(store: TaskPauseStore, entry: dict) -> bool:
    """Read the existing claim exclusions without spending a recovery episode."""
    proof = entry["context"]["recovery_return"]
    return (proof["deadline_at"] is None
        and store.db._conn.execute(
            "SELECT 1 FROM task_completion_recoveries WHERE task_id=? AND agent=? "
            "AND (origin_session_id=? OR state='claimed') LIMIT 1",
            (entry["task_id"], entry["agent"], proof["origin_session_id"])).fetchone() is None)


def _deferred_invocation_uncommitted(orch: Any, task: TaskRecord, metadata: dict | None,
                                    row: dict | None) -> TaskInvocation | None:
    """Authenticate a decoded journal copy; publish no reservation or write."""
    store = orch._db._task_pause_store
    if row is not None:
        _observe_settled_producers(store, row)
    entries = [] if row is None else [e for e in row["journal"]["entries"]
                                      if e["task_id"] == task.id and e["owner"] != "job"
                                      and not e["context"].get("producer_settled")]
    if any(live.task.id == task.id for live in store._live.values()):
        raise DeferredRootPause("invocation already live")
    if not entries:
        store.held_uncommitted(task.id)
        return None
    if len(entries) != 1 or entries[0]["phase"] not in {"retry_deferred", "recovery_deferred"}:
        raise DeferredRootPause("invocation already owned")
    entry = entries[0]
    if entry["owner"] == "sequential":
        raise DeferredRootPause("sequential_native_recovery_unavailable")
    if entry["owner"] == "coding":
        # K3 control/recovery remains unavailable; never adopt as ordinary.
        raise DeferredRootPause("coding_native_recovery_unavailable")
    f = entry["fingerprint"]
    if (task.parent_task_id != f["parent"]
            or hashlib.sha256(task.brief.encode()).hexdigest() != f["brief_digest"]
            or task.status != TaskStatus.IN_PROGRESS or task.block_kind is not None):
        raise DeferredRootPause("deferred continuation changed")
    consumer_sid = (entry["context"]["recovery_return"]["origin_session_id"]
                    if entry["phase"] == "recovery_deferred" else entry["session_id"])
    result_id = store.db.get_callback_result_id(task.id, entry["agent"], consumer_sid)
    consumer_only = type(result_id) is int
    if not consumer_only:
        if entry["context"].get("execution_unknown"):
            raise DeferredRootPause("preparation cleanup unknown")
        store.held_uncommitted(task.id)
    if "authority_v2_generation" in entry["owner_identity"]:
        if (not isinstance(metadata, dict) or metadata.get("authority_v2_generation")
                != entry["owner_identity"].get("authority_v2_generation")):
            raise DeferredRootPause("v2 retry requires original tagged delivery")
        _authenticate_deferred_v2(store, entry)
    elif isinstance(metadata, dict) and "authority_v2_generation" in metadata:
        raise DeferredRootPause("tagged delivery cannot adopt another owner")
    if task.cancelled_at is not None or task.status in {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED, TaskStatus.SUPERSEDED}:
        raise DeferredRootPause("deferred owner no longer eligible")
    if entry["phase"] == "retry_deferred":
        if (task.current_session_id != entry["session_id"] or task.assigned_agent != entry["agent"]
                or not entry["retry"]
                or task.orchestration_step_count != f["count"] + 1):
            raise PauseControlError("pause_control_unavailable")
        if not consumer_only and datetime.fromisoformat(entry["retry"]["not_before"]) > datetime.now(timezone.utc):
            raise DeferredRootPause("retry backoff pending")
        original = task.model_copy(update={"status": TaskStatus(f["status"]),
            "block_kind": BlockKind(f["block_kind"]) if f["block_kind"] else None,
            "orchestration_step_count": f["count"], "current_session_id": f["session_id"],
            "assigned_agent": f["agent"], "active_fanout": f["fanout"], "blocked_on_job_ids": f["jobs"]})
        admitted = True
    else:
        proof = entry["context"]["recovery_return"]
        if task.current_session_id != proof["origin_session_id"] or task.assigned_agent != entry["agent"]:
            raise PauseControlError("pause_control_unavailable")
        if fingerprint(task) != f or (not consumer_only and not _unclaimed_recovery_current(store, entry)):
            raise DeferredRootPause("recovery continuation changed")
        original, admitted = task, False
    metadata = dict(entry["owner_identity"])
    invocation = TaskInvocation(orch, original, entry["agent"], entry["session_id"],
                                owner=entry["owner"], metadata=metadata, identity=entry["id"], admitted=admitted)
    invocation.deferred_recovery = entry["phase"] == "recovery_deferred"
    invocation.consumer_only = consumer_only
    invocation.consumer_session_id = consumer_sid
    invocation.deferred_adoption_pending = True
    invocation.deferred_entry = deepcopy(entry)
    return invocation


def _same_deferred_owner(left: TaskInvocation, right: TaskInvocation) -> bool:
    return ((left.identity, left.agent, left.session_id, left.owner, left.metadata,
             left.task.team, left.task.task_type, fingerprint(left.task), left.deferred_entry) ==
            (right.identity, right.agent, right.session_id, right.owner, right.metadata,
             right.task.team, right.task.task_type, fingerprint(right.task), right.deferred_entry))


def deferred_invocation(orch: Any, task: TaskRecord, metadata: dict | None = None,
                        *, adopt: bool = True) -> TaskInvocation | None:
    """Identify the durable owner before any fallible adoption write."""
    store = orch._db._task_pause_store
    with store.db._lock:
        current = store.db.get_task(task.id)
        if current is None:
            raise DeferredRootPause("deferred owner disappeared")
        row = store.row_uncommitted(store.root_uncommitted(task.id)["id"])
        invocation = _deferred_invocation_uncommitted(orch, current, metadata, row)
    if invocation is not None and adopt:
        adopt_deferred_invocation(invocation)
    return invocation


def adopt_deferred_invocation(invocation: TaskInvocation) -> None:
    """Revalidate under the native writer; the caller already owns attribution."""
    store = invocation.store
    try:
        with store.writer(invocation.task.id, admission=True) as (_, row):
            task = store.db.get_task(invocation.task.id)
            if task is None:
                raise DeferredRootPause("deferred owner disappeared")
            current = _deferred_invocation_uncommitted(invocation.orch, task, invocation.metadata, row)
            if current is None or not _same_deferred_owner(invocation, current):
                raise DeferredRootPause("deferred owner changed")
            invocation.move_reservation = invocation.orch._team_moves.reserve_task_uncommitted(invocation)
            invocation.consumer_only = current.consumer_only
            entry = invocation._entry(row)
            entry["phase"] = "result_processing" if current.consumer_only else "prepared"
            store.save_journal_uncommitted(row)
    except BaseException:
        # Reservation alone has no effects. A rolled-back adoption must not
        # leave a pristine local owner_live latch blocking its next delivery;
        # release_task retains every possible-launch/failed-cleanup blocker.
        invocation.orch._team_moves.release_task(invocation)
        raise
    with store.db._lock:
        invocation.deferred_adoption_pending = False
        store.register_live(invocation)


@contextmanager
def origin_guard(org: Any, task_id: str | None):
    """Serialize a synchronous work-starting mutation with the origin hold.

    Call only after awaiting org.db_lock. No await or external operation may
    cross this gate. Existing mutation helpers keep their own DB ownership.
    """
    store = getattr(org.db, "_task_pause_store", None)
    if store is None or task_id is None:
        yield
        return
    with org.db._lock:
        root_id = store.root_uncommitted(task_id)["id"]
    with store.gate(root_id):
        assert_origin_unheld(org, task_id)
        yield


def release_live(invocation: TaskInvocation, *, failed: bool = False) -> None:
    if invocation.commit_unknown:
        # Neither proposed owner can release the other's durable preparation.
        raise PauseControlError("pause_control_unavailable")
    if getattr(invocation, 'sequential_failure_settled', False):
        return
    with invocation.store.db._lock:
        invocation.store.remove_live(invocation)
        from runtime.orchestrator.team_move import _task_tail
        tail = _task_tail.get()
        if tail is not None:
            tail.append((invocation, failed))
    if tail is None:
        settle_live(invocation, failed=failed)


def settle_live(invocation: TaskInvocation, *, failed: bool = False, cleanup: Any = None) -> None:
    """Close durable attribution only after reconcile and actual outer cleanup."""
    from runtime.workflows.sequential_launch_failures import settle_failure
    if settle_failure(invocation, cleanup=cleanup, failed=failed):
        return
    original_error = sys.exception()
    reservation = invocation.move_reservation
    native_entry = None
    close_disposition = None
    if failed and reservation is not None:
        reservation.failed_cleanup()
    try:
        if failed:
            with invocation.store.writer(invocation.task.id) as (_, row):
                entry = invocation._entry(row)
                entry["context"]["execution_unknown"] = True
                facts = dict(
                    reason="producer_tail_failed" if cleanup is None or cleanup.kind != "unknown" else cleanup.reason,
                    processes=[] if cleanup is None else list(cleanup.processes))
                # Append diagnostics within the existing 64KiB UTF8 suffix
                # allowance. Never overwrite earlier cleanup facts or use
                # these lines as process/quiescence proof. Unknown entries
                # cannot be adopted as deferred retry/recovery preparations.
                lines = entry["context"].setdefault("cleanup", {"suffix_lines": []})["suffix_lines"]
                available = 65536 - sum(len(line.encode()) for line in lines)
                diagnostic = "\nProducer tail cleanup unknown: " + json.dumps(facts, sort_keys=True) + "\n"
                truncated = len(diagnostic.encode()) > available
                if truncated:
                    marker = " [truncated]\n"
                    diagnostic = (diagnostic.encode()[:max(0, available - len(marker))].decode("utf8", errors="ignore")
                                  + marker) if available >= len(marker) else ""
                if diagnostic:
                    lines.append(diagnostic)
                invocation.store.save_journal_uncommitted(row)
            if truncated:
                logging.getLogger(__name__).warning(
                    "task %s session %s owner %s cleanup suffix capacity; new diagnostics truncated: %s",
                    invocation.task.id, invocation.session_id, invocation.identity, facts)
        with invocation.store.db._lock:
            row = invocation.store.row_uncommitted(invocation.store.root_uncommitted(invocation.task.id)["id"])
            native_entry = deepcopy(invocation._entry(row))
            phase = native_entry["phase"]
        # Genuine deferred retries/recovery keep their exact owner for the
        # existing redelivery owner. Failure must first become durable unknown.
        if (failed or (reservation is not None and reservation.cleanup_failed)
                or phase not in {"retry_deferred", "recovery_deferred"}):
            close_disposition = invocation.close(cleanup=cleanup)
            native_entry = close_disposition["invocation"]
    except BaseException as exc:
        failed = True
        if reservation is not None:
            reservation.failed_cleanup()
        if original_error is None:
            raise
        # Finalization must retain the original launch/reconcile/cleanup
        # exception. A refused save is a failed retained settlement, never a
        # successful release; expose it without replacing the original cause.
        original_error.add_note(f"Pause tail settlement failed for {invocation.identity}: {exc!r}")
        logging.getLogger(__name__).exception(
            "task %s session %s owner %s Pause tail settlement failed; original error preserved",
            invocation.task.id, invocation.session_id, invocation.identity)
    finally:
        tail_error = sys.exception() or original_error
        release_disposition = None
        try:
            # Observe the actual final release, under its native ownership.
            # Absence alone is insufficient: close must also have committed
            # the positive removal of this exact original native owner.
            with invocation.store.db._lock:
                owned = (reservation is not None and
                    invocation.orch._team_moves._reservations.get(reservation.owner_id) is reservation)
                invocation.orch._team_moves.release_task(invocation, failed=failed)
                if reservation is not None:
                    release_disposition = dict(owner_id=reservation.owner_id, task_id=reservation.task_id,
                        agent=reservation.identity.agent_id, session_id=reservation.session_id,
                        owner_live=reservation.owner_live, cleanup_failed=reservation.cleanup_failed,
                        possible_launch=reservation.possible_launch, quiescent=reservation.quiescent,
                        removed=owned and invocation.orch._team_moves._reservations.get(reservation.owner_id) is None)
                    work = _queue_work.get()
                    if (work is not None and work.invocation is invocation
                            and not failed and tail_error is None and cleanup and cleanup.kind == 'safe'
                            and close_disposition and close_disposition['removed'] and release_disposition['removed']
                            and not reservation.owner_live and reservation.quiescent and not reservation.cleanup_failed
                            and not invocation.unsettled and all(reservation.repository_obligations.values())
                            and native_entry['phase'] == 'result_processing'
                            and not native_entry['context'].get('execution_unknown')
                            and native_entry['context'].get('recovery_return') == invocation.recovery_proof
                            and native_entry['id'] == reservation.owner_id == invocation.identity
                            and native_entry['agent'] == reservation.identity.agent_id == invocation.agent
                            and native_entry['session_id'] == reservation.session_id == invocation.session_id
                            and native_entry['task_id'] == reservation.task_id == invocation.task.id
                            and native_entry['owner'] == invocation.owner
                            and (invocation.identity, invocation.session_id) not in invocation.store._promises):
                        # This receipt never outlives the overlapping queue users.
                        # Absence of a reservation cannot replace either removal.
                        work.released = (invocation.identity, id(reservation), invocation.task.id, invocation.agent,
                                         invocation.session_id, invocation.owner, native_entry['generation'])
        except BaseException as exc:
            failed = True
            if tail_error is None:
                raise
            tail_error.add_note(f"Move tail release failed for {invocation.identity}: {exc!r}")
            logging.getLogger(__name__).exception("move tail release failed; original error preserved")
        finally:
            active_error = sys.exception() or tail_error
            try:
                sequential = getattr(invocation.orch, "_workflow_sequential_dispatch", None)
                if sequential is not None:
                    try:
                        sequential.outer_settled(invocation, failed=failed, cleanup=cleanup, native_entry=native_entry,
                            close_disposition=close_disposition, release_disposition=release_disposition)
                        continuation = getattr(invocation.orch, '_workflow_continuation', None)
                        if continuation is not None:
                            continuation.settled(invocation.task.id)
                            if (invocation.refused_origin and not failed and active_error is None
                                    and close_disposition and close_disposition['removed']
                                    and release_disposition and release_disposition['removed']
                                    and release_disposition['owner_id'] == native_entry['id'] == invocation.identity
                                    and release_disposition['task_id'] == native_entry['task_id'] == invocation.task.id
                                    and release_disposition['session_id'] == invocation.session_id
                                    and native_entry['session_id'] == invocation.session_id
                                    and native_entry['owner'] == invocation.owner == 'recovery'
                                    and native_entry['context']['recovery_return'] == invocation.recovery_proof
                                    and native_entry['context']['recovery_return']['origin_session_id']
                                    == invocation.refused_origin):
                                from runtime.orchestrator.run_step import _enqueue_parent_if_waiting
                                _enqueue_parent_if_waiting(invocation.orch, invocation.task.id)
                    except BaseException as exc:
                        if active_error is None:
                            raise
                        active_error.add_note(f"Sequential tail observation failed for {invocation.identity}: {exc!r}")
                        logging.getLogger(__name__).exception("sequential tail observation failed; original error preserved")

            finally:
                if getattr(invocation, '_sequential_cancel_owners', ()):
                    from runtime.workflows.sequential_cancel_owners import observe_cancel_owners
                    observer_error = sys.exception()
                    try:
                        observe_cancel_owners(invocation, failed=failed or observer_error is not None,
                            cleanup=cleanup, native_entry=native_entry, close_disposition=close_disposition,
                            release_disposition=release_disposition)
                    except BaseException as exc:
                        if observer_error is None:
                            raise
                        observer_error.add_note(f"Mixed cancellation tail observation failed for {invocation.identity}: {exc!r}")
                        logging.getLogger(__name__).exception("mixed cancellation tail observation failed; original error preserved")


def _ordinary_unknown_entries(store: TaskPauseStore, task: TaskRecord, row: dict | None, *,
                              refusal_only: bool = False) -> list[dict]:
    """Select one session purpose. Neither selection proves native closure."""
    if row is None or row["held"] or not task.assigned_agent or not task.current_session_id:
        return []
    entries = [e for e in row["journal"]["entries"]
               if e["task_id"] == task.id and not e["context"].get("producer_settled")]
    def ordinary_identity(identity: dict) -> bool:
        # TaskInvocation.prepare preserves these two ordinary job-wake
        # provenance fields; they do not make the invocation job-owned.
        return not identity or (set(identity) == {"trigger", "triggering_job_id"} and (
            (identity["trigger"] == "block_submit" and identity["triggering_job_id"] is None)
            or (identity["trigger"] == "job_terminal" and isinstance(identity["triggering_job_id"], str)
                and bool(identity["triggering_job_id"]))))
    reserved = refusal_only and len(entries) == 1 and entries[0]["owner"] == "v2"
    if not entries or any(e["owner"] != ("v2" if reserved else "ordinary") or e["phase"] != "unknown"
            or e["agent"] != task.assigned_agent or e["session_id"] != task.current_session_id
            or e["fingerprint"]["count"] + 1 != task.orchestration_step_count
            or e["fingerprint"]["parent"] != task.parent_task_id
            or e["fingerprint"]["brief_digest"] != hashlib.sha256(task.brief.encode()).hexdigest()
            or (not reserved and not ordinary_identity(e["owner_identity"]))
            or (e["retry"] and not refusal_only) or e["id"] in store._live
            for e in entries):
        return []
    db = store.db
    from runtime.workflows.recovery import classify_task
    from runtime.orchestrator.active_authority_policy import (
        ActiveAuthorityPolicyError, load_session_policy_binding, load_session_policy_snapshot,
    )
    from runtime.orchestrator.authority_policy_store import AuthorityPolicyStore
    from runtime.infrastructure.task_pause_controls import normal_session_entry
    if classify_task(db, task.id, org_slug=store.org_slug).kind != "legacy":
        return []
    if db._conn.execute("SELECT 1 FROM task_completion_recoveries WHERE task_id=? "
            "AND (origin_session_id=? OR recovery_session_id=?) LIMIT 1",
            (task.id, task.current_session_id, task.current_session_id)).fetchone() is not None:
        return []
    try:
        binding = load_session_policy_binding(db=db, task_id=task.id,
            session_id=task.current_session_id, agent_name=task.assigned_agent)
        if binding is not None and binding.get("mode") == "v2":
            if not refusal_only:
                return []
        elif reserved:
            return []
        elif binding is not None:
            load_session_policy_snapshot(db=db, store=AuthorityPolicyStore(db), task_id=task.id,
                session_id=task.current_session_id, agent_name=task.assigned_agent)
        if refusal_only:
            refusal = db._escalation_refusal(task.id, task.assigned_agent,
                task.current_session_id, task.orchestration_step_count)
            if (len(entries) != 1 or not refusal or task.parent_task_id is not None or task.task_type != "task"
                    or db.get_callback_result_id(task.id, task.assigned_agent, task.current_session_id) is not None
                    or db.fetch_one_readonly("SELECT 1 FROM authority_policy_v2_attempts "
                        "WHERE root_task_id=? AND manager_session_id=? LIMIT 1",
                        (task.id, task.current_session_id))):
                return []
            # The host initializes the first launch's retry schedule before
            # admission. Only this first, already-started turn can qualify.
            retry = entries[0]["retry"]
            if retry and (retry["ordinal"] != 0 or retry["boundary"] != "host"
                    or not datetime.fromisoformat(retry["enqueued_at"]) <= datetime.fromisoformat(
                        retry["not_before"]) <= datetime.fromisoformat(refusal["timestamp"])):
                return []
    except (ActiveAuthorityPolicyError, ValueError, TypeError):
        return []  # Mixed/malformed authority never becomes ordinary permission.
    if not all(normal_session_entry(db._conn, e) for e in entries):
        return []
    return entries


@dataclass
class OrdinaryUnknownOwner:
    """Narrow sweep observation, revalidated before existing lifecycle writes."""
    store: TaskPauseStore
    task: TaskRecord
    entries: list[dict]
    refusal_generation: int | None = None

    def current(self, row: dict | None) -> bool:
        """Recheck the selected owner and any refusal-only fence under the writer."""
        restricted = self.refusal_generation is not None
        return (self.store.db.get_task(self.task.id) == self.task
                and (not restricted or row is not None and row["generation"] == self.refusal_generation)
                and _ordinary_unknown_entries(self.store, self.task, row, refusal_only=restricted) == self.entries)

    def _death_observation(self) -> tuple[int | None, bool]:
        """Read host evidence before taking root/DB writer ownership."""
        boot_time = None
        try:
            boot = [line.split() for line in Path("/proc/stat").read_text().splitlines()
                    if line.startswith("btime ")]
            if (len(boot) == 1 and len(boot[0]) == 2
                    and boot[0][1].isascii() and boot[0][1].isdigit()):
                boot_time = int(boot[0][1])
        except (OSError, ValueError):
            pass
        if self.task.executor_pid is not None:
            try:
                os.kill(self.task.executor_pid, 0)
            except ProcessLookupError:
                return boot_time, True
            except Exception:
                pass
        return boot_time, False

    def _death_proven(self, boot_time: int | None, pid_dead: bool) -> bool:
        # A boot second must be strictly later than the exact current session's
        # persisted server start. Creation/heartbeat/journal times are not starts.
        if pid_dead:
            return True
        if boot_time is None:
            return False
        try:
            starts = []
            with self.store.db._lock:
                rows = self.store.db._conn.execute(
                    "SELECT agent,payload,timestamp FROM audit_log WHERE task_id=? AND action='session_start'",
                    (self.task.id,)).fetchall()
            for row in rows:
                payload = json.loads(row["payload"])
                if payload.get("session_id") == self.task.current_session_id:
                    if row["agent"] != self.task.assigned_agent:
                        raise ValueError("session start agent mismatch")
                    starts.append(datetime.fromisoformat(row["timestamp"]))
            if (len(starts) == 1
                    and starts[0].utcoffset() == timedelta(0)
                    and 0 < starts[0].timestamp() < boot_time):
                return True
        except (OSError, ValueError, TypeError, AttributeError, OverflowError):
            pass  # Missing/malformed/non-UTC/equal-second evidence proves no reboot.
        return False

    def process_dead(self) -> bool:
        return self._death_proven(*self._death_observation())

    @contextmanager
    def writer(self, *, allow_result: bool = False, require_dead: bool = True) -> Iterator[bool]:
        """Arbitrate result/hold/session winners before flag or terminal commit.

        Existing task/audit writers retain their commits; no opaque tail runs
        here. Journal settlement is a separate post-terminal writer below.
        """
        db = self.store.db
        observation = self._death_observation() if require_dead else (None, False)
        with self.store.writer(self.task.id) as (_, row):
            yield (self.current(row)
                and (allow_result or db.get_callback_result_id(self.task.id, self.task.assigned_agent, self.task.current_session_id) is None)
                and (not require_dead or self._death_proven(*observation)))

    def settle(self, *, escalation_handoff: bool = False) -> None:
        """Record ended producer only AFTER disposition. Retain unknown bytes."""
        with self.store.writer(self.task.id) as (_, row):
            current = self.store.db.get_task(self.task.id)
            outcomes = ({TaskStatus.ESCALATED} if escalation_handoff else
                        {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED})
            if (current is None or current.status not in outcomes
                    or (escalation_handoff and current.orchestration_step_count != self.task.orchestration_step_count)
                    or current.assigned_agent != self.task.assigned_agent
                    or current.current_session_id != self.task.current_session_id
                    or _ordinary_unknown_entries(self.store, current, row) != self.entries):
                return
            for entry in row["journal"]["entries"]:
                if entry in self.entries:
                    entry["context"]["execution_unknown"] = True
                    entry["context"]["producer_settled"] = True
            self.store.save_journal_uncommitted(row)


def ordinary_unknown_owner(db: Any, task: TaskRecord, *, refusal_only: bool = False) -> OrdinaryUnknownOwner | None:
    """A refusal-only observation never grants ordinary death processing."""
    store = getattr(db, "_task_pause_store", None)
    if (store is None or task.status != TaskStatus.IN_PROGRESS or task.block_kind is not None
            or task.cancelled_at is not None):
        return None
    with db._lock:
        root = store.root_uncommitted(task.id)
        row = store.row_uncommitted(root["id"])
        entries = _ordinary_unknown_entries(store, task, row, refusal_only=refusal_only)
        if not entries:
            return None
        return OrdinaryUnknownOwner(store, task, deepcopy(entries), row["generation"] if refusal_only else None)


def close_unknown_refusal(orch: Any, owner: OrdinaryUnknownOwner | None, *,
                          native_proof: Callable[[], bool] | None = None) -> None:
    """Only the unanswered pre-result refusal, never ordinary v2 death handling."""
    if orch is None or owner is None or owner.refusal_generation is None or owner.store.db is not orch._db:
        return
    task, store, db = owner.task, owner.store, orch._db
    observation = owner._death_observation() if native_proof is None else None
    try:
        with store.writer(task.id) as (_, row):
            if not owner.current(row) or not (native_proof() if native_proof else owner._death_proven(*observation)):
                return
            if owner.entries[0]["owner"] == "v2":
                # Any unexpected settlement write must roll back with the
                # writer, even though the observation normally reads only.
                _authenticate_v2_retry(store, owner.entries[0])
            reason = db._settle_escalation_refusal_uncommitted(task.id, task.assigned_agent,
                task.current_session_id, task.orchestration_step_count, restart=True)
            if not reason:
                return
            _observe_refusal_handoff(store, row, db.get_task(task.id))
            store.save_journal_uncommitted(row)
    except DeferredRootPause:
        return
    from runtime.orchestrator.run_step import _surface_invalid_escalation
    _surface_invalid_escalation(orch, task, reason)


def _observe_refusal_handoff(store: TaskPauseStore, row: dict, task: TaskRecord) -> None:
    """A committed handoff ends this logical producer, never its execution tree."""
    if (task is None or task.status not in {TaskStatus.ESCALATED, TaskStatus.PENDING} or task.parent_task_id is not None
            or not task.current_session_id or not task.assigned_agent):
        return
    entries = [e for e in row["journal"]["entries"] if e["task_id"] == task.id
               and e["owner"] != "job" and not e["context"].get("producer_settled")]
    if len(entries) != 1:
        return
    entry, = entries
    sid, agent, step = task.current_session_id, task.assigned_agent, task.orchestration_step_count
    if (entry["phase"] != "unknown" or entry["id"] in store._live
            or entry["owner"] not in {"ordinary", "v2", "recovery"}
            or entry["session_id"] != sid or entry["agent"] != agent
            or entry["fingerprint"]["count"] + (entry["owner"] != "recovery") != step):
        return
    db = store.db
    refusal = db._escalation_refusal(task.id, agent, sid, step)
    if not refusal or db.get_callback_result_id(task.id, agent, sid) is not None:
        return
    latest = db.fetch_one_readonly(
        "SELECT agent,payload FROM audit_log WHERE task_id=? AND action='escalation' ORDER BY id DESC LIMIT 1",
        (task.id,))
    if latest and latest["agent"] == agent:
        payload = json.loads(latest["payload"])
        if (isinstance(payload, dict) and payload.get("reason_code") == "invalid_escalation"
                and type(payload.get("refusal_audit_id")) is int and payload["refusal_audit_id"] == refusal["id"]):
            entry["context"].update(execution_unknown=True, producer_settled=True)


def pause_deferred_owner(db: Any, task_id: str) -> bool:
    store = getattr(db, "_task_pause_store", None)
    if store is None:
        return False
    with db._lock:
        task = db.get_task(task_id)
        if task is not None and task.assigned_agent and task.current_session_id:
            if (db.get_callback_result_id(task_id, task.assigned_agent, task.current_session_id) is not None
                    or db.get_accepted_task_completion_recovery_result(task_id=task_id, agent=task.assigned_agent) is not None):
                return False
            recovery = db.get_claimed_task_completion_recovery(task_id=task_id, agent=task.assigned_agent)
            if recovery is not None and task.current_session_id in {
                    recovery["origin_session_id"], recovery["recovery_session_id"]}:
                # An admitted episode belongs to the existing recovery-ledger
                # settlement, including crash-before-launch. Unknown journal
                # evidence remains a drain blocker, not a deferral that can
                # hide the spent claim from startup forever.
                return False
        root = store.root_uncommitted(task_id)
        row = store.row_uncommitted(root["id"])
        return bool(row and any(e["task_id"] == task_id and e["owner"] != "job"
            and not e["context"].get("producer_settled") and e["phase"] in {"prepared", "retry_deferred", "recovery_deferred", "action_started", "possible_launch", "unknown"}
            for e in row["journal"]["entries"]))


def restore_pause_preparations(orch: Any) -> None:
    """Cold boot retains unclosed task preparation and launch uncertainty.

    Prepared is not affirmative no-effect evidence. Possible launch/ACTION
    and missing closure remain unknown. A deferred
    retry/recovery retains its original identity and budget, without replaying
    a consumed result or treating missing PID as a no-launch proof.
    Canonical byte-identical journals keep their existing writer transaction
    but perform no UPDATE, including the later sweep's repeated restore.
    """
    store = getattr(orch._db, "_task_pause_store", None)
    if store is None:
        return
    with store.db._lock:
        root_ids = [r[0] for r in store.db._conn.execute("SELECT root_task_id FROM task_pause_controls")]
    for root_id in root_ids:
        with store.writer(root_id) as (_, row):
            retained = []
            for entry in row["journal"]["entries"]:
                task = orch._db.get_task(entry["task_id"])
                if entry["owner"] != "job" and (entry["phase"] == "prepared"
                        or entry["context"].get("execution_unknown")):
                    # The process died with native preparation unclosed, or
                    # with already-recorded uncertainty. Neither a terminal
                    # row, recovery metadata nor retry budget proves cleanup.
                    entry["phase"] = "unknown"
                    entry["context"]["execution_unknown"] = True
                    entry["started_at"] = entry["captured_generation"] = None
                elif (task is not None and (task.cancelled_at is not None or task.status.value in {"completed", "failed", "cancelled", "superseded"})
                        and entry["phase"] in {"retry_deferred", "recovery_deferred"}
                        and not entry["context"].get("execution_unknown")):
                    continue
                elif entry["phase"] in {"possible_launch", "running", "action_started", "result_processing"}:
                    entry["phase"] = "unknown"
                    entry["started_at"] = entry["captured_generation"] = None
                retained.append(entry)
            row["journal"]["entries"] = retained
            if retained:
                _observe_refusal_handoff(store, row, store.db.get_task(root_id))
            store.save_journal_uncommitted(row)


async def discover_root_pause_work(org: Any, queue: Any, root_id: str, generation: int) -> bool:
    with org._runner_lifetime() as admitted:
        if not admitted:
            return False
        from runtime.infrastructure.async_work import joined_thread
        loop = asyncio.get_running_loop()
        if queue is not None and hasattr(queue, "bind_loop"):
            queue.bind_loop(loop)
        from runtime.daemon.queue import _Publication
        owner = _Publication()
        with owner.track(org):
            try:
                return await joined_thread(owner.run, _discover_root_pause_work, org, queue, root_id, generation, loop)
            finally:
                await owner.join_puts()


def _discover_root_pause_work(org: Any, queue: Any, root_id: str, generation: int,
                             loop: asyncio.AbstractEventLoop) -> bool:
    """Rediscover one root; acknowledge release only after a complete inspection."""
    with ExitStack() as observations:
        return _rediscover_root(org, queue, root_id, generation, loop, observations)


class _DeliveryLost(Exception):
    """Roll back only this acknowledgement if a take won during the write."""


def _rediscover_root(org: Any, queue: Any, root_id: str, generation: int,
                     loop: asyncio.AbstractEventLoop, observations: ExitStack) -> bool:
    store = getattr(org.db, "_task_pause_store", None)
    if store is None or queue is None:
        return False
    from runtime.workflows.recovery import classify_task
    from runtime.orchestrator.authority import (
        ENQUEUE_DISPATCH_ORDINARY, ENQUEUE_DISPATCH_PUBLISHED, enqueue_task_generation_aware,
    )
    from runtime.daemon.routes.jobs import _run_job_core
    with org.db.coherent_read_view() as conn:
        root = store.root_uncommitted(root_id)
        row = store.row_uncommitted(root_id)
        held = row["held"] and root["status"] not in {"completed", "failed", "cancelled", "superseded"}
        task_rows = conn.execute("WITH RECURSIVE tree(id) AS (SELECT ? UNION ALL "
            "SELECT t.id FROM tasks t JOIN tree ON t.parent_task_id=tree.id) "
            "SELECT id FROM tree LIMIT 10001", (root_id,)).fetchall()
        complete = len(task_rows) <= 10000
        entries = list(row["journal"]["entries"])
    # A pending job rejected without ever committing launch is closed by
    # that actual row. A terminal record for possible/unknown launch is
    # not a quiescence receipt and is deliberately retained.
    with store.writer(root_id) as (_, current):
        _observe_settled_producers(store, current)
        retained = []
        for entry in current["journal"]["entries"]:
            job = org.db.get_job(entry["owner_identity"]["job_id"]) if entry["owner"] == "job" else None
            task = org.db.get_task(entry["task_id"])
            closed_pending = (entry["phase"] == "pending_job" and job is not None
                              and job.status.value in {"completed", "failed", "rejected"})
            closed_deferred = (entry["owner"] != "job" and entry["phase"] in {"retry_deferred", "recovery_deferred"}
                               and task is not None and (task.cancelled_at is not None or task.status.value in {"completed", "failed", "cancelled", "superseded"})
                               and not entry["context"].get("execution_unknown"))
            if not closed_pending and not closed_deferred:
                retained.append(entry)
        current["journal"]["entries"] = retained
        store.save_journal_uncommitted(current)
        entries = list(retained)
    if not complete:
        return False
    # Exact landed callbacks settle through the existing consumer even
    # while held. Delivery itself grants no provider-launch permission.
    deferred_callbacks = {e["task_id"]: e for e in entries if e["owner"] != "job"
        and not e["context"].get("producer_settled")
        and e["phase"] in {"retry_deferred", "recovery_deferred"}}
    if held:
        for entry in deferred_callbacks.values():
            task = org.db.get_task(entry["task_id"])
            if task is None or task.cancelled_at is not None or task.status.value in {"completed", "failed", "cancelled", "superseded"}:
                continue
            sid = (entry["context"]["recovery_return"]["origin_session_id"]
                   if entry["phase"] == "recovery_deferred" else entry["session_id"])
            result_id = org.db.get_callback_result_id(entry["task_id"], entry["agent"], sid)
            if type(result_id) is int:
                if "authority_v2_generation" in entry["owner_identity"]:
                    try:
                        with org.db.coherent_read_view():
                            _authenticate_deferred_v2(store, entry)
                    except DeferredRootPause:
                        continue
                queue.enqueue_if_absent(org.slug, entry["task_id"], metadata=dict(entry["owner_identity"]))
    else:
        release_failed = False
        paid = {}

        def remember(task_id, delivery, observed, scope):
            # Transfer the exact pre-selection observation without a gap.
            # The stack owns no locks, and unwinds after the root writer.
            observations.enter_context(scope.pop_all())
            paid[task_id] = delivery, observed

        deferred = {e["task_id"]: e for e in entries if e["owner"] != "job"
                    and not e["context"].get("producer_settled")
                    and e["phase"] in {"retry_deferred", "recovery_deferred"}}
        for (task_id,) in task_rows:
            task = org.db.get_task(task_id)
            # Retain unknown evidence, but terminal owners cannot launch
            # or replay consumed callbacks through the deferred branch.
            if task is None:
                release_failed = True
                continue
            if task.cancelled_at is not None or task.status.value in {"completed", "failed", "cancelled", "superseded"}:
                continue
            publication = False
            owner_notification = False
            delegated_owner = (classify_task(org.db, task_id, org_slug=org.slug)
                               if task.block_kind == BlockKind.DELEGATED and task_id not in deferred else None)
            if task_id in deferred:
                entry = deferred[task_id]
                if "authority_v2_generation" in entry["owner_identity"]:
                    try:
                        with org.db.coherent_read_view():
                            _authenticate_deferred_v2(store, entry)
                    except DeferredRootPause:
                        release_failed = True
                        continue
                    # This is delivery for the already admitted SAME
                    # owner, not publication/admission of a pending G.
                    publication = queue.enqueue_if_absent(org.slug, task_id, metadata=dict(entry["owner_identity"]))
                else:
                    publication = queue.enqueue_if_absent(org.slug, task_id,
                        publisher=lambda task_id=task_id, entry=entry: enqueue_task_generation_aware(
                            org.orchestrator, queue, org.slug, task_id, metadata=dict(entry["owner_identity"])))
            elif delegated_owner and delegated_owner.kind == 'reconciliation_required':
                release_failed = True
                continue
            elif delegated_owner and delegated_owner.kind == 'seq_source_wait_set':
                publication = org.orchestrator._workflow_continuation.wake(
                    task_id, queue=queue, recover=True, resume=True, paid=remember)
                if publication is None:
                    continue
            elif eligible(org.orchestrator, task):
                ownership = classify_task(org.db, task_id, org_slug=org.slug)
                owner_notification = ownership.kind == "seq_visit"
                if ownership.kind == 'seq_visit':
                    publication = org.workflow_sequential_dispatch.notify_queued(task_id, queue)
                elif ownership.kind == 'seq_source_wait_set':
                    publication = org.orchestrator._workflow_continuation.wake(task_id, queue=queue, resume=True)
                    if publication is None:
                        continue  # No longer ready; no current release work.
                elif ownership.kind == "legacy":
                    publication = queue.enqueue_if_absent(org.slug, task_id,
                        publisher=lambda task_id=task_id: enqueue_task_generation_aware(
                            org.orchestrator, queue, org.slug, task_id))
                # Unavailable or nonpublishing owners retain the default
                # failure. Their classification never permits legacy enqueue.
            else:
                continue  # No current release work for an ineligible task.
            # Owner notification methods have a void return contract. Explicit
            # refusals and unhandled outcomes cannot acknowledge release.
            if publication is None and owner_notification:
                continue
            if publication not in (True, ENQUEUE_DISPATCH_ORDINARY, ENQUEUE_DISPATCH_PUBLISHED):
                release_failed = True
        for entry in entries:
            if entry["owner"] == "job" and entry["phase"] == "pending_job":
                job_id = entry["owner_identity"]["job_id"]
                job = org.db.get_job(job_id)
                if job is not None and job.status.value == "pending" and not job.review_required:
                    try:
                        # This point is outside every DB context. The async job
                        # owner stays on the daemon loop; only this worker waits.
                        publication = asyncio.run_coroutine_threadsafe(
                            _run_job_core(org, job_id=job_id, cwd_override=None, timeout_override=None,
                                trigger="agent", trigger_actor=entry["agent"], submit_session_id=entry["session_id"]),
                            loop).result()
                        if publication.get("deferred") or publication.get("status") != "running":
                            release_failed = True
                    except Exception:
                        release_failed = True
                        import logging
                        logging.getLogger(__name__).exception("pause rediscovery job remains pending: %s", job_id)
                elif job is None or job.status.value != "running":
                    release_failed = True
        if not release_failed:
            from contextlib import nullcontext
            from runtime.orchestrator.workflow_continuation import _source_roster
            # Acquire roster before the writer. Only a nonblocking local
            # delivery veto may touch queue state inside the transaction.
            with _source_roster(org.db) if paid else nullcontext(True) as held_roster:
                if held_roster:
                    with suppress(_DeliveryLost), store.writer(root_id) as (_, current):
                        if (current["generation"] == current["release_pending_generation"] == generation
                                and not current["held"]
                                and (not paid or org.orchestrator._workflow_continuation.paid_release_current(queue, paid))):
                            store.write_control_uncommitted("UPDATE task_pause_controls SET release_pending_generation=NULL WHERE root_task_id=?", (root_id,))
                            if paid and not queue.join_credit_current(org, loop, paid):
                                raise _DeliveryLost
    return True


async def discover_pause_work(org: Any, queue: Any) -> None:
    """Bounded durable rediscovery through the existing owner publishers."""
    with org._runner_lifetime() as admitted:
        if not admitted:
            return
        store = getattr(org.db, "_task_pause_store", None)
        if store is None or queue is None:
            return
        # One bounded page per sweep, retaining cursor only as a traversal aid.
        # Historical ended roots need traversal only while release is pending.
        cursor = getattr(store, "_discovery_cursor", "")
        from runtime.infrastructure.async_work import joined_thread
        roots = await joined_thread(_pause_discovery_page, org, cursor)
        if not roots:
            store._discovery_cursor = ""
            return
        for root_id, generation in roots:
            if await discover_root_pause_work(org, queue, root_id, generation):
                store._discovery_cursor = root_id


def _pause_discovery_page(org: Any, cursor: str) -> list:
    with org.db._lock:
        roots = org.db._conn.execute(
            "SELECT p.root_task_id,p.generation FROM task_pause_controls p "
            "JOIN tasks t ON t.id=p.root_task_id WHERE p.root_task_id>? "
            "AND (t.status NOT IN ('completed','failed','cancelled','superseded') "
            "OR p.release_pending_generation IS NOT NULL) ORDER BY p.root_task_id LIMIT 32",
            (cursor,),
        ).fetchall()
    return roots


def prepared_cancel_controls(db: Any, task_id: str) -> list[tuple[str, Callable[[], None]]]:
    store = getattr(db, "_task_pause_store", None)
    if store is None:
        return []
    with db._lock:
        return [(inv.agent, inv.cancel_control) for inv in store._live.values()
                if inv.task.id == task_id and getattr(inv, "cancel_control", None) is not None]


def pause_overview(org: Any, *, limit: int, before: str | None) -> dict:
    """Read a stable org-scoped root page; never discover or mutate work."""
    from runtime.workflows.recovery import SEQUENTIAL_HELD_KINDS, classify_task
    store = org.db._task_pause_store
    import time
    deadline = time.monotonic() + 1.0
    sections = {name: [] for name in ("unheld_runnable", "pausing", "paused", "terminal_drain", "unavailable_roots")}
    with org.db.coherent_read_view() as conn:
        rows = conn.execute("SELECT id FROM tasks WHERE parent_task_id IS NULL AND id>? ORDER BY id LIMIT ?",
                            (before or "", limit + 1)).fetchall()
        more = len(rows) > limit
        complete = not more and before is None
        stamp = now()
        scanned = 0
        for (task_id,) in rows[:limit]:
            if scanned and time.monotonic() >= deadline:
                complete = False
                break
            scanned += 1
            task = org.db.get_task(task_id)
            projection = store.projection(task_id, deadline=min(deadline, time.monotonic() + 0.25))
            projection["observed_at"] = stamp
            complete = complete and projection["evidence_complete"]
            if task.status.value in {"completed", "failed", "cancelled", "superseded"}:
                if projection["blockers"] or not projection["evidence_complete"]:
                    sections["terminal_drain"].append(projection)
            elif projection["effective_hold"]:
                sections[projection["control_state"]].append(projection)
            else:
                ownership = classify_task(org.db, task_id, org_slug=org.slug)
                runnable = False
                if time.monotonic() >= deadline:
                    projection["evidence_complete"] = False
                elif ownership.kind == "legacy":
                    runnable = eligible(org.orchestrator, task)
                    dispatch = org.db.classify_authority_policy_v2_root_dispatch_for_enqueue(task_id)
                    if dispatch.kind == "pending":
                        notification = org.db.get_authority_policy_v2_recovery_notification(dispatch.generation_id)
                        code = "unavailable"
                        if notification is not None:
                            code, _ = org.db._authenticate_v2_admission_ready_uncommitted(
                                root_task_id=task_id, manager_agent=notification.manager_agent,
                                manager_session_id=notification.manager_session_id, result_id=notification.result_id)
                        runnable = runnable and code is None
                        if code is not None:
                            projection["evidence_complete"] = False
                    elif dispatch.kind not in {"absent", "retired"}:
                        runnable = False
                        projection["evidence_complete"] = False
                elif ownership.kind in SEQUENTIAL_HELD_KINDS or ownership.kind.startswith('coding_'):
                    # Complete saved ownership is known; downstream execution
                    # is unavailable. It cannot become an ordinary runnable root.
                    projection["evidence_complete"] = False
                if runnable:
                    sections["unheld_runnable"].append(projection)
                elif ownership.kind != "legacy" or not projection["evidence_complete"]:
                    projection["evidence_complete"] = False
                    sections["unavailable_roots"].append(projection)
                    complete = False
        return dict(org_slug=org.slug, observed_at=stamp, evidence_complete=complete,
                    next_cursor=rows[scanned - 1][0] if scanned and (more or scanned < len(rows)) else None,
                    counts={name: len(values) for name, values in sections.items()} if complete else None,
                    **sections)
