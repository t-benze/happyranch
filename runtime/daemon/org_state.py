"""Per-org runtime state: DB, queue events, sessions, teams, locks.

One ``OrgState`` per active org under ``<runtime>/orgs/<slug>/``. Constructed
once at daemon startup (via ``DaemonState.from_runtime``) or lazily on
``happyranch orgs init <slug>``. Each instance is fully self-contained — no
cross-references to other orgs.
"""
from __future__ import annotations

import asyncio
import logging
import sqlite3
import threading
import uuid
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from runtime.daemon.lifetime_lock import LockProof
    from runtime.infrastructure.thread_file_upload_service import ThreadFileUploads
    from runtime.daemon.thread_file_lifecycle import ThreadFileLifecycle
    from runtime.infrastructure.org_access_fence import OrgAccessFence
    from runtime.infrastructure.memory_collection import CollectionObserver
    from runtime.daemon.cleanup_diagnostics import _Attachment

from runtime.config import Settings
from runtime.daemon.dream_queue import DreamQueue
from runtime.daemon.event_bus import EventBus
from runtime.daemon.schedule_queue import ScheduleQueue
from runtime.daemon.wake_queue import WakeQueue
from runtime.daemon.sessions import SessionTracker
from runtime.daemon.thread_queue import ThreadQueue
from runtime.infrastructure.database import Database
from runtime.infrastructure.thread_store import ThreadStore
from runtime.infrastructure.workflow_schema_load import org_load_validation, read_workflow_schema_for_org_load
from runtime.workflows.cutover import WorkflowCutoverStore
from runtime.models import BlockKind, TaskStatus
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.dashboard_projection import DashboardProjectionManager
from runtime.orchestrator.orchestrator import Orchestrator
from runtime.orchestrator.org_validation import validate_team_membership
from runtime.orchestrator.teams import TeamsRegistry
from runtime.workflows.authority import WorkflowAuthorityCoordinator
from runtime.workflows.coding_builtin import CodingBuiltinStore
from runtime.workflows.repository_artifacts import WorkflowRepositoryArtifactService

logger = logging.getLogger(__name__)


@contextmanager
def _startup_load_timing() -> Iterator[None]:
    from runtime.daemon.__main__ import _startup_span
    with _startup_span("org_load"):
        yield


def _build_authority_evaluator():
    """S6a: production semantics come from the authenticated manager result.

    The injectable evaluator seam remains available to strict unit fakes and
    legacy static-policy tests; production never launches a second LLM.
    """
    return None


class _OrgBusyError(RuntimeError):
    """Process-local lifetime refusal, mapped by the existing unload route."""

    def __init__(self, code: str, *, task_ids: list[str] | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.task_ids = task_ids


class _WorkflowStops:
    """Keep the attachment until every submitted original control returns."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="workflow-stop")
        self._pending: set[Future] = set()
        self._closed = False

    def submit(self, operation: Callable, control: Callable) -> Future:
        # submit() can enqueue before starting a worker and then raise.
        # Only an operation linked to a tracked future may touch the org.
        admitted = False
        def run() -> bool:
            with self._lock:
                if not admitted:
                    return False
            return operation(control)

        with self._lock:
            if self._closed:
                raise _OrgBusyError("workflow_stops_closed")
            future = self._pool.submit(run)
            self._pending.add(future)
            future.add_done_callback(self._retire)
            admitted = True
            return future

    def _retire(self, future: Future) -> None:
        with self._lock:
            self._pending.remove(future)

    def assert_idle(self) -> None:
        with self._lock:
            if self._pending:
                raise _OrgBusyError("workflow_stops_in_flight")

    def close_idle(self) -> None:
        with self._lock:
            self.assert_idle()
            self._closed = True
        self._pool.shutdown()

    async def drain(self) -> None:
        with self._lock:
            self._closed = True
            pending = tuple(self._pending)
        # Cancellation of a waiter must never cancel an original take.
        await asyncio.gather(*(asyncio.shield(asyncio.wrap_future(f)) for f in pending),
                             return_exceptions=True)
        self.close_idle()


@dataclass
class OrgState:
    slug: str
    root: Path                        # <runtime>/orgs/<slug>
    db: Database
    teams: TeamsRegistry
    settings: Settings
    orchestrator: Orchestrator
    workflow_authority: WorkflowAuthorityCoordinator = field(init=False)
    workflow_coding_builtin: CodingBuiltinStore = field(init=False)
    workflow_sequential_dispatch: Any = field(init=False)
    workflow_repository_artifacts: WorkflowRepositoryArtifactService = field(init=False)
    memory_collection: CollectionObserver | None = field(init=False, default=None)
    memory_collection_unavailable: str | None = field(init=False, default=None)
    naming_readiness: str = field(init=False, default="unavailable")
    naming_diagnostic: str | None = field(init=False, default="naming_not_initialized")
    naming_install_diagnostic: str | None = field(init=False, default=None)
    sessions: SessionTracker = field(default_factory=SessionTracker)
    db_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    kb_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    teams_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    thread_queue: ThreadQueue = field(default_factory=ThreadQueue)
    dream_queue: DreamQueue = field(default_factory=DreamQueue)
    wake_queue: WakeQueue = field(default_factory=WakeQueue)
    schedule_queue: ScheduleQueue = field(default_factory=ScheduleQueue)
    event_bus: EventBus = field(init=False)
    thread_store: ThreadStore = field(init=False)
    thread_file_uploads: ThreadFileUploads | None = field(init=False, default=None)
    _thread_file_lifecycle: ThreadFileLifecycle | None = field(init=False, default=None, repr=False)
    _thread_file_startup_proof: Any = field(init=False, default=None, repr=False)
    _dream_startup_proof: LockProof | None = field(init=False, default=None, repr=False)
    # Dashboard projection: per-org durable last-known-good cache, refreshed
    # every 10s by a coalesced asyncio scheduler. The HTTP route reads ONLY
    # from this projection; it never calls compose_dashboard_summary directly.
    dashboard_projection: DashboardProjectionManager = field(init=False)
    # THR-229 checkpoint C2: owning daemon-process UUID recorded as the
    # ``origin_boot_id`` on every admitted v2 attempt.  It is allocated once per
    # live OrgState (daemon process), never per request and never from an OS
    # boot identifier.  It is an ownership marker, not a credential.
    authority_v2_origin_boot_id: str = field(default_factory=lambda: str(uuid.uuid4()))

    _workflow_stops: _WorkflowStops = field(init=False, default_factory=_WorkflowStops, repr=False)

    # Event-loop-only: admission and detach/close contain no await. This tracks
    # actual runner callers through native finish, not durable owner clearance.
    _runner_admission_closed: bool = field(init=False, default=False, repr=False)
    _startup_authority_error: BaseException | None = field(init=False, default=None, repr=False)
    _startup_publication_held: bool = field(init=False, default=False, repr=False)
    _workflow_light_audit_pending: bool = field(init=False, default=False, repr=False)
    _local_close_complete: bool = field(init=False, default=False, repr=False)
    _local_close_error: BaseException | None = field(init=False, default=None, repr=False)
    _runner_tasks: set[asyncio.Task] = field(init=False, default_factory=set, repr=False)
    # Queue tokens survive consumer cancellation through native retirement.
    _native_task_users: set[object] = field(init=False, default_factory=set, repr=False)

    # Diagnostic acquisition is separate from ordinary runner/task busy state.
    # A revoked attachment is never re-admitted by detach refusal or reload.
    _cleanup_diagnostic_attachment: _Attachment | None = field(init=False, default=None, repr=False)
    _cleanup_diagnostic_unavailable: str | None = field(init=False, default="not_initial_attachment", repr=False)
    _cleanup_diagnostic_users: set[object] = field(init=False, default_factory=set, repr=False)

    # C is independent of diagnostic B and ordinary runner/task ownership.
    _thread_release_attachment: Any = field(init=False, default=None, repr=False)
    _thread_release_users: set[object] = field(init=False, default_factory=set, repr=False)

    def _acquire_thread_release(self, operation) -> bool:
        a = self._thread_release_attachment
        if (self._runner_admission_closed or a is None or operation.attachment is not a
                or not a.intake or a.revoked or not a.current()):
            return False
        self._thread_release_users.add(operation)
        return True

    def _release_thread_release(self, operation) -> None:
        self._thread_release_users.remove(operation)

    def _revoke_thread_releases(self) -> None:
        if self._thread_release_attachment is not None:
            self._thread_release_attachment.revoke()

    def _assert_thread_releases_idle(self) -> None:
        if self._thread_release_users or getattr(self.db, "_thread_release_settings_unsafe", False):
            raise _OrgBusyError("thread_release_native_in_flight_or_unsafe")

    def _acquire_cleanup_diagnostic(self, token: _Attachment) -> bool:
        if (self._runner_admission_closed or self._cleanup_diagnostic_attachment is not token
                or token.revoked.is_set()):
            return False
        self._cleanup_diagnostic_users.add(token)
        return True

    def _release_cleanup_diagnostic(self, token: _Attachment) -> None:
        self._cleanup_diagnostic_users.remove(token)

    def _revoke_cleanup_diagnostics(self) -> None:
        if self._cleanup_diagnostic_attachment is not None:
            self._cleanup_diagnostic_attachment.revoke()
        self._cleanup_diagnostic_unavailable = "attachment_revoked"

    def _assert_cleanup_diagnostics_idle(self) -> None:
        if self._cleanup_diagnostic_users:
            raise _OrgBusyError("cleanup_diagnostic_native_in_flight_or_unsafe")

    @contextmanager
    def _runner_lifetime(self) -> Iterator[bool]:
        if self._runner_admission_closed:
            # A queue consumer may still hold this old OrgState after detach.
            # Refuse before it can reserve an owner or touch the closed DB.
            yield False
            return
        task = asyncio.current_task()
        if task is None:
            raise RuntimeError("org runner requires an asyncio task")
        registered = task not in self._runner_tasks
        self._runner_tasks.add(task)
        try:
            yield True
        finally:
            if registered:
                self._runner_tasks.remove(task)

    def _acquire_native_task(self, owner: object) -> bool:
        # Like runner registration, submission/close is event-loop-only.
        if self._runner_admission_closed:
            return False
        self._native_task_users.add(owner)
        return True

    def _release_native_task(self, owner: object) -> None:
        self._native_task_users.remove(owner)

    def _assert_runners_idle(self, *, thread_releases: bool = True) -> None:
        if thread_releases:
            self._assert_thread_releases_idle()
        self._workflow_stops.assert_idle()
        if self._native_task_users:
            raise _OrgBusyError("native_tasks_in_flight")
        if self._runner_tasks:
            raise _OrgBusyError("active_runners_in_flight")

    _TERMINAL_STATUS_TO_EVENT = {
        TaskStatus.COMPLETED: "task_complete",
        TaskStatus.FAILED: "task_failed",
        # A superseded-resolution is a non-failure terminal, so it replays as a
        # completion-class event; `_synthesize_terminal_event` carries the
        # precise label in `outcome` ("superseded").
        TaskStatus.SUPERSEDED: "task_complete",
        # Path B: cancellation is a non-success terminal, so it replays as a
        # failure-class event — mirroring how SUPERSEDED rides the
        # completion class — with the precise label in `outcome` ("cancelled").
        # Avoids inventing a new EventBus event type. (The founder-facing record
        # is the distinct `log_task_cancelled` audit row; this map only governs
        # terminal-event replay synthesis.)
        TaskStatus.CANCELLED: "task_failed",
    }

    def __post_init__(self) -> None:
        from runtime.identities.registry import prepare_message_addresses, validate_message_addresses
        self.db._thread_address_prepare = lambda body: prepare_message_addresses(self, body)
        self.db._thread_address_validate = lambda addresses: validate_message_addresses(self, addresses)
        try:
            from runtime.infrastructure.memory_collection import CollectionObserver
            self.memory_collection = CollectionObserver(org=self.slug, root=self.root, db=self.db)
            self.memory_collection.context = self
            self.db._memory_collection_context = self
            self.orchestrator.attach_memory_collection(self.memory_collection)
        except Exception:
            self.memory_collection_unavailable = "observer_initialization_failed"
            if self.memory_collection is not None:
                self.memory_collection.unavailable(self.memory_collection_unavailable)
            logger.exception("org %r: memory collection observation unavailable", self.slug)
        self.workflow_authority = WorkflowAuthorityCoordinator(
            db=self.db,
            org_slug=self.slug,
            root=self.root,
            teams=self.teams,
        )
        self.workflow_coding_builtin = CodingBuiltinStore(self)
        from runtime.workflows.sequential_dispatch import SequentialDispatcher
        self.workflow_sequential_dispatch = SequentialDispatcher(self)
        self.workflow_repository_artifacts = WorkflowRepositoryArtifactService()
        if self.orchestrator is not None:
            self.orchestrator._workflow_sequential_dispatch = self.workflow_sequential_dispatch
            from runtime.orchestrator.workflow_continuation import WorkflowContinuation
            self.orchestrator._workflow_continuation = WorkflowContinuation(self)
        self.db._workflow_sequential_dispatch = self.workflow_sequential_dispatch
        from runtime.orchestrator.workflow_continuation import WorkflowContinuation
        self.db._workflow_continuation = WorkflowContinuation(self)
        self.dashboard_projection = DashboardProjectionManager(
            org_slug=self.slug, org_root=self.root,
        )
        def loader(task_id: str) -> list[dict]:
            task = self.db.get_task(task_id)
            if task is not None:
                # Task Activity: gather audit logs for the root task and all
                # descendants (children, grandchildren, etc.), then merge and
                # deduplicate in chronological order (by audit-log id).
                task_ids = [task_id]
                task_ids.extend(self.db.get_descendant_task_ids(task_id))
                all_logs: list[dict] = []
                for tid in task_ids:
                    all_logs.extend(self.db.get_audit_logs(tid))
                # Deduplicate by id, sort chronologically.
                seen: set[int] = set()
                history: list[dict] = []
                for log in sorted(all_logs, key=lambda x: x["id"]):
                    if log["id"] not in seen:
                        seen.add(log["id"])
                        history.append({"type": "audit", **log})
            else:
                # Non-task topic (thread:*, job:*) or unknown task id:
                # preserve existing behavior — try audit logs for the raw
                # topic string (always empty for non-task topics).
                history = [
                    {"type": "audit", **log}
                    for log in self.db.get_audit_logs(task_id)
                ]
            terminal = self._synthesize_terminal_event(task) if task else None
            if terminal is not None:
                history.append(terminal)
            return history
        self.event_bus = EventBus(history_loader=loader)
        self.thread_store = ThreadStore(self.root / "threads")
        from runtime.infrastructure.thread_archive import bind_thread_archive_notifications
        bind_thread_archive_notifications(self)
        if self.orchestrator is not None:
            self.orchestrator._signal_task_discussion = self._signal_task_discussion

    def _signal_task_discussion(self, root_id: str) -> None:
        from runtime.daemon.thread_breaker_scheduler import deliver_task_discussion

        loop = self.orchestrator._main_loop
        if loop is not None and loop.is_running():
            delivery = deliver_task_discussion(self, root_id)
            try:
                asyncio.run_coroutine_threadsafe(delivery, loop)
            except RuntimeError:
                delivery.close()
                raise

    def start_dashboard_projection(self, loop: asyncio.AbstractEventLoop | None = None) -> asyncio.Task:
        """Load the last good snapshot and start one refresh task on this loop."""
        mgr = self.dashboard_projection
        if mgr._refresh_task is not None and not mgr._refresh_task.done():
            return mgr._refresh_task
        from runtime.infrastructure.kb_store import KBStore
        persisted = mgr.load_from_disk()
        if persisted is not None:
            mgr._projection = persisted
            logging.getLogger("happyranch.daemon").info(
                "dashboard projection loaded from disk for org %s (generated_at=%s)",
                self.slug, persisted.generated_at.isoformat(),
            )
        return mgr.start_scheduler(
            db=self.db, kb_store=KBStore(self.root / "kb"), teams=self.teams,
            loop=loop, initial_warm=True,
        )

    def memory_collection_observation(self) -> dict:
        """Read this serving org; observation failure never changes launch state."""
        try:
            from runtime.infrastructure.memory_collection import serving_observation, current_epoch_references, _census_budget
            with _census_budget(captures=2):
                return current_epoch_references(self, serving_observation(self))
        except Exception:
            # Module/constructor acquisition can itself be unavailable. Keep the
            # ordinary audit route usable without importing a second observer.
            from datetime import datetime, timezone
            return {"contract_version": 1, "org": self.slug, "boot_id": None,
                    "installed_identity": None, "generation": None, "assigned_intents": None,
                    "intent_digest": None, "phase_counts": None, "phase_digests": None,
                    "active_preparations": None,
                    "observation_error": self.memory_collection_unavailable or "observation_unavailable",
                    "latest_seal_audit_id": None, "epoch_id": None, "epoch_audit_id": None,
                    "sampled_at": datetime.now(timezone.utc).isoformat(), "data_through": None}

    def bind_authority_v2_owner(self) -> None:
        """Bind the real owning-process identity + permission-surface reader.

        THR-229 checkpoint C3d4b: the v2 claim/publication/housekeeping writers
        read a trusted daemon-process boot identity and a server-owned
        permission-surface digest.  Both bindings previously existed only on the
        test/store seam; production now binds them once per live ``OrgState``,
        BEFORE any startup recovery/publication and before the API admits work.

        This allocates no new identity (``authority_v2_origin_boot_id`` already
        exists) and rewrites no permission generation: the reader is the existing
        strict server-side digest reader, closed over this org's orchestrator.
        """
        from runtime.orchestrator.authority import _strict_permission_surface_digest

        self.db.bind_authority_policy_v2_process_boot_id(
            self.authority_v2_origin_boot_id
        )
        orchestrator = self.orchestrator

        def _reader(agent: str) -> str:
            return _strict_permission_surface_digest(orchestrator, agent)

        self.db.bind_authority_policy_v2_permission_surface_reader(_reader)

    def _synthesize_terminal_event(self, task) -> dict | None:
        if task.status in self._TERMINAL_STATUS_TO_EVENT:
            return {
                "type": self._TERMINAL_STATUS_TO_EVENT[task.status],
                "outcome": task.status.value,
                "synthesized": True,
                "timestamp": self._terminal_event_timestamp(task),
            }
        # Path B: escalated is a top-level non-terminal status. Late
        # subscribers still get the right synthesized event.
        if task.status == TaskStatus.ESCALATED:
            return {
                "type": "task_blocked",
                "outcome": "escalated",
                "synthesized": True,
                "timestamp": self._terminal_event_timestamp(task),
            }
        return None

    @staticmethod
    def _terminal_event_timestamp(task) -> str:
        """Durable persisted timestamp for a synthesized terminal replay event.

        ``completed_at`` is authoritative when the task actually reached a
        terminal state (COMPLETED/FAILED/SUPERSEDED/CANCELLED all write it).
        Legacy rows with a NULL ``completed_at`` fall back to ``updated_at`` —
        the last durable write — mirroring ``list_agent_tasks``'s
        ``COALESCE(completed_at, updated_at, created_at)`` ordering. We never
        manufacture wall-clock time at replay.

        ESCALATED is non-terminal by design: ``try_escalate`` and
        ``try_escalate_over_budget`` write only ``updated_at`` (the transition
        timestamp), never ``completed_at`` — so the fallback naturally yields
        the escalation transition without reinterpreting ``completed_at``.
        """
        ts = task.completed_at or task.updated_at
        return ts.isoformat()

    @classmethod
    @_startup_load_timing()
    def load(cls, *, slug: str, root: Path, settings: Settings, attachment_owner: dict | None = None,
             access_fence: OrgAccessFence | None = None,
             startup_lock_proof: Any = None) -> "OrgState":
        from runtime.infrastructure.org_access_fence import OrgAccessFence, bind_org_fence
        owner = attachment_owner if attachment_owner is not None else {}
        owner['load_db_closed'] = True
        fence = access_fence if access_fence is not None else OrgAccessFence.acquire(root)
        if fence.root != root or fence.exclusive:
            raise ValueError('org_access_attachment_fence_mismatch')
        owner['access_fence'] = fence
        try:
            fence.assert_held()
            state = cls._load_fenced(slug=slug, root=root, settings=settings,
                                     attachment_owner=owner, access_fence=fence,
                                     startup_lock_proof=startup_lock_proof)
            bind_org_fence(fence)
            return state
        except BaseException:
            # The inner loader records whether its ORIGINAL connection closed.
            # No new handle, dead PID or terminal task supplies that proof.
            if owner.get('load_db_closed'):
                fence.close()
            else:
                fence.retain_unknown()
            raise

    @classmethod
    def _load_fenced(cls, *, slug: str, root: Path, settings: Settings,
                     attachment_owner: dict | None, access_fence: OrgAccessFence,
                     startup_lock_proof: Any = None) -> "OrgState":
        from runtime.daemon.__main__ import _startup_span
        paths = OrgPaths(root=root)
        from runtime.identities.schema import preflight
        if attachment_owner is not None and attachment_owner.get('startup_acquisition'):
            # The historical diagnostic is advisory. Its separate native open
            # must not introduce a replenished five-second busy wait.
            from runtime.identities.schema import validate_names
            naming_preflight = None
            diagnostic = None
            try:
                diagnostic = sqlite3.connect(paths.db_path.as_uri() + '?mode=ro', uri=True, timeout=0)
                attachment_owner['naming_connection'] = diagnostic
                attachment_owner['load_db_closed'] = False
                diagnostic.execute('PRAGMA query_only=ON')
                validate_names(diagnostic, org_slug=slug)
            except (ValueError, sqlite3.DatabaseError, OSError):
                naming_preflight = 'naming_preflight_unavailable'
            finally:
                if diagnostic is not None:
                    diagnostic.close()
                    attachment_owner['load_db_closed'] = True
                    del attachment_owner['naming_connection']
        else:
            naming_preflight = preflight(paths.db_path, org_slug=slug)
        if attachment_owner is not None:
            attachment_owner["db_construction_started"] = True
        with _startup_span("org_database"):
            db = Database(paths.db_path, construction_owner=attachment_owner,
                          acquisition_timeout=0 if attachment_owner is not None
                          and attachment_owner.get('startup_acquisition') else None)
            db._org_access_fence = access_fence
        if attachment_owner is not None:
            attachment_owner["load_db"] = db
        state = None
        try:
            with org_load_validation(db, org_slug=slug) as validation:
                from runtime.daemon.coding_startup_validation import CodingStartupValidation, deadline_interrupt
                deferred_coding = None
                with _startup_span("org_workflow_schema"):
                    with db._lock:
                        try:
                            read_workflow_schema_for_org_load(db._conn, expected_org_slug=slug, schema_only=True)
                        except sqlite3.OperationalError as exc:
                            if (attachment_owner is None or not attachment_owner.get('startup_acquisition')
                                    or not deadline_interrupt(exc) or db._conn.in_transaction):
                                raise
                            deferred_coding = CodingStartupValidation.defer(db, slug)
                # Retain the frozen org-owned extension after D38 schema or complete
                # compatibility validation, before producer attachment.
                # Generic Database never installs this extension.
                with _startup_span("org_team_move_schema", org=slug):
                    from runtime.infrastructure.team_move_store import install_team_move_schema, validate_team_move_schema
                    if deferred_coding is None:
                        install_team_move_schema(db, org_slug=slug)
                    else:
                        with db.coherent_read_view() as team_view:
                            if not validate_team_move_schema(team_view, org_slug=slug):
                                raise ValueError('team_move_schema_missing')
                with _startup_span("org_cutover_recovery", org=slug):
                    if deferred_coding is None:
                        WorkflowCutoverStore(db, org_slug=slug).recover_authorized()
                with _startup_span("org_pause_schema", org=slug):
                    from runtime.infrastructure.task_pause_controls import install_pause_schema, TaskPauseStore
                    install_pause_schema(db, org_slug=slug)
                    db._task_pause_store = TaskPauseStore(db, slug)
                with _startup_span("org_workflow_revalidation"):
                    if deferred_coding is None:
                        with db._lock:
                            read_workflow_schema_for_org_load(db._conn, expected_org_slug=slug, schema_only=True)
                with _startup_span("org_task_ownership", org=slug):
                    from runtime.infrastructure.workflow_task_ownership import install_task_ownership
                    if deferred_coding is None:
                        install_task_ownership(db, org_slug=slug)
                    else:
                        # The complete structural comparator proved the existing
                        # ownership layout. Every ordinary task still authenticates
                        # its persisted selected binding; no mark is installed.
                        db._task_ownership_org = slug
                with _startup_span("org_thread_file_schema", org=slug):
                    from runtime.infrastructure.thread_file_operations import install_thread_file_schema
                    install_thread_file_schema(db)
                with _startup_span("org_teams_load", org=slug):
                    teams = TeamsRegistry.load(root)
                # THR-095: one-shot seed — copy the 4 web-writable knobs from
                # config.yaml into the org_settings DB table exactly once per org.
                # Idempotent (sentinel); runs on every daemon startup but is a no-op
                # after the first run.
                with _startup_span("org_settings", org=slug):
                    from runtime.orchestrator.org_config import establish_reviewer_agents_policy
                    establish_reviewer_agents_policy(paths, db)
                    try:
                        from runtime.orchestrator.org_config import (
                            backfill_reviewer_agents_setting,
                            seed_org_settings_from_config,
                        )
                        seed_org_settings_from_config(paths, db)
                        # THR-175: reviewer_agents is a 5th knob orgs seeded before this
                        # change never received.  Backfill is idempotent (row-absent) and
                        # never overwrites an explicit setting.
                        backfill_reviewer_agents_setting(paths, db)
                    except Exception as exc:
                        logger.warning(
                            "org %r: org_settings seed skipped (non-fatal): %s", slug, exc
                        )

                # Refuse to attach if agent files and teams.yaml disagree. Raises
                # OrgConsistencyError on drift; DaemonState.from_runtime catches
                # per-org so one broken org cannot crash daemon startup, while
                # add_org propagates so explicit founder actions fail loudly.
                with _startup_span("org_teams_validation", org=slug):
                    validate_team_membership(paths, teams)
                with _startup_span("org_custom_skill_owners", org=slug):
                    from runtime.skills.custom.maintenance import backfill_owner_teams
                    backfill_owner_teams(db, teams, org_slug=slug)
                with _startup_span("org_orchestrator", org=slug):
                    orchestrator = Orchestrator(
                        db=db,
                        settings=settings,
                        paths=paths,
                        slug=slug,
                        teams=teams,
                        authority_evaluator=_build_authority_evaluator(),
                    )
                # Only initial main construction forwards its actual acquired
                # lock proof. Capture before this FIRST restore destroys the
                # prepared/possible-launch distinction; dynamic loads omit it.
                if startup_lock_proof is not None:
                    from runtime.daemon.preparation_recovery import StartupPreparations
                    orchestrator._startup_preparations = StartupPreparations(orchestrator, startup_lock_proof)
                with _startup_span("org_pause_restore", org=slug):
                    from runtime.orchestrator.task_pause import restore_pause_preparations
                    restore_pause_preparations(orchestrator)
                with _startup_span("org_state", org=slug):
                    state = cls(
                        slug=slug,
                        root=root,
                        db=db,
                        teams=teams,
                        settings=settings,
                        orchestrator=orchestrator,
                    )
                if attachment_owner is not None:
                    attachment_owner["org"] = state
                from runtime.daemon.thread_file_lifecycle import read_configuration, reference_check_for
                from runtime.infrastructure.thread_file_upload_service import ThreadFileUploads
                state.thread_file_uploads = ThreadFileUploads(
                    root.parent.parent, root, db, read_configuration(paths.org_config_path),
                    reference_check=reference_check_for(state))
                state._thread_file_startup_proof = startup_lock_proof
                state._dream_startup_proof = startup_lock_proof
                from runtime.identities.registry import read_name_metadata, load_names
                # Binding reads current validated org metadata at prompt construction;
                # no cached snapshot, reconciliation or new launch/readiness gate.
                orchestrator._name_metadata_reader = lambda: read_name_metadata(state)
                state.naming_diagnostic = naming_preflight
                # Observe original native/ordinary ownership before any startup
                # writer. UNKNOWN survives a cold boot and cannot be republished or
                # adopted merely because its process/lease disappeared.
                from runtime.infrastructure.producer_admission import (
                    NativeWriterStore,
                    historical_disk_sweep,
                    native_owner_uncommitted,
                )
                from runtime.orchestrator.team_move import DeferredTeamMove
                from runtime.workflows.authority import WorkflowAuthorityError
                from runtime.workflows.profile_coordinator import startup_forward_remove_profile
                with _startup_span("org_startup_owner", org=slug):
                    try:
                        with db._lock:
                            history = NativeWriterStore(db, slug).history_uncommitted()
                            active = state.workflow_authority._active_journal(db._conn, state.workflow_authority.namespace)
                            # THR320seq477 extended to startup: a stale nightly sweep
                            # touches only workspaces, never what startup publishes. An
                            # unavailable native owner keeps every record blocking.
                            try:
                                owner = native_owner_uncommitted(db)
                            except DeferredTeamMove:
                                owner = None
                            unsettled = any(
                                row.state != "settled"
                                and (owner is None or (
                                    not historical_disk_sweep(key, row, owner.writers)
                                    and startup_forward_remove_profile(state, row, owner.writers) is None))
                                for key, row in history.items()
                            )
                            ordinary = (active is not None and active["publisher"] != "org-startup"
                                        and not active["publisher_invocation"].startswith("profile-coordinator:"))
                        if unsettled or ordinary:
                            raise WorkflowAuthorityError("authority_pointer_not_ready")
                    except (ValueError, sqlite3.DatabaseError, WorkflowAuthorityError) as exc:
                        state._startup_publication_held = True
                        state._runner_admission_closed = True
                        state._startup_authority_error = exc
                        logger.exception("org %r: original startup authority owner remains held", slug)
                if not state._startup_publication_held:
                    # Cold load has no concurrent route coroutine. Discovery stays
                    # outside short publication/profile leases.
                    with _startup_span("org_naming", org=slug):
                        if deferred_coding is None:
                            load_names(state)
                        else:
                            from runtime.identities.registry import refresh_names
                            with state.workflow_authority.writer_interval(publisher='identity_names_load') as interval:
                                refresh_names(state, writer=interval.native_disposition)
                    with _startup_span("org_workflow_authority", org=slug):
                        try:
                            state.workflow_authority.recover_or_publish()
                        except Exception as exc:
                            state._startup_authority_error = exc
                            logger.exception(
                                "org %r: workflow authority startup publication remains fenced", slug,
                            )
                with _startup_span("org_sequential_builtin", org=slug):
                    from runtime.workflows.sequential_builtin import SequentialBuiltinStore
                    if deferred_coding is None:
                        SequentialBuiltinStore(state).ensure_registered()
                state._workflow_light_audit_pending = bool(getattr(validation, 'light_reads', 0))
                return state
        except BaseException as primary:
            if attachment_owner is not None:
                attachment_owner["primary"] = primary
                if attachment_owner.get("org") is not None:
                    attachment_owner["org"]._runner_admission_closed = True
            # Unpublished construction has no queue/runner admission yet.
            try:
                if state is not None and state.thread_file_uploads is not None:
                    state.thread_file_uploads.close()
                db.close()
                if attachment_owner is not None:
                    attachment_owner["load_db_closed"] = True
            except BaseException as cleanup:
                if attachment_owner is not None:
                    attachment_owner["load_close_error"] = cleanup
                primary.add_note("unpublished org close failed: " + type(cleanup).__name__)
            raise

    def close(self) -> None:
        if self._local_close_complete:
            return
        if self._local_close_error is not None:
            raise self._local_close_error
        self._revoke_thread_releases()
        self._assert_thread_releases_idle()
        self._revoke_cleanup_diagnostics()
        self._assert_cleanup_diagnostics_idle()
        self._assert_runners_idle()
        self._workflow_stops.close_idle()
        self._runner_admission_closed = True
        # Runtime swap uses this synchronous close path too. Retire its idle
        # dashboard timer so lifespan cannot later join an endless old owner.
        self.dashboard_projection.cancel_scheduler()
        if self._thread_file_lifecycle is not None:
            self._thread_file_lifecycle.close_idle()
        if self.thread_file_uploads is not None:
            self.thread_file_uploads.close()
        try:
            self.db.close()
        except BaseException as exc:
            self._local_close_error = exc
            raise
        from runtime.infrastructure.org_access_fence import unbind_org_fence
        fence = getattr(self.db, '_org_access_fence', None)
        if fence is not None:
            unbind_org_fence(fence)
            fence.close()
        self._local_close_complete = True
