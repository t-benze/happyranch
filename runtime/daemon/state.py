"""Process-wide state holder for the daemon."""
from __future__ import annotations

import asyncio
import logging
import sqlite3
import threading
from concurrent.futures import Future
from contextlib import contextmanager
from contextvars import copy_context
from collections.abc import Callable, Iterator
from dataclasses import InitVar, dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from runtime.infrastructure.thread_file_upload_service import ThreadFileUploads
    from runtime.daemon.lifetime_lock import LockProof
    from runtime.daemon.cleanup_diagnostics import _CleanupDiagnostics
    from runtime.daemon.thread_delivery_release_service import _ThreadDeliveryReleaseService

from runtime.config import Settings
from runtime.daemon.direct_connect_store import DirectConnectAuthorityStore
from runtime.daemon.host_session_store import HostSessionStore
from runtime.daemon.metrics import MetricsRegistry
from runtime.daemon.metrics_store import MetricsStore
from runtime.daemon.org_state import OrgState, _OrgBusyError
from runtime.daemon.queue import TaskQueue
from runtime.daemon.registration_token import RegistrationTokenStore
from runtime.orchestrator.org_validation import OrgConsistencyError
from runtime.runtime import RuntimeDir
from runtime.workflows.profile_coordinator import ProfileCoordinator

logger = logging.getLogger(__name__)


def _startup_failure_reason(exc: Exception) -> str:
    """Closed diagnostics: never expose SQLite cells, SQL or exception text."""
    if isinstance(exc, sqlite3.Error):
        code = getattr(exc, 'sqlite_errorcode', 0) & 255
        return {sqlite3.SQLITE_BUSY: 'org_database_busy', sqlite3.SQLITE_LOCKED: 'org_database_busy',
                sqlite3.SQLITE_CORRUPT: 'org_database_corrupt', sqlite3.SQLITE_NOTADB: 'org_database_corrupt',
                sqlite3.SQLITE_FULL: 'org_database_full', sqlite3.SQLITE_INTERRUPT: 'org_database_interrupted',
                sqlite3.SQLITE_IOERR: 'org_database_io'}.get(code, 'org_database_unavailable')
    if isinstance(exc, OSError):
        return 'org_filesystem_unavailable'
    if isinstance(exc, (ValueError, OrgConsistencyError)):
        return 'org_load_refused'
    return 'org_startup_unavailable'


@dataclass
class DaemonState:
    runtime: RuntimeDir | None
    settings: Settings
    orgs: dict[str, OrgState] = field(default_factory=dict)
    # Orgs whose folder is on disk but failed to attach (typically an
    # OrgConsistencyError from validate_team_membership, or a
    # ValueError / AgentParseError from agent file validation).
    # Surfaced via GET /orgs so the founder isn't left guessing why an
    # org went missing after a restart.
    broken_orgs: dict[str, str] = field(default_factory=dict)
    # Independent discovery only: never attaches an org or grants workflow access.
    workflow_setup_roots: dict[str, Path] = field(default_factory=dict)
    queue: TaskQueue = field(default_factory=TaskQueue)
    registration_token_store: RegistrationTokenStore = field(
        default_factory=RegistrationTokenStore
    )
    direct_connect_authority_store: DirectConnectAuthorityStore | None = None
    orgs_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    metrics_registry: MetricsRegistry = field(default_factory=MetricsRegistry)
    metrics_store: MetricsStore | None = None
    # Throttle for periodic snapshot writes — monotonic timestamp of last write.
    _last_metrics_snapshot_at: float = 0.0
    # Telemetry starts only after actual ASGI/listener startup returns.
    _metrics_serving: bool = False
    _metrics_startup_task: asyncio.Task | None = field(default=None, repr=False)
    _metrics_persist_lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    # Daemon-wide HostSessionSupervisor (THR-207 real-caller wiring): task,
    # schedule, thread, dream, and wake producers run through it; the app
    # lifespan drain calls its ``shutdown()`` before producer workers are
    # cancelled. Constructed in ``from_runtime``; ``None`` for idle/test
    # states (the producers then keep the legacy uncontained path).
    host_supervisor: "HostSessionSupervisor | None" = None
    host_cleanup_recovery: Any = None
    # Process-local observations only; no persistence or admission authority.
    runtime_health: Any = None
    # Bounded in-memory receipt + health store (THR-207 observability slice):
    # the supervisor's receipt publisher lands here, and the existing
    # /metrics + /health surfaces compose the bounded ``host_sessions`` block
    # from it plus the supervisor's live admission/backpressure view.
    # Always constructed (idle and runtime states) so the payload shape is
    # deterministic.
    host_session_store: HostSessionStore = field(default_factory=HostSessionStore)
    # U2B same-host coordinator for machine-global executor profiles.  It is
    # constructed only for runtime-backed states after every initial OrgState
    # has loaded, then reconciled before the DaemonState is returned.
    profile_coordinator: ProfileCoordinator | None = None
    _runner_shutdown: bool = field(init=False, default=False, repr=False)
    _shutdown_complete: bool = field(init=False, default=False, repr=False)
    _workflow_integrity_monitor: Any = field(init=False, default=None, repr=False)

    _cleanup_diagnostics: _CleanupDiagnostics | None = field(init=False, default=None, repr=False)

    _thread_release_service: _ThreadDeliveryReleaseService | None = field(init=False, default=None, repr=False)

    # Only attachment membership and in-memory reader/worker bookkeeping use
    # this mutex. Never acquire DB/profile locks, await or close under it.
    _org_map_lock: threading.RLock = field(init=False, default_factory=threading.RLock, repr=False)
    _attachment_swap_pending: bool = field(init=False, default=False, repr=False)
    _attachment_swap_failed: bool = field(init=False, default=False, repr=False)
    _startup_held_orgs: dict[str, OrgState] = field(init=False, default_factory=dict, repr=False)
    _attachment_closes: dict[int, dict] = field(init=False, default_factory=dict, repr=False)
    _thread_file_requests: dict[int, int] = field(init=False, default_factory=dict, repr=False)
    # An idle or empty runtime still owns a ledger. A reader can finish on
    # an AnyIO worker, so signal the serving loop with a thread-safe Future.
    _direct_readers: set[Future[None]] = field(init=False, default_factory=set, repr=False)
    _direct_submit_denials: set[str] = field(init=False, default_factory=set, repr=False)
    _org_readers: dict[int, int] = field(init=False, default_factory=dict, repr=False)
    _retiring_orgs: set[int] = field(init=False, default_factory=set, repr=False)
    _attachment_tasks: set[asyncio.Task] = field(init=False, default_factory=set, repr=False)
    _attachment_workers: dict[object, dict] = field(init=False, default_factory=dict, repr=False)
    _attachment_owners: dict[object, dict] = field(init=False, default_factory=dict, repr=False)
    _construction_owner: InitVar[dict | None] = field(default=None, kw_only=True)

    def admission_health_snapshot(self) -> dict | None:
        """In-memory facts only; the watchdog must never wait on an owner."""
        supervisor = self.host_supervisor
        host = supervisor.admission_observation() if supervisor is not None else {
            "reason": "host_supervisor_unavailable" if self.runtime is not None else None,
            "record_id": None, "oldest_wait_seconds": 0.0,
        }
        if host is None or not self._org_map_lock.acquire(blocking=False):
            return None
        try:
            held = dict(self.broken_orgs)
            if self._attachment_swap_failed or self._attachment_swap_pending:
                held.setdefault("*", "runtime_attachment_unavailable")
            coordinator = self.profile_coordinator
            if coordinator is not None:
                held.update(coordinator._startup_holds.copy())
                for slug in coordinator._startup_missing_orgs.copy():
                    held.setdefault(slug, "profile_org_unavailable")
                if coordinator._startup_unknown:
                    held.setdefault("*", "profile_startup_unavailable")
            for slug, org in self._startup_held_orgs.items():
                held.setdefault(slug, "startup_attachment_held")
            for slug, org in self.orgs.items():
                if org._runner_admission_closed:
                    held.setdefault(slug, "runner_admission_closed")
            blocks = {"org_admission:" + slug: {"org": slug, "cause": str(reason)[:200], "record_id": None}
                      for slug, reason in held.items()}
        finally:
            self._org_map_lock.release()
        import json
        projection = host.get("scope_blocks")
        if projection is not None and projection.get("unavailable"):
            return None
        if projection is not None:
            for detail in projection["details"]:
                kind = detail["kind"]
                identity = (detail.get("org"), detail.get("agent_id"), detail.get("logical_id"))
                key = kind + "_admission:" + json.dumps(identity, ensure_ascii=True, separators=(",", ":"))
                if key not in blocks:
                    blocks[key] = dict(detail, causes=[])
                blocks[key]["causes"].append({name: detail[name] for name in ("cause", "cause_id", "generation")})
        global_reason = host.get("global_reason") if projection is not None else host["reason"]
        if global_reason is not None:
            blocks["host_admission:host"] = {"kind": "host", "cause": str(global_reason)[:200],
                "reason": str(global_reason)[:200],
                "record_id": str(host["record_id"])[:200] if host["record_id"] is not None else None,
                "oldest_wait_seconds": round(host["oldest_wait_seconds"], 3)}
        host_blocked = global_reason is not None or bool(projection and projection["by_kind"]["host"])
        return {"blocks": blocks, "org_held": bool(held), "host_blocked": host_blocked,
                "scope_blocks": projection, "scope_overflow": projection.get("overflow", {}) if projection else {}}

    def orgs_snapshot(self) -> dict[str, OrgState]:
        """Membership only; existing runner admission still owns execution."""
        with self._org_map_lock:
            return {slug: org for slug, org in self.orgs.items()
                    if id(org) not in self._retiring_orgs and not self._attachment_swap_failed}

    def workflow_setup_root(self, slug: str) -> Path | None:
        """Known root lookup without OrgDep, authority, or database access."""
        import re
        import time
        if self.runtime is None or not re.fullmatch(r'[a-z0-9-]{1,40}', slug):
            return None
        expected = self.runtime.root / 'orgs' / slug
        with self._org_map_lock:
            known = slug in self.orgs or slug in self.broken_orgs
            recorded = self.workflow_setup_roots.get(slug)
        if known or recorded == expected:
            return expected
        # Discover newly registered/unattached roots outside the runnable map.
        # Retained roots never depend on a successful repeat filesystem scan.
        deadline = time.monotonic() + 1
        try:
            for index, (name, root) in enumerate(self.runtime.iter_org_roots()):
                if index >= 4096 or time.monotonic() >= deadline:
                    return None
                if name == slug:
                    self.workflow_setup_roots[slug] = root
                    return root
        except OSError:
            return None
        return None

    def _all_orgs_snapshot(self) -> dict[str, OrgState]:
        """Custody inventory, including nonrunnable startup attachments."""
        with self._org_map_lock:
            retired = {record["org"].slug: record["org"] for record in self._attachment_closes.values()}
            return {**retired, **self.orgs, **self._startup_held_orgs}

    def _hold_startup_orgs(self, reasons: dict[str, str]) -> None:
        with self._org_map_lock:
            for slug, reason in reasons.items():
                org = self.orgs.pop(slug, None) or self._startup_held_orgs.get(slug)
                if org is not None:
                    org._runner_admission_closed = True
                    self._startup_held_orgs[slug] = org
                    # The original exception stays on the owned OrgState.
                    # Public broken-org status carries only the closed cause.
                    self.broken_orgs.setdefault(slug, reason[:1024])

    @contextmanager
    def _capture_profile_orgs(self) -> Iterator[dict[str, OrgState]]:
        with self._capture_org_inventory(profiles=True) as orgs:
            yield orgs

    @contextmanager
    def capture_orgs(self, slugs: tuple[str, ...] | None = None, *, original: OrgState | None = None) -> Iterator[dict[str, OrgState]]:
        with self._capture_org_inventory(slugs, original=original) as orgs:
            yield orgs

    @contextmanager
    def _capture_org_inventory(self, slugs: tuple[str, ...] | None = None, *, original: OrgState | None = None,
                               profiles: bool = False) -> Iterator[dict[str, OrgState]]:
        with self._org_map_lock:
            if (self._attachment_swap_pending or self._attachment_swap_failed
                    or (original is not None and id(original) in self._retiring_orgs)):
                raise _OrgBusyError("attachment_retiring")
            inventory = self._all_orgs_snapshot() if profiles else dict(self.orgs)
            orgs = inventory if slugs is None else {slug: inventory[slug] for slug in slugs if slug in inventory}
            if any(id(org) in self._retiring_orgs for org in orgs.values()):
                raise _OrgBusyError("attachment_retiring")
            if original is not None and orgs.get(original.slug) is not original:
                raise _OrgBusyError("attachment_changed_during_read")
            for org in orgs.values():
                self._org_readers[id(org)] = self._org_readers.get(id(org), 0) + 1
        try:
            yield orgs
        finally:
            with self._org_map_lock:
                for org in orgs.values():
                    remaining = self._org_readers[id(org)] - 1
                    if remaining:
                        self._org_readers[id(org)] = remaining
                    else:
                        del self._org_readers[id(org)]

    @contextmanager
    def thread_file_request(self, org: OrgState) -> Iterator[ThreadFileUploads]:
        """B2 admission: retain through ingress AND every joined native worker.

        Existing org reader custody makes remove/swap refuse before close.
        A stale reference or shutdown refuses before any database access.
        """
        with self.capture_orgs((org.slug,), original=org):
            with self._org_map_lock:
                if self._runner_shutdown or org._runner_admission_closed:
                    raise _OrgBusyError("daemon_shutting_down")
                if org.thread_file_uploads is None:
                    raise _OrgBusyError("thread_file_service_unavailable")
                self._thread_file_requests[id(org)] = self._thread_file_requests.get(id(org), 0) + 1
            try:
                yield org.thread_file_uploads
            finally:
                with self._org_map_lock:
                    count = self._thread_file_requests[id(org)] - 1
                    if count:
                        self._thread_file_requests[id(org)] = count
                    else:
                        del self._thread_file_requests[id(org)]

    def start_thread_file_lifecycles(self) -> None:
        from runtime.daemon.thread_file_lifecycle import ThreadFileLifecycle
        for org in self.orgs_snapshot().values():
            if org.thread_file_uploads is not None and org._thread_file_lifecycle is None:
                org._thread_file_lifecycle = ThreadFileLifecycle(self, org, org._thread_file_startup_proof)
                org._thread_file_lifecycle.start()

    async def stop_thread_file_lifecycles(self) -> None:
        orgs = tuple(self._all_orgs_snapshot().values())
        await asyncio.gather(*(org._thread_file_lifecycle.stop() for org in orgs
                               if org._thread_file_lifecycle is not None))
        while True:
            with self._org_map_lock:
                if not self._thread_file_requests:
                    break
            await asyncio.sleep(0.01)
        # Calls made directly through the synchronous service also retain its
        # native lifetime, even without B2's request reader. Close drains them.
        await asyncio.gather(*(asyncio.to_thread(org.thread_file_uploads.close) for org in orgs
                               if org.thread_file_uploads is not None))

    def _close_attachments(self, orgs: tuple[OrgState, ...]) -> None:
        """Close each original local handle once; retain first/secondary causes."""
        self._begin_attachment_close(orgs)
        primary = None
        for org in orgs:
            identity = id(org)
            record = self._attachment_closes.get(identity)
            if record is not None and record.get("attempted"):
                if record.get("error") is not None:
                    primary = primary or record["error"]
                elif not record.get("closed"):
                    primary = primary or _OrgBusyError("attachment_native_return_unknown")
                continue
            record = self._attachment_closes.setdefault(identity, {"org": org, "closed": False})
            record["attempted"] = True
            try:
                org.close()
            except BaseException as exc:
                record["error"] = exc
                primary = primary or exc
            else:
                record["closed"] = True
        if primary is not None:
            raise primary

    def _fail_construction(self, owner: dict, primary: BaseException) -> None:
        owner["candidate"], owner["primary"] = self, primary
        try:
            self._stop_runner_admission()
        except BaseException as cleanup:
            owner["admission_error"] = cleanup
            primary.add_note("runtime construction admission close failed: " + type(cleanup).__name__)
        try:
            # A failed unpublished load keeps its own owner. It cannot suppress
            # independently owed closes of the other positively loaded handles.
            self._close_attachments(tuple(self._all_orgs_snapshot().values()))
        except BaseException as cleanup:
            owner["close_error"] = cleanup
            primary.add_note("runtime construction cleanup failed: " + type(cleanup).__name__)
        owner["closes"] = self._attachment_closes
        self._close_runtime_stores(owner, primary)

    @contextmanager
    def direct_connect_reader(self) -> Iterator[DirectConnectAuthorityStore | None]:
        """Pin the ledger, live content map and coordinator across replacement."""
        done: Future[None] = Future()
        with self._org_map_lock:
            if self._runner_shutdown or self._attachment_swap_pending or self._attachment_swap_failed:
                raise _OrgBusyError("attachment_retiring")
            self._direct_readers.add(done)
            store = self.direct_connect_authority_store
        try:
            yield store
        finally:
            with self._org_map_lock:
                self._direct_readers.remove(done)
            done.set_result(None)

    async def _drain_direct_connect(self) -> None:
        # _stop_runner_admission closed admission under this same mutex.
        with self._org_map_lock:
            pending = tuple(self._direct_readers)
        if pending:
            await asyncio.gather(*(asyncio.wrap_future(done) for done in pending))

    def remember_direct_denial(self, fingerprint: str) -> None:
        # Denial only, for the lifetime of the process registration challenges.
        with self._org_map_lock:
            self._direct_submit_denials.add(fingerprint)

    def denies_direct_submit(self, fingerprint: str) -> bool:
        with self._org_map_lock:
            return fingerprint in self._direct_submit_denials

    def _close_runtime_stores(self, owner: dict, primary: BaseException | None = None) -> None:
        """Retire both local handles once, retaining uncertain closes on the owner."""
        stores = (self.direct_connect_authority_store, self.metrics_store)
        self.direct_connect_authority_store = self.metrics_store = None
        owner.setdefault("stores", []).extend(stores)
        first_error = None
        for store in stores:
            if store is None:
                continue
            try:
                store.close()
            except BaseException as error:
                owner.setdefault("store_errors", []).append((store, error))
                if primary is not None:
                    primary.add_note("runtime store close failed: " + type(error).__name__)
                elif first_error is None:
                    first_error = error
        if first_error is not None:
            raise first_error

    def _assert_attachment_readers_idle(self, orgs: tuple[OrgState, ...]) -> None:
        with self._org_map_lock:
            if any(self._org_readers.get(id(org), 0) for org in orgs):
                raise _OrgBusyError("attachment_readers_in_flight")
            for org in orgs:
                if org._thread_file_lifecycle is not None:
                    org._thread_file_lifecycle.assert_idle()
                if org.thread_file_uploads is not None:
                    from runtime.infrastructure.thread_file_capacity import UploadError
                    try:
                        org.thread_file_uploads.assert_idle()
                    except UploadError as exc:
                        raise _OrgBusyError("thread_file_worker_in_flight") from exc

    def _begin_attachment_close(self, orgs: tuple[OrgState, ...]) -> None:
        # Admission and the idle observation are atomic, but close is outside
        # this mutex. A failed close remains fenced, with its actual owner.
        with self._org_map_lock:
            self._assert_attachment_readers_idle(orgs)
            self._retiring_orgs.update(id(org) for org in orgs)
            for org in orgs:
                # Retain all originals before the first close, including on an
                # unpublished candidate whose original map remains diagnostic.
                self._attachment_closes.setdefault(id(org), {"org": org, "closed": False, "attempted": False})
        for org in orgs:
            org._runner_admission_closed = True

    def _assert_attachment_loads_idle(self) -> None:
        with self._org_map_lock:
            if self._attachment_tasks or self._attachment_workers or self._attachment_owners:
                raise _OrgBusyError("attachment_native_in_flight_or_unsafe")

    def _begin_attachment_swap(self) -> None:
        # Called at the final loop preflight, before registry/activation effects.
        # Prevent a new native reader from opening the close race afterward.
        with self._org_map_lock:
            self._assert_attachment_readers_idle(tuple(self._all_orgs_snapshot().values()))
            if self._direct_readers:
                raise _OrgBusyError("attachment_readers_in_flight")
            if self.profile_coordinator is not None and self.profile_coordinator._startup_missing_orgs:
                raise _OrgBusyError("profile_consumer_unloaded")
            self._attachment_swap_pending = True

    def _finish_attachment_swap(self) -> None:
        with self._org_map_lock:
            if not self._attachment_swap_failed:
                self._attachment_swap_pending = False

    def _assert_attachment_unpublished_idle(self, slug: str) -> None:
        """Fresh-org rollback cannot delete a published or uncertain owner."""
        with self._org_map_lock:
            if slug in self._all_orgs_snapshot() or any(o.get("slug") == slug for o in self._attachment_owners.values()):
                raise _OrgBusyError("attachment_published_or_unsafe")

    async def _drain_attachments(self) -> None:
        # Strong children survive caller cancellation. Join the original tasks,
        # including repeated shutdown cancellation, before any DB/host close.
        tasks = tuple(self._attachment_tasks)
        joined = asyncio.gather(*tasks, return_exceptions=True)
        cancellation = None
        while not joined.done():
            try:
                await asyncio.shield(joined)
            except asyncio.CancelledError as exc:
                cancellation = cancellation or exc
        joined.result()
        self._assert_attachment_loads_idle()
        if cancellation is not None:
            raise cancellation

    def _revoke_thread_releases(self, org=None) -> None:
        if self._thread_release_service is not None:
            self._thread_release_service.revoke(org)
        else:
            for current in self._all_orgs_snapshot().values() if org is None else (org,):
                current._revoke_thread_releases()

    async def _drain_thread_releases(self, org=None) -> None:
        if self._thread_release_service is not None:
            await self._thread_release_service.drain(org)
        for current in self._all_orgs_snapshot().values() if org is None else (org,):
            current._assert_thread_releases_idle()

    def _capture_attachments(self) -> tuple:
        with self._org_map_lock:
            return self._capture_attachments_locked()

    def _capture_attachments_locked(self) -> tuple:
        # Private two-phase detach identity, captured under orgs_lock. Paths
        # accompany object identity so in-place root/DB changes also refuse.
        return (self.orgs, self._startup_held_orgs, self.runtime, self.runtime.root if self.runtime else None,
                self.host_supervisor, self._thread_release_service, tuple((slug, org, org.root, org.db, org.db.db_path, org.sessions, org._thread_release_attachment)
                                            for slug, org in self._all_orgs_snapshot().items()),
                tuple((slug, id(org)) for slug, org in self.orgs.items()),
                tuple((slug, id(org)) for slug, org in self._startup_held_orgs.items()))

    def _assert_attachments_unchanged(self, captured: tuple) -> None:
        with self._org_map_lock:
            self._assert_attachments_unchanged_locked(captured)

    def _assert_attachments_unchanged_locked(self, captured: tuple) -> None:
        org_map, held_map, runtime, root, supervisor, release_service, orgs, runnable, held = captured
        inventory = self._all_orgs_snapshot()
        if (self.orgs is not org_map or self._startup_held_orgs is not held_map or self.runtime is not runtime
                or (self.runtime.root if self.runtime else None) != root
                or self.host_supervisor is not supervisor or self._thread_release_service is not release_service
                or tuple((slug, id(org)) for slug, org in self.orgs.items()) != runnable
                or tuple((slug, id(org)) for slug, org in self._startup_held_orgs.items()) != held
                or len(inventory) != len(orgs)
                or any(inventory.get(slug) is not org or org.slug != slug or org.root != org_root
                       or org.db is not db or db.db_path != db_path or org.sessions is not tracker
                       or org._thread_release_attachment is not release_attachment
                       for slug, org, org_root, db, db_path, tracker, release_attachment in orgs)):
            raise _OrgBusyError("attachment_changed_during_diagnostic_drain")

    def _revoke_cleanup_diagnostics(self) -> None:
        if self._cleanup_diagnostics is not None:
            self._cleanup_diagnostics.revoke()
        for org in self._all_orgs_snapshot().values():
            org._revoke_cleanup_diagnostics()

    async def _drain_cleanup_diagnostics(self, org: OrgState | None = None) -> None:
        if self._cleanup_diagnostics is not None:
            await self._cleanup_diagnostics.drain(org)
        for current in self._all_orgs_snapshot().values() if org is None else (org,):
            current._assert_cleanup_diagnostics_idle()

    def _stop_runner_admission(self) -> None:
        # No await: fence both existing OrgState references and later add_org.
        with self._org_map_lock:
            self._runner_shutdown = True
            orgs = tuple(self._all_orgs_snapshot().values())
        self.queue.close_admission()
        for org in orgs:
            org._runner_admission_closed = True
        # Finite C revoke; incomplete acquisition raises BEFORE host shutdown.
        self._revoke_thread_releases()

    @classmethod
    def idle(cls, settings: Settings) -> "DaemonState":
        state = cls(runtime=None, settings=settings)
        state._open_runtime_stores(None)
        return state

    def __post_init__(self, _construction_owner: dict | None = None) -> None:
        if self.runtime is not None:
            self._open_runtime_stores(self.runtime.root, _construction_owner)

    def _open_runtime_stores(self, root: Path | None, owner: dict | None = None) -> None:
        if self.metrics_store is None:
            self.metrics_store = MetricsStore(str(root / "metrics.db") if root else None)
        if self.direct_connect_authority_store is None:
            try:
                self.direct_connect_authority_store = DirectConnectAuthorityStore(
                    root / "direct_connect_authority.db" if root else None, runtime_root=root,
                )
            except BaseException as primary:
                # from_runtime cannot assign its candidate until __init__
                # returns. Keep cleanup on the original startup or swap owner.
                if owner is None:
                    owner = {}
                owner["candidate"], owner["primary"] = self, primary
                primary._attachment_owner = owner
                self._close_runtime_stores(owner, primary)
                raise

    @classmethod
    def from_runtime(cls, runtime: RuntimeDir, settings: Settings, *, construction_owner: dict | None = None,
                     startup_lock_proof: LockProof | None = None) -> "DaemonState":
        construction = construction_owner if construction_owner is not None else {}
        state = cls(runtime=runtime, settings=settings, _construction_owner=construction)
        construction["candidate"] = state
        try:
            # __post_init__ constructs metrics_store at runtime.root/metrics.db

            # THR-207 task-producer wiring: construct the daemon-wide supervisor
            # with the capability-factory-selected REAL backend (Linux
            # systemd/cgroup-v2 when the operational probe is healthy, macOS
            # process-group otherwise, honest no-enforcement passthrough as the
            # fallback) and the configured 429 retry schedule owned by the
            # supervisor (finish/release/sleep/reacquire with original enqueue
            # age + fresh backend handle). The same 5/15/45 values the executor
            # throttle used — no policy-default change. Task, schedule, thread,
            # dream, and wake sessions run through it (thread/dream/wake via the
            # worker loops below, which pass ``state.host_supervisor`` to each
            # producer; when it is absent — tests / idle state — the producers
            # keep the legacy uncontained path).
            from runtime.orchestrator.host_supervisor import (
                build_default_host_supervisor,
                canary_policy,
            )
            from runtime.platform.backend_factory import select_session_backend
            state.host_supervisor = build_default_host_supervisor(
                backend=select_session_backend(),
                policy=canary_policy(
                    global_session_cap=settings.host_global_session_cap,
                    producer_envelope=settings.queue_workers + 7,
                ),
                publisher=state.host_session_store.publish,
                max_retry_attempts=len(settings.executor_rate_limit_backoff_seconds),
                backoff_seconds=tuple(settings.executor_rate_limit_backoff_seconds),
            )

            from runtime.orchestrator.runtime_executor_store import (
                load_runtime_profiles,
            )
            from runtime.runtime import daemon_home

            from runtime.daemon.host_cleanup_recovery import HostCleanupRecovery
            from runtime.infrastructure.host_cleanup_store import HostCleanupStore
            state.host_cleanup_recovery = HostCleanupRecovery(
                HostCleanupStore(daemon_home(), runtime.root), state.host_supervisor)

            state.profile_coordinator = ProfileCoordinator(
                daemon_home=daemon_home(),
                orgs=state.orgs,
                capture_orgs=state._capture_profile_orgs,
                hold_startup=state._hold_startup_orgs,
                org_roots=runtime.iter_org_roots,
            )

            # Load runtime-level executor profiles into the process-wide registry
            # so every org can resolve them (machine-global, visible to all orgs).
            #
            # Per-profile iteration: a bad persisted profile must not prevent
            # valid later profiles from loading. Each profile is validated and
            # registered individually; invalid entries are logged and skipped.
            from runtime.orchestrator.executor_registry import get_registry
            runtime_profiles = load_runtime_profiles()
            if runtime_profiles:
                registry = get_registry()
                for name in runtime_profiles:
                    try:
                        with state.profile_coordinator.profile_read(name):
                            # Re-read this exact profile while paired with the
                            # process cache publication. A concurrent supported
                            # writer can never expose split YAML/registry state.
                            current = load_runtime_profiles().get(name)
                            if current is not None:
                                profile = registry.validate_custom_profile_config(
                                    name, current
                                )
                                registry.register_custom_profile(profile)
                    except Exception as exc:
                        logger.warning(
                            "runtime executor profile %r skipped during "
                            "startup load: %s",
                            name,
                            exc,
                        )

            roots = tuple(runtime.iter_org_roots())
            for slug, root in roots:
                state.workflow_setup_roots[slug] = root
                if slug in state.broken_orgs:
                    continue
                owner = {"slug": slug, "root": root, "org": None, "published": False,
                         "startup_acquisition": True}
                token = object()
                state._attachment_owners[token] = owner
                try:
                    org = OrgState.load(slug=slug, root=root, settings=settings, attachment_owner=owner,
                                        startup_lock_proof=startup_lock_proof)
                    owner['load_returned'] = True
                    owner["org"] = org
                    org._profile_coordinator = state.profile_coordinator
                    org.workflow_authority._profile_coordinator = state.profile_coordinator
                    org.orchestrator.attach_queue(state.queue)
                    org.orchestrator.attach_sessions(org.sessions)
                    org.orchestrator.attach_host_supervisor(state.host_supervisor)
                    # Only a fully attached candidate enters the runnable map.
                    state.orgs[slug] = org
                    del state._attachment_owners[token]
                except Exception as exc:
                    owner["primary"] = exc
                    candidate = owner.get("org")
                    if candidate is not None and owner.get('load_returned'):
                        candidate._runner_admission_closed = True
                        candidate._startup_publication_held = True
                        candidate._startup_authority_error = exc
                        state._startup_held_orgs[slug] = candidate
                        # A returned OrgState owns its intact open connection.
                        # Transfer custody to the held attachment map; an
                        # unfinished-construction token would prevent shutdown.
                        del state._attachment_owners[token]
                    elif owner.get("load_db_closed"):
                        del state._attachment_owners[token]
                    state.broken_orgs[slug] = _startup_failure_reason(exc)
                    logger.error("org %r startup held: %s", slug, state.broken_orgs[slug])
                    continue
            assert state.profile_coordinator is not None
            for org in state.orgs.values():
                # Keep the established route-call signatures intact: org-scoped
                # writers reach their daemon-owned machine coordinator through
                # the already-injected OrgState.
                org._profile_coordinator = state.profile_coordinator
            custody = state._all_orgs_snapshot()
            # Known failed initial loads cannot certify ANY profile dependency.
            # Retain their exact identity for this coordinator's whole lifetime;
            # returned-held objects still require the conservative unknown hold.
            state.profile_coordinator._startup_missing_orgs.update(
                (slug, root) for slug, root in roots if slug in state.broken_orgs and slug not in custody
            )
            if state.broken_orgs.keys() & custody.keys():
                state.profile_coordinator._startup_unknown = True
            # Classify/recover and synchronize the complete dependency closure
            # BEFORE a bound selector writer captures its profile projection.
            # The candidate is still unpublished; original holds retain custody.
            state.profile_coordinator.reconcile_startup()
            from runtime.orchestrator.active_authority_policy import is_eligible_policy_manager
            for org in state.orgs_snapshot().values():
                try:
                    for team in org.teams.teams():
                        manager = org.teams.executable_manager_for_team(team)
                        if manager is not None and is_eligible_policy_manager(
                            root=org.root, agent_name=manager, team=team, teams=org.teams,
                        ):
                            org.workflow_authority.ensure_authority_selector(
                                team=team, publisher="daemon-state-load:selector-initialization",
                            )
                except Exception as exc:
                    reason = _startup_failure_reason(exc)
                    state.broken_orgs[org.slug] = reason
                    state._hold_startup_orgs({org.slug: reason})
                    state.profile_coordinator._startup_unknown = True
                    logger.error("org %r selector startup held: %s", org.slug, reason)
            # Supported publication can retain a prepared journal/native UNKNOWN
            # without raising. Renew complete classification after selectors so
            # no such failure is exposed as a runnable attachment.
            state.profile_coordinator.reconcile_startup()
            for org in state.orgs_snapshot().values():
                try:
                    org.db.execute('PRAGMA busy_timeout=5000')
                except Exception as exc:
                    reason = _startup_failure_reason(exc)
                    state.broken_orgs[org.slug] = reason
                    state._hold_startup_orgs({org.slug: reason})
            if state.host_cleanup_recovery is not None:
                state.host_cleanup_recovery.bind_orgs(state, startup_lock_proof)
            return state
        except BaseException as primary:
            state._fail_construction(construction, primary)
            primary._attachment_owner = construction
            raise

    @property
    def is_idle(self) -> bool:
        return self.runtime is None

    def get_org(self, slug: str) -> OrgState:
        with self._org_map_lock:
            org = self.orgs.get(slug)
            if org is None or self._attachment_swap_failed or id(org) in self._retiring_orgs:
                raise KeyError(slug)
            return org

    async def add_org(self, slug: str) -> OrgState:
        """Own the entire native/loop attachment before the first await."""
        if self._runner_shutdown:
            raise _OrgBusyError("daemon_shutting_down")
        task = asyncio.create_task(self._add_org(slug), name="org-attachment:" + slug)
        self._attachment_tasks.add(task)
        def retired(done: asyncio.Task) -> None:
            self._attachment_tasks.discard(done)
            if not done.cancelled():
                done.exception()  # consume late errors even after disconnect
        task.add_done_callback(retired)
        cancellation = None
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError as exc:
                cancellation = cancellation or exc
        result = task.result()
        if cancellation is not None:
            raise cancellation
        return result

    async def _attachment_native(self, owner: dict, callback: Callable[[], Any]) -> Any:
        """One joined native interval; retain uncertain submission/retirement."""
        ticket = object()
        work = {"owner": owner, "callback": callback, "returned": threading.Event()}
        context = copy_context()
        def run() -> None:
            try:
                work["result"] = context.run(callback)
            except BaseException as exc:
                work["error"] = exc
            finally:
                work["returned"].set()
        with self._org_map_lock:
            self._attachment_workers[ticket] = work
        # No cancellation or submission error can discard this original ticket.
        worker = asyncio.get_running_loop().run_in_executor(None, run)
        work["worker"] = worker
        cancellation = None
        while not worker.done():
            try:
                await asyncio.shield(worker)
            except asyncio.CancelledError as exc:
                cancellation = cancellation or exc
        worker.result()
        if not work["returned"].is_set():
            raise _OrgBusyError("attachment_native_return_unknown")
        with self._org_map_lock:
            del self._attachment_workers[ticket]
        if "error" in work:
            raise work["error"]
        if cancellation is not None:
            raise cancellation
        return work.get("result")

    async def _add_org(self, slug: str) -> OrgState:
        async with self.orgs_lock:
            if self._runner_shutdown:
                raise _OrgBusyError("daemon_shutting_down")
            if self._attachment_swap_pending or self._attachment_swap_failed or slug in self._startup_held_orgs:
                raise _OrgBusyError("attachment_retiring")
            current = self.orgs_snapshot().get(slug)
            if current is not None:
                current.start_dashboard_projection()
                return current
            if any(owner.get("slug") == slug for owner in self._attachment_owners.values()):
                raise _OrgBusyError("attachment_native_in_flight_or_unsafe")
            assert self.runtime is not None
            owner = {"slug": slug, "runtime": self.runtime, "org_map": self.orgs,
                     "root": self.runtime.orgs_dir / slug,
                     "profiles": self.profile_coordinator, "org": None, "published": False,
                     "task": asyncio.current_task(), "native_token": None}
            token = object()
            with self._org_map_lock:
                self._attachment_owners[token] = owner
            primary = None
            try:
                await self._attachment_native(owner, lambda: self._load_attachment(owner))
                org = owner["org"]
                native_token = object()
                if not org._acquire_native_task(native_token):
                    raise _OrgBusyError("daemon_shutting_down")
                owner["native_token"] = native_token
                # Actual asyncio references/publication stay on their loop.
                org.orchestrator.attach_queue(self.queue)
                org.orchestrator.attach_sessions(org.sessions)
                org.orchestrator.attach_host_supervisor(self.host_supervisor)
                org._profile_coordinator = owner["profiles"]
                org.workflow_authority._profile_coordinator = owner["profiles"]
                org._cleanup_diagnostic_unavailable = "dynamic_attachment_unsupported"
                loop = asyncio.get_running_loop()
                org.orchestrator.attach_thread_queue(org.thread_queue, loop, rediscover=False)
                await self._attachment_native(owner, lambda: self._publish_attachment(owner))
                # Reuse the original returned-notification owner, with its actual
                # raw queue handoff on this loop, before releasing native lifetime.
                from runtime.daemon.queue import _AttachmentNotificationQueue
                queue = _AttachmentNotificationQueue(self.queue, loop, org.thread_queue)
                owner["notifications"] = queue
                await self._attachment_native(owner, lambda: org.orchestrator._rediscover_returned(queue=queue))
                await queue.join_puts()
                self.broken_orgs.pop(slug, None)
            except BaseException as exc:
                primary = exc
                owner["primary"] = exc
                raise
            finally:
                # A successful Future is insufficient if native retirement is
                # unknown. The ticket and actual loaded handle stay reachable.
                with self._org_map_lock:
                    uncertain = any(w["owner"] is owner for w in self._attachment_workers.values())
                notifications = owner.get("notifications")
                if notifications is not None and notifications.has_unretired_puts():
                    uncertain = True
                if owner["org"] is None and owner.get("db_construction_started") and not owner.get("load_db_closed"):
                    uncertain = True
                if not uncertain:
                    org = owner["org"]
                    if owner["native_token"] is not None:
                        org._release_native_task(owner["native_token"])
                        owner["native_token"] = None
                    safe = True
                    if org is not None and not owner["published"]:
                        try:
                            await self._attachment_native(owner, org.close)
                        except BaseException as cleanup:
                            safe = False
                            owner["close_error"] = cleanup
                            if primary is None:
                                raise
                            primary.add_note("unpublished attachment close failed: " + type(cleanup).__name__)
                    if safe:
                        with self._org_map_lock:
                            del self._attachment_owners[token]
            # All native intervals, queue handoffs and lifetime retirement have
            # completed successfully. A failed/cancelled attachment never starts
            # a refresh; the shielded attachment still owns caller disconnects.
            org.start_dashboard_projection()
            if self._workflow_integrity_monitor is not None:
                self._workflow_integrity_monitor.launch_light_attach(org)
            self.start_thread_file_lifecycles()
            return org

    def _load_attachment(self, owner: dict) -> None:
        slug, root = owner["slug"], owner["root"]
        org = OrgState.load(slug=slug, root=root, settings=self.settings, attachment_owner=owner)
        owner["org"] = org  # strong handle before selector validation can fail
        if org._startup_publication_held:
            from runtime.workflows.profile_coordinator import ProfileCoordinatorError
            raise ProfileCoordinatorError("profile_consumer_changed")
        profiles = owner["profiles"]
        org._profile_coordinator = profiles
        org.workflow_authority._profile_coordinator = profiles
        if profiles is not None:
            # Prepare the unpublished dependency projection before the bound
            # selector writer. Final attachment recaptures global/local inputs
            # under its own leases before insertion; this is no serving grant.
            with profiles.dynamic_org_attachment(org):
                pass
        from runtime.orchestrator.active_authority_policy import is_eligible_policy_manager
        for team in org.teams.teams():
            manager = org.teams.executable_manager_for_team(team)
            if manager is not None and is_eligible_policy_manager(
                root=org.root, agent_name=manager, team=team, teams=org.teams,
            ):
                org.workflow_authority.ensure_authority_selector(
                    team=team, publisher="daemon-dynamic-add:selector-initialization",
                )

    def _publish_attachment(self, owner: dict) -> None:
        org, profiles = owner["org"], owner["profiles"]
        def insert() -> None:
            with self._org_map_lock:
                if (self._runner_shutdown or self.runtime is not owner["runtime"]
                        or self.orgs is not owner["org_map"]
                        or self.profile_coordinator is not profiles
                        or (profiles is not None and profiles.orgs is not self.orgs)
                        or org.slug in self.orgs):
                    raise _OrgBusyError("attachment_changed_during_preparation")
                self.orgs[org.slug] = org
                owner["published"] = True
        if profiles is None:
            insert()
        else:
            # Acquire/use/release every native profile/publication lease on
            # THIS worker, including publication before the leases are released.
            with profiles.dynamic_org_attachment(org):
                insert()

    def _assert_can_remove_org(self, slug: str) -> OrgState | None:
        if self._runner_shutdown:
            raise _OrgBusyError("daemon_shutting_down")
        if slug in self._startup_held_orgs or self._attachment_swap_failed:
            raise _OrgBusyError("attachment_retiring")
        current = self.orgs_snapshot().get(slug)
        if current is not None:
            current._assert_runners_idle()
            in_flight = current.db.get_nonterminal_task_ids()
            if in_flight:
                raise _OrgBusyError("active_tasks_in_flight", task_ids=in_flight)
        return current

    async def remove_org(self, slug: str) -> None:
        async with self.orgs_lock:
            # Local checks only: C may own the DB through a stalled COMMIT.
            # Reach finite revoke before any DB-backed task preflight.
            if self._runner_shutdown:
                raise _OrgBusyError("daemon_shutting_down")
            current = self.orgs_snapshot().get(slug)
            if current is not None:
                current._assert_runners_idle(thread_releases=False)
            captured = self._capture_attachments()
            if current is not None:
                self._revoke_thread_releases(current)
                current._revoke_cleanup_diagnostics()
        # Never await a native scan under orgs/root/move/terminal locks.
        if current is not None:
            await self._drain_thread_releases(current)
            await self._drain_cleanup_diagnostics(current)
        async with self.orgs_lock:
            self._assert_attachments_unchanged(captured)
            current = self._assert_can_remove_org(slug)
            if current is not None:
                current.dashboard_projection.cancel_scheduler()
                await current.dashboard_projection.reap_scheduler()
                try:
                    # Reaping yields: renew the original preflight before close.
                    self._assert_attachments_unchanged(captured)
                    self._assert_can_remove_org(slug)
                    self._close_attachments((current,))
                except BaseException:
                    # Reader/preflight refusals leave the original org usable.
                    # Failed closes retain their existing retirement fence.
                    if (self.orgs_snapshot().get(slug) is current
                            and id(current) not in self._retiring_orgs
                            and not self._runner_shutdown):
                        current.start_dashboard_projection()
                    raise
                with self._org_map_lock:
                    self.orgs.pop(slug)
                    self._attachment_closes.pop(id(current))
                    self._retiring_orgs.discard(id(current))

    async def close_all(self) -> None:
        # Own the whole close across repeated caller cancellation, including
        # native upload drains. Only re-raise after all databases are closed.
        self._stop_runner_admission()
        task = asyncio.create_task(self._close_all())
        cancellation = None
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError as exc:
                cancellation = cancellation or exc
        task.result()
        if cancellation is not None:
            raise cancellation

    async def _close_all(self) -> None:
        await self._drain_direct_connect()
        for org in self._all_orgs_snapshot().values():
            await org._workflow_stops.drain()
        if self.host_cleanup_recovery is not None:
            await self.host_cleanup_recovery.close()
        await self._drain_attachments()
        await self.stop_thread_file_lifecycles()
        captured = self._capture_attachments()
        await self._drain_thread_releases()
        self._assert_attachments_unchanged(captured)
        self._revoke_cleanup_diagnostics()
        await self._drain_cleanup_diagnostics()
        # Refuse native users before any service/org closure. The final
        # all-org preflight below renews this after the service/lock awaits.
        self.queue.assert_native_idle()
        for org in self._all_orgs_snapshot().values():
            org._assert_runners_idle()
        async with self.orgs_lock:
            self._assert_attachments_unchanged(captured)
            # Fail before any close if an unexpected caller still owns an org.
            # Lifespan joins the actual runners; cancellation is not that proof.
            self.queue.assert_native_idle()
            for org in self._all_orgs_snapshot().values():
                org._assert_runners_idle()
                org._assert_cleanup_diagnostics_idle()
            orgs = tuple(self._all_orgs_snapshot().values())
            for org in orgs:
                org.dashboard_projection.cancel_scheduler()
            for org in orgs:
                await org.dashboard_projection.reap_scheduler()
            self._close_attachments(orgs)
            with self._org_map_lock:
                self.orgs.clear()
                self._startup_held_orgs.clear()
                self._retiring_orgs.difference_update(id(org) for org in orgs)
        if self.direct_connect_authority_store is not None:
            self.direct_connect_authority_store.close()
        self._shutdown_complete = True
