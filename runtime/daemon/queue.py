"""Asyncio queue + worker pool for invoking Orchestrator.run_step.

Items are ``(slug, task_id, metadata)`` tuples. The worker loop unpacks each
item, captures ``state.get_org(slug)`` before submission, and calls that org's
``Orchestrator.run_step(task_id, metadata=metadata)`` on a thread.
``metadata`` is an optional dict that callers can use to pass trigger context
(e.g. ``{"trigger": "job_terminal", "triggering_job_id": "JOB-5"}``); it is
forwarded unchanged to ``run_step`` and defaults to ``None`` when omitted.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import Future, ThreadPoolExecutor
from collections import Counter
from contextlib import AsyncExitStack, contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from functools import partial
import logging
import threading
import time
from typing import TYPE_CHECKING, Any, Awaitable, Callable, Iterator, Protocol

if TYPE_CHECKING:
    from runtime.daemon.metrics import MetricsRegistry
    from runtime.orchestrator.host_supervisor import AdmissionController, AdmissionScope
    from runtime.daemon.org_state import OrgState

logger = logging.getLogger("happyranch.daemon.queue")

# Heartbeat cadence while a subprocess is alive. Independent of the
# session timeout (1800s) — small enough that `happyranch details` shows recent
# liveness for long-running tasks, large enough that we don't flood the
# audit DB with unrelated writes.
HEARTBEAT_INTERVAL_SECONDS = 30
PUBLICATION_TIMEOUT_SECONDS = 5.0


class _Dispatcher(Protocol):
    def task_attachment(self, slug: str) -> OrgState | None: ...
    def task_dispatch_scope(
        self, slug: str, task_id: str, metadata: dict | None = None, *, attachment: OrgState,
    ) -> tuple[str, str] | None: ...
    def run_step(self, slug: str, task_id: str, metadata: dict | None = None, **kwargs: object) -> None: ...
    def heartbeat(self, slug: str, task_id: str, queue_owner: object = None, **kwargs: object) -> None: ...
    def worker_started(self, slug: str, task_id: str, **kwargs: object) -> object: ...
    def worker_finished(self, slug: str, task_id: str, owner: object) -> None: ...
    def task_admission_allowed(self, slug: str, task_id: str, metadata: dict | None = None, **kwargs: object) -> bool: ...


_QueueItem = tuple[str, str, dict | None]
_native_publication_puts: ContextVar[list[Future] | None] = ContextVar("task_queue_native_puts", default=None)


@dataclass(eq=False)
class _NativeWork:
    """One queue delivery, owned beyond cancellation of its consumer."""

    dispatcher: _Dispatcher
    item: _QueueItem
    attachment: OrgState | None = None
    runner: ThreadPoolExecutor | None = None
    task: asyncio.Task | None = None
    preparation: asyncio.Future | None = None
    run: asyncio.Future | None = None
    retirement: asyncio.Future | None = None
    owner: object = None
    abandoned: bool = False
    failures: list[BaseException] = field(default_factory=list)
    overlap: tuple = field(default=(), repr=False)
    invocation: Any = field(default=None, repr=False)
    released: tuple | None = None
    publication: _QueueItem | None = field(default=None, repr=False)
    tick_returned: bool = True
    selected: Any = field(default=None, repr=False)

    def dispatch(self) -> None:
        from runtime.orchestrator.task_pause import _queue_work

        token = _queue_work.set(self)
        try:
            self.call("run_step", *self.item)()
        finally:
            _queue_work.reset(token)

    def call(self, method: str, *args: object) -> Callable[[], object]:
        callback = getattr(self.dispatcher, method)
        if self.attachment is not None:
            return partial(callback, *args, attachment=self.attachment)
        return partial(callback, *args)


class _TrackedAsyncQueue(asyncio.Queue[_QueueItem]):
    """Keep TaskQueue pending counts atomic with the actual dequeue."""

    def __init__(
        self,
        admission_lock: threading.RLock,
        on_remove: Callable[[_QueueItem], None],
    ) -> None:
        super().__init__()
        self._admission_lock = admission_lock
        self._on_remove = on_remove

    def first_eligible(self, held: set[str]) -> int | None:
        # No copy, rotation or temporary removal of covered deliveries.
        return next((i for i, item in enumerate(self._queue) if item[0] not in held), None)

    def _get(self, index: int = 0) -> _QueueItem:
        # asyncio.Queue.get/get_nowait both remove through this synchronous
        # hook. Holding the same lock as enqueue_if_absent makes "pending"
        # end at the exact dequeue operation, without a taken-item gap.
        with self._admission_lock:
            if index:
                item = self._queue[index]
                del self._queue[index]
            else:
                item = super()._get()
            self._on_remove(item)
            return item


_publication_owner: ContextVar[_Publication | None] = ContextVar('task_publication_owner', default=None)


class _Publication:
    """One rediscovery worker and all its actual loop callback returns."""

    def __init__(self) -> None:
        self.task_puts: list[Future] = []
        self.deferred: list[tuple[TaskQueue, tuple[str, str]]] = []
        self.unconfirmed: list[tuple[TaskQueue, tuple[str, str], _JoinObservation]] = []
        self.returned = threading.Event()

    def run(self, operation: Callable, *args: Any, **kwargs: Any) -> Any:
        token = _publication_owner.set(self)
        try:
            return operation(*args, **kwargs)
        finally:
            _publication_owner.reset(token)
            self.returned.set()

    @contextmanager
    def track(self, org: OrgState) -> Iterator[None]:
        task = asyncio.current_task()
        if task is None or task not in org._runner_tasks:
            raise RuntimeError('publication_owner_missing')
        try:
            yield
        finally:
            if not self.returned.is_set() or self.has_unretired_puts():
                with org._native_task_lock:
                    org._uncertain_publications.setdefault(task, []).append(self)

    def _puts(self) -> tuple[Future, ...]:
        return tuple(self.task_puts)

    def has_unretired_puts(self) -> bool:
        return any(not done.done() or done.cancelled() for done in self._puts())

    def register(self, done: Future) -> None:
        self.task_puts.append(done)
        bounded = _native_publication_puts.get()
        if bounded is not None:
            bounded.append(done)

    def send(self, loop: asyncio.AbstractEventLoop, action: Callable, deadline: float,
             *, withdrawn: Callable | None = None) -> Any:
        """Withdraw before entry, or observe the real synchronous effect.

        Submission can enqueue AND raise. A withdrawn callback is inert but
        still owes its own return, separately from the worker's refusal.
        """
        result, returned = Future(), Future()
        self.register(returned)

        def deliver() -> None:
            try:
                if not result.set_running_or_notify_cancel():
                    if withdrawn is not None:
                        withdrawn()
                    return
                try:
                    value = action()
                except BaseException as exc:
                    result.set_exception(exc)
                else:
                    result.set_result(value)
            finally:
                returned.set_result(None)

        try:
            loop.call_soon_threadsafe(deliver)
        except BaseException:
            result.cancel()
            raise
        try:
            returned.result(timeout=max(0, deadline - time.monotonic()))
        except TimeoutError:
            if result.cancel():
                raise TimeoutError('task_queue_publication_timeout') from None
            # Entry won. Its short synchronous action has the sole outcome.
            returned.result()
        return result.result()

    async def join_puts(self) -> None:
        # A failed earlier callback must not short circuit the rest. Never
        # cancel a missing receipt to satisfy the close barrier.
        callbacks = self._puts()
        if not callbacks:
            return
        combined = asyncio.gather(*(asyncio.wrap_future(f) for f in callbacks), return_exceptions=True)
        deadline = time.monotonic() + PUBLICATION_TIMEOUT_SECONDS
        cancelled = None
        while not combined.done():
            try:
                await asyncio.wait((combined,), timeout=max(0, deadline - time.monotonic()))
                if not combined.done():
                    raise TimeoutError('publication_return_unknown')
            except asyncio.CancelledError as exc:
                cancelled = cancelled or exc
        results = combined.result()
        if self.returned.is_set() and not self.has_unretired_puts():
            for queue, key in self.deferred:
                queue._release_bounded_enqueue(key)
            self.deferred.clear()
            for queue, key, observation in self.unconfirmed:
                with queue._admission_lock:
                    observation.uncertain -= 1
                    if not observation.readers and not observation.uncertain:
                        del queue._join_observations[key]
            self.unconfirmed.clear()
        if cancelled is not None:
            raise cancelled
        for result in results:
            if isinstance(result, BaseException):
                raise result


class _AttachmentNotificationQueue(_Publication):
    """Per-attachment adapter: native publisher, actual raw put on its loop.

    The native caller waits for the SAME synchronous put result before its
    acknowledgement/failure bookkeeping. No DB/profile work runs in the loop
    callback and no queue/map mutex is held while waiting. A timeout records a
    definite refusal before insertion; a submission exception still retains its
    original uncertain receipt and supplies no retirement.
    """

    def __init__(self, queue: TaskQueue, loop: asyncio.AbstractEventLoop, thread_queue: Any) -> None:
        super().__init__()
        self._queue = queue
        self._loop = loop
        self.thread_queue = _AttachmentThreadQueue(thread_queue)

    def join_queue(self) -> TaskQueue:
        return self._queue

    def enqueue(self, *args: object, **kwargs: object) -> None:
        self._queue._publish_on_loop(
            self._loop, lambda: self._queue.enqueue(*args, **kwargs), self.task_puts,
        )

    def put_nowait(self, *args: object, **kwargs: object) -> None:
        self.enqueue(*args, **kwargs)

    def enqueue_if_absent(self, slug: str, task_id: str, *, metadata: dict | None = None, publisher: Callable | None = None) -> bool:
        # Original reservation and generation publisher run natively. Their
        # supplied publisher reaches this adapter only for the real raw put.
        first_put = len(self.task_puts)
        return self._queue.enqueue_if_absent(slug, task_id, metadata=metadata,
            publisher=publisher or (lambda: self.enqueue(slug, task_id, metadata=metadata)),
            _put_outcomes=lambda: tuple(self.task_puts[first_put:]))

    def _puts(self) -> tuple[Future, ...]:
        return (*self.task_puts, *self.thread_queue.puts)


class _AttachmentThreadQueue:
    """Retain the original notification's actual loop put until it returns."""

    def __init__(self, queue: Any) -> None:
        self._queue = queue
        self.puts: list[Future] = []

    def put(self, job: Any) -> Awaitable[None]:
        done: Future = Future()
        self.puts.append(done)  # before the original thread-safe submission
        async def publish() -> None:
            try:
                await self._queue.put(job)
            except BaseException as exc:
                done.set_exception(exc)
                raise
            else:
                done.set_result(None)
        return publish()


@dataclass
class _JoinObservation:
    """Only retained across active discovery reads for this exact key."""

    stamp: object = field(default_factory=object)
    readers: int = 0
    uncertain: int = 0


class TaskQueue:
    """Wrapper around asyncio.Queue + a worker pool."""

    def __init__(self) -> None:
        self._admission_lock = threading.RLock()
        self._pending_counts: Counter[tuple[str, str]] = Counter()
        self._pending_deliveries: Counter[tuple] = Counter()
        self._admission_reservations: set[tuple[str, str]] = set()
        self._join_observations: dict[tuple[str, str], _JoinObservation] = {}
        # Native async redelivery needs an insertion receipt that
        # survives dequeue while its native generation acknowledgement runs.
        self._native_publication_puts: dict[tuple[str, str], bool] = {}
        self._queue = _TrackedAsyncQueue(
            self._admission_lock, self._record_dequeue,
        )
        self._worker_tasks: list[asyncio.Task] = []
        self._ready = asyncio.Event()
        self._rediscovery_scheduled = False
        self._workers: AdmissionController | None = None
        self._stopping = False
        self._publication_loop: asyncio.AbstractEventLoop | None = None
        # Leaf order: pending counts (loop mutations only), native work,
        # attachment users. Native readers never take the pending-count
        # lock. No database access, callbacks or awaits inside these leaves.
        self._native_lock = threading.Lock()
        self._native_work: set[_NativeWork] = set()
        # The single pump borrows a runner before taking a delivery. Its
        # read pins both close barriers but is never an overlap producer.
        self._scope_read: _NativeWork | None = None
        self._stop_task: asyncio.Task | None = None
        self._metrics_registry: MetricsRegistry | None = None  # set by daemon wiring

    def _record_dequeue(self, item: _QueueItem) -> None:
        key = item[0], item[1]
        if observation := self._join_observations.get(key):
            observation.stamp = object()
        delivery = (item[2] or {}).get('ordinary_return')
        if item[2] is None or delivery is not None:
            marker = (*key, delivery.pending_key if delivery is not None else None)
            self._pending_deliveries[marker] -= 1
            if not self._pending_deliveries[marker]:
                del self._pending_deliveries[marker]
        count = self._pending_counts[key]
        if count <= 1:
            self._pending_counts.pop(key, None)
        else:
            self._pending_counts[key] = count - 1

    def ordinary_pending(self, slug: str, task_id: str, delivery: Any) -> bool:
        """Pause requires a matching pending delivery, never just a reservation."""
        with self._admission_lock:
            return not self._stopping and self._pending_deliveries[
                slug, task_id, delivery.pending_key] > 0

    def untagged_pending(self, slug: str, task_id: str) -> bool:
        """Existing workflow mail can coalesce even after new admission closes."""
        with self._admission_lock:
            return self._pending_deliveries[slug, task_id, None] > 0

    def join_queue(self) -> TaskQueue:
        return self

    def _scope_uncertain(self) -> bool:
        work = self._scope_read
        return work is not None and (work.preparation is None or work.preparation.cancelled())

    def retired_available(self, org: OrgState, keys: frozenset[str], budget: Any) -> bool:
        """Order one original action against live registrations and stop.

        A successful cut assigns this action its order. It conveys no
        clearance for the next action, even on the same invocation.
        """
        from runtime.daemon.thread_runner import _InvocationWorker
        from runtime.orchestrator.thread_move import ThreadPreparation

        with self._native_lock, org._native_task_lock:
            if (self._stopping or org._runner_admission_closed or org._startup_publication_held
                    or org._uncertain_publications or self._scope_uncertain()
                    or org.orchestrator._queue is not self):
                return False
            size = len(self._native_work) + len(org._native_task_users)
            if size > budget.traversal_limit - budget.traversed:
                return False
            budget.work(size)
            for work in self._native_work:
                if type(work) is not _NativeWork or type(work.attachment) is not type(org):
                    return False
                slug, key, _ = work.item
                if type(slug) is not str or not slug or type(key) is not str or not key:
                    return False
                if work.attachment is org:
                    if slug != org.slug or key in keys or work not in org._native_task_users:
                        return False
                else:
                    other = work.attachment
                    if slug == org.slug or slug != other.slug or other.orchestrator._queue is not self:
                        return False
                    with other._native_task_lock:
                        if (other._runner_admission_closed or other._startup_publication_held
                                or work not in other._native_task_users):
                            return False
            for user in org._native_task_users:
                if type(user) is _NativeWork:
                    if user not in self._native_work or user.attachment is not org:
                        return False
                elif type(user) is _InvocationWorker and type(user.owner) is ThreadPreparation:
                    owner = user.owner
                    state = owner.state
                    if (owner.admission is not org.orchestrator._team_moves.threads
                            or owner.abort_control.admission is not owner.admission
                            or state.org_slug != org.slug or user.key != owner.abort_control.key
                            or user.key != (state.invocation_id, state.agent_id, state.thread_id,
                                            state.session_id, state.preparation_id)
                            or user.key[:3] != (owner.inv.id, owner.inv.agent_name, owner.inv.thread_id)):
                        return False
                else:
                    # A dynamic attachment can still publish to this key.
                    # An opaque pin or unconfirmed put is never an exemption.
                    return False
            return True

    @contextmanager
    def observe_join(self, slug: str, task_id: str) -> Iterator[tuple]:
        # Begin before selection. Even a failed take followed by retirement
        # and an identical replacement tuple invalidates the earlier read.
        key = slug, task_id
        with self._admission_lock:
            observation = self._join_observations.setdefault(key, _JoinObservation())
            observation.readers += 1
            stamp = observation.stamp
        try:
            yield observation, stamp
        finally:
            with self._admission_lock:
                observation.readers -= 1
                if not observation.readers and not observation.uncertain:
                    del self._join_observations[key]

    def join_credit_current(self, org: OrgState, loop: asyncio.AbstractEventLoop, paid: dict) -> bool:
        """Final veto after the provisional debt update, before commit.

        The worker owns the root writer. Never wait here or perform a DB
        operation while holding queue custody. A take permanently invalidates
        the original stamp even if it failed before dispatch or was replaced.
        """
        if not self._admission_lock.acquire(blocking=False):
            return False
        try:
            if (self._stopping or self._publication_loop is not loop or org.orchestrator._queue is not self
                    or org._runner_admission_closed or org._startup_publication_held):
                return False
            for task_id, (_, (observation, token)) in paid.items():
                key = org.slug, task_id
                if (self._join_observations.get(key) is not observation or observation.stamp is not token
                        or observation.uncertain or key in self._admission_reservations
                        or self._scope_uncertain()
                        or self._scope_read is not None and self._scope_read.item[:2] == key
                        or not self._pending_deliveries[*key, None]):
                    return False
            return True
        finally:
            self._admission_lock.release()

    def join_available(self, org: OrgState, task_id: str, budget: Any, *, reserved: bool) -> bool:
        """Loop-only. Dequeue frees a slot, but never retires native work."""
        if self._publication_loop is not asyncio.get_running_loop() or org.orchestrator._queue is not self:
            return False
        key = org.slug, task_id
        if not self._admission_lock.acquire(blocking=False):
            return False
        try:
            if (self._stopping or org._runner_admission_closed or org._startup_publication_held
                    or self._scope_uncertain()
                    or (key in self._admission_reservations) != reserved):
                return False
            if reserved:
                if self._pending_counts[key]:
                    return False
            elif not self._pending_deliveries[*key, None]:
                return False
            # No copy, external call, wait or DB operation in this scan.
            # Compare both registrations even after a failed worker's task_done.
            size = len(self._native_work) + len(org._native_task_users)
            if size > budget.traversal_limit - budget.traversed:
                return False
            budget.work(size)
            for work in self._native_work:
                if work.item[0] == org.slug and (work.attachment is not org
                        or work not in org._native_task_users or work.item[1] == task_id):
                    return False
            return all(work in self._native_work and work.attachment is org and work.item[0] == org.slug
                       for work in org._native_task_users)
        finally:
            self._admission_lock.release()

    def publish_join(self, bridge: Any, task_id: str, observed: tuple, selected: Any,
                     *, reserved: bool, verify: Callable) -> bool:
        """Lend one paid action the serving gates, never a native lock.

        The original worker repeats selection and routing. The loop grants
        only an uncontended interval, then waits asynchronously for that
        worker. Neither callback borrows a connection or requests a thread.
        """
        owner, loop = _publication_owner.get(), self._publication_loop
        if owner is None or loop is None or not observed:
            return False
        org = bridge.org
        authority, namespace, stamp = selected.authority
        key = org.slug, task_id
        observation, token = observed
        deadline = min(selected.budget.deadline, time.monotonic() + PUBLICATION_TIMEOUT_SECONDS)
        granted, retired = Future(), Future()
        first = len(owner.task_puts)
        owner.register(retired)

        def remaining() -> float:
            return max(0, deadline - time.monotonic())

        def current() -> bool:
            return (remaining() > 0 and observation.stamp is token and not observation.uncertain
                    and org.workflow_authority is authority and org.db is bridge.db
                    and org.db._workflow_continuation is selected.identity[0]
                    and org.orchestrator._workflow_continuation is selected.identity[1] is bridge
                    and org.orchestrator._queue is self and self._publication_loop is loop)

        async def interval() -> None:
            try:
                async with AsyncExitStack() as gates:
                    for gate in (authority._async_writer_lock, org.teams_lock, org.db_lock):
                        # A released Lock can still have an earlier waiter.
                        # Never queue behind a writer that might need this worker.
                        if gate.locked() or getattr(gate, '_waiters', None):
                            return
                        await gates.enter_async_context(gate)
                    if not current():
                        return
                    before = selected.budget.traversed
                    if not self.join_available(org, task_id, selected.budget, reserved=reserved):
                        return
                    release = asyncio.Event()
                    if not granted.set_running_or_notify_cancel():
                        return
                    granted.set_result((release, selected.budget.traversed - before))
                    try:
                        async with asyncio.timeout(remaining()):
                            await release.wait()
                    except TimeoutError:
                        pass
                    finally:
                        release.set()
            finally:
                if not granted.done():
                    granted.set_result(None)

        def complete(task: asyncio.Task) -> None:
            try:
                task.result()
            except BaseException as exc:
                retired.set_exception(exc)
            else:
                retired.set_result(None)

        def start() -> None:
            if granted.cancelled():
                retired.set_result(None)
                return
            loop.create_task(interval()).add_done_callback(complete)

        def deliver() -> bool:
            try:
                if release.is_set() or not proof or not current():
                    return False
                # The local generation cannot authorize an effect. It can
                # only veto the worker's proof across the final unlocked gap.
                with authority.publication_current(namespace, stamp) as unchanged:
                    if not unchanged or not self._admission_lock.acquire(blocking=False):
                        return False
                    try:
                        if not current() or not self.join_available(org, task_id, proof.budget, reserved=reserved):
                            return False
                        if not current():
                            return False
                        if reserved:
                            self.put_nowait(*key)
                        return self.untagged_pending(*key)
                    finally:
                        self._admission_lock.release()
            finally:
                release.set()

        try:
            try:
                loop.call_soon_threadsafe(start)
                grant = granted.result(timeout=remaining())
            except BaseException:
                granted.cancel()
                raise
            if grant is None:
                retired.result(timeout=remaining())
                return False
            release, charged = grant
            proof = None
            try:
                proof = verify()
                if proof:
                    proof.budget.work(charged)
            except BaseException:
                proof = None
                raise
            finally:
                delivered = owner.send(loop, deliver, deadline, withdrawn=release.set)
                retired.result(timeout=remaining())
            return delivered
        finally:
            if any(not done.done() or done.cancelled() for done in owner.task_puts[first:]):
                with self._admission_lock:
                    observation.uncertain += 1
                    owner.unconfirmed.append((self, key, observation))

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Bind raw publication; DB-aware native publishers keep their own work."""
        if (self._publication_loop is not None and self._publication_loop is not loop
                and not self._publication_loop.is_closed()):
            raise RuntimeError("task_queue_publication_loop_changed")
        self._publication_loop = loop

    def enqueue(self, slug: str, task_id: str, *, metadata: dict | None = None) -> None:
        loop = self._publication_loop
        try:
            current = asyncio.get_running_loop()
        except RuntimeError:
            current = None
        if loop is not None and current is not loop:
            self._publish_on_loop(
                loop, lambda: self.enqueue(slug, task_id, metadata=metadata),
                _native_publication_puts.get(),
            )
            return
        with self._admission_lock:
            if self._stopping:
                logger.warning(
                    "task queue is stopping; refusing %s/%s", slug, task_id,
                )
                return
            delivery = (metadata or {}).get('ordinary_return')
            if delivery is not None and delivery.custody is not None:
                # On the bound loop, no submit or retire can interleave
                # this final check and put. close_admission also owns the
                # pending-count lock. Never perform a DB read here.
                if not delivery.custody.current(self):
                    return
            item = (slug, task_id, metadata)
            self._queue.put_nowait(item)
            if metadata is None:
                from runtime.orchestrator.task_pause import _queue_work
                publisher = _queue_work.get()
                if (publisher is not None and publisher.invocation is None and publisher.item[0] == slug
                        and publisher.item[1] != task_id and publisher in self._native_work):
                    # A pre-reservation failure has no invocation release.
                    # Keep the actual untagged put on its publishing lifetime.
                    publisher.publication = item
            self._pending_counts[(slug, task_id)] += 1
            if metadata is None or delivery is not None:
                marker = delivery.pending_key if delivery is not None else None
                self._pending_deliveries[slug, task_id, marker] += 1
            self._ready.set()
            if (slug, task_id) in self._native_publication_puts:
                self._native_publication_puts[(slug, task_id)] = True

    def publish_recovery(self, receipt_lock: Any, publish: Callable[[], bool]) -> bool:
        """Enter the receipt fence on the bound loop, never wait inside it."""
        return self.on_publication_loop(publish, receipt_lock)

    def on_publication_loop(self, publish: Callable[[], bool], receipt_lock: Any = None) -> bool:
        """Dispatch before taking any receipt, roster or DB lock."""
        loop = self._publication_loop
        try:
            current = asyncio.get_running_loop()
        except RuntimeError:
            current = None
        if loop is None:
            return publish()
        if current is loop:
            if receipt_lock is None:
                return publish()
            if not receipt_lock.acquire(blocking=False):
                return False
            try:
                return publish()
            finally:
                receipt_lock.release()
        result = Future()

        def deliver() -> None:
            if result.cancelled():
                return
            if receipt_lock is not None and not receipt_lock.acquire(blocking=False):
                loop.call_later(0.01, deliver)
                return
            try:
                if result.set_running_or_notify_cancel():
                    try:
                        result.set_result(publish())
                    except BaseException as exc:
                        result.set_exception(exc)
            finally:
                if receipt_lock is not None:
                    receipt_lock.release()

        loop.call_soon_threadsafe(deliver)
        try:
            return result.result(timeout=PUBLICATION_TIMEOUT_SECONDS)
        except TimeoutError:
            if result.cancel():
                return False
            # Already entered the bounded synchronous effect. Its actual
            # outcome, not cancellation of a waiter, retires this publication.
            return result.result()

    def _publish_on_loop(
        self, loop: asyncio.AbstractEventLoop, publish: Callable[[], None],
        outcomes: list[Future] | None,
    ) -> None:
        """Return the real raw-put outcome, or refuse before any insertion.

        The admission mutex serializes timeout refusal with the entire raw put
        and its receipt. It never covers DB work or an external publisher, and
        is never held during the loop wait. Thus a DB writer can refuse a queued
        callback without releasing its claim reservation or allowing a late put.
        """
        owner = _publication_owner.get()
        if owner is not None:
            owner.send(loop, publish, time.monotonic() + PUBLICATION_TIMEOUT_SECONDS)
            return
        done: Future = Future()
        if outcomes is not None:
            outcomes.append(done)  # retain before even an uncertain submission

        def put() -> None:
            with self._admission_lock:
                if done.done():
                    return  # A timeout already positively refused this put.
                try:
                    publish()
                except BaseException as exc:
                    done.set_exception(exc)
                else:
                    done.set_result(None)

        # If submission itself raises, preserve the original uncertain receipt:
        # the callback might still run. Only this wait's timeout can refuse it.
        loop.call_soon_threadsafe(put)
        try:
            done.result(timeout=PUBLICATION_TIMEOUT_SECONDS)
        except TimeoutError:
            with self._admission_lock:
                if not done.done():
                    done.set_exception(TimeoutError("task_queue_publication_timeout"))
                # Raw put + receipt are one critical section. A concurrent put
                # either completed with its real outcome, or cannot run later.
                done.result(timeout=0)

    def put_nowait(self, slug: str, task_id: str, *, metadata: dict | None = None) -> None:
        self.enqueue(slug, task_id, metadata=metadata)

    def enqueue_if_absent(
        self,
        slug: str,
        task_id: str,
        *,
        metadata: dict | None = None,
        publisher: Callable[[], None] | None = None,
        _put_outcomes: Callable[[], tuple[Future, ...]] | None = None,
    ) -> bool:
        """Publish only when this task has no reservation or pending item.

        This is a narrow producer-selected boundary, not global coalescing:
        ordinary ``enqueue`` and ``put_nowait`` remain non-deduplicating.
        ``publisher`` lets generation-aware producers retain their existing
        classification and metadata logic.  Admission first claims an
        in-memory reservation under the queue lock, then invokes that external
        callback without the lock: DB-aware publishers must never participate
        in a queue-lock/DB-lock cycle.  Concurrent bounded producers observe
        the reservation and lose until publication succeeds or refuses.  The
        reservation is released after a returned publisher outcome. An
        uncertain attachment loop submission retains this SAME reservation;
        only the actual put's positive retirement can qualify its release.
        A successful insertion remains owned by the pending count until the
        same locked dequeue operation, so a later qualifying wake is admitted.
        """
        if not self._reserve_bounded_enqueue(slug, task_id):
            return False
        key = slug, task_id
        native_puts: list[Future] = []
        token = _native_publication_puts.set(native_puts)
        try:
            if publisher is None:
                self.enqueue(slug, task_id, metadata=metadata)
            else:
                publisher()
            with self._admission_lock:
                return self._pending_counts[key] > 0
        finally:
            # The generation publisher can record/catch a raw-put exception.
            # Its return therefore cannot retire an uncertain loop submission.
            # Observe the SAME per-call outcomes even on that caught-error path;
            # cancellation is never callback retirement. No late retry/clearance.
            _native_publication_puts.reset(token)
            outcomes = (*native_puts, *(_put_outcomes() if _put_outcomes is not None else ()))
            if all(done.done() and not done.cancelled() for done in outcomes):
                self._release_bounded_enqueue(key)
            elif owner := _publication_owner.get():
                owner.deferred.append((self, key))

    def _reserve_bounded_enqueue(self, slug: str, task_id: str, *, track_put: bool = False) -> bool:
        key = slug, task_id
        with self._admission_lock:
            if self._stopping:
                logger.warning(
                    "task queue is stopping; refusing %s/%s", slug, task_id,
                )
                return False
            if self._pending_counts[key]:
                # The original delivery may now be due. Refuse the duplicate
                # as before, but let the pump re-read eligibility. Before
                # startup the pump's first pass already covers pending work.
                if self._worker_tasks and not self._rediscovery_scheduled:
                    loop = self._worker_tasks[0].get_loop()
                    try:
                        loop.call_soon_threadsafe(self._notify_rediscovery)
                    except RuntimeError:
                        logger.exception("task pump rediscovery wake failed")
                    else:
                        self._rediscovery_scheduled = True
                return False
            if key in self._admission_reservations:
                return False
            self._admission_reservations.add(key)
            if track_put:
                self._native_publication_puts[key] = False
            return True

    def _notify_rediscovery(self) -> None:
        with self._admission_lock:
            self._rediscovery_scheduled = False
            if not self._stopping and self._pending_counts:
                self._ready.set()

    def _release_bounded_enqueue(self, key: tuple[str, str]) -> None:
        with self._admission_lock:
            self._admission_reservations.discard(key)
            self._native_publication_puts.pop(key, None)

    async def _enqueue_if_absent_native(
        self, slug: str, task_id: str, *, publisher: Callable[[], Awaitable[str]],
    ) -> bool:
        """Same bounded reservation for the joined native deferred-work publisher."""
        if not self._reserve_bounded_enqueue(slug, task_id, track_put=True):
            return False
        key = slug, task_id
        retired = True
        try:
            await publisher()
            with self._admission_lock:
                return self._native_publication_puts[key]
        except BaseException as exc:
            # A private native submission/bridge failure retains the actual
            # service owner. Do not release this SAME reservation underneath
            # an uncertain publisher. Ordinary returned failures still release.
            retired = not BaseException.__getattribute__(exc, "__dict__").get(
                "_team_move_native_unretired", False,
            )
            raise
        finally:
            if retired:
                self._release_bounded_enqueue(key)

    @staticmethod
    async def _heartbeat(work: _NativeWork) -> None:
        """Keep attribution on the captured attachment until native return."""
        slug, task_id, _metadata = work.item
        loop = asyncio.get_running_loop()

        def tick(returned: threading.Event) -> None:
            try:
                work.call("heartbeat", slug, task_id, work.owner)()
            except Exception:
                logger.exception("heartbeat for %s/%s failed", slug, task_id)
            finally:
                returned.set()

        while True:
            returned = threading.Event()
            work.tick_returned = False
            try:
                future = loop.run_in_executor(None, tick, returned)
                cancellation = None
                # Normal teardown also cancels this coroutine. Join the same
                # native tick, without treating this as consumer abandonment.
                while not future.done():
                    try:
                        await asyncio.shield(future)
                    except asyncio.CancelledError as exc:
                        cancellation = exc
                future.result()
                if cancellation is not None:
                    raise cancellation
            finally:
                work.tick_returned = returned.is_set()
                if not work.tick_returned:
                    work.failures.append(RuntimeError("native_heartbeat_return_unknown"))
            await asyncio.sleep(HEARTBEAT_INTERVAL_SECONDS)

    @staticmethod
    async def _join_native(work: _NativeWork, future: asyncio.Future) -> object:
        # Only this lifetime owns native futures. Consumer/stop cancellation
        # never reaches them. Even loop-shutdown cancellation must not abandon
        # an already submitted future or its SAME-owner retirement.
        while True:
            try:
                return await asyncio.shield(future)
            except asyncio.CancelledError:
                work.abandoned = True
                if future.done():
                    # Observe cancellation of the wrapper OR CancelledError
                    # raised by the native callable itself. Neither is a
                    # successful retirement; do not spin on a done future.
                    return future.result()

    @staticmethod
    async def _start_runner() -> ThreadPoolExecutor | None:
        # submit can enqueue its callable BEFORE Thread.start raises. Only
        # submit a no-op until we know the private thread exists. Even a late
        # start in a discarded executor can never run a delivery.
        runner = ThreadPoolExecutor(max_workers=1, thread_name_prefix="task-run")
        try:
            runner.submit(lambda: None)
        except (RuntimeError, OSError):
            runner.shutdown(wait=False)
            # Keep the FIFO head pending. Don't spin on producer wakeups.
            await asyncio.sleep(.1)
            return None
        return runner

    def _submit(self, dispatcher: _Dispatcher, item: _QueueItem,
                runner: ThreadPoolExecutor | None = None) -> _NativeWork | None:
        # Submission and org close/preflight are synchronous on the event loop.
        # Register before submitting any dispatcher callback or awaiting.
        if self._stopping:
            return None
        attachment_reader = getattr(dispatcher, "task_attachment", None)
        attachment = attachment_reader(item[0]) if attachment_reader else None
        if attachment_reader is not None and attachment is None:
            return None
        work = _NativeWork(dispatcher, item, attachment, runner)
        with self._admission_lock, self._native_lock:
            if self._stopping or attachment is not None and not attachment._acquire_native_task(work):
                return None
            if observation := self._join_observations.get((item[0], item[1])):
                observation.stamp = object()
            if attachment is not None and item[2] is None:
                # The loop has not yielded since tracked removal. Keep the
                # actual older lifetimes even if they retire before selection.
                work.overlap = tuple(w for w in self._native_work
                                     if w.attachment is attachment and w is not self._scope_read)
            self._native_work.add(work)
        work.task = asyncio.create_task(self._run_owned(work))

        def shutdown(_task: asyncio.Task) -> None:
            if work.runner is not None:
                work.runner.shutdown(wait=False)

        work.task.add_done_callback(shutdown)
        return work

    async def _run_owned(self, work: _NativeWork) -> None:
        loop = asyncio.get_running_loop()
        slug, task_id, metadata = work.item
        hb = None
        submitting_run = False
        t0 = time.monotonic()
        try:
            # Direct consumers already own a removed item. Keep that same
            # attachment across startup retries, before preparing an owner.
            while work.runner is None and not self._stopping and not work.abandoned:
                work.runner = await self._start_runner()
            if self._stopping or work.abandoned:
                return
            runner = work.runner
            admission = getattr(work.dispatcher, "task_admission_allowed", None)
            if admission is not None:
                allowed = loop.run_in_executor(runner, work.call("task_admission_allowed", slug, task_id, metadata))
                if not await self._join_native(work, allowed) or work.abandoned or self._stopping:
                    return
            if getattr(work.dispatcher, "worker_started", None) is not None:
                work.preparation = loop.run_in_executor(
                    runner, work.call("worker_started", slug, task_id),
                )
                work.owner = await self._join_native(work, work.preparation)
            # Late preparation after cancellation must retire its returned
            # owner, without launching another native run during shutdown.
            if not self._stopping and not work.abandoned:
                hb = asyncio.create_task(self._heartbeat(work))
                if work.overlap and getattr(work.dispatcher, "select_join", None) is not None:
                    selection = loop.run_in_executor(runner, work.call("select_join", task_id, work.overlap))
                    work.selected = await self._join_native(work, selection)
                    work.overlap = ()
                    if work.selected is not None:
                        if not work.selected.join_owner:
                            return
                        pending = work.selected.join_pending
                        for producer, release in pending:
                            if release is None and producer.publication is not work.item:
                                return
                            # Await only older deliveries. No thread or native
                            # lock is held, including on the last free slot.
                            await self._join_native(work, producer.task)
                        if any(producer.failures or producer.released != release or not producer.tick_returned
                               or producer.attachment is not work.attachment
                               or release is None and (producer.publication is not work.item
                                   or producer.invocation is not None or producer.run is None
                                   or not producer.run.done() or producer.run.cancelled() or producer.run.exception())
                               or producer in self._native_work or producer in work.attachment._native_task_users
                               for producer, release in pending):
                            raise RuntimeError("native_join_retirement_unconfirmed")
                        work.selected.join_pending = ()
                    if work.abandoned or self._stopping:
                        return
                # Reuse the proven worker through retirement. Long host waits
                # cannot borrow the loop pool needed by replies.
                submitting_run = True
                work.run = loop.run_in_executor(runner, work.dispatch)
                submitting_run = False
                await self._join_native(work, work.run)
        except BaseException as exc:
            work.failures.append(exc)
            logger.exception("native task %s/%s failed; retaining close barrier", slug, task_id)
        finally:
            work.overlap = ()
            if hb is not None:
                hb.cancel()
                # Join teardown independently of repeated lifetime cancellation.
                outcome, = await self._join_native(work, asyncio.gather(hb, return_exceptions=True))
                if isinstance(outcome, BaseException) and not isinstance(outcome, asyncio.CancelledError):
                    work.failures.append(outcome)
            # A failed run still genuinely returned and can retire its owner;
            # cancellation of its future is NOT that proof. Retain failures
            # even when worker_finished succeeds; never infer settlement.
            returned = not submitting_run and (
                work.run is None or (work.run.done() and not work.run.cancelled())
            )
            if work.owner is not None and returned and work.tick_returned:
                try:
                    work.retirement = loop.run_in_executor(
                        runner, work.dispatcher.worker_finished, slug, task_id, work.owner,
                    )
                    await self._join_native(work, work.retirement)
                except BaseException as exc:
                    work.failures.append(exc)
                    logger.exception("native retirement %s/%s failed; retaining close barrier", slug, task_id)
            if not work.failures:
                with self._admission_lock, self._native_lock:
                    if work.attachment is not None:
                        work.attachment._release_native_task(work)
                    self._native_work.remove(work)
                self._queue.task_done()
            if self._metrics_registry is not None:
                self._metrics_registry.record_loop_tick(
                    "run_step_worker", 0, time.monotonic() - t0,
                )

    async def _consume(self, dispatcher: _Dispatcher, item: _QueueItem) -> None:
        work = self._submit(dispatcher, item)
        if work is None:
            self._queue.task_done()
            return
        try:
            await asyncio.shield(work.task)
        except asyncio.CancelledError:
            work.abandoned = True
            raise

    async def _read_scope(self, dispatcher: _Dispatcher, item: _QueueItem,
                          runner: ThreadPoolExecutor) -> tuple[str, str] | None:
        """Borrow the proven runner while the delivery is still pending."""
        reader = getattr(dispatcher, "task_dispatch_scope", None)
        if reader is None:
            return None
        slug, key, metadata = item
        attachment = dispatcher.task_attachment(slug)
        work = _NativeWork(dispatcher, item, attachment, runner, task=asyncio.current_task())
        with self._admission_lock, self._native_lock:
            if self._stopping or attachment is None or not attachment._acquire_native_task(work):
                return None
            self._scope_read = work
            self._native_work.add(work)
        try:
            work.preparation = asyncio.get_running_loop().run_in_executor(
                runner, partial(reader, slug, key, metadata, attachment=attachment))
            result = await self._join_native(work, work.preparation)
        except Exception:
            # Failed lookups supply no scope. A missing submission receipt
            # cannot release the attachment or certify a clean shutdown.
            if work.preparation is None:
                raise
            logger.warning("task scope unavailable for %s/%s", slug, key)
            result = None
        finally:
            if work.preparation is not None and not work.preparation.cancelled():
                with self._admission_lock, self._native_lock:
                    attachment._release_native_task(work)
                    self._native_work.remove(work)
                    self._scope_read = None
        if work.abandoned:
            raise asyncio.CancelledError
        return result if dispatcher.task_attachment(slug) is attachment else None

    async def _worker_loop(self, dispatcher: _Dispatcher, admission: AdmissionController) -> None:
        def retired(work: _NativeWork, _task: asyncio.Task) -> None:
            if work not in self._native_work:
                admission.retire_task(work.item)
                self._ready.set()

        runner = None
        try:
            while not self._stopping:
                self._ready.clear()
                with self._admission_lock:
                    selection = None if self._queue.empty() else admission.task_candidates()
                    if selection is not None:
                        scopes, confirmed_only = selection
                        held = {s.org for s in scopes if s.kind == "org"}
                        index = self._queue.first_eligible(held)
                if selection is None or index is None:
                    await self._ready.wait()
                    continue
                if runner is None:
                    runner = await self._start_runner()
                    if runner is None:
                        continue

                # Only narrow causes require a dispatch read. Never infer a
                # session from the queue key. Unknown items can still follow
                # ordinary preparation, but cannot claim a confirmed turn.
                narrow = {s.org for s in scopes if s.kind in ("agent", "session")}
                candidate = self._queue._queue[index]
                if candidate[0] in narrow:
                    blocked = {(s.org, s.agent_id, s.logical_id) for s in scopes}
                    # The pump is the only consumer. Native publishers may
                    # append while we await, so iterate stable references.
                    for index, candidate in enumerate(tuple(self._queue._queue)):
                        slug = candidate[0]
                        if slug in held:
                            continue
                        if slug not in narrow:
                            break
                        identity = await self._read_scope(dispatcher, candidate, runner)
                        if self._stopping:
                            return
                        if identity is None:
                            if not confirmed_only:
                                break
                        elif ((slug, identity[0], None) not in blocked
                              and (slug, *identity) not in blocked):
                            break
                    else:
                        await self._ready.wait()
                        continue

                def dequeue(current: frozenset[AdmissionScope], require_identity: bool) -> _QueueItem | None:
                    if (current != scopes or require_identity != confirmed_only
                            or index >= self._queue.qsize() or self._queue._queue[index] is not candidate):
                        return None
                    return self._queue._get(index)

                with self._admission_lock:
                    item = None if self._stopping else admission.take_task(dequeue)
                if item is None:
                    # Re-select on changed coverage or capacity. A wake which
                    # arrived during the native read must not be lost.
                    continue
                # No await between removal and native registration. The
                # queue-owned task survives cancellation of this pump.
                work = self._submit(dispatcher, item, runner)
                if work is None:
                    runner.shutdown(wait=False)
                    self._queue.task_done()
                    admission.retire_task(item)
                else:
                    work.task.add_done_callback(partial(retired, work))
                runner = None
                await asyncio.sleep(0)
        finally:
            if runner is not None:
                runner.shutdown(wait=False)

    def start_workers(self, dispatcher: _Dispatcher, n: int = 6, *,
                      admission: AdmissionController | None = None) -> None:
        if admission is None:
            from runtime.orchestrator.host_supervisor import AdmissionController
            admission = AdmissionController(cap=n)
        loop = asyncio.get_running_loop()
        admission.bind_workers(n, lambda: loop.call_soon_threadsafe(self._ready.set))
        self._workers = admission
        self._worker_tasks.append(asyncio.create_task(self._worker_loop(dispatcher, admission)))

    def is_running(self) -> bool:
        with self._admission_lock:
            return bool(self._native_work) or any(not t.done() for t in self._worker_tasks)

    def pending_slugs(self) -> set[str]:
        """Snapshot slugs with queued items or unretired native work.

        Read-only; used by the portability preflight quiescence check as
        defense-in-depth on top of the DB nonterminal-task predicate. The
        queue-owned pending counts are read under the admission lock. Native
        obligations remain visible even after a consumer/task became terminal.
        """
        with self._admission_lock:
            return {
                slug for (slug, _task_id), count in self._pending_counts.items()
                if count > 0
            } | {work.item[0] for work in self._native_work}

    def close_admission(self) -> None:
        with self._admission_lock, self._native_lock:
            self._stopping = True
            if self._workers is not None:
                self._workers.close_workers()

    def assert_native_idle(self) -> None:
        with self._admission_lock:
            if self._native_work:
                raise RuntimeError("native_task_drain_incomplete")

    async def _drain(self) -> None:
        for task in self._worker_tasks:
            task.cancel()
        # This join is itself queue-owned, never canceled by stop's waiter.
        # Shield both groups even if shutdown directly cancels the drain task.
        workers_done = asyncio.gather(*self._worker_tasks, return_exceptions=True)
        while not workers_done.done():
            try:
                await asyncio.shield(workers_done)
            except asyncio.CancelledError:
                pass
        workers_done.result()
        native_done = asyncio.gather(
            *(work.task for work in self._native_work), return_exceptions=True,
        )
        while not native_done.done():
            try:
                await asyncio.shield(native_done)
            except asyncio.CancelledError:
                pass
        native_done.result()
        self.assert_native_idle()

    async def stop(self, *, timeout: float = 5.0) -> None:
        self.close_admission()
        if self._stop_task is None:
            self._stop_task = asyncio.create_task(self._drain())
            # Observe a late error after timeout without dropping its owned
            # task or the native obligations. No DB work lives in callbacks.
            self._stop_task.add_done_callback(self._observe_drain)
        deadline = asyncio.get_running_loop().time() + max(0.0, timeout)
        cancellation = None
        while not self._stop_task.done():
            remaining = deadline - asyncio.get_running_loop().time()
            if remaining <= 0:
                raise TimeoutError("native_task_drain_incomplete")
            try:
                done, _pending = await asyncio.wait(
                    [self._stop_task],
                    timeout=remaining,
                )
                if not done:
                    raise TimeoutError("native_task_drain_incomplete")
            except asyncio.CancelledError as exc:
                cancellation = cancellation or exc
                # Keep the same deadline and owned join on repeated cancel.
        self._stop_task.result()
        if cancellation is not None:
            raise cancellation

    @staticmethod
    def _observe_drain(task: asyncio.Task) -> None:
        if task.cancelled():
            logger.error("native task drain canceled; close barrier retained")
        elif task.exception() is not None:
            logger.error("native task drain incomplete: %r", task.exception())

    async def drain_sync(self, dispatcher: _Dispatcher) -> None:
        # Retained alternative entrypoint: use exactly the same owned native
        # submission/retirement as the worker pool, including cancellation.
        while not self._stopping and not self._queue.empty():
            await self._consume(dispatcher, self._queue.get_nowait())
