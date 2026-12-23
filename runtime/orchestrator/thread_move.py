"""Thread preparation, native retry/abort ownership and reserved move readers.

Founder settlement, delivery-release permission and archived-thread redelivery
retain their existing checks. Dead move-only reset/capture/drain APIs are removed.
"""
from __future__ import annotations

import asyncio
import logging
import hashlib
import json
import threading
import uuid
from concurrent.futures import Future
from contextlib import closing, contextmanager, nullcontext
from contextvars import ContextVar
from typing import Any, Callable, Iterator

from runtime.infrastructure.thread_admission import (
    AbortPredecessorAttestation, ThreadAdmissionStore, ThreadAttempt, ThreadLifecycle,
    CLOSURE_ACTION, QUIESCENT_ACTION, ClosedInventory, ThreadProducerClosure,
    ThreadCleanupEvidence, cleanup_target_digest, SPAWN_FAILURE_ACTION, ThreadSpawnFailureEvidence,
    ThreadCleanupBinding, ThreadNoLaunchClosure, NO_LAUNCH_ACTION,
)
from runtime.infrastructure.team_move_store import MoveRequest, _decode
from runtime.models import ThreadInvocationPurpose, ThreadInvocationStatus
from runtime.orchestrator.team_move import DeferredTeamMove, PermanentAgentIdentity, selection_lock

logger = logging.getLogger(__name__)


class ThreadDrainDeferred(DeferredTeamMove):
    """Positive drain before native preparation/launch; not provider failure."""


class AbortPredecessorAttestationRefused(Exception):
    """Founder attestation refused; nothing was written."""
    def __init__(self, code: str, **detail: Any) -> None:
        self.code, self.detail = code, detail
        super().__init__(code)


_current: ContextVar[ThreadPreparation | None] = ContextVar("team_move_thread_preparation", default=None)


def current_thread_preparation() -> ThreadPreparation | None:
    return _current.get()


@contextmanager
def bind_thread_preparation(owner: ThreadPreparation) -> Iterator[None]:
    token = _current.set(owner)
    try:
        yield
    finally:
        _current.reset(token)


@contextmanager
def thread_preparation_effects() -> Iterator[None]:
    """Carry the actual thread or task owner into native filesystem helpers.

    Keep this existing facade for cache/direct/legacy executor callers; a task
    keeps its own Pause journal and reservation, never a thread/producer alias.
    """
    from runtime.orchestrator.task_pause import current_invocation
    owner = current_thread_preparation() or current_invocation()
    if owner is None:
        yield
    else:
        with owner.preparation_effects():
            yield


class _ThreadAbortControl:
    """Exact native generation, retained through original worker settlement.

    The DB lock owns map publication; this last-leaf mutex never enters DB or
    invokes a callback. Stop threads have capacity independent of provider pools.
    """
    def __init__(self, admission: ThreadMoveAdmission, inv: Any, state: ThreadLifecycle) -> None:
        from runtime.orchestrator.host_supervisor import CancellationToken
        self.admission = admission
        self.key = (inv.id, inv.agent_name, inv.thread_id, state.session_id, state.preparation_id)
        self.token = CancellationToken()
        self.preparation_stop = threading.Event()
        self.lock = threading.Lock()
        self.children: set[Any] = set()
        self.dispatch_future: Future[None] | None = None
        self.failure: BaseException | None = None
        self.mode: str | None = None
        self.launched = False
        self.worker_running = False
        self.audit_attempted = False
        self.audit_mode: str | None = None

    def record_failure(self, exc: BaseException) -> None:
        with self.lock:
            if self.failure is None:
                self.failure = exc
            elif self.failure is not exc:
                self.failure.add_note(f"thread abort secondary: {exc!r}")

    def _capture_unsupported_unlocked(self) -> None:
        if self.token.cancelled and self.launched and self.worker_running and self.mode is not None:
            self.audit_mode = self.audit_mode or self.mode

    def signal(self) -> None:
        with self.lock:
            self.token.signal()
            self.preparation_stop.set()
            self._capture_unsupported_unlocked()
            for token in self.children:
                token.signal()

    def attach(self, token: Any) -> None:
        with self.lock:
            self.children.add(token)
            if self.token.cancelled:
                token.signal()

    def detach(self, token: Any) -> None:
        with self.lock:
            self.children.discard(token)

    def unsupported_stop_audit(self) -> None:
        with self.lock:
            self._capture_unsupported_unlocked()
            if self.audit_mode is None or self.audit_attempted:
                return
            self.audit_attempted = True
            mode = self.audit_mode
        invocation_id, agent, thread, sid, preparation = self.key
        try:
            self.admission.db.insert_audit_log(thread, agent, "thread_abort_could_not_stop", {
                "org": self.admission.store.org_slug, "invocation_id": invocation_id,
                "agent_id": agent, "thread_id": thread, "session_id": sid,
                "preparation_id": preparation, "mode": mode,
                "limitation": "no_authoritative_running_stop_control",
                "execution_state": "launched_worker_unreturned",
            })
        except BaseException as exc:
            self.record_failure(exc)
            raise

    def dispatch(self) -> Future[None]:
        # Claim once before starting: a failed start is retained, never replayed.
        with self.lock:
            if self.dispatch_future is not None:
                return self.dispatch_future
            future = self.dispatch_future = Future()

        def stop() -> None:
            primary = None
            with self.lock:
                tokens = (self.token, *self.children)
            for action in (*[token.cancel for token in tokens], self.unsupported_stop_audit):
                try:
                    action()
                except BaseException as exc:
                    if primary is None:
                        primary = exc
                    else:
                        primary.add_note(f"thread abort secondary: {exc!r}")
            if primary is not None:
                self.record_failure(primary)
                future.set_exception(primary)
            else:
                future.set_result(None)
        try:
            threading.Thread(target=stop, name=f"thread-abort-{self.key[0]}", daemon=True).start()
        except BaseException as exc:
            self.record_failure(exc)
            future.set_exception(exc)
        return future

    async def join_dispatch(self) -> None:
        if not self.token.cancelled:
            return
        worker = asyncio.wrap_future(self.dispatch())
        cancellation = None
        while not worker.done():
            try:
                await asyncio.shield(worker)
            except asyncio.CancelledError as exc:
                cancellation = cancellation or exc
            except BaseException:
                break
        try:
            worker.result()
        except BaseException as exc:
            if cancellation is None:
                raise
            cancellation.add_note(f"thread abort dispatch failed: {exc!r}")
        if cancellation is not None:
            raise cancellation
        # A late original on_started may have recorded an audit failure after
        # the once-only dispatch returned. Never retry that write or hide it.
        if self.failure is not None:
            raise self.failure


class ThreadPreparation:
    def __init__(self, admission: ThreadMoveAdmission, inv: Any, state: ThreadLifecycle) -> None:
        self.admission, self.inv, self.state = admission, inv, state
        self.identity = PermanentAgentIdentity(state.org_slug, state.agent_id)
        self.owner_live = True
        self.selection_started = False
        self.selection_stale = False
        self.last_spec: Any = None
        self.secret_snapshot = None
        self.prompt_reader = None
        self.executor: str | None = None
        self.model: str | None = None
        self.reasoning_effort: str | None = None
        self.claim: Any = None
        self.claimed = inv.started_at is not None
        self.attempt_open = False
        self.safe_selflaunch_defer = False
        self.abort_control = admission.controls.get(inv.id) or _ThreadAbortControl(admission, inv, state)

        self._repository_preparations = {}
        self._repository_effect_intervals = []
        self._repository_retained_effects = []
        self._repository_worker_active = False
        self._worker_generation = uuid.uuid4().hex
        self._invocation_workers: list[Any] = []
        self._original_returned = False
        self._finish_failed = True
        self._cleanup_unrelated = False
        self._drain_mode: str | None = None
        self._cleanup_records: dict[str, ThreadCleanupBinding] = {}

    def note_cleanup_record(self, record: Any) -> None:
        with self.admission.db._lock:
            o, s = record.owner, self.state
            if (self._original_returned or not self.owner_live or len(self._cleanup_records) >= 64
                    and record.record_id not in self._cleanup_records
                    or (o.org, o.invocation_id, o.thread_id, o.agent_id, o.session_id, o.preparation_id) != (
                        s.org_slug, s.invocation_id, s.thread_id, s.agent_id, s.session_id, s.preparation_id)
                    or not any(a.attempt_id == o.attempt_id for a in s.attempts)):
                raise ValueError("cleanup binding after original return")
            self._cleanup_records[record.record_id] = ThreadCleanupBinding(
                attempt_id=record.owner.attempt_id, record_id=record.record_id,
                descriptor_digest=cleanup_target_digest(record.target))

    def repository_preparation_binding(self):
        from runtime.orchestrator.workspace_adapters import _repo_owner_binding
        return _repo_owner_binding(self)

    def repository_preparation_revalidate(self, evidence):
        from runtime.orchestrator.workspace_adapters import _repo_preparation_writer
        with _repo_preparation_writer(self, evidence):
            self.admission.revalidate_uncommitted(self)

    def record_repository_preparation(self, evidence, body):
        from runtime.orchestrator.workspace_adapters import _repo_native_record
        return _repo_native_record(self, evidence, body)

    def settle_repository_preparation(self, evidence):
        from runtime.orchestrator.workspace_adapters import _repo_native_settle
        return _repo_native_settle(self, evidence)

    @property
    def move_reservation(self) -> ThreadPreparation:
        return self

    @property
    def session_id(self) -> str:
        return self.state.session_id

    def _save(self, **changes: Any) -> None:
        candidate = self.state.model_copy(update=changes)
        self.admission.store.save_uncommitted(self.inv, candidate)
        self.state = candidate

    @contextmanager
    def preparation_effects(self) -> Iterator[None]:
        """Own native effects before a caught error can settle the invocation.

        The existing active lifecycle covers interruption. Only errors inside
        this effect interval become sticky cleanup uncertainty; ordinary early
        no-effect refusals do not. A later successful interval cannot clear it.
        """
        if self.abort_control.token.cancelled:
            raise DeferredTeamMove("thread_invocation_aborted")
        from runtime.orchestrator.workspace_adapters import _repo_effect_interval
        try:
            with _repo_effect_interval(self):
                yield
        except BaseException as exc:
            try:
                self.failed_cleanup()
            except BaseException as evidence:
                exc.add_note(f"thread preparation evidence failed: {evidence}")
            raise

    def before_fifo(self) -> None:
        with self.admission.move.gate, self.admission.db._lock:
            self.admission.revalidate_uncommitted(self)
            if self.selection_started:
                self._check_selection()

    def start_phase(self, phase: str) -> None:
        with self.admission.move.gate, self.admission.db._lock:
            self.admission.revalidate_uncommitted(self)
            self._check_selection()
            if self.state.retry_initialized is None:
                raise DeferredTeamMove("team_move_thread_retry_initialization_unknown")
            self.admission.write(self, phase=phase, ordinal=0, schedule=(), retry_initialized=False)
        self.before_fifo()

    def retry_schedule(self, boundary: str, schedule: tuple[float, ...]) -> tuple[int, tuple[float, ...]]:
        with self.admission.move.gate, self.admission.db._lock:
            self.admission.revalidate_uncommitted(self)
            if self.state.retry_initialized is None:
                raise DeferredTeamMove("team_move_thread_retry_initialization_unknown")
            if self.state.retry_initialized is False:
                self.admission.write(self, retry_initialized=True, boundary=boundary, schedule=tuple(float(x) for x in schedule))
            elif self.state.boundary != boundary:
                raise DeferredTeamMove("team_move_thread_retry_owner_mismatch")
            return self.state.ordinal, self.state.schedule

    def next_attempt(self, ordinal: int) -> None:
        # Persist original retry budget BEFORE sleeping/reacquiring; no gate in
        # the host terminal leaf. Each unknown attempt stays in the audit.
        with self.admission.db._lock:
            if self.state.retry_initialized is not True or not self.state.ordinal < ordinal <= len(self.state.schedule):
                raise DeferredTeamMove("team_move_thread_retry_budget")
            self.admission.write(self, ordinal=ordinal)

    def begin_selection(self, deadline: float) -> None:
        # Reservation precedes the per-pair guard. A waiter that has not read
        # its definition yet can safely observe the new provider after an edit.
        with selection_lock(self.admission.move.gate, deadline), selection_lock(self.admission.db._lock, deadline):
            self.admission.revalidate_uncommitted(self)
            self._check_selection()
            self.selection_started = True

    def _check_selection(self) -> None:
        if self.selection_stale or self.inv.agent_name in self.admission.selection_changes:
            raise DeferredTeamMove("thread_selection_changed")

    def commit(self, ctx: Any = None) -> bool:
        with self.admission.move.gate, self.admission.db._lock:
            self.admission.revalidate_uncommitted(self)
            self._check_selection()
            with ctx._lock if ctx is not None else nullcontext():
                if ctx is not None and ctx._terminal_reason is not None:
                    return False
                if self.attempt_open:
                    raise DeferredTeamMove("team_move_thread_attempt_unsettled")
                if self.state.retry_initialized is not True:
                    raise DeferredTeamMove("team_move_thread_retry_initialization_unknown")
                self.admission.db._conn.execute("BEGIN IMMEDIATE")
                previous = self.state
                try:
                    # The actual claim owner stamps lifecycle together with the
                    # durable possible-launch audit, under the terminal leaf.
                    if not self.claimed:
                        if self.inv.purpose is ThreadInvocationPurpose.REPLY:
                            self.claim = self.admission.db.claim_conversational_reply(
                                self.inv.invocation_token, executor=self.executor, model=self.model,
                                _move_owner=self,
                            )
                            if self.claim is None:
                                raise DeferredTeamMove("team_move_thread_claim_lost")
                        else:
                            self.admission.db._conn.execute(
                                "UPDATE thread_invocations SET started_at=COALESCE(started_at,?),"
                                "session_id=?,executor=?,model=? WHERE id=? AND status='pending'",
                                (self.admission.now(), self.session_id, self.executor, self.model, self.inv.id))
                        if self.reasoning_effort is not None:
                            self.admission.db.insert_audit_log_uncommitted(self.inv.thread_id, self.identity.agent_id,
                                "thread_reasoning_selection", {"invocation_token": self.inv.invocation_token,
                                "session_id": self.session_id, "executor": self.executor, "model": self.model,
                                "reasoning_effort": self.reasoning_effort})
                        self.claimed = True
                    attempts = self.state.attempts + (ThreadAttempt(attempt_id=uuid.uuid4().hex,
                        phase=self.state.phase, boundary=self.state.boundary, ordinal=self.state.ordinal,
                        executor=self.executor, model=self.model, possible_launch=True),)
                    self._save(attempts=attempts, deferred=False, producer_settled=False)
                    self.admission.db._conn.commit()
                    self.attempt_open = True
                    self.safe_selflaunch_defer = False
                except BaseException as exc:
                    self.admission.db._conn.rollback()
                    self.state = previous
                    self.claimed = self.inv.started_at is not None
                    if isinstance(exc, Exception) and not isinstance(exc, DeferredTeamMove):
                        raise DeferredTeamMove("team_move_thread_commit_unavailable") from exc
                    raise
        return True

    def _thread_move_commit(self, ctx: Any) -> Any:
        from runtime.org_secrets.session import refresh_session_spec
        self.before_fifo()
        self.last_spec = refresh_session_spec(self.last_spec, self)
        if self.prompt_reader is not None:
            self.prompt_reader()  # Rebound using the admitted snapshot before commitment.
        if not self.commit(ctx):
            return None
        # Host retries share one runner and control. Once the retry commits,
        # the previous contained launch belongs only to its lifecycle row.
        # The new attempt's on_started will latch its own launch before return.
        if len(self.state.attempts) > 1:
            previous = self.state.attempts[-2]
            if previous.launched and previous.settled and previous.quiescent:
                with self.abort_control.lock:
                    if self.abort_control.mode is None:
                        self.abort_control.launched = False
        return self.last_spec

    def __call__(self) -> None:
        # Host recognizes only the private commitment protocol above.
        pass

    def terminal(self, outcome: Any) -> None:
        # Called only after backend finish; DB only, NEVER move gate.
        with self.admission.db._lock:
            if outcome is not None:
                from runtime.platform.session_backend import TerminalReason
                if outcome.cleanup_error is not None or outcome.terminal_reason is TerminalReason.PREPARE_FAILURE:
                    # Backend preparation/abandonment can fail before the first
                    # thread launch commitment. No attempt is not cleanup proof.
                    self.failed_cleanup()
            if not self.attempt_open:
                return
            receipt = None if outcome is None else outcome.receipt
            clean = bool(receipt is not None and receipt.backend != "passthrough"
                and receipt.quiescent is True and receipt.cleanup_status.value != "incomplete"
                and not receipt.survivors and outcome.cleanup_error is None)
            no_launch = self.safe_selflaunch_defer and not self.state.attempts[-1].launched
            clean = clean or bool(no_launch and not self.state.failed_cleanup
                and (outcome is None or outcome.cleanup_error is None))
            last = self.state.attempts[-1].model_copy(update={"settled": True, "quiescent": clean,
                "no_launch_deferred": bool(no_launch)})
            self.admission.write(self, attempts=self.state.attempts[:-1] + (last,))
            self.attempt_open = False

    def defer_selflaunch(self):
        self.safe_selflaunch_defer = self.attempt_open

    def before_selflaunch(self) -> None:
        # Real executors call this AFTER throttle and immediately BEFORE
        # Popen. A passthrough host reservation is not a running process.
        try:
            self.before_fifo()
        except DeferredTeamMove:
            self.safe_selflaunch_defer = self.attempt_open
            raise
        if self.prompt_reader is not None:
            from runtime.platform.session_backend import PrelaunchRefused
            try:
                self.prompt_reader()
            except PrelaunchRefused:
                self.defer_selflaunch()
                raise
        if not self.attempt_open and not self.commit():
            raise DeferredTeamMove("team_move_thread_selflaunch_cancelled")

    def on_started(self) -> None:
        with self.admission.db._lock:
            if not self.attempt_open:
                raise DeferredTeamMove("team_move_thread_process_owner_missing")
            last = self.state.attempts[-1].model_copy(update={"launched": True})
            try:
                self.admission.write(self, attempts=self.state.attempts[:-1] + (last,))
            except Exception:
                # A process already exists. Keep its actual observation and
                # failed attribution without interrupting containment cleanup.
                self._cleanup_unrelated = True
                self.state = self.state.model_copy(update={"failed_cleanup": True,
                    "attempts": self.state.attempts[:-1] + (last,)})
                logger.exception("Thread launched observation persistence failed; retaining unknown owner")

    def direct_terminal(self) -> None:
        # Original communicate returned; this is not uncontained tree proof.
        # Preserve an already-captured abort fact, but a later abort in retry
        # backoff must not claim that the previous process is still executing.
        with self.abort_control.lock:
            self.abort_control._capture_unsupported_unlocked()
            self.abort_control.launched = False
        self.terminal(None)

    def failed_cleanup(self, *, repository_deadline: float | None = None) -> None:
        self._cleanup_unrelated = True
        if repository_deadline is not None:
            # An expired/busy persistence gate cannot delay the local latch.
            self.state = self.state.model_copy(update={"failed_cleanup": True})
            from runtime.orchestrator.workspace_adapters import _repo_preparation_cleanup
            with _repo_preparation_cleanup(self, repository_deadline):
                self.admission.write(self, failed_cleanup=True)
            return
        with self.admission.db._lock:
            # Retain uncertainty BEFORE persistence: interruption of that write
            # must not let a caught preparation error finish as a clean owner.
            # The writer's rollback also restores this already-unknown state.
            self.state = self.state.model_copy(update={"failed_cleanup": True})
            try:
                self.admission.write(self, failed_cleanup=True)
            except Exception:
                logger.exception("Thread cleanup attribution persistence failed; retaining unknown owner")

    def session_attempt(
        self, operation: Callable[[], None], waited: asyncio.Event | None,
    ) -> asyncio.Event | None:
        """Arbitrate and run the guarded operation in one DB critical section."""
        with self.admission.db._lock:
            writer = self.admission.selection_changes.get(self.inv.agent_name)
            if writer is not None and writer is not waited and not self.selection_stale:
                return writer
            # A previously signalled writer still installed is a terminal fence.
            # save_session and eviction_uncommitted refuse it just like staleness.
            operation()
            return None

    def save_session(
        self, *, agent_session_id: str | None, last_resumed_seq: int,
        expected_pair: tuple[str | None, int], expected_status: ThreadInvocationStatus,
    ) -> bool:
        # Abort A/S and session saves/clears arbitrate on the SAME DB RLock.
        with self.admission.db._lock:
            inv = self.admission.db.get_invocation_any_status(self.inv.invocation_token)
            if (self.selection_stale or self.inv.agent_name in self.admission.selection_changes
                    or self.admission.live.get(self.inv.id) is not self or not self.owner_live
                    or self.admission.controls.get(self.inv.id) is not self.abort_control
                    or self.abort_control.token.cancelled or self.abort_control.failure is not None
                    or inv is None or inv.status is not expected_status
                    or (inv.id, inv.thread_id, inv.agent_name, inv.invocation_token) !=
                    (self.inv.id, self.inv.thread_id, self.identity.agent_id, self.inv.invocation_token)
                    or self.claimed and inv.session_id != self.session_id
                    or inv.status not in {ThreadInvocationStatus.PENDING,
                        ThreadInvocationStatus.CONSUMED, ThreadInvocationStatus.DECLINED}
                    or self.admission.db.get_thread_session(inv.thread_id, inv.agent_name) != expected_pair):
                return False
            if agent_session_id is None and (inv.status is not ThreadInvocationStatus.PENDING
                    or not expected_pair[0] or expected_pair[1] != last_resumed_seq):
                return False
            self.admission.db.update_thread_session(self.inv.thread_id, self.inv.agent_name,
                agent_session_id=agent_session_id, last_resumed_seq=last_resumed_seq)
            return True

    def finish(self, *, deferred: bool, failed: bool) -> None:
        with self.admission.db._lock:
            control = self.abort_control
            failed = (failed or control.failure is not None
                or control.dispatch_future is not None and not control.dispatch_future.done()
                or any(not v.closed for v in self._repository_preparations.values()))
            self._finish_failed = failed or self._cleanup_unrelated
            self.owner_live = False
            self.admission.write(self, deferred=deferred, producer_settled=True,
                failed_cleanup=self.state.failed_cleanup or failed)
            if (not self.state.unknown and not failed
                    and all(v.closed for v in self._repository_preparations.values())
                    and self.admission.live.get(self.inv.id) is self
                    and self.admission.controls.get(self.inv.id) is control):
                self.admission.live.pop(self.inv.id)
                if not deferred:
                    self.admission.controls.pop(self.inv.id)

    def close_no_launch_drain(self) -> None:
        """Original runner only, after all callables and stop dispatch joined."""
        if self._drain_mode is None or self.state.attempts or self.state.unknown:
            return
        from runtime.orchestrator.workspace_adapters import _repo_effect_inventory
        inventory = ClosedInventory.model_validate_json(json.dumps(_repo_effect_inventory(self)), strict=True)
        a, c = self.admission, self.abort_control
        with a.move.gate, a.db._lock:
            cancelled_reply_waiter = False
            if not c.token.cancelled:
                a.revalidate_uncommitted(self)
            else:
                # Shutdown may cancel a pair or FIFO waiter. Only the
                # still-pending exact original can close; founder abort is terminal.
                pending = a.db.get_pending_invocation(self.inv.invocation_token)
                a.check_agent_uncommitted(self.inv.agent_name)
                thread = a.db.get_thread(self.inv.thread_id)
                if (pending is None or pending.id != self.inv.id
                        or a.live.get(self.inv.id) is not self or a.controls.get(self.inv.id) is not c
                        or not a.db._thread_release_pair_permitted_uncommitted(self.inv.thread_id, self.inv.agent_name)
                        or thread is None or thread.status != "open"
                        or not a.db.is_thread_participant(self.inv.thread_id, self.inv.agent_name)):
                    raise DeferredTeamMove("thread_no_launch_owner_changed")
                cancelled_reply_waiter = (self.inv.purpose is ThreadInvocationPurpose.REPLY
                    and not self._invocation_workers)
                try:
                    a._abort_predecessors_uncommitted(self)
                except DeferredTeamMove as exc:
                    # A predecessor veto blocks reserve and execution, but cannot
                    # invalidate this waiter's own proof of zero submissions.
                    if not cancelled_reply_waiter or exc.code != "thread_abort_predecessor_unsettled":
                        raise
                if cancelled_reply_waiter:
                    slot = a.db.get_reply_delivery_state(self.inv.thread_id, self.inv.agent_name)
                    if (pending != self.inv or pending.started_at is not None
                            or slot is None or slot.queued_invocation_token != self.inv.invocation_token
                            or slot.running_invocation_token is not None or c.dispatch_future is None):
                        raise DeferredTeamMove("thread_no_launch_reply_changed")
            workers = self._invocation_workers
            if (not self.owner_live or self._repository_worker_active or self.attempt_open
                    or any(not v.closed for v in self._repository_preparations.values())
                    or any(w.key != c.key or not w.returned.is_set() or w.submission_error is not None
                        or w.original_error is not None and not isinstance(w.original_error, ThreadDrainDeferred)
                        for w in workers)):
                raise DeferredTeamMove("thread_no_launch_original_unclosed")
            with c.lock:
                if (c.failure is not None or c.children or c.worker_running or c.launched
                        or c.dispatch_future is not None and (not c.dispatch_future.done()
                            or c.dispatch_future.cancelled() or c.dispatch_future.exception() is not None)):
                    raise DeferredTeamMove("thread_no_launch_dispatch_unclosed")
            final = a.store.read_final_uncommitted(self.inv)
            if final is None or final[1] != self.state:
                raise DeferredTeamMove("thread_no_launch_row_changed")
            fact = ThreadNoLaunchClosure(org_slug=self.state.org_slug, thread_id=self.inv.thread_id,
                invocation_id=self.inv.id, agent_id=self.inv.agent_name, session_id=self.session_id,
                preparation_id=self.state.preparation_id, lifecycle_audit_id=final[0],
                generation=self._worker_generation, workers=tuple(w.generation for w in workers),
                repository_worker=next((w.generation for w in workers if w.repository_preparation), None),
                inventory=inventory, preparation_digest=a._preparation_digest_uncommitted(self.inv, self.state),
                closure=self._drain_mode, retry_initialized=self.state.retry_initialized,
                boundary=self.state.boundary, phase=self.state.phase, ordinal=self.state.ordinal,
                schedule=self.state.schedule)
            a.db._conn.execute("BEGIN IMMEDIATE")
            try:
                audit_id = a.store.append_fact_uncommitted(self.inv, NO_LAUNCH_ACTION, fact)
                if cancelled_reply_waiter and (audit_id, fact) not in a.store.no_launch_closures_uncommitted(self.inv):
                    raise DeferredTeamMove("thread_no_launch_readback_failed")
                a.db._conn.commit()
            except BaseException:
                a.db._conn.rollback()
                raise

    def acknowledge_runner_return(self) -> None:
        """Only the original runner tail calls this after its final worker join."""
        workers = self._invocation_workers
        if (not workers or any(w.key != self.abort_control.key or not w.returned.is_set()
                or w.submission_error is not None or w.original_error is not None for w in workers)):
            return
        self._original_returned = True
        if not self.state.unknown:
            return
        try:
            self.admission.record_producer_return(self)
        except Exception:
            # Original custody remains available for automatic publication retry.
            logger.warning("Thread original-return evidence pending")


class ThreadMoveAdmission:
    def __init__(self, move: Any) -> None:
        self.move, self.db = move, move.store.db
        self.store = ThreadAdmissionStore(self.db, move.store.org_slug)
        self.live: dict[int, ThreadPreparation] = {}
        self.selection_changes: dict[str, asyncio.Event] = {}
        self.controls: dict[int, _ThreadAbortControl] = {}
        self.captured: dict[str, frozenset[tuple[int, str, str]]] = {}
        self.cleanup_runtime: str | None = None
        self.cleanup_database: str | None = None
        self._local_closures: dict[int, int] = {}
        self._cleanup_checks: dict[str, ThreadCleanupEvidence] = {}

    def capture_no_launch_drains(self, proof: Any) -> tuple[tuple[dict, int, ThreadNoLaunchClosure], ...]:
        """Capture before startup tails; no map-absence or journal-absence proof."""
        from runtime.daemon.lifetime_lock import LockProof
        if type(proof) is not LockProof or proof.proven is not True:
            return ()
        with self.db._lock:
            rows = list(self.db._conn.execute(
                "SELECT * FROM thread_invocations WHERE status='pending' ORDER BY id LIMIT 4097"))
            if len(rows) > 4096 or sum(len(json.dumps(dict(r)).encode()) for r in rows) > 2*1024*1024:
                raise ValueError("no-launch startup population bound")
            captured = []
            for row in rows:
                inv = self.db._row_to_invocation(row)
                facts = self.store.no_launch_closures_uncommitted(inv)
                if not facts:
                    continue
                final = self.store.read_final_uncommitted(inv)
                matches = [fact for _, fact in facts if final is not None and fact.lifecycle_audit_id == final[0]]
                if len(matches) > 1:
                    raise ValueError("duplicate no-launch certificate")
                if matches:
                    captured.append((dict(row), final[0], matches[0]))
            return tuple(captured)

    def recover_no_launch_drains(self, proof: Any, captured: Any) -> None:
        from runtime.daemon.lifetime_lock import LockProof
        if type(proof) is not LockProof or proof.proven is not True:
            return
        for original, row_id, fact in captured:
            with self.move.gate, self.db._lock:
                row = self.db._conn.execute("SELECT * FROM thread_invocations WHERE id=?", (original["id"],)).fetchone()
                if row is None or dict(row) != original:
                    continue
                inv = self.db._row_to_invocation(row)
                if inv.id in self.live or inv.id in self.controls:
                    continue
                try:
                    self.check_agent_uncommitted(inv.agent_name)
                    if not self.db._thread_release_pair_permitted_uncommitted(inv.thread_id, inv.agent_name):
                        continue
                    thread = self.db.get_thread(inv.thread_id)
                    if thread is None or thread.status != "open" or not self.db.is_thread_participant(inv.thread_id, inv.agent_name):
                        continue
                    final = self.store.read_final_uncommitted(inv)
                    if final is None or final[0] != row_id:
                        continue
                    state = final[1]
                    if (state.attempts or state.unknown or state.producer_settled or state.deferred
                            or (fact.session_id, fact.preparation_id, fact.retry_initialized, fact.boundary,
                                fact.phase, fact.ordinal, fact.schedule) != (state.session_id, state.preparation_id,
                                state.retry_initialized, state.boundary, state.phase, state.ordinal, state.schedule)
                            or fact.preparation_digest != self._preparation_digest_uncommitted(inv, state)
                            or not any(value == fact for _, value in self.store.no_launch_closures_uncommitted(inv))):
                        continue
                    candidate = state.model_copy(update={"deferred": True, "producer_settled": True})
                    self.db._conn.execute("BEGIN IMMEDIATE")
                    try:
                        self.store.save_uncommitted(inv, candidate)
                        self.db._conn.commit()
                    except BaseException:
                        self.db._conn.rollback()
                        raise
                except (ValueError, DeferredTeamMove):
                    continue  # Positive closure missing/changed: retain the original block.

    def cleanup_record_retired(self, invocation_id: int) -> None:
        with self.db._lock:
            if invocation_id not in self.live:
                self._local_closures = {key: value for key, value in self._local_closures.items()
                                        if value != invocation_id}
                self._cleanup_checks = {key: value for key, value in self._cleanup_checks.items()
                                        if value.owner.invocation_id != invocation_id}

    def _preparation_digest_uncommitted(self, inv: Any, state: ThreadLifecycle) -> str:
        history = self.db.repository_preparation_history_uncommitted(inv.thread_id)
        selected, streams = [], {}
        for row in history:
            event, binding = row["event"], row["event"]["owner"]
            if binding["invocation_id"] != state.preparation_id:
                continue
            if (binding["org"], binding["kind"], binding["scope"], binding["agent"],
                    binding["session_id"], binding["native_id"]) != (
                    state.org_slug, "thread", inv.thread_id, inv.agent_name, state.session_id, inv.id):
                raise ValueError("cleanup preparation owner")
            selected.append(row)
            streams[event["obligation"]] = event
        if any(event["phase"] != "closed" for event in streams.values()):
            raise ValueError("cleanup preparation still open")
        return hashlib.sha256(json.dumps(selected, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def _returned_owner_uncommitted(self, owner: ThreadPreparation, final: tuple[int, ThreadLifecycle]) -> bool:
        c, s = owner.abort_control, final[1]
        with c.lock:
            return bool(self.live.get(owner.inv.id) is owner and self.controls.get(owner.inv.id) is c
                and owner._original_returned and not owner.owner_live and not owner.attempt_open
                and not owner._finish_failed and not owner._repository_worker_active
                and all(v.closed for v in owner._repository_preparations.values())
                and owner.state == s and s.producer_settled and all(a.settled for a in s.attempts)
                and c.key == (s.invocation_id, s.agent_id, s.thread_id, s.session_id, s.preparation_id)
                and c.failure is None and not c.children and not c.worker_running
                and c.dispatch_future is not None and c.dispatch_future.done()
                and not c.dispatch_future.cancelled() and c.dispatch_future.exception() is None
                and owner._invocation_workers and all(w.key == c.key and w.returned.is_set()
                    and w.submission_error is None and w.original_error is None for w in owner._invocation_workers))

    def record_producer_return(self, owner: ThreadPreparation) -> None:
        with self.db._lock:
            if not owner._original_returned or owner.owner_live or owner.attempt_open:
                return
        # Filesystem inventory runs before entering move/DB locks.
        from runtime.orchestrator.workspace_adapters import _repo_effect_inventory
        inventory = ClosedInventory.model_validate_json(json.dumps(_repo_effect_inventory(owner)), strict=True)
        with self.move.gate, self.db._lock:
            inv = self.db.get_invocation_any_status(owner.inv.invocation_token)
            if inv is None or inv.decline_reason != "founder_aborted" or inv.consumed_at is None:
                return
            final = self.store.cleanup_final_uncommitted(inv)
            if final is None or not self._returned_owner_uncommitted(owner, final):
                return
            record = ThreadProducerClosure(org_slug=final[1].org_slug, thread_id=inv.thread_id,
                invocation_id=inv.id, agent_id=inv.agent_name, session_id=final[1].session_id,
                preparation_id=final[1].preparation_id, lifecycle_audit_id=final[0],
                generation=owner._worker_generation, workers=tuple(w.generation for w in owner._invocation_workers),
                inventory=inventory, preparation_digest=self._preparation_digest_uncommitted(inv, final[1]),
                targets=tuple(owner._cleanup_records[key] for key in sorted(owner._cleanup_records)))
            existing = [fact for _, fact in self.store.closures_uncommitted(inv)
                        if fact.lifecycle_audit_id == final[0]]
            if existing:
                if existing != [record]:
                    raise ValueError("conflicting producer closure")
                self._local_closures.update((key, inv.id) for key, fact in self.store.closures_uncommitted(inv)
                                            if fact == record)
                return
            self.db._conn.execute("BEGIN IMMEDIATE")
            try:
                audit_id = self.store.append_fact_uncommitted(inv, CLOSURE_ACTION, record)
                self.db._conn.commit()
            except BaseException:
                self.db._conn.rollback()
                raise
            self._local_closures[audit_id] = inv.id

    def _automatic_evidence_uncommitted(self, inv: Any, final: tuple[int, ThreadLifecycle]) -> bool:
        row_id, state = final
        if not state.producer_settled or not all(a.settled for a in state.attempts):
            return False
        closures = dict(self.store.closures_uncommitted(inv))
        preparation_digest = self._preparation_digest_uncommitted(inv, state)
        covered = set()
        for _, fact in self.store.cleanup_evidence_uncommitted(inv):
            owner = fact.owner
            if fact.lifecycle_audit_id != row_id:
                continue
            closure = closures.get(fact.producer_closure_audit_id)
            if (closure is None or closure.lifecycle_audit_id != row_id
                    or closure.preparation_id != state.preparation_id
                    or owner.preparation_id != state.preparation_id
                    or owner.database != self.cleanup_database
                    or owner.runtime != self.cleanup_runtime
                    or not any((v.attempt_id, v.record_id, v.descriptor_digest) == (
                        owner.attempt_id, fact.cleanup_record_id, fact.descriptor_digest) for v in closure.targets)
                    or not any(a.attempt_id == owner.attempt_id and a.possible_launch and a.settled
                               for a in state.attempts)
                    or closure.preparation_digest != preparation_digest):
                raise ValueError("cleanup companion binding changed")
            covered.add(owner.attempt_id)
        uncertain = {a.attempt_id for a in state.attempts if a.possible_launch and not a.quiescent}
        # A sticky failure without an uncertain native attempt has another owner.
        return bool(uncertain and uncertain <= covered)

    def _spawn_failure_uncommitted(self, inv: Any, record: Any, samples: tuple,
                                   startup_cutoff: int | None, exclusion: Any) -> bool:
        """Separate retirement rule for failed, unbound thread launches (THR-407 seq88)."""
        o = record.owner
        prefix = "session spawn_failure before launch"
        reason = inv.decline_reason or ""
        if (inv.status != ThreadInvocationStatus.FAILED
                or not (reason == prefix or reason.startswith(prefix + ": "))
                or reason.startswith(prefix + ": durable cleanup ")
                or (reason.startswith(prefix + ": scope ")
                    and not reason.startswith(f"{prefix}: scope {record.unit} "))
                or (reason.startswith(prefix + ": cannot start systemd-run for scope ")
                    and not reason.startswith(f"{prefix}: cannot start systemd-run for scope {record.unit}:"))
                or len(samples) != 3 or samples[-1] != record.latest_observation
                or self.db.execute("SELECT 1 FROM thread_invocations WHERE thread_id=? "
                    "AND agent_name=? AND session_id=? AND status IN ('pending','running') LIMIT 1",
                    (o.thread_id, o.agent_id, o.session_id)).fetchone()):
            return False
        final = self.store.cleanup_final_uncommitted(inv)
        if final is None:
            return False
        row_id, state = final
        if (state.preparation_id != o.preparation_id or state.session_id != o.session_id
                or state.failed_cleanup or state.deferred or not state.producer_settled or not state.attempts
                or any(not a.settled or not a.quiescent for a in state.attempts[:-1])):
            return False
        attempt = state.attempts[-1]
        if (attempt.attempt_id != o.attempt_id or attempt.boundary != "host" or not attempt.possible_launch
                or attempt.launched or attempt.no_launch_deferred or not attempt.settled or attempt.quiescent):
            return False

        existing = self.store.spawn_failure_evidence_uncommitted(inv)
        owner = self.live.get(inv.id)
        prior = None
        if owner is not None:
            # Maps retain even a fully returned generation until durable readback.
            c = owner.abort_control
            binding = ThreadCleanupBinding(attempt_id=o.attempt_id, record_id=record.record_id,
                descriptor_digest=cleanup_target_digest(record.target))
            with c.lock:
                if (self.controls.get(inv.id) is not c or owner.state != state
                        or not owner._original_returned or owner.owner_live or owner.attempt_open
                        or owner._finish_failed or owner._repository_worker_active
                        or any(not v.closed for v in owner._repository_preparations.values())
                        or owner._cleanup_records.get(record.record_id) != binding
                        or c.key != (inv.id, o.agent_id, o.thread_id, o.session_id, o.preparation_id)
                        or c.failure is not None or c.children or c.worker_running or c.launched
                        or c.token.cancelled or c.dispatch_future is not None
                        or not owner._invocation_workers or any(w.key != c.key or not w.returned.is_set()
                            or w.submission_error is not None or w.original_error is not None
                            for w in owner._invocation_workers)):
                    return False
        elif inv.id in self.controls:
            return False
        elif len(existing) == 1 and self._local_closures.get(existing[0][0]) == inv.id:
            pass  # Retry after this original generation's successful readback.
        elif exclusion is not None and startup_cutoff is not None and row_id <= startup_cutoff:
            prior = exclusion
        else:
            return False

        fact = ThreadSpawnFailureEvidence(rule="thread_spawn_failure_before_launch", ruling="THR-407 seq88",
            owner=o, lifecycle_audit_id=row_id, target=record.target,
            cleanup_record_id=record.record_id, observations=samples, daemon_exclusion=prior,
            preparation_digest=self._preparation_digest_uncommitted(inv, state))
        if not existing:
            self.db.execute("BEGIN IMMEDIATE")
            try:
                self.store.append_fact_uncommitted(inv, SPAWN_FAILURE_ACTION, fact)
                self.db.commit()
            except BaseException:
                self.db.rollback()
                raise
            existing = self.store.spawn_failure_evidence_uncommitted(inv)
        # Revalidate every gate on retries, keeping the first committed proof.
        if (len(existing) != 1 or existing[0][1].model_copy(update={
                "observations": samples, "daemon_exclusion": prior}) != fact
                or self.store.cleanup_final_uncommitted(inv) != final):
            return False
        if owner is not None and record.phase == "retiring":
            self._local_closures[existing[0][0]] = inv.id
            self.live.pop(inv.id)
            self.controls.pop(inv.id)
        return True

    def publish_cleanup_evidence(self, record: Any, observation: Any, *, previous: dict[int, Any],
                                 spawn_samples: tuple = (), startup_cutoff: int | None = None,
                                 checked_records: dict[str, Any], exclusion: Any = None) -> bool:
        """Append/read back one exact-final-row companion, then retire exact controls."""
        o = record.owner
        owner = self.live.get(o.invocation_id)
        if owner is not None:
            self.record_producer_return(owner)  # retry an earlier uncertain closure write
        with self.move.gate, self.db._lock:
            row = self.db._conn.execute("SELECT * FROM thread_invocations WHERE id=? AND thread_id=?",
                (o.invocation_id, o.thread_id)).fetchone()
            inv = self.db._row_to_invocation(row) if row is not None else None
            if (inv is None or inv.agent_name != o.agent_id or inv.session_id != o.session_id
                    or inv.status == ThreadInvocationStatus.PENDING or inv.consumed_at is None):
                return False
            if inv.decline_reason != "founder_aborted":
                return self._spawn_failure_uncommitted(inv, record, spawn_samples, startup_cutoff, exclusion)
            final = self.store.cleanup_final_uncommitted(inv)
            if final is None:
                return False
            row_id, state = final
            attempt = next((a for a in state.attempts if a.attempt_id == o.attempt_id), None)
            if (state.preparation_id != o.preparation_id or not state.producer_settled
                    or not all(a.settled for a in state.attempts) or attempt is None
                    or not attempt.possible_launch or attempt.quiescent):
                return False
            closures = [(key, c) for key, c in self.store.closures_uncommitted(inv)
                        if c.lifecycle_audit_id == row_id and c.preparation_id == o.preparation_id]
            if len(closures) != 1:
                return False
            closure_id, closure = closures[0]
            if closure.preparation_digest != self._preparation_digest_uncommitted(inv, state):
                return False
            if not any((v.attempt_id, v.record_id, v.descriptor_digest) == (
                    o.attempt_id, record.record_id, cleanup_target_digest(record.target)) for v in closure.targets):
                return False
            if owner is not None:
                if (not self._returned_owner_uncommitted(owner, final)
                        or closure.generation != owner._worker_generation
                        or closure.workers != tuple(w.generation for w in owner._invocation_workers)):
                    return False
                proof = "current_original_return"
            else:
                if inv.id in self.controls:
                    return False
                if closure_id in self._local_closures:
                    proof = "current_original_return"
                elif previous.get(closure_id) == closure:
                    proof = "previous_daemon_excluded"
                else:
                    return False
            native = ("armed_unbound_absent" if record.target.invocation_id is None else
                      "bound_absent" if observation.unit_result == "not_found" else "bound_terminal_empty")
            fact = ThreadCleanupEvidence(owner=o, lifecycle_audit_id=row_id,
                cleanup_record_id=record.record_id, target=record.target,
                descriptor_digest=cleanup_target_digest(record.target), observation=observation,
                native_proof=native, producer_proof=proof, producer_closure_audit_id=closure_id,
                daemon_exclusion=exclusion if proof == "previous_daemon_excluded" else None)
            # Do not publish partial native clearance. Every uncertain settled
            # attempt needs either validated exact-row evidence or a current
            # coordinator check bound to this producer closure. Persisted spool
            # observations alone are never a fresh check after reconstruction.
            self._cleanup_checks[record.record_id] = fact
            self._automatic_evidence_uncommitted(inv, final)  # validate existing facts
            covered = {v.owner.attempt_id for _, v in self.store.cleanup_evidence_uncommitted(inv)
                       if v.lifecycle_audit_id == row_id}
            for binding in closure.targets:
                checked = checked_records.get(binding.record_id)
                if (checked is None or checked.owner.model_copy(update={"attempt_id": o.attempt_id}) != o
                        or checked.owner.attempt_id != binding.attempt_id
                        or checked.record_id != binding.record_id
                        or cleanup_target_digest(checked.target) != binding.descriptor_digest
                        or checked.phase not in ("publish_pending", "retiring")
                        or checked.latest_observation is None):
                    continue
                checked_native = ("armed_unbound_absent" if checked.target.invocation_id is None else
                    "bound_absent" if checked.latest_observation.unit_result == "not_found" else "bound_terminal_empty")
                checked_fact = ThreadCleanupEvidence(owner=checked.owner, lifecycle_audit_id=row_id,
                    cleanup_record_id=checked.record_id, target=checked.target,
                    descriptor_digest=binding.descriptor_digest, observation=checked.latest_observation,
                    native_proof=checked_native, producer_proof=proof, producer_closure_audit_id=closure_id,
                    daemon_exclusion=exclusion if proof == "previous_daemon_excluded" else None)
                if self._cleanup_checks.get(binding.record_id) == checked_fact:
                    covered.add(binding.attempt_id)
            uncertain = {a.attempt_id for a in state.attempts if a.possible_launch and not a.quiescent}
            if not uncertain <= covered:
                return False
            existing = [v for _, v in self.store.cleanup_evidence_uncommitted(inv) if v.key == fact.key]
            if existing:
                # A fresh observation is required by the caller even on readback;
                # retain the original durable observation/timestamp after COMMIT.
                if len(existing) != 1 or existing[0].model_copy(update={"observation": observation,
                        "producer_proof": proof, "native_proof": native,
                        "daemon_exclusion": exclusion if proof == "previous_daemon_excluded" else None}) != fact:
                    return False
                fact = existing[0]
            else:
                self.db._conn.execute("BEGIN IMMEDIATE")
                try:
                    self.store.append_fact_uncommitted(inv, QUIESCENT_ACTION, fact)
                    self.db._conn.commit()
                except BaseException:
                    self.db._conn.rollback()
                    # A successful but uncertain COMMIT is resolved below by
                    # exact-key readback; absence/conflict propagates as a block.
            readback = [v for _, v in self.store.cleanup_evidence_uncommitted(inv) if v.key == fact.key]
            if readback != [fact] or self.store.cleanup_final_uncommitted(inv) != final:
                return False
            if self._automatic_evidence_uncommitted(inv, final) and owner is not None:
                if not self._returned_owner_uncommitted(owner, final):
                    return False
                self.live.pop(inv.id)
                self.controls.pop(inv.id)
            return True

    @staticmethod
    def now() -> str:
        from datetime import datetime, timezone
        return datetime.now(timezone.utc).isoformat()

    def held_uncommitted(self, agent_id: str) -> dict | None:
        row = self.move.active_uncommitted()
        return row if row is not None and agent_id in _decode(MoveRequest, row["request_bytes"]).affected_agents else None

    def check_agent_uncommitted(self, agent_id: str) -> None:
        row = self.held_uncommitted(agent_id)
        if row is not None:
            raise DeferredTeamMove("team_move_thread_held", row["operation_id"])

    def write(self, owner: ThreadPreparation, **changes: Any) -> None:
        # Leaf writer may be called under DB, never obtains the move gate.
        previous = owner.state
        self.db._conn.execute("BEGIN IMMEDIATE")
        try:
            owner._save(**changes)
            self.db._conn.commit()
        except BaseException as exc:
            self.db._conn.rollback()
            owner.state = previous
            if isinstance(exc, Exception) and not isinstance(exc, DeferredTeamMove):
                raise DeferredTeamMove("team_move_thread_evidence_unavailable") from exc
            raise

    def reserve(self, token: str) -> ThreadPreparation | None:
        with self.move.gate, self.db._lock:
            inv = self.db.get_pending_invocation(token)
            if inv is None:
                return None
            self.check_agent_uncommitted(inv.agent_name)
            if not self.db._thread_release_pair_permitted_uncommitted(inv.thread_id, inv.agent_name):
                raise DeferredTeamMove("thread_delivery_release_permission_revoked")
            # These are trusted persisted permanent owners. No request actor,
            # logical-ID parsing, prompt file or display name supplies identity.
            thread = self.db.get_thread(inv.thread_id)
            if thread is None or thread.status != "open" or not self.db.is_thread_participant(inv.thread_id, inv.agent_name):
                raise DeferredTeamMove("team_move_thread_identity_unavailable")
            if inv.id in self.live:
                raise DeferredTeamMove("team_move_thread_owner_live")
            state = self.store.read_uncommitted(inv)
            if state is not None:
                if state.retry_initialized is None:
                    raise DeferredTeamMove("team_move_thread_retry_initialization_unknown")
                if state.unknown or not (state.deferred and state.producer_settled):
                    raise DeferredTeamMove("team_move_thread_owner_unsettled")
            elif inv.started_at is not None:
                raise DeferredTeamMove("team_move_thread_legacy_owner_unknown")
            else:
                state = ThreadLifecycle(org_slug=self.move.store.org_slug,
                    invocation_id=inv.id, thread_id=inv.thread_id, agent_id=inv.agent_name,
                    session_id=f"sess-{uuid.uuid4().hex}", preparation_id=uuid.uuid4().hex, retry_initialized=False)
            owner = ThreadPreparation(self, inv, state)
            if (owner.abort_control.key != (inv.id, inv.agent_name, inv.thread_id,
                    state.session_id, state.preparation_id) or owner.abort_control.failure is not None):
                raise DeferredTeamMove("thread_abort_control_unsettled")
            if state.deferred:
                # Strict replay already proved this producer settled cleanly.
                # Recheck the actual blocker before republishing ownership;
                # unchanged blocked polls must not toggle lifecycle evidence.
                # Fresh owners still record initial evidence and first deferral,
                # and before_fifo/commit keep their final racing-blocker check.
                self._abort_predecessors_uncommitted(owner)
            # Publish before the fallible native COMMIT. A failed/uncertain write
            # keeps the exact original owner, and cannot permit effects/reentry.
            self.controls[inv.id] = owner.abort_control
            self.live[inv.id] = owner
            try:
                self.write(owner, deferred=False, producer_settled=False)
            except BaseException as exc:
                owner.abort_control.failure = exc
                raise
            return owner

    def signal_aborted_uncommitted(self, invocations: tuple[Any, ...]) -> tuple[tuple[_ThreadAbortControl, ...], list[BaseException]]:
        """Signal exact transitioned generations after A, still under DB RLock."""
        controls, errors = [], []
        for inv in invocations:
            control = self.controls.get(inv.id)
            if control is None:
                continue  # A won before any reservation; native pending recheck refuses.
            controls.append(control)  # Retain original even when validation/signalling fails.
            try:
                state = self.store.read_uncommitted(inv)
                if state is None or control.key != (inv.id, inv.agent_name, inv.thread_id,
                        state.session_id, state.preparation_id):
                    raise RuntimeError("thread_abort_control_identity_mismatch")
                control.signal()
            except BaseException as exc:
                control.record_failure(exc)
                errors.append(exc)
        return tuple(controls), errors

    def _abort_predecessors_uncommitted(self, owner: ThreadPreparation) -> None:
        # Durable history, not map absence or a no-op receipt, decides settlement.
        # This mutation-free interval shares ONE complete thread replay, including
        # final row IDs for attestations. Never reuse it across admission calls.
        lifecycle = self.store._read_segment(owner.inv.thread_id)
        for inv in self.db.list_thread_invocations(owner.inv.thread_id):
            if inv.id == owner.inv.id or inv.agent_name != owner.inv.agent_name or inv.decline_reason != "founder_aborted":
                continue
            final = lifecycle.read_final(inv)
            state = final[1] if final is not None else None
            control = self.controls.get(inv.id)
            if (state is None and inv.started_at is not None
                    and not self._pre_lifecycle_settled_uncommitted(inv, control)
                    or state is not None and (state.unknown or not state.producer_settled)
                    and not self._attested_settled_uncommitted(inv, control, final)
                    or control is not None and (control.failure is not None
                        or control.dispatch_future is None or not control.dispatch_future.done())):
                raise DeferredTeamMove("thread_abort_predecessor_unsettled")

    def _pre_lifecycle_settled_uncommitted(self, inv: Any, control: Any) -> bool:
        # Founder-approved era cutoff: an abort that closed before this org
        # wrote any lifecycle row ran under pre-lifecycle code and can never
        # gain lifecycle evidence. Only a terminal, consumed, uncontrolled row
        # that finished strictly before the first lifecycle row qualifies.
        if control is not None or inv.status == ThreadInvocationStatus.PENDING or inv.consumed_at is None:
            return False
        epoch = self.store.lifecycle_epoch_uncommitted()
        consumed = inv.consumed_at
        if epoch is None or consumed.tzinfo is None:
            return False
        return consumed < epoch

    @staticmethod
    def _attestable(state: ThreadLifecycle) -> bool:
        # The only uncertainty left is the sticky cleanup fact: the producer
        # settled and every recorded attempt settled and went quiescent. An
        # attempt is committed (possible_launch) before any launch, so zero
        # attempts means nothing could have launched.
        return bool(state.failed_cleanup and state.producer_settled
            and all(a.settled and a.quiescent for a in state.attempts))

    def _attested_settled_uncommitted(
        self, inv: Any, control: Any, final: tuple[int, ThreadLifecycle] | None,
    ) -> bool:
        # Both companion kinds settle only this veto; history remains sticky.
        if control is not None or inv.status == ThreadInvocationStatus.PENDING or inv.consumed_at is None:
            return False
        if final is None:
            return False
        row_id, state = final
        try:
            if self._automatic_evidence_uncommitted(inv, final):
                return True
        except (ValueError, TypeError):
            raise DeferredTeamMove("thread_abort_companion_unavailable") from None
        record = self.store.read_attestation_uncommitted(inv)
        return bool(record is not None and self._attestable(state)
            and (record.lifecycle_audit_id, record.session_id, record.preparation_id)
                == (row_id, state.session_id, state.preparation_id))

    def attest_abort_predecessor(
        self, thread_id: str, invocation_id: int, *, agent_id: str, reason: str,
        host_blockers: tuple[dict, ...],
    ) -> dict:
        """Founder: record that one founder-aborted predecessor is settled.

        `host_blockers` comes from the host census, captured by the caller
        without DB/move locks. Every other check runs here under both locks.
        """
        refuse = AbortPredecessorAttestationRefused
        with self.move.gate, self.db._lock:
            inv = next((i for i in self.db.list_thread_invocations(thread_id) if i.id == invocation_id), None)
            if inv is None:
                raise refuse("not_found")
            if inv.agent_name != agent_id:
                raise refuse("invocation_changed")
            if inv.decline_reason != "founder_aborted":
                raise refuse("not_founder_aborted")
            if inv.status == ThreadInvocationStatus.PENDING or inv.consumed_at is None:
                raise refuse("not_terminal")
            if inv.id in self.controls or inv.id in self.live:
                raise refuse("owner_live")
            held = self.held_uncommitted(inv.agent_name)
            if held is not None:
                raise refuse("team_move_held", operation_id=held["operation_id"])
            final = self.store.read_final_uncommitted(inv)
            if final is None:
                raise refuse("lifecycle_missing")
            row_id, state = final
            if not (state.unknown or not state.producer_settled):
                raise refuse("already_settled")
            if not self._attestable(state):
                raise refuse("attempts_not_quiescent")
            existing = self.store.read_attestation_uncommitted(inv)
            if existing is not None:
                if existing.lifecycle_audit_id != row_id:
                    raise refuse("lifecycle_changed_after_attestation")
                return {"thread_id": thread_id, "invocation_id": inv.id, "agent_name": inv.agent_name,
                        "lifecycle_audit_id": row_id, "idempotent": True}
            if host_blockers:
                raise refuse("host_owner_or_residue_unknown", blockers=list(host_blockers))
            record = AbortPredecessorAttestation(
                org_slug=self.store.org_slug, thread_id=thread_id, invocation_id=inv.id,
                agent_id=inv.agent_name, session_id=state.session_id,
                preparation_id=state.preparation_id, lifecycle_audit_id=row_id, reason=reason,
            )
            self.db._conn.execute("BEGIN IMMEDIATE")
            try:
                audit_id = self.store.append_attestation_uncommitted(inv, record)
                self.db._conn.commit()
            except BaseException:
                self.db._conn.rollback()
                raise
            return {"thread_id": thread_id, "invocation_id": inv.id, "agent_name": inv.agent_name,
                    "lifecycle_audit_id": row_id, "attestation_audit_id": audit_id, "idempotent": False}

    def revalidate_uncommitted(self, owner: ThreadPreparation) -> None:
        if self.live.get(owner.inv.id) is not owner or not owner.owner_live:
            raise DeferredTeamMove("team_move_thread_preparation_missing")
        if (self.controls.get(owner.inv.id) is not owner.abort_control
                or owner.abort_control.failure is not None):
            raise DeferredTeamMove("thread_abort_control_unsettled")
        if owner.abort_control.token.cancelled:
            raise DeferredTeamMove("thread_invocation_aborted")
        self._abort_predecessors_uncommitted(owner)
        if not self.db._thread_release_pair_permitted_uncommitted(owner.inv.thread_id, owner.identity.agent_id):
            raise DeferredTeamMove("thread_delivery_release_permission_revoked")
        inv = self.db.get_pending_invocation(owner.inv.invocation_token)
        if inv is None or (inv.id, inv.thread_id, inv.agent_name) != (owner.inv.id, owner.inv.thread_id, owner.identity.agent_id):
            raise DeferredTeamMove("team_move_thread_invocation_changed")
        if inv.session_id is not None and inv.session_id != owner.session_id:
            raise DeferredTeamMove("team_move_thread_session_changed")
        if owner.claimed and inv.purpose is ThreadInvocationPurpose.REPLY:
            delivery = self.db.get_reply_delivery_state(inv.thread_id, inv.agent_name)
            if (delivery is None or owner.claim is None or delivery.running_invocation_token != inv.invocation_token
                    or (delivery.running_from_seq, delivery.running_through_seq) !=
                    (owner.claim.running_from_seq, owner.claim.running_through_seq)):
                raise DeferredTeamMove("team_move_thread_running_claim_changed")
        thread = self.db.get_thread(inv.thread_id)
        if thread is None or thread.status != "open" or not self.db.is_thread_participant(inv.thread_id, inv.agent_name):
            raise DeferredTeamMove("team_move_thread_participant_changed")

    def callback_uncommitted(self, token: str) -> None:
        inv = self.db.get_invocation_any_status(token)
        if inv is None:
            return  # Existing callback validator owns missing-token response.
        row = self.held_uncommitted(inv.agent_name)
        if row is None:
            return
        owner = self.live.get(inv.id)
        captured = self.captured.get(row["operation_id"], frozenset())
        if (row["phase"] != "waiting" or owner is None or not owner.attempt_open
                or (inv.id, owner.session_id, owner.state.preparation_id) not in captured):
            raise DeferredTeamMove("team_move_thread_callback_not_captured", row["operation_id"])

    def settlement_uncommitted(self, token: str) -> None:
        inv = self.db.get_invocation_any_status(token)
        if inv is None:
            return
        row = self.held_uncommitted(inv.agent_name)
        if row is None:
            return
        owner = self.live.get(inv.id)
        if (row["phase"] != "waiting" or owner is None
                or (inv.id, owner.session_id, owner.state.preparation_id) not in self.captured.get(row["operation_id"], ())):
            raise DeferredTeamMove("team_move_thread_settlement_not_captured", row["operation_id"])

    def eviction_uncommitted(
        self, owner: ThreadPreparation, *, thread_id: str, agent_id: str,
        executor: str,
    ) -> None:
        """Validate native eviction observation under DB, without launch admission.

        A winning hold cannot erase an already-observed provider eviction.
        Only this actual live producer's durable launched/settled initial
        attempt qualifies. This grants no callback, retry, reset or release;
        earlier uncertain cleanup stays in the unchanged lifecycle history.
        """
        owner._check_selection()
        inv = self.db.get_invocation_any_status(owner.inv.invocation_token)
        state = self.store.read_uncommitted(owner.inv)
        if (owner.admission is not self or self.live.get(owner.inv.id) is not owner
                or self.controls.get(owner.inv.id) is not owner.abort_control
                or owner.abort_control.token.cancelled
                or not owner.owner_live or not owner.claimed or owner.attempt_open
                or inv is None or inv.status is not ThreadInvocationStatus.PENDING
                or (owner.inv.thread_id, owner.identity.agent_id) != (thread_id, agent_id)
                or (inv.id, inv.thread_id, inv.agent_name, inv.session_id) !=
                (owner.inv.id, thread_id, agent_id, owner.session_id)
                or state != owner.state or state is None or state.phase != "initial"
                or not state.attempts or state.attempts[-1].phase != "initial"
                or state.attempts[-1].executor != executor
                or not state.attempts[-1].launched or not state.attempts[-1].settled):
            raise DeferredTeamMove("team_move_thread_eviction_owner_unavailable")

    def _settled_without_owner(self, inv: Any, state: Any) -> bool:
        # The producer finished with certain cleanup and no deferral, and no
        # live owner remains (e.g. its runner was cancelled by shutdown after
        # the provider attempt settled quiescent). Nothing owns the pending
        # receipt any more, so ordinary pre-C2 restart recovery applies.
        return bool(state.producer_settled and not state.deferred and not state.unknown
            and state.retry_initialized is not None and inv.id not in self.live)

    def preserve_recovery_uncommitted(self, inv: Any) -> bool:
        # Ordinary pre-C2 restart rules remain when no C2 state/hold exists.
        # Held/uncertain evidence is NEVER reaped/rekeyed to claim clearance.
        if self.held_uncommitted(inv.agent_name) is not None:
            return True
        from runtime.infrastructure.thread_delivery_release import delivery_view, pair_permission
        view = delivery_view(self.db, inv.thread_id)
        if not pair_permission(view, inv.thread_id, inv.agent_name):
            return True
        state = self.store.read_uncommitted(inv)
        return state is not None and not self._settled_without_owner(inv, state)

    def preserve_pair_uncommitted(self, thread_id: str, agent_id: str) -> bool:
        from runtime.infrastructure.thread_delivery_release import delivery_view
        lifecycle = None

        def read_state(inv: Any) -> ThreadLifecycle | None:
            nonlocal lifecycle
            if lifecycle is None:
                lifecycle = self.store._read_segment(thread_id)
            return lifecycle.read(inv)

        try:
            return self._preserve_pair_uncommitted(thread_id, agent_id,
                view=lambda: delivery_view(self.db, thread_id), read_state=read_state)
        finally:
            lifecycle = None

    def _preserve_pair_uncommitted(
        self, thread_id: str, agent_id: str, *, view: Callable[[], Any],
        read_state: Callable[[Any], ThreadLifecycle | None],
    ) -> bool:
        # Cutover and recovery supply only local lazy readers, never cached
        # permission/live/hold conclusions.
        if self.held_uncommitted(agent_id) is not None:
            return True
        from runtime.infrastructure.thread_delivery_release import pair_permission
        materialized = view()
        if not pair_permission(materialized, thread_id, agent_id):
            return True
        with closing(self.db._conn.execute("SELECT * FROM thread_invocations WHERE thread_id=? AND agent_name=?",
                (thread_id, agent_id))) as cursor:
            for raw in cursor:
                inv = self.db._row_to_invocation(raw)
                if materialized is not None and materialized.released(inv.id):
                    continue  # Delivery interpretation only; census remains raw.
                state = read_state(inv)
                if state is None:
                    continue
                if inv.status is ThreadInvocationStatus.PENDING and self._settled_without_owner(inv, state):
                    continue
                if inv.status is ThreadInvocationStatus.PENDING or state.unknown or not state.producer_settled:
                    return True
        return False

    def recovery_protected_ids(self) -> tuple[int, ...]:
        with self.db._lock:
            return tuple(inv.id for inv in self.db.list_pending_thread_invocations()
                if self.preserve_recovery_uncommitted(inv))

    def runnable_tokens(self) -> tuple[str, ...]:
        """Durable release/redelivery census, no process-local defer list.

        Safe unstarted/correctly deferred obligations only. Unknown attempts,
        active owners and legacy started rows require their actual recovery owner.
        """
        with self.move.gate, self.db._lock:
            self.move.active_uncommitted()  # Malformed presence fails closed.
            result = []
            for inv in self.db.list_pending_thread_invocations():
                if self.held_uncommitted(inv.agent_name) is not None or inv.id in self.live:
                    continue
                # Skip this pass only. Resume or restored membership can make
                # the same receipt eligible, and reserve still checks races.
                if not self.db._thread_has_open_participant_uncommitted(inv.thread_id, inv.agent_name):
                    continue
                if not self.db._thread_release_pair_permitted_uncommitted(inv.thread_id, inv.agent_name):
                    continue
                state = self.store.read_uncommitted(inv)
                if state is not None:
                    if state.retry_initialized is None or state.unknown or not (state.deferred and state.producer_settled):
                        continue
                elif inv.started_at is not None:
                    continue
                result.append(inv.invocation_token)
            return tuple(result)
