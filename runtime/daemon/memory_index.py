"""Per-attachment Memory indexing. No task launch or automatic recovery sends."""
from __future__ import annotations

import asyncio
import contextvars
from collections import deque
from contextlib import ExitStack, asynccontextmanager
from dataclasses import dataclass, replace
import hashlib
import secrets
import threading
import time
from typing import Any, AsyncIterator, Callable, Literal, TypeVar

from fastapi import Request
from pydantic import BaseModel

from runtime.daemon import paths
from runtime.daemon.org_state import OrgState
from runtime.infrastructure import memory_consent as authority
from runtime.infrastructure import memory_index as files
from runtime.infrastructure.async_work import joined_thread
from runtime.infrastructure.learnings_store import MemoryItem, MemoryStore
from runtime.infrastructure.memory_consent import ConsentError
from runtime.infrastructure.memory_embeddings import EmbeddingError, destination, embed

MAX_BATCHES = 64
MAX_CONCURRENT = 4
_T = TypeVar("_T")


class Progress(BaseModel):
    agent: str
    connection: authority.Connection
    usable: int
    failed: int
    pending: int
    unfinished: int
    stale: int
    stopped: bool
    issue: str | None
    eligible: int = 0
    skipped: int = 0
    charge_warning: bool = True
    proof: str | None = None
    retry_proof: str | None = None


@dataclass
class Attempt:
    agent: str
    grant: str
    identifier: str
    token: str
    timed_out: bool = False


@dataclass
class Write:
    stamp: authority.Stamp
    predecessors: frozenset[authority.Stamp]
    created: bool
    # Only reconciliation may stand in for a discarded ledger row.
    enrolled: tuple[authority.Stamp, str | None] | None = None
    retired: tuple[authority.Stamp, str] | None = None

    def predecessor(self, record: files.Record | None) -> tuple[authority.Stamp, str | None] | None:
        if record is None:
            return self.enrolled
        if record.state == "unfinished" or record.stamp not in self.predecessors:
            return None
        return record.stamp, record.attempt if record.state == "pending" else None

    def continues(self, record: files.Record | None, active: set[str]) -> bool:
        prior = self.predecessor(record)
        return prior is not None and (prior[1] is None or prior[1] in active or prior == self.retired)


def _matches(record: files.Record, note: files.Note | None) -> bool:
    return note is not None and (note.revision, note.stamp) == (record.revision, record.stamp)


def _target(scope: files.Scope):
    connection = scope.consent.connection
    target = destination(**connection.model_dump(exclude_none=True, exclude={"version", "dimensions"}))
    return replace(target, width=connection.dimensions)


def _read(scope: files.Scope, only: set[str] | None | Literal["tracked"]
          ) -> tuple[dict[str, files.Note], int, authority.Inventory, set[str] | None]:
    # Only controls need to inspect the full tracked set. This copy never
    # becomes a writer. If the set changes we must repeat the scan.
    if only == "tracked":
        only = set(scope.load().records)
    bearer = paths.read_token()
    if not bearer:
        raise ConsentError("unauthorized", 401)
    return (*scope.notes(bearer, only), only)


def _selection(scope: files.Scope, ledger: files.Ledger, notes: dict[str, files.Note],
               active: set[str], history: bool) -> dict[str, tuple[str, authority.Stamp]]:
    dirty = False
    for mid, record in list(ledger.records.items()):
        if not _matches(record, notes.get(mid)):
            scope.discard(record)
            del ledger.records[mid]
            dirty = True
            continue
        work = record.work
        if work.state == "pending" and work.attempt not in active:
            scope.discard(work)
            work.state, work.issue = "unfinished", "interrupted"
            dirty = True
        if record.state == "usable" and scope.vector(record) is None:
            record.state, record.issue = "stale", "reindex"
            dirty = True
    if dirty:
        scope.save(ledger)
    # Never fold retries, pending sends or existing successes into a new
    # history selection. Stale vectors need their own explicit reindex.
    selected = {}
    for mid, note in notes.items():
        existing = ledger.records.get(mid)
        if existing and existing.replacement and existing.work.state != "unfinished":
            continue
        state = existing.state if existing else None
        if state in ((None, "unfinished") if history else ("usable", "stale")):
            selected[mid] = (note.revision, note.stamp)
    return selected


def _report(scope: files.Scope, ledger: files.Ledger, issue: str | None) -> Progress:
    states = [r.state for r in ledger.records.values()]
    states.extend(r.replacement.state for r in ledger.records.values() if r.replacement)
    failures = sorted(r.work.attempt for r in ledger.records.values() if r.work.state == "failed")
    retry = hashlib.sha256("".join(failures).encode()).hexdigest() if failures else None
    return Progress(agent=scope.agent, connection=scope.consent.connection, retry_proof=retry,
                    usable=states.count("usable"), pending=states.count("pending"),
                    unfinished=states.count("unfinished"), failed=states.count("failed"),
                    stale=states.count("stale"), stopped=ledger.stopped,
                    issue=issue or next((r.work.issue for r in ledger.records.values() if r.work.issue), None))


class Index:
    def __init__(self, org: OrgState) -> None:
        self.org = org
        self.lock = asyncio.Lock()
        self.slots = asyncio.Semaphore(MAX_CONCURRENT)
        self.readers = asyncio.Semaphore(MAX_CONCURRENT)
        # Serialize local screenings with each other, never with revocation.
        # The store also takes its exclusive file lease on a read.
        self.screening = asyncio.Lock()
        self.tasks: dict[asyncio.Task, deque[Attempt]] = {}
        self.previews: dict[str, tuple] = {}
        self.writes: dict[tuple[str, str, str], Write] = {}
        self.issues: dict[str, str] = {}
        self.recovered = False
        self.closing = False

    async def recover(self, current: authority.Consent | None) -> None:
        """Called under the index lock after a grant change and at first access."""
        self.recovered = False
        live = {grant.id for grant in current.grants.values()} if current else set()
        self.previews.clear()
        self.writes = {k: v for k, v in self.writes.items() if k[1] in live}
        self.issues = {k: v for k, v in self.issues.items() if k in live}
        await joined_thread(files.purge, self.org.root, current)
        self.recovered = True

    async def read(self, operation: Callable[..., _T], *args: Any) -> _T:
        # A caller deadline cannot cancel an OS read. Charge the native
        # operation until it actually returns, even after a timeout, so a
        # stalled service cannot exhaust the executor with abandoned reads.
        def retired(future: asyncio.Future) -> None:
            self.readers.release()
            if not future.cancelled():
                future.exception()

        await self.readers.acquire()
        try:
            work = asyncio.get_running_loop().run_in_executor(None, operation, *args)
        except BaseException:
            self.readers.release()
            raise
        work.add_done_callback(retired)
        return await asyncio.shield(work)

    async def lookup(self, agent: str, grant: str | None = None) -> files.Scope:
        return await self.read(files.open_scope, self.org.root, agent, grant)

    @asynccontextmanager
    async def access(self, agent: str, grant: str | None = None, *,
                     expected: bytes | None = None) -> AsyncIterator[files.Scope]:
        # Stop and invalidation need no content scan.
        for _ in range(2):
            async with asyncio.timeout(1):
                scope = await self.lookup(agent, grant)
            if expected is not None and scope.sealed != expected:
                raise ConsentError("stale_revision")
            async with self.lock:
                if await asyncio.to_thread(authority.snapshot, self.org.root) == scope.sealed:
                    yield scope
                    return
            grant = scope.grant.id
        raise ConsentError("stale_revision")

    @asynccontextmanager
    async def screened(self, daemon: Any, agent: str, grant: str | None,
                       only: set[str] | None | Literal["tracked"], *, expected: bytes | None = None
                       ) -> AsyncIterator[tuple[files.Scope, files.Ledger, dict[str, files.Note], int, authority.Inventory]]:
        # A slow key or Org Secrets probe owns neither the review nor the
        # index writer. Discard its entire observation on cancellation.
        for attempt in range(2):
            async with asyncio.timeout(1):
                scope = await self.lookup(agent, grant)
            if expected is not None and scope.sealed != expected:
                raise ConsentError("stale_revision")
            grant = scope.grant.id
            async with self.screening:
                try:
                    # Full controls already have the route deadline. A
                    # single-note background read needs its own budget.
                    async with asyncio.timeout(1 if isinstance(only, set) else None):
                        notes, skipped, inventory, scanned = await self.read(_read, scope, only)
                except ConsentError as exc:
                    if attempt or exc.code != "history_unavailable":
                        raise
                    continue
                async with self.lock:
                    if await asyncio.to_thread(authority.snapshot, self.org.root) != scope.sealed:
                        continue
                    # Never write back the speculative ledger. Stop, eager
                    # invalidation or a bystander may have won in between.
                    ledger = await asyncio.to_thread(scope.load_existing)
                    if ledger is None:
                        # A poll can remove the last row, never the ledger.
                        # Drop that proof before any writer can recreate it.
                        for (owner, permit, _), receipt in self.writes.items():
                            if (owner, permit) == (agent, grant):
                                receipt.enrolled = None
                        ledger = files.Ledger()
                    if only == "tracked" and scanned != ledger.records.keys():
                        continue
                    try:
                        await self.validate(daemon, scope, inventory)
                    except ConsentError as exc:
                        if attempt or exc.code != "history_unavailable":
                            raise
                        continue
                    yield scope, ledger, notes, skipped, inventory
                    return
        raise ConsentError("stale_revision")

    async def validate(self, daemon, scope: files.Scope, inventory: authority.Inventory) -> None:
        # No OS service, full reads, pool joins, fsync or HTTP inside these gates.
        if self.closing:
            raise ConsentError("org_unavailable")
        async with asyncio.timeout(.25):
            async with self.org.teams_lock, self.org.db_lock:
                if scope.agent not in self.org.teams.all_agents():
                    raise ConsentError("unknown_agent")
                await asyncio.to_thread(authority.check_inventory, inventory)
                with daemon.capture_orgs((self.org.slug,), original=self.org):
                    if daemon.is_idle or self.org._runner_admission_closed:
                        raise ConsentError("org_unavailable")

    def active(self, *, include_timeouts: bool = False) -> set[str]:
        return {item.token for task, batch in self.tasks.items()
                if not task.done() and not task.cancelling() for item in batch
                if include_timeouts or not item.timed_out}

    def reconcile_writes(self, scope: files.Scope, ledger: files.Ledger,
                         notes: dict[str, files.Note], active: set[str]) -> None:
        # Only the loop touches live receipts. Transfer proof of enrollment,
        # never a vector or credit, before _selection evicts a stale record.
        for mid, record in ledger.records.items():
            key = scope.agent, scope.grant.id, mid
            receipt = self.writes.get(key)
            note = notes.get(mid)
            if receipt is None or _matches(record, note):
                continue
            if note and note.stamp == receipt.stamp and receipt.continues(record, active):
                receipt.enrolled = receipt.predecessor(record)
            else:
                self.writes.pop(key, None)

    async def control(self, daemon: Any, agent: str, operation: str, proof: str | None,
                      mode: Literal["history", "reindex"], expected: bytes) -> Progress:
        if operation in ("stop", "cancel"):
            # Fence pending work before waiting for a fresh progress report.
            async with self.access(agent, expected=expected) as scope:
                self.previews.pop(agent, None)
                if operation == "stop":
                    self.writes = {k: v for k, v in self.writes.items() if k[0] != agent}
                    ledger = await asyncio.to_thread(scope.load)
                    for record in ledger.records.values():
                        if record.work.state == "pending":
                            record.work.state, record.work.issue = "unfinished", None
                    ledger.stopped = True
                    await joined_thread(scope.save, ledger)
        history = operation in ("preview", "start") and mode == "history"
        async with self.screened(daemon, agent, None, None if history else "tracked", expected=expected) as read:
            scope, ledger, notes, skipped, inventory = read
            if not self.recovered:
                await self.recover(scope.consent)
                await self.validate(daemon, scope, inventory)
            grant = scope.grant.id
            if self.writes:
                self.reconcile_writes(scope, ledger, notes, self.active())
            # Progress must still let a settling timeout record its failure.
            active = self.active(include_timeouts=True)
            selected = await joined_thread(_selection, scope, ledger, notes, active, history)
            await self.validate(daemon, scope, inventory)
            result = _report(scope, ledger, self.issues.get(grant))
            if operation == "preview":
                self.previews.pop(agent, None)
                result.eligible, result.skipped = len(selected), skipped
                if selected:
                    result.proof = secrets.token_hex(32)
                    self.previews[agent] = (result.proof, grant, mode, selected, time.monotonic() + 300)
            elif operation in ("start", "retry"):
                if operation == "start":
                    old = self.previews.pop(agent, None)
                    if (not selected or not old or old[:4] != (proof, grant, mode, selected)
                            or time.monotonic() >= old[4]):
                        raise ConsentError("stale_preview")
                    ledger.stopped = False
                else:
                    # A second click must not retry a failure of the first retry.
                    if proof != result.retry_proof:
                        return result
                    selected = {mid: (r.revision, r.stamp) for mid, r in ledger.records.items()
                                if r.work.state == "failed"}
                if selected:
                    await self.enqueue(daemon, scope, ledger, {mid: notes[mid] for mid in selected})
                    result = _report(scope, ledger, None)
            return result

    async def enqueue(self, daemon, scope: files.Scope, ledger: files.Ledger,
                      notes: dict[str, files.Note]) -> None:
        if self.closing or len(self.tasks) >= MAX_BATCHES:
            raise ConsentError("queue_full")
        batch: deque[Attempt] = deque()
        for mid, note in notes.items():
            token = secrets.token_hex(16)
            previous = ledger.records.get(mid)
            if previous and previous.state in ("usable", "stale") and _matches(previous, note):
                # Do not transfer credit to the speculative attempt. The
                # old vector stays bound to its own name until commit.
                previous.replacement = files.Work(attempt=token)
            else:
                if previous:
                    await joined_thread(scope.discard, previous)
                ledger.records[mid] = files.Record(revision=note.revision, stamp=note.stamp, attempt=token)
            batch.append(Attempt(scope.agent, scope.grant.id, mid, token))
        await joined_thread(scope.save, ledger)
        self.issues.pop(scope.grant.id, None)
        # Persist the whole reviewed set before starting. A cold process has
        # no task handle and treats every unfinished attempt as interrupted.
        task = asyncio.create_task(self.run(daemon, batch), context=contextvars.Context())
        self.tasks[task] = batch
        task.add_done_callback(self.tasks.pop)

    def retire_obsolete(self, item: Attempt, record: files.Record | None) -> None:
        # Only the actual pending predecessor can leave this evidence, and
        # only on its live audited successor. Admission screens it afresh.
        receipt = self.writes.get((item.agent, item.grant, item.identifier))
        if receipt is not None:
            prior = receipt.predecessor(record)
            if prior and prior[1] == item.token and item.token in self.active():
                receipt.retired = (prior[0], item.token)

    @asynccontextmanager
    async def current(self, daemon: Any, item: Attempt) -> AsyncIterator[
        tuple[files.Scope, files.Ledger, files.Record, files.Note, authority.Inventory] | None
    ]:
        async with self.screened(daemon, item.agent, item.grant, {item.identifier}) as read:
            scope, ledger, notes, _, inventory = read
            record = ledger.records.get(item.identifier)
            note = notes.get(item.identifier)
            if not record or record.work.attempt != item.token or not _matches(record, note):
                if note and not item.timed_out:
                    self.retire_obsolete(item, record)
                yield None
            elif record.work.state != "pending":
                raise ConsentError("stopped")
            else:
                try:
                    yield scope, ledger, record, note, inventory
                except ConsentError as exc:
                    # The edit may also win after screening, during staging.
                    # Keep the final fence failure and discard the old result.
                    if exc.code == "history_unavailable" and not item.timed_out:
                        self.retire_obsolete(item, record)
                    raise

    async def commit(self, daemon, scope: files.Scope, inventory: authority.Inventory, *,
                     write: Callable[[], None] | None = None, rename: Callable[[], None] | None = None) -> None:
        # Preparation, OS lookup, file syncs and network waits are outside
        # these gates. The index lock already excludes consent and Stop.
        deadline = time.monotonic() + .25

        decision = threading.Lock()
        aborted = renaming = False

        def check() -> None:
            nonlocal renaming
            if time.monotonic() >= deadline:
                raise TimeoutError
            lease.enter_context(scope.fence(inventory))
            if rename is not None:
                with decision:
                    if aborted or time.monotonic() >= deadline:
                        raise TimeoutError
                    renaming = True
                try:
                    rename()
                finally:
                    lease.close()

        with ExitStack() as lease, ExitStack() as gates:
            async with asyncio.timeout(.25):
                for gate in (self.org.teams_lock, self.org.db_lock):
                    await gate.acquire()
                    gates.callback(gate.release)
                if self.closing or scope.agent not in self.org.teams.all_agents():
                    raise ConsentError("unknown_agent")
                with daemon.capture_orgs((self.org.slug,), original=self.org):
                    if daemon.is_idle or self.org._runner_admission_closed:
                        raise ConsentError("org_unavailable")
                    work = asyncio.get_running_loop().run_in_executor(None, check)
                    try:
                        await asyncio.shield(work)
                    except asyncio.CancelledError:
                        # A delayed metadata read must not pin the org. As
                        # for consent, only an already claimed rename needs
                        # the gates until its native writer has retired.
                        with decision:
                            aborted = True
                            if not renaming:
                                gates.close()
                        while not work.done():
                            try:
                                await asyncio.shield(work)
                            except asyncio.CancelledError:
                                continue
                            except Exception:
                                break
                        if not work.cancelled():
                            work.exception()
                        raise
                    if write is not None:
                        # No suspension from releasing the loop gates to
                        # TLS handoff. Only the writer lease spans both.
                        gates.close()
                        if time.monotonic() >= deadline or daemon.is_idle or self.org._runner_admission_closed:
                            raise ConsentError("org_unavailable")
                        write()

    async def transfer(self, daemon, item: Attempt) -> None:
        with daemon.capture_orgs((self.org.slug,), original=self.org):
            async with self.current(daemon, item) as first:
                if first is None:
                    return
                scope, _, _, note, _ = first

        async def dispatch(write: Callable[[], None]) -> None:
            with daemon.capture_orgs((self.org.slug,), original=self.org):
                for attempt in range(2):
                    async with self.current(daemon, item) as observed:
                        if observed is None:
                            raise ConsentError("stale_revision")
                        current, _, _, latest, inventory = observed
                        if (latest != note or current.consent.connection != scope.consent.connection
                                or current.consent.api_key != scope.consent.api_key):
                            raise ConsentError("stale_revision")
                        try:
                            await self.commit(daemon, current, inventory, write=write)
                            return
                        except ConsentError as exc:
                            # Only the pre-write lease can request a reread.
                            if attempt or exc.code != "history_unavailable":
                                raise

        vector = None
        issue = None
        try:
            vector = await embed(_target(scope), scope.consent.api_key, note.text, dispatch=dispatch)
        except TimeoutError:
            issue = "timeout"
        except EmbeddingError as exc:
            issue = exc.code
        # An audited edit may already be ahead of finish in the screening queue.
        item.timed_out = issue == "timeout"
        with daemon.capture_orgs((self.org.slug,), original=self.org):
            await self.finish(daemon, item, issue, vector)

    async def finish(self, daemon, item: Attempt, issue: str | None, vector: list[float] | None) -> None:
        async with self.current(daemon, item) as observed:
            if observed is None:
                return
            scope, ledger, record, note, _ = observed
            if vector is None:
                record.work.state, record.work.issue = "failed", issue
                await joined_thread(scope.save, ledger)
                return
            result = files.Record(revision=note.revision, stamp=note.stamp, attempt=item.token, state="usable")
            await joined_thread(scope.publish, result, vector)

        # Reopen after vector sync. Never carry a mutable ledger across an
        # unlocked key lookup. Only the final ledger rename grants credit.
        committed = False
        try:
            async with self.current(daemon, item) as last:
                if last is None or last[3] != note:
                    return
                current, ledger, previous, _, inventory = last
                ledger.records[item.identifier] = result

                def replace_ledger() -> None:
                    nonlocal committed
                    rename()
                    committed = True

                stack = ExitStack()
                try:
                    rename = await joined_thread(stack.enter_context, current.stage(ledger))
                    await self.commit(daemon, current, inventory, rename=replace_ledger)
                finally:
                    await joined_thread(stack.close)
                if previous.replacement:
                    previous.replacement = None
                    await joined_thread(current.discard, previous)
        finally:
            if not committed:
                async with self.lock:
                    await joined_thread(scope.discard, result)

    async def run(self, daemon, batch: deque[Attempt]) -> None:
        while batch:
            item = batch[0]
            try:
                async with self.slots:
                    await self.transfer(daemon, item)
            except ConsentError as exc:
                if exc.code not in ("stopped", "invalid_selection", "stale_revision"):
                    self.issues[item.grant] = exc.code
                return
            except Exception:
                # Never stringify a provider, OS service or note exception.
                # Exit on uncertain authority. No automatic retry of this batch.
                self.issues[item.grant] = "interrupted"
                return
            finally:
                # active() must see queued work and this transfer through
                # retirement, but never a finished attempt during the next.
                batch.popleft()


def index_for(org: OrgState) -> Index:
    if "_memory_index" not in vars(org):
        vars(org)["_memory_index"] = Index(org)
    return vars(org)["_memory_index"]


@asynccontextmanager
async def lifespan(app):
    """The nested router drains its own tasks before the daemon closes orgs."""
    daemon = app.state.daemon

    async def recover() -> None:
        for org in daemon.orgs_snapshot().values():
            try:
                with daemon.capture_orgs((org.slug,), original=org):
                    index = index_for(org)
                    if index.recovered:
                        continue
                    data = await asyncio.to_thread(authority.snapshot, org.root)
                    if data:
                        current, _ = await asyncio.to_thread(authority.open_consent, org.root, data)
                        async with index.lock:
                            if not index.recovered and await asyncio.to_thread(authority.snapshot, org.root) == data:
                                await index.recover(current)
            except Exception:
                # Defer to first owner access. No work is resumed at startup.
                continue

    sweep = asyncio.create_task(recover())
    try:
        yield
    finally:
        tasks = [sweep]
        for org in daemon.orgs_snapshot().values():
            index = index_for(org)
            index.closing = True
            index.writes.clear()
            tasks.extend(index.tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


async def witness(request: Request | None, org: OrgState, agent: str) -> str | None:
    """Obtain the actual grant before entering the serialized note writer."""
    if request is None:
        return None
    try:
        async with asyncio.timeout(.5):
            return (await index_for(org).lookup(agent)).grant.id
    except Exception:
        return None


def previous(store: MemoryStore, identifier: str) -> authority.Stamp | None:
    # Called in the original serialized writer. Metadata only, no extra
    # note read. The previous file must be the exact witnessed instance.
    try:
        path = store._entry_path(identifier)
        return authority._stamp(path.lstat())
    except Exception:
        return None


def audited(org: OrgState, store: MemoryStore, agent: str, grant: str | None, written: MemoryItem,
            prior: authority.Stamp | None = None) -> Write | None:
    """Link exact successful writes while the note writer still owns db_lock."""
    if grant is None:
        return None
    try:
        stamp = authority._stamp(store.path_for(written.id, written.slug).lstat())
    except OSError:
        return None
    writes = index_for(org).writes
    key = agent, grant, written.id
    earlier = writes.get(key)
    if prior is None:
        receipt = Write(stamp, frozenset(), True)
    elif earlier and earlier.stamp == prior:
        receipt = replace(earlier, stamp=stamp, predecessors=earlier.predecessors | {prior})
    else:
        receipt = Write(stamp, frozenset({prior}), False)
    writes[key] = receipt
    return receipt


async def invalidate(org: OrgState, agent: str, identifiers: list[str]) -> None:
    """Best-effort eager deletion. Every consumer also rechecks independently."""
    index = index_for(org)
    numbers = {mid[4:] for mid in identifiers}
    for key in list(index.writes):
        if key[0] == agent and key[2][4:] in numbers:
            del index.writes[key]
    try:
        async with asyncio.timeout(1), index.access(agent) as scope:
            ledger = await asyncio.to_thread(scope.load)
            dirty = False
            for mid in list(ledger.records):
                if mid[4:] in numbers:
                    await joined_thread(scope.discard, ledger.records.pop(mid))
                    dirty = True
            if dirty:
                await joined_thread(scope.save, ledger)
    except Exception:
        return


async def committed(request: Request | None, org: OrgState, store: MemoryStore, agent: str,
                    grant: str | None, written: MemoryItem, receipt: Write | None) -> None:
    """Only called after a successful original write and audit, outside db_lock."""
    if request is None or grant is None or receipt is None:
        return
    index = index_for(org)
    mid = written.id
    key = agent, grant, mid
    try:
        if target := getattr(written, "_superseded_target_id", None):
            await invalidate(org, agent, [target])
        daemon = request.app.state.daemon
        async with asyncio.timeout(1), index.screened(daemon, agent, grant, {mid}) as read:
            scope, ledger, notes, _, inventory = read
            if not index.recovered:
                await index.recover(scope.consent)
                await index.validate(daemon, scope, inventory)
            if index.writes.get(key) is not receipt:
                return
            if receipt.created:
                if not mid.startswith("MEM-") or int(mid[4:]) <= scope.grant.after:
                    return
            elif not receipt.continues(ledger.records.get(mid), index.active()):
                return
            note = notes.get(mid)
            if (not note or note.stamp != receipt.stamp
                    or hashlib.sha256(store._serialize(written).encode()).hexdigest() != note.revision):
                return
            await index.enqueue(daemon, scope, ledger, {mid: note})
    except ConsentError as exc:
        index.issues[grant] = exc.code
    except Exception:
        index.issues[grant] = "index_unavailable"
    finally:
        if index.writes.get(key) is receipt:
            del index.writes[key]
