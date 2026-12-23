"""Daemon-wide exact-target cleanup recovery; org evidence is a separate owner.

Native and filesystem I/O are serialized outside accountant/attempt/DB locks.
An absent evidence publisher deliberately retains the global obligation.
"""
from __future__ import annotations

import asyncio
from collections import deque
import logging
from contextlib import ExitStack, closing
from pathlib import Path
import threading
import time
from typing import Any, Callable
import uuid

from runtime.cleanup_guidance import DISCOVERY_GUIDANCE
from runtime.infrastructure.host_cleanup_store import (
    CleanupCause, CleanupOwner, DirectoryFailure, DiscoveryReason, HostCleanupError,
    HostCleanupPending, HostCleanupRecord, HostCleanupStore, TaskCleanFinish, TaskTeardownFailure,
)
from runtime.org_secrets.output import logging_snapshot, mask
from runtime.orchestrator.host_supervisor import AdmissionScope, ScopeProof, cleanup_scope
from runtime.platform.linux_systemd import LinuxSystemdBackend
from runtime.platform.session_backend import CleanupIdentity, BackendPrepareError, CleanupObservation, CleanupStatus, CleanupTarget, PendingHandle, RunningHandle

BACKOFF = (1.0, 2.0, 5.0, 10.0, 30.0, 60.0)
logger = logging.getLogger(__name__)


def _warning(problem: DiscoveryReason, path: Path, mode: int | None) -> str:
    """Mask before escaping or clipping. The daemon's closed formatter still applies."""
    text = f"{DISCOVERY_GUIDANCE[problem.name.lower()]} New tasks and replies cannot start across all orgs."
    if mode is not None:
        text += f" Mode {mode:04o}."
    snapshot = logging_snapshot()
    if snapshot is None:
        return text
    # Use an inert quoted path even for controls, bidi and shell syntax.
    parts = []
    size = 0
    for char in mask(str(path), snapshot):
        if char.isprintable() and char not in '"\'\\`$;&|<>()!':
            part = char
        else:
            part = f"\\u{ord(char):04x}" if ord(char) <= 65535 else f"\\U{ord(char):08x}"
        size += len(part.encode())
        if size > 700:
            parts.append("...")
            break
        parts.append(part)
    message = text + ' Path "' + "".join(parts) + '".'
    # Very short mask values can expand substantially on delivery.
    if len(mask(message, snapshot).encode()) > 1024:
        return text if len(mask(text, snapshot).encode()) <= 1024 else "Cleanup discovery blocked."
    return message


class HostCleanupRecovery:
    def __init__(self, store: HostCleanupStore, supervisor: Any, *,
                 publish_evidence: Callable[[HostCleanupRecord, CleanupObservation], bool | None] | None = None,
                 monotonic: Callable[[], float] = time.monotonic) -> None:
        self.store, self.supervisor = store, supervisor
        self.backend = supervisor._backend
        self.accountant = supervisor._residue
        # Slice 3 installs the exact-final-row + original-producer closure owner.
        self.publish_evidence = publish_evidence
        self._evidence_retired: Callable[[HostCleanupRecord], None] | None = None
        self._capture_task_boundaries: Callable[[], None] | None = None
        self.monotonic = monotonic
        self._lock = threading.RLock()
        self._io = threading.Lock()
        self._live: dict[str, HostCleanupRecord] = {}
        self._producers: dict[str, Any] = {}
        self._orgs: Callable[[], dict] | None = None
        self._records: dict[str, HostCleanupRecord] = {}
        # Disk snapshots never supply current-boot native proof. Retain only
        # exact generations observed and published by this coordinator.
        self._observed: dict[str, HostCleanupRecord] = {}
        self._spawn_samples: dict[str, tuple[CleanupObservation, ...]] = {}
        self._schedule: deque[str] = deque()
        self._due: dict[str, float] = {}
        self._cursor = None
        self._inventory_complete = False
        self._rotation = 0
        self._retry_indices: dict[str, int] = {}
        self._pending: dict[str, HostCleanupRecord] = {}
        self._unpublished: dict[str, tuple[HostCleanupRecord, HostCleanupRecord | None]] = {}
        self._prelaunch_returns: dict[str, HostCleanupRecord] = {}
        # Exact cause generation latched by a failed bind, owned by the same
        # record lifecycle so a proven-quiescent retirement can compare-clear it
        # (#2047). A later bump of that cause refuses the clear (fail closed).
        self._bind_failures: dict[str, int] = {}
        self._pending_bindings: set[str] = set()
        self._prefer_pending = True
        self._closed = False
        self._task = None
        self._stop = None
        self._diagnosis: tuple[DiscoveryReason, bool, int | None] | None = None
        self._pending_since: dict[str, tuple[tuple[int, ...], HostCleanupRecord, float]] = {}
        self._scan_pending: dict[str, tuple[tuple[int, ...], HostCleanupRecord, float]] = {}
        self._scan_problem: DiscoveryReason | None = None
        self.accountant.note_measurement_failure(
            "cleanup_discovery", cause_id="cleanup_discovery", scope=AdmissionScope())
        supervisor._cleanup_recovery = self

    def bind_orgs(self, state: Any, lock_proof: Any) -> None:
        """Install the org publisher before current-boot admission.

        Only these pre-admission orgs/boundaries can use prior-daemon exclusion.
        Dynamic attachments and incomplete/corrupt proof gain none.
        """
        from runtime.daemon.lifetime_lock import LockProof
        from runtime.infrastructure.thread_admission import CLOSURE_ACTION, ThreadProducerClosure, PreviousDaemonProof
        exclusion = (PreviousDaemonProof(proven=True, transition_boot=lock_proof.transition_boot,
            reason=lock_proof.reason, previous_pid=lock_proof.previous_pid)
            if type(lock_proof) is LockProof and lock_proof.proven is True else None)
        from runtime.daemon.task_cleanup_recovery import TaskCleanupPublisher
        previous, task_publishers = {}, {}
        pending_captures: deque[TaskCleanupPublisher] = deque()
        # The pre-admission inventory token remains host-wide until every org
        # token exists; complete inventory clears it, never narrows it by label.
        capture_generation = self.accountant.note_measurement_failure(
            "task_cleanup_capture_pending", cause_id="task_cleanup_capture", scope=AdmissionScope())
        capture_tokens = {}
        orgs = state.orgs_snapshot()
        # Current-startup roots account for both loaded and explicitly held
        # orgs. A failed org already has its own admission fence; its missing
        # publisher is not unknown host inventory. Unaccounted roots/owners
        # and an uncertain attachment swap still retain the host token.
        accounted_orgs = set(orgs) | set(getattr(state, "broken_orgs", {}))
        inventory_complete = (accounted_orgs == set(getattr(state, "workflow_setup_roots", {}))
            and not getattr(state, "_attachment_swap_failed", False)
            and not getattr(state, "_attachment_swap_pending", False))
        for org in orgs.values():
            publisher = TaskCleanupPublisher(org, self.store.runtime, exclusion)
            task_publishers[(org.slug, publisher.database)] = (org, publisher)
            pending_captures.append(publisher)
            capture_tokens[id(publisher)] = self.accountant.note_measurement_failure(
                "task_cleanup_capture_pending", cause_id="task_cleanup_capture:" + org.slug,
                scope=AdmissionScope("org", org.slug), revision=(org.slug, publisher.database))
            admission = org.db._team_move_coordinator.threads
            admission.cleanup_runtime = self.store.runtime
            admission.cleanup_database = str(Path(org.db.db_path).resolve(strict=True))
            if type(lock_proof) is not LockProof or lock_proof.proven is not True:
                continue
            try:
                captured, size = {}, 0
                with org.db._lock:
                    rows = org.db._conn.execute("SELECT id,agent,task_id,CASE WHEN typeof(payload)='text' AND "
                        "length(CAST(payload AS BLOB))<=16384 THEN payload END AS payload FROM audit_log "
                        "WHERE action=? ORDER BY id LIMIT 4097", (CLOSURE_ACTION,))
                    with closing(rows):
                        for row in rows:
                            raw = row["payload"]
                            if type(raw) is not str or len(raw.encode()) > 16384 or len(captured) >= 4096:
                                raise ValueError("closure population bound")
                            size += len(raw.encode())
                            if size > 2 * 1024 * 1024:
                                raise ValueError("closure population bytes")
                            fact = ThreadProducerClosure.model_validate_json(raw, strict=True)
                            if (fact.org_slug, fact.thread_id, fact.agent_id) != (org.slug, row["task_id"], row["agent"]):
                                raise ValueError("closure population owner")
                            captured[row["id"]] = fact
                previous[(org.slug, str(Path(org.db.db_path).resolve(strict=True)))] = captured
            except Exception:
                logger.warning("Cleanup previous-producer population unavailable")

        def capture_task_boundary() -> None:
            if pending_captures:
                publisher = pending_captures.popleft()
                try:
                    publisher.capture_boundary()
                except Exception:
                    pending_captures.append(publisher)
                else:
                    self.accountant.handle_successful_reprobe(
                        cause_id="task_cleanup_capture:" + publisher.org.slug,
                        generation=capture_tokens[id(publisher)])
            if not pending_captures and inventory_complete:
                self.accountant.handle_successful_reprobe(
                    cause_id="task_cleanup_capture", generation=capture_generation)
                self._capture_task_boundaries = None

        if inventory_complete:
            self.accountant.handle_successful_reprobe(cause_id="task_cleanup_capture", generation=capture_generation)
        self._capture_task_boundaries = capture_task_boundary
        for _ in range(len(pending_captures)):
            capture_task_boundary()

        def publish(record: HostCleanupRecord, observation: CleanupObservation) -> bool | None:
            owner = record.owner
            if (owner.runtime != self.store.runtime
                    or record.latest_observation != observation or not observation.quiescent
                    or record.phase not in ("publish_pending", "retiring")
                    or self.store.read(record.record_id) != record):
                return False
            org = state.orgs_snapshot().get(owner.org)
            if org is None or str(Path(org.db.db_path).resolve(strict=True)) != owner.database:
                return False
            admission = org.db._team_move_coordinator.threads
            admission.cleanup_runtime = self.store.runtime
            admission.cleanup_database = owner.database
            checked = {}
            for key, candidate in self._observed.items():
                if candidate.owner.model_copy(update={"attempt_id": owner.attempt_id}) != owner:
                    continue
                if len(checked) >= 64:
                    return False
                if self._records.get(key) == candidate and self.store.read(key) == candidate:
                    checked[key] = candidate
            if owner.thread_id is None:
                captured = task_publishers.get((owner.org, owner.database))
                if captured is None or captured[0] is not org or not self._inventory_complete:
                    return False
                # Do not fail a task while a later same-session target remains
                # live/unknown, including a launch whose PID audit never landed.
                related = (*self._records.values(), *self._live.values(), *self._pending.values(),
                           *(value[0] for value in self._unpublished.values()))
                for other in related:
                    if (other.owner.org, other.owner.database, other.owner.agent_id, other.owner.session_id) == (
                            owner.org, owner.database, owner.agent_id, owner.session_id):
                        if checked.get(other.record_id) != other:
                            return False
                return captured[1].publish(record, observation)
            captured = task_publishers.get((owner.org, owner.database))
            cutoff = (captured[1].startup_audit_cutoff if captured and captured[0] is org
                      and exclusion is not None else None)
            return admission.publish_cleanup_evidence(record, observation,
                spawn_samples=self._spawn_samples.get(record.record_id, ()), startup_cutoff=cutoff,
                previous=previous.get((owner.org, owner.database), {}), exclusion=exclusion,
                checked_records=checked)

        self.publish_evidence = publish
        self._orgs = state.orgs_snapshot

        def retired(record: HostCleanupRecord) -> None:
            if record.owner.thread_id is None:
                return
            # Keep current-original acknowledgement custody until every related
            # outstanding record is gone, including an earlier failed unlink.
            owner = record.owner
            related = (*self._records.values(), *self._live.values(), *self._pending.values(),
                       *(value[0] for value in self._unpublished.values()))
            if any(other.record_id != record.record_id and (
                    other.owner.org, other.owner.database, other.owner.invocation_id,
                    other.owner.session_id, other.owner.preparation_id) == (
                    owner.org, owner.database, owner.invocation_id, owner.session_id, owner.preparation_id)
                    for other in related):
                return
            org = state.orgs_snapshot().get(record.owner.org)
            if org is not None:
                org.db._team_move_coordinator.threads.cleanup_record_retired(record.owner.invocation_id)

        self._evidence_retired = retired

    def _descriptor(self, pending: Any) -> CleanupTarget:
        """Reserve only a positively absent unit/path under its resolved slice.

        Use the selected backend's bounded no-follow observation primitives;
        no user-manager path is guessed from a UID or unit name.
        """
        if not isinstance(self.backend, LinuxSystemdBackend):
            raise HostCleanupError("cleanup backend unavailable")
        try:
            return self.backend.prepare_cleanup_target(pending)
        except BackendPrepareError as exc:
            # Backend messages are fixed WHY codes, never command diagnostics.
            logger.warning("Cleanup prelaunch preparation refused: %s", exc)
            raise HostCleanupError(str(exc)) from exc

    def _owner(self, request: Any, native: Any) -> CleanupOwner:
        if native is None:
            raise HostCleanupError("cleanup native owner unavailable")
        if request.invocation_kind == "repository_preparation":
            from runtime.orchestrator.workspace_adapters import _RepoPreparationEvidence
            if not isinstance(native, _RepoPreparationEvidence) or request.logical_id not in native.pending:
                raise HostCleanupError("cleanup repository owner unavailable")
            native.revalidate()
            binding, db = native.binding, native.db
            org, agent, sid = binding["org"], binding["agent"], binding["session_id"]
            prep, attempt = binding["invocation_id"], binding["attempt_id"]
            thread = binding["scope"] if binding["kind"] == "thread" else None
            invocation = binding["native_id"] if thread is not None else None
        elif hasattr(native, "orch"):
            db, prep, attempt = native.store.db, native.identity, native.refusal_attempt_id
            org = native.store.org_slug
            thread, invocation = None, None
            agent, sid = native.agent, native.session_id
        else:
            state, db = native.state, native.admission.db
            org = state.org_slug
            if not state.attempts:
                raise HostCleanupError("cleanup attempt unavailable")
            prep, attempt = state.preparation_id, state.attempts[-1].attempt_id
            agent, sid = state.agent_id, state.session_id
            thread = state.thread_id if hasattr(native, "inv") else None
            invocation = native.inv.id if thread is not None else None
        if agent != request.agent_id or org != request.org:
            raise HostCleanupError("cleanup owner changed")
        return CleanupOwner(runtime=self.store.runtime, org=request.org,
            database=str(Path(db.db_path).resolve(strict=True)), agent_id=agent,
            session_id=sid, preparation_id=prep, attempt_id=attempt,
            thread_id=thread, invocation_id=invocation)

    def arm(self, request: Any, pending: Any, native: Any, *,
            register: Callable[[HostCleanupRecord], None] | None = None) -> HostCleanupRecord:
        with self._io:
            if self._closed:
                raise HostCleanupError("cleanup service stopping")
            # Attribution refusal precedes every native observation/write and
            # cannot create an ownerless native-measurement cause.
            owner = self._owner(request, native)
            record_id = uuid.uuid4().hex
            record = HostCleanupRecord(record_id=record_id, generation=1, phase="preparing",
                owner=owner, reserved_unit=pending.token)
            with self._lock:
                if self._closed:
                    raise HostCleanupError("cleanup service stopping")
                # Register before any fallible write and before launch.
                self._live[record_id] = record
            try:
                if register is not None:
                    register(record)
                generation = self.accountant.note_measurement_failure(
                    "cleanup_arm_pending", cause_id=record_id, scope=AdmissionScope(), owner=owner, revision=record)
                self._unpublished[record_id] = (record, None)
                self.store.publish(record)
                self._unpublished.pop(record_id)
                target = self._descriptor(pending)
                armed = record.model_copy(update={"generation": record.generation + 1,
                                                  "phase": "armed", "target": target})
                # Publication may fail before or after replace. Keep the exact
                # attempted generation and predecessor before either window.
                self._unpublished[record_id] = (armed, record)
                self._live[record_id] = armed
                self.store.publish(armed, expected=record)
                self._unpublished.pop(record_id)
                record = armed
                self._live[record_id] = record
                if hasattr(native, "note_cleanup_record"):
                    native.note_cleanup_record(record)
                    self._producers[record_id] = native
                elif request.invocation_kind == "task" and getattr(native, "owner", None) == "sequential":
                    self._producers[record_id] = native
                self.accountant.handle_successful_reprobe(cause_id=record_id, generation=generation)
                return record
            except BaseException:
                self.accountant.note_measurement_failure("cleanup_arm_unavailable", cause_id=record_id,
                    scope=AdmissionScope(), owner=owner, revision=self._live[record_id])
                # Retain the attempted write even when readback would already
                # see it committed. Only the real terminal tail supplies closure.
                raise

    @staticmethod
    def _remember(record: HostCleanupRecord, observation: CleanupObservation | None = None) -> HostCleanupRecord:
        identities = dict.fromkeys(record.remembered_processes)
        complete = record.remembered_complete
        if record.target is not None:
            identities.update(dict.fromkeys(record.target.original_processes))
            for sample in (record.original_observation, record.latest_observation, observation):
                if sample is None or sample.unit != record.target.unit:
                    continue
                # These checks carry identities authenticated before this sample,
                # independently of its final unit query. Never lose that provenance
                # (or an exhausted coverage marker) when the query is unknown.
                identities.update(dict.fromkeys(p.original for p in sample.survivor_checks))
                complete = complete and sample.process_checks_complete
                if sample.identity_matches and sample.boot_id == record.target.boot_id:
                    identities.update(dict.fromkeys(sample.members))
                    identities.update(dict.fromkeys(p.original for p in sample.original_checks))
        # The existing 1024 process-check budget is unchanged. Exhaustion is a
        # durable UNKNOWN, never permission to forget identities and reopen.
        return record.model_copy(update={"remembered_processes": tuple(identities)[:1024],
            "remembered_complete": complete and len(identities) <= 1024})

    def _inspect(self, record: HostCleanupRecord) -> CleanupObservation:
        if record.target is None:
            started = self.backend._monotonic()
            target = self._descriptor(PendingHandle(self.backend.name, record.unit, record.record_id))
            return self.backend.inspect_cleanup(target,
                timeout=max(0.0, 2.0 - (self.backend._monotonic() - started)))
        remembered = self._remember(record)
        survivors = tuple(p for p in remembered.remembered_processes if p not in record.target.original_processes)
        observation = (self.backend.inspect_cleanup(record.target, remembered_processes=survivors)
            if survivors else self.backend.inspect_cleanup(record.target))
        if (not remembered.remembered_complete
                or tuple(p.original for p in observation.original_checks) != record.target.original_processes
                or tuple(p.original for p in observation.survivor_checks) != survivors):
            observation = observation.model_copy(update={"identity_matches": False})
        return observation

    def _bounded_snapshot(self, candidate: HostCleanupRecord, previous: HostCleanupRecord) -> HostCleanupRecord:
        try:
            candidate.to_bytes()
        except HostCleanupError:
            # A rejected larger snapshot must not leave only the older, smaller
            # identity set on disk. Preserve that exact descriptor/original WHY
            # and durably mark coverage UNKNOWN instead. Optional latest data
            # is disposable; missing identities can never be inferred dead.
            candidate = previous.model_copy(update={"generation": candidate.generation,
                "remembered_complete": False, "latest_observation": None, "last_checked_at": None})
            self.accountant.note_measurement_failure("cleanup_identity_unavailable", cause_id=previous.record_id,
                generation=candidate.generation, scope=AdmissionScope(), owner=previous.owner, revision=candidate)
        return candidate

    def bind(self, record: HostCleanupRecord, running: Any) -> HostCleanupRecord:
        with self._io:
            try:
                target = self.backend.cleanup_target(running).model_copy(update={"prelaunch_absent": True})
                bound = record.model_copy(update={"generation": record.generation + 1,
                                                   "phase": "bound", "target": target})
                self.store.publish(bound, expected=record)
                native = self._producers.get(record.record_id)
                if native is not None and hasattr(native, "note_cleanup_record"):
                    native.note_cleanup_record(bound)
                elif native is not None:
                    # Preserve the dependency even if both org writes fail
                    # before the original task publishes its terminal proof.
                    native.sequential_host_record_id = bound.record_id
                    try:
                        from runtime.workflows.sequential_cancel_teardown import bind_attempt
                        bind_attempt(native, bound, running)
                    except Exception:
                        # Evidence loss cannot turn an already launched task into
                        # a launch refusal or bypass its actual finish owner.
                        self._pending_bindings.add(record.record_id)
                        logger.warning("Sequential host binding evidence unavailable")
                with self._lock:
                    self._live[record.record_id] = bound
                return bound
            except BaseException:
                generation = self.accountant.note_measurement_failure(
                    "cleanup_binding_unavailable", cause_id=record.record_id, scope=AdmissionScope(),
                    owner=record.owner, revision=record)
                with self._lock:
                    self._bind_failures[record.record_id] = generation
                raise

    def finished(self, record: HostCleanupRecord, receipt: Any, *, failed: bool = False,
                 running: RunningHandle | None = None, teardown_raised: bool = False) -> None:
        """Latch uncertainty before persistence; original WHY is immutable."""
        with ExitStack() as after, self._io:
            with self._lock:
                current = self._live.get(record.record_id)
            if current is None:
                return
            if not current.remembered_complete:
                return  # A later receipt cannot replace lost identity coverage.
            native = self._producers.get(record.record_id)
            task_id = native.task.id if getattr(native, "owner", None) == "sequential" else None
            observation = receipt.cleanup_observation if receipt is not None else None
            clean = (not failed and not teardown_raised and receipt is not None and receipt.quiescent
                     and receipt.cleanup_status != CleanupStatus.INCOMPLETE)
            changes: dict[str, Any] = {"generation": current.generation + 1}
            if clean:
                changes.update(phase="retiring", latest_observation=observation)
                if task_id is not None and running is not None and current == record:
                    proof = TaskCleanFinish.observe(current, running, receipt, task_id)
                    if proof is not None:
                        changes.update(task_clean=proof, original_observation=observation,
                                       binding_pending=current.record_id in self._pending_bindings)
            else:
                code = "cleanup_incomplete" if observation is not None and not observation.quiescent else "cleanup_exception"
                cause = CleanupCause(code=code, generation=current.generation + 1)
                causes = current.causes + (cause,)
                if running is not None and current == record:
                    failure = TaskTeardownFailure.observe(current, running, receipt,
                        teardown_raised=teardown_raised)
                    if failure is not None:
                        changes["binding_pending"] = current.record_id in self._pending_bindings
                        causes += (failure.model_copy(update={"task_id": task_id}),)
                changes.update(phase="unresolved", causes=causes,
                               original_observation=observation, latest_observation=observation)
                self.accountant.note_measurement_failure(code, cause_id=record.record_id,
                                                         generation=current.generation + 1, scope=cleanup_scope(current, observation),
                    owner=current.owner, revision=current, coverage=observation)
            next_record = self._remember(current.model_copy(update=changes), observation)
            if receipt is not None:
                # The accountant owns these exact verified survivors too. Never
                # let later native proof forget an identity from the receipt.
                remembered = tuple(dict.fromkeys((*next_record.remembered_processes,
                    *(CleanupIdentity(pid=sv.pid, start_identity=sv.start_identity) for sv in receipt.survivors))))
                next_record = next_record.model_copy(update={"remembered_processes": remembered[:1024],
                    "remembered_complete": next_record.remembered_complete and len(remembered) <= 1024})
            next_record = self._bounded_snapshot(next_record, current)
            try:
                self.store.publish(next_record, expected=current)
            except BaseException:
                # Preserve the first WHY even if publication created no pending
                # inode. The original receipt deque is not durable ownership.
                self._unpublished[current.record_id] = (next_record, current)
                raise
            with self._lock:
                self._live[record.record_id] = next_record
            if observation is not None and observation.quiescent:
                tokens = self._scope_tokens(record.record_id)
                if any(tokens):
                    self._narrow(next_record, self._inspect(next_record), tokens)

            if task_id is not None:
                try:
                    self._publish_attempt(after, next_record)
                except Exception:
                    if next_record.task_clean is not None:
                        # returned() must transfer custody to recovery instead
                        # of unlinking the only durable copy of this finish.
                        self.accountant.note_measurement_failure("cleanup_publication_unavailable",
                            cause_id=current.record_id, scope=AdmissionScope(), owner=current.owner, revision=next_record)
                    logger.warning("Sequential finish publication pending")

    def _publish_attempt(self, after: ExitStack, record: HostCleanupRecord) -> None:
        failure = next((c for c in record.causes if isinstance(c, TaskTeardownFailure)), None)
        proof = failure or record.task_clean
        if proof is None or proof.task_id is None:
            return
        org = self._orgs().get(record.owner.org) if self._orgs else None
        if (org is None or record.owner.runtime != self.store.runtime
                or self.store.read(record.record_id) != record):
            raise HostCleanupError("sequential attempt unavailable")
        from runtime.workflows.sequential_cancel_teardown import publish_result
        pending = publish_result(org, proof.task_id, record, failure=failure)
        if pending is not None:
            # No authority capture, wake or business CAS under cleanup I/O.
            after.callback(self._finish_failure, org, *pending)

    @staticmethod
    def _finish_failure(org: Any, run: dict, compiled: Any) -> None:
        try:
            from runtime.workflows.sequential_cancel_teardown import finish_failure
            finish_failure(org, run, compiled)
        except Exception:
            # The cancellation tail can rediscover the committed failure.
            logger.warning("Sequential failure notification pending")

    def _scope_tokens(self, record_id: str) -> tuple:
        return tuple(self.accountant.cause_snapshot(key) for key in (record_id, "sample:" + record_id))

    def _narrow(self, record: HostCleanupRecord, observation: CleanupObservation, tokens: tuple) -> None:
        """Native/FS proof remains under _io; only compare-update enters accountant."""
        if (record.owner.runtime != self.store.runtime or self.store.read(record.record_id) != record
                or not observation.quiescent or cleanup_scope(record, observation).kind != "agent"):
            return
        for cause in tokens:
            if cause is None or cause.owner != record.owner or not isinstance(cause.revision, HostCleanupRecord):
                continue
            if not cause.revision.remembered_complete:
                continue  # Lost sampling/record coverage is never reconstructed from a partial census.
            self.accountant.compare_update_scope(cause_id=cause.cause_id, generation=cause.generation,
                revision=cause.revision, updated_revision=record,
                scope=cleanup_scope(record, observation), proof=ScopeProof(record, observation))

    def _clear_sample(self, record: HostCleanupRecord, observation: CleanupObservation, sample: Any) -> None:
        """Separate clearer, after exact original publication and retirement."""
        if (sample is not None and sample.cause_id == "sample:" + record.record_id
                and sample.owner == record.owner and isinstance(sample.revision, HostCleanupRecord)
                and sample.revision.remembered_complete
                and (set(sample.revision.remembered_processes) | (set(sample.revision.target.original_processes) if sample.revision.target else set())).issubset(
                    set(record.remembered_processes) | (set(record.target.original_processes) if record.target else set()))
                and observation.started_at >= sample.raised_at
                and ScopeProof(record, observation).supports(record, AdmissionScope("agent", record.owner.org, record.owner.agent_id))):
            self.accountant.handle_successful_reprobe(cause_id=sample.cause_id, generation=sample.generation)

    def returned(self, record: HostCleanupRecord, *, no_launch: bool = False) -> None:
        """The supervisor terminal tail settled; uncertain producer proof stays pending."""
        with self._io:
            self._pending_bindings.discard(record.record_id)
            with self._lock:
                current = self._live.get(record.record_id)
                bind_generation = self._bind_failures.get(record.record_id)
            if current is None:
                return
            if current.phase in ("preparing", "armed") and no_launch:
                # Keep acknowledgement separate from the uncertain write. Its
                # closing generation is derived from the reconciled candidate.
                if current.record_id in self._unpublished or current.phase == "armed":
                    self._prelaunch_returns[current.record_id] = current
                    self._unpublished.setdefault(current.record_id, (current, None))
                else:
                    closed = current.model_copy(update={"generation": current.generation + 1, "prelaunch_closed": True})
                    self._unpublished[current.record_id] = (closed, current)
                    try:
                        self.store.publish(closed, expected=current)
                    except BaseException:
                        pass
                    else:
                        self._unpublished.pop(current.record_id)
                    current = closed
            cause = self.accountant.cause_snapshot(current.record_id)
            # Post-commit proof I/O can fail after finished() installs retiring.
            # The supervisor then raises a newer publication cause. Its owner
            # must obtain fresh proof through recovery; unlinking here would
            # orphan that cause because the saved bind token cannot clear it.
            recovery_owned = cause is not None and cause.generation != bind_generation
            if current.phase == "retiring" and not recovery_owned:
                sample = self.accountant.cause_snapshot("sample:" + current.record_id)
                try:
                    self.store.retire(current)
                except BaseException:
                    # A failed unlink has a recovery owner even after run returns.
                    self.accountant.note_measurement_failure("cleanup_return_unavailable", cause_id=current.record_id,
                        scope=AdmissionScope(), owner=current.owner, revision=current)
                    with self._lock:
                        self._records[current.record_id] = current
                        self._schedule.append(current.record_id)
                        self._due[current.record_id] = self.monotonic()
                        self._live.pop(current.record_id, None)
                        self._producers.pop(current.record_id, None)
                    raise
                if current.latest_observation is not None:
                    self._clear_sample(current, current.latest_observation, sample)
                self._bind_failures.pop(current.record_id, None)
                if bind_generation is not None:
                    # finished() proved this attempt quiescent with complete
                    # identity coverage and the record is now retired; no
                    # recovery owner remains for the bind cause. Compare-clear
                    # only the exact generation bind latched (#2047).
                    self.accountant.handle_successful_reprobe(
                        cause_id=current.record_id, generation=bind_generation)
            else:
                # Recovery now owns this record's cause at a later generation.
                self.accountant.note_measurement_failure("cleanup_pending", cause_id=current.record_id,
                                                         generation=current.generation, scope=AdmissionScope(), owner=current.owner, revision=current)
                with self._lock:
                    # An attempted generation is not yet a committed recovery
                    # record. Its pending/retry owner must reconcile it first.
                    if current.record_id not in self._unpublished:
                        self._records[current.record_id] = current
                        self._schedule.append(current.record_id)
                    self._due[current.record_id] = self.monotonic()
            with self._lock:
                self._live.pop(record.record_id, None)
                self._producers.pop(record.record_id, None)

    @property
    def discovery_reason(self) -> str | None:
        diagnosis = self._diagnosis
        return diagnosis[0].name.lower() if diagnosis else None

    def _report_problem(self, problem: DiscoveryReason, *, home: bool = False,
                        mode: int | None = None, stable: bool = False) -> None:
        diagnosis = problem, home, mode
        if self._diagnosis == diagnosis:
            return
        if self._diagnosis and not stable:
            previous = self._diagnosis[0]
            if problem == DiscoveryReason.DIRECTORY_UNAVAILABLE and previous != problem:
                return
            if problem < DiscoveryReason.DIRECTORY_UNSAFE and previous > problem:
                return
        self._diagnosis = diagnosis
        path = self.store.home if home else self.store.home/"host-cleanup"
        try:
            logger.warning(_warning(problem, path, mode))
        except Exception:
            # A diagnostic formatter failure cannot interrupt proof or retries.
            pass

    def _observe_pending(self, record: HostCleanupRecord, signature: tuple[int, ...], now: float) -> None:
        key = record.record_id
        previous = self._pending_since.get(key)
        if previous is None or previous[:2] != (signature, record):
            self._pending_since[key] = (signature, record, now)
        elif key not in self._scan_pending and now - previous[2] >= 60:
            self._scan_problem = self._scan_problem or DiscoveryReason.PERSISTENT_PENDING
        self._scan_pending[key] = self._pending_since[key]

    def _forget_pending_age(self, key: str) -> None:
        self._pending_since.pop(key, None)
        self._scan_pending.pop(key, None)

    def _discover(self) -> None:
        try:
            if self._cursor is None:
                self._inventory_complete = False
                self._scan_token = self.accountant.discovery_token()
                self._scan_problem = None
                self._scan_unreadable = False
                self._scan_pending = {}
                self._cursor = self.store.discover(monotonic=self.monotonic)
            try:
                page = next(self._cursor)
            except StopIteration as end:
                # An invalid terminal page exhausts on the following turn.
                self._cursor = None
                if end.value is True:
                    self._pending_since = self._scan_pending
                    if self._scan_problem:
                        # Enumeration excludes an unknown name, but an unreadable
                        # file could still contain the prior foreign/invalid record.
                        previous = self._diagnosis[0] if self._diagnosis else None
                        inconclusive = self._scan_unreadable and previous in (
                            DiscoveryReason.FOREIGN_RECORD, DiscoveryReason.INVALID_RECORD)
                        self._report_problem(self._scan_problem, mode=0o700, stable=not inconclusive)
                return
            self._scan_unreadable |= page.unreadable
            if page.problem:
                self._scan_problem = max(self._scan_problem or page.problem, page.problem)
            for record, (signature, observed_at) in zip(page.pending, page.pending_sightings, strict=True):
                self._observe_pending(record, signature, observed_at)
            # Only an enumerated pending name can preserve age through
            # unreadability. Never qualify it without a fresh matching read.
            for key in page.unreadable_pending:
                if key in self._pending_since:
                    self._scan_pending[key] = self._pending_since[key]
            records = page.records
            for record in records:
                # This committed record had no pending peer. Do not
                # transfer age across disappearance or alter recovery custody.
                self._forget_pending_age(record.record_id)
            self._pending.update((record.record_id, record) for record in page.pending)
            for record in (*page.records, *page.pending):
                retained = self._unpublished.get(record.record_id)
                if (retained is not None and retained[0] == record
                        and record.record_id not in self._prelaunch_returns):
                    self._unpublished.pop(record.record_id, None)
            if page.unavailable:
                self.accountant.note_measurement_failure(
                    "cleanup_discovery", cause_id="cleanup_discovery", scope=AdmissionScope())
                if self._scan_problem:
                    self._report_problem(self._scan_problem, mode=0o700)
            with self._lock:
                for record in records:
                    if self._observed.get(record.record_id) != record:
                        self._observed.pop(record.record_id, None)
                    if record.record_id in self._live:
                        continue
                    if record.record_id in self._unpublished:
                        continue
                    if record.record_id not in self._records:
                        self._schedule.append(record.record_id)
                    if self._records.get(record.record_id) != record or self.accountant.cause_snapshot(record.record_id) is None:
                        # Widen BEFORE publishing changed record/identity uncertainty.
                        self.accountant.note_measurement_failure("cleanup_pending", cause_id=record.record_id,
                            generation=record.generation, scope=AdmissionScope(), owner=record.owner, revision=record)
                    self._records[record.record_id] = record
                    self._due.setdefault(record.record_id, self.monotonic())
            if page.complete:
                # Register every record cause before the matching compare-clear.
                try:
                    next(self._cursor)
                except StopIteration as end:
                    self._cursor = None
                    if end.value is not True:
                        self.accountant.note_measurement_failure(
                            "cleanup_discovery", cause_id="cleanup_discovery", scope=AdmissionScope())
                        return
                else:
                    raise HostCleanupError("unexpected extra cleanup page")
                self._pending_since = {}
                generation, _ = self._scan_token
                if generation is None:
                    self._inventory_complete = self.accountant.discovery_token() == self._scan_token
                else:
                    self._inventory_complete = self.accountant.handle_successful_reprobe(
                        cause_id="cleanup_discovery", generation=generation).accepted
                if self._inventory_complete:
                    self._diagnosis = None
        except (OSError, HostCleanupError) as exc:
            self._inventory_complete = False
            self.accountant.note_measurement_failure(
                "cleanup_discovery", cause_id="cleanup_discovery", scope=AdmissionScope())
            if self._cursor is not None:
                self._cursor.close()
            self._cursor = None
            if isinstance(exc, DirectoryFailure):
                self._report_problem(exc.reason, home=exc.home, mode=exc.mode)
            else:
                self._report_problem(DiscoveryReason.DIRECTORY_UNAVAILABLE)

    def _track_spawn_absence(self, record: HostCleanupRecord,
                              prior: tuple[CleanupObservation, ...]) -> None:
        # Linux cannot authenticate a terminal *present* unit without a bound
        # generation. Only positive unit AND path absence can match here.
        target, sample = record.target, record.latest_observation
        if (record.owner.thread_id is None or record.prelaunch_closed or target is None
                or not target.prelaunch_absent or target.invocation_id is not None
                or record.original_observation is not None or record.remembered_processes
                or tuple(c.code for c in record.causes) != ("launch_uncertain",)
                or sample is None or not sample.boot_id or not sample.quiescent
                or sample.unit_result != "not_found" or sample.cgroup_result != "absent"):
            return
        if prior and (prior[-1].boot_id != sample.boot_id
                      or sample.started_at < prior[-1].finished_at + BACKOFF[0]):
            prior = ()
        self._spawn_samples[record.record_id] = (*prior[-2:], sample)

    def turn(self) -> None:
        """One advancing inventory page and at most one exact native check."""
        with ExitStack() as after, self._io:
            if self._closed:
                return
            if self._capture_task_boundaries is not None:
                self._capture_task_boundaries()
            self._discover()
            # A failed prelaunch write may have created no inode at all. Retain
            # its exact descriptor in this original daemon and retry publication
            # only after another positive absence observation. No launch occurred.
            for key, (record, expected) in tuple(self._unpublished.items())[:64]:
                self._spawn_samples.pop(key, None)
                if self._due.get(key, 0) > self.monotonic():
                    continue
                index = self._retry_indices.get(key, 0)
                self._due[key] = self.monotonic() + BACKOFF[index]
                self._retry_indices[key] = min(index + 1, len(BACKOFF) - 1)
                try:
                    observation = self._inspect(record)
                    if observation.quiescent or expected is not None:
                        try:
                            committed = self.store.read(key)
                        except HostCleanupPending as exc:
                            if exc.record != record:
                                raise HostCleanupError("changed pending publication")
                            self.store.reconcile_pending(record, observation)
                        except HostCleanupError:
                            self.store.publish(record, expected=expected)
                        else:
                            if committed != record:
                                self.store.publish(record, expected=expected)
                        del self._unpublished[key]
                        self._pending.pop(key, None)
                        self._forget_pending_age(key)
                        closed = self._prelaunch_returns.pop(key, None)
                        if closed is not None:
                            closed = record.model_copy(update={"generation": record.generation + 1,
                                "phase": "retiring" if record.phase == "armed" else record.phase,
                                "prelaunch_closed": True})
                            self._unpublished[key] = (closed, record)
                except Exception:
                    pass
                return
            pending = [record for key, record in self._pending.items()
                       if self._due.get(key, 0) <= self.monotonic()]
            if pending and (self._prefer_pending or not self._records):
                self._prefer_pending = False
                record = pending[self._rotation % len(pending)]
                self._rotation += 1
                self._spawn_samples.pop(record.record_id, None)
                index = self._retry_indices.get(record.record_id, 0)
                if self._due.get(record.record_id, 0) <= self.monotonic():
                    self._due[record.record_id] = self.monotonic() + BACKOFF[index]
                    self._retry_indices[record.record_id] = min(index + 1, len(BACKOFF) - 1)
                    try:
                        observation = self._inspect(record)
                        self.store.reconcile_pending(record, observation)
                        del self._pending[record.record_id]
                        self._forget_pending_age(record.record_id)
                        closed = self._prelaunch_returns.pop(record.record_id, None)
                        if closed is not None:
                            closed = record.model_copy(update={"generation": record.generation + 1,
                                "phase": "retiring" if record.phase == "armed" else record.phase,
                                "prelaunch_closed": True})
                            self._unpublished[record.record_id] = (closed, record)
                    except Exception:
                        pass  # Discovery's explicit global cause remains.
                    return  # One native observation per turn.
            self._prefer_pending = True
            with self._lock:
                key = None
                for _ in range(min(64, len(self._schedule))):
                    candidate_key = self._schedule.popleft()
                    if candidate_key not in self._records:
                        continue
                    self._schedule.append(candidate_key)
                    if self._due[candidate_key] <= self.monotonic():
                        key = candidate_key
                        break
                if key is None:
                    return
                record = self._records[key]
            index = self._retry_indices.get(key, record.retry_index)
            # Install the retry deadline even if observation/publication raises.
            self._due[key] = self.monotonic() + BACKOFF[index]
            self._retry_indices[key] = min(index + 1, len(BACKOFF) - 1)
            # Consume the streak before any fallible operation. Only an exact
            # successor of our last fresh publication can extend it.
            prior = self._spawn_samples.pop(key, ())
            if self._observed.pop(key, None) != record:
                prior = ()
            try:
                # Retry the immutable original finish before any later observation
                # can advance the record to retirement.
                self._publish_attempt(after, record)
                if not record.remembered_complete:
                    self._inspect(record)
                    return  # Keep retrying, but missing identities remain UNKNOWN.
                if record.phase == "preparing" or record.prelaunch_closed:
                    if record.target is None:
                        target = self._descriptor(PendingHandle(self.backend.name, record.unit, record.record_id))
                    else:
                        if not self._inspect(record).quiescent:
                            return
                        target = record.target
                    # A crash before the original positive no-launch tail is
                    # never settled from a missing live map or daemon death.
                    if not record.prelaunch_closed:
                        return
                    retiring = record.model_copy(update={"generation": record.generation + 1,
                        "phase": "retiring", "target": target})
                    self.store.publish(retiring, expected=record)
                    self._records[key] = retiring
                    self.store.retire(retiring)
                    generation = self.accountant.note_measurement_failure("cleanup_pending", cause_id=key,
                        generation=retiring.generation, scope=AdmissionScope(), owner=retiring.owner, revision=retiring)
                    self.accountant.handle_successful_reprobe(cause_id=key, generation=generation)
                    del self._records[key]
                    del self._due[key]
                    return
                # Raise/widen before inspecting; a newer raise invalidates these
                # captured tokens and can never reuse this observation.
                cause_generation = self.accountant.note_measurement_failure("cleanup_pending", cause_id=key,
                    generation=record.generation, scope=AdmissionScope(), owner=record.owner, revision=record)
                tokens = self._scope_tokens(key)
                sample = tokens[1]
                observation = self._inspect(record)
                phase = "publish_pending" if observation.quiescent else "unresolved"
                if record.phase == "retiring":
                    phase = "retiring"
                causes = record.causes or (CleanupCause(code="launch_uncertain", generation=record.generation),)
                candidate = self._remember(record.model_copy(update={"generation": record.generation + 1,
                    "phase": phase, "causes": causes, "latest_observation": observation,
                    "last_checked_at": self.monotonic(), "retry_index": min(index + 1, len(BACKOFF) - 1)}), observation)
                # An armed/bound crash is first made unresolved, never skipped.
                if record.phase in ("armed", "bound"):
                    candidate = candidate.model_copy(update={"phase": "unresolved"})
                candidate = self._bounded_snapshot(candidate, record)
                try:
                    self.store.publish(candidate, expected=record)
                except Exception:
                    self._unpublished[key] = (candidate, record)
                    raise
                self._records[key] = candidate
                if observation.quiescent and candidate.remembered_complete:
                    self._observed[key] = candidate
                    self._track_spawn_absence(candidate, prior)
                self._narrow(candidate, observation, tokens)
                if (observation.quiescent and candidate.remembered_complete
                        and candidate.phase in ("publish_pending", "retiring") and self.publish_evidence is not None):
                    published = self.publish_evidence(candidate, observation)
                    if published is None:
                        # Only complete, fresh host proof reaches this branch.
                        # Pending DB evidence must not inherit a 60-second wait;
                        # refusals and host-side waits retain ordinary backoff.
                        self._due[key] = self.monotonic() + BACKOFF[0]
                    elif published is True:
                        retiring = candidate.model_copy(update={"generation": candidate.generation + 1, "phase": "retiring"})
                        self.store.publish(retiring, expected=candidate)
                        self._records[key] = retiring
                        self._observed[key] = retiring
                        # Disk publication yielded outside org locks. Rebind the
                        # exact final row before unlink/compare-clear as well.
                        published = self.publish_evidence(retiring, observation)
                        if published is not True:
                            if published is None:
                                self._due[key] = self.monotonic() + BACKOFF[0]
                            return
                        self.store.retire(retiring)
                        if self._evidence_retired is not None:
                            self._evidence_retired(retiring)
                        self.accountant.handle_successful_reprobe(cause_id=key, generation=cause_generation)
                        self._clear_sample(retiring, observation, sample)
                        del self._records[key]
                        del self._due[key]
                        self._observed.pop(key, None)
                        self._spawn_samples.pop(key, None)
            except Exception:
                self._observed.pop(key, None)
                # No signal is reissued: a natural exit can recover, a changed
                # generation never grants authority to stop its replacement.
                self.accountant.note_measurement_failure("cleanup_retry_unavailable", cause_id=key,
                    scope=AdmissionScope(), owner=record.owner, revision=record)

    def start(self) -> None:
        if self._task is not None:
            return
        self._stop = asyncio.Event()
        self._task = asyncio.create_task(self.run())

    async def run(self) -> None:
        while not self._stop.is_set():
            await asyncio.to_thread(self.turn)
            try:
                await asyncio.wait_for(self._stop.wait(), timeout=0.1)
            except TimeoutError:
                pass

    async def close(self) -> None:
        # Do not cancel to_thread: join its original I/O before closing stores.
        with self._lock:
            self._closed = True
        if self._stop is not None:
            self._stop.set()
        if self._task is not None:
            await asyncio.shield(self._task)
        await asyncio.to_thread(self._join)

    def _join(self) -> None:
        with self._io:
            if self._cursor is not None:
                self._cursor.close()
                self._cursor = None
