"""Per-attachment Memory indexing. No task launch or automatic recovery sends."""
from __future__ import annotations

import asyncio
import contextvars
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
import hashlib
import secrets
import time
from typing import Literal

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


@dataclass(frozen=True)
class Attempt:
    agent: str
    grant: str
    identifier: str
    token: str


def _matches(record: files.Record, note: files.Note | None) -> bool:
    return note is not None and (note.revision, note.stamp) == (record.revision, record.stamp)


def _target(scope: files.Scope):
    connection = scope.consent.connection
    target = destination(**connection.model_dump(exclude_none=True, exclude={"version", "dimensions"}))
    return replace(target, width=connection.dimensions)


def _read(scope: files.Scope, only: set[str] | None = None):
    bearer = paths.read_token()
    if not bearer:
        raise ConsentError("unauthorized", 401)
    return scope.notes(bearer, only)


def _selection(scope: files.Scope, active: set[str], history: bool):
    ledger = scope.load()
    notes, skipped, inventory = _read(scope, None if history else set(ledger.records))
    dirty = False
    for mid, record in list(ledger.records.items()):
        if not _matches(record, notes.get(mid)):
            scope.discard(record)
            del ledger.records[mid]
            dirty = True
        elif record.state == "pending" and record.attempt not in active:
            scope.discard(record)
            record.state, record.issue = "unfinished", "interrupted"
            dirty = True
        elif record.state == "usable" and scope.vector(record) is None:
            record.state, record.issue = "stale", "reindex"
            dirty = True
    if dirty:
        scope.save(ledger)
    # Never fold retries, pending sends or existing successes into a new
    # history selection. Stale vectors need their own explicit reindex.
    selected = {}
    for mid, note in notes.items():
        existing = ledger.records.get(mid)
        state = existing.state if existing else None
        if state in ((None, "unfinished") if history else ("usable", "stale")):
            selected[mid] = (note.revision, note.stamp)
    return ledger, notes, selected, skipped, inventory


def _report(scope: files.Scope, ledger: files.Ledger, issue: str | None) -> Progress:
    states = [record.state for record in ledger.records.values()]
    failures = sorted(r.attempt for r in ledger.records.values() if r.state == "failed")
    retry = hashlib.sha256("".join(failures).encode()).hexdigest() if failures else None
    return Progress(agent=scope.agent, connection=scope.consent.connection, retry_proof=retry,
                    usable=states.count("usable"), pending=states.count("pending"),
                    unfinished=states.count("unfinished"), failed=states.count("failed"),
                    stale=states.count("stale"), stopped=ledger.stopped,
                    issue=issue or next((r.issue for r in ledger.records.values() if r.issue), None))


class Index:
    def __init__(self, org: OrgState) -> None:
        self.org = org
        self.lock = asyncio.Lock()
        self.slots = asyncio.Semaphore(MAX_CONCURRENT)
        self.tasks: dict[asyncio.Task, list[Attempt]] = {}
        self.previews: dict[str, tuple] = {}
        self.issues: dict[str, str] = {}
        self.recovered = False
        self.closing = False

    async def recover(self, current: authority.Consent | None) -> None:
        """Called under the index lock after a grant change and at first access."""
        self.recovered = False
        live = {grant.id for grant in current.grants.values()} if current else set()
        self.previews.clear()
        self.issues = {k: v for k, v in self.issues.items() if k in live}
        await joined_thread(files.purge, self.org.root, current)
        self.recovered = True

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

    async def control(self, daemon, agent: str, operation: str, proof: str | None,
                      mode: Literal["history", "reindex"]) -> Progress:
        # The route also holds the existing review lock and checked the revision.
        async with self.lock:
            scope = await asyncio.to_thread(files.open_scope, self.org.root, agent)
            if not self.recovered:
                await self.recover(scope.consent)
            grant = scope.grant.id
            if operation == "cancel":
                self.previews.pop(agent, None)
            if operation == "stop":
                self.previews.pop(agent, None)
                ledger = await asyncio.to_thread(scope.load)
                for record in ledger.records.values():
                    if record.state == "pending":
                        record.state, record.issue = "unfinished", None
                ledger.stopped = True
                await joined_thread(scope.save, ledger)
            active = {item.token for batch in self.tasks.values() for item in batch}
            ledger, notes, selected, skipped, inventory = await joined_thread(
                _selection, scope, active, operation in ("preview", "start") and mode == "history")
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
                    selected = {mid for mid, r in ledger.records.items() if r.state == "failed"}
                if selected:
                    await self.enqueue(daemon, scope, ledger, {mid: notes[mid] for mid in selected})
                    result = _report(scope, ledger, None)
            return result

    async def enqueue(self, daemon, scope: files.Scope, ledger: files.Ledger,
                      notes: dict[str, files.Note]) -> None:
        if self.closing or len(self.tasks) >= MAX_BATCHES:
            raise ConsentError("queue_full")
        batch = []
        for mid, note in notes.items():
            token = secrets.token_hex(16)
            previous = ledger.records.get(mid)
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

    async def current(self, daemon, item: Attempt):
        # A different entry can replace the directory index during a read.
        # Re-read locally once. Never repeat a provider exchange.
        try:
            return await self._observe(daemon, item)
        except ConsentError as exc:
            if exc.code != "history_unavailable":
                raise
        return await self._observe(daemon, item)

    async def _observe(self, daemon, item: Attempt):
        scope = await asyncio.to_thread(files.open_scope, self.org.root, item.agent, item.grant)
        ledger = await asyncio.to_thread(scope.load)
        record = ledger.records.get(item.identifier)
        if not record or record.attempt != item.token:
            return None
        if record.state != "pending":
            raise ConsentError("stopped")
        notes, _, inventory = await asyncio.to_thread(_read, scope, {item.identifier})
        note = notes.get(item.identifier)
        if not _matches(record, note):
            return None
        await self.validate(daemon, scope, inventory)
        return scope, ledger, record, note

    async def transfer(self, daemon, item: Attempt) -> None:
        with daemon.capture_orgs((self.org.slug,), original=self.org):
            async with self.lock:
                first = await self.current(daemon, item)
            if first is None:
                return
            scope, _, _, note = first

        async def before_send() -> None:
            # Last suspension in embed before the authenticated socket write.
            with daemon.capture_orgs((self.org.slug,), original=self.org):
                async with self.lock:
                    live = await self.current(daemon, item)
                if (not live or live[0].consent.connection != scope.consent.connection
                        or live[0].consent.api_key != scope.consent.api_key or live[3] != note):
                    raise ConsentError("stale_revision")

        vector = None
        issue = None
        try:
            vector = await embed(_target(scope), scope.consent.api_key, note.text, before_send=before_send)
        except TimeoutError:
            issue = "timeout"
        except EmbeddingError as exc:
            issue = exc.code
        with daemon.capture_orgs((self.org.slug,), original=self.org):
            async with self.lock:
                await self.finish(daemon, item, issue, vector)

    async def finish(self, daemon, item: Attempt, issue: str | None, vector: list[float] | None) -> None:
        last = await self.current(daemon, item)
        if last is None:
            return
        current, ledger, record, _ = last
        if vector is None:
            record.state, record.issue = "failed", issue
        else:
            await joined_thread(current.publish, record, vector)
            # A note or secret can change during vector sync. The ledger
            # alone grants visibility, after a second current read.
            try:
                if await self.current(daemon, item) is None:
                    await joined_thread(current.discard, record)
                    return
            except BaseException:
                await joined_thread(current.discard, record)
                raise
            record.state = "usable"
        await joined_thread(current.save, ledger)

    async def run(self, daemon, batch: list[Attempt]) -> None:
        for item in batch:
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
                    async with index.lock:
                        if not index.recovered:
                            data = await asyncio.to_thread(authority.snapshot, org.root)
                            if data:
                                current, _ = await asyncio.to_thread(authority.open_consent, org.root, data)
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
            return (await asyncio.to_thread(files.open_scope, org.root, agent)).grant.id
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


async def invalidate(org: OrgState, agent: str, identifiers: list[str]) -> None:
    """Best-effort eager deletion. Every consumer also rechecks independently."""
    try:
        async with asyncio.timeout(1), index_for(org).lock:
            scope = await asyncio.to_thread(files.open_scope, org.root, agent)
            ledger = await asyncio.to_thread(scope.load)
            numbers = {mid[4:] for mid in identifiers}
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
                    grant: str | None, written: MemoryItem, *, prior: authority.Stamp | None = None) -> None:
    """Only called after a successful original write and audit, outside db_lock."""
    if request is None or grant is None:
        return
    if target := getattr(written, "_superseded_target_id", None):
        await invalidate(org, agent, [target])
    index = index_for(org)
    mid = written.id
    try:
        async with asyncio.timeout(1), index.lock:
            scope = await asyncio.to_thread(files.open_scope, org.root, agent, grant)
            if not index.recovered:
                await index.recover(scope.consent)
            ledger = await asyncio.to_thread(scope.load)
            if prior is None:
                if not mid.startswith("MEM-") or int(mid[4:]) <= scope.grant.after:
                    return
            else:
                old = ledger.records.get(mid)
                if not old or old.stamp != prior or old.state == "unfinished":
                    return
            notes, _, inventory = await asyncio.to_thread(_read, scope, {mid})
            note = notes.get(mid)
            if not note or hashlib.sha256(store._serialize(written).encode()).hexdigest() != note.revision:
                return
            daemon = request.app.state.daemon
            await index.validate(daemon, scope, inventory)
            await index.enqueue(daemon, scope, ledger, {mid: note})
    except ConsentError as exc:
        index.issues[grant] = exc.code
    except Exception:
        index.issues[grant] = "index_unavailable"
