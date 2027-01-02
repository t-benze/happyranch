from __future__ import annotations

import sys
import json
import logging
import os
import sqlite3
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from collections.abc import Callable, Iterator
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

if TYPE_CHECKING:
    from runtime.orchestrator.agent_def import AgentDef
    from runtime.infrastructure.memory_collection import CollectionObserver, InvocationObservation
    from runtime.daemon.queue import TaskQueue
    from runtime.daemon.sessions import SessionTracker

from runtime.config import Settings
from runtime.infrastructure.audit_logger import AuditLogger
from runtime.infrastructure.database import Database
from runtime.infrastructure.db.authority_v2_admission import authenticated_omitted_result
from runtime.orchestrator.context_builder import refresh_session_instructions
from runtime.orchestrator.executor_registry import build_executor, get_registry
from runtime.models import (
    CompletionReport,
    LocalCiEvidence,
    NextStep,
    StepRecord,
    TaskRecord,
    TaskStatus,
    TokenUsage,
)
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.executors import (
    ClaudeExecutor,
    CodexExecutor,
    ExecutorResult,
    OpencodeExecutor,
    PiExecutor,
)
from runtime.orchestrator.task_scratch import (
    ScratchRootCreation,
    TaskScratchError,
    activate_task_scratch,
    prepare_task_scratch,
    reset_task_scratch,
)
from runtime.orchestrator.task_scratch_report import report_task_scratch
from runtime.orchestrator.org_config import (
    load_org_config,
    render_current_time_line,
    resolve_managed_skills_index,
    resolve_org_timezone_display,
)
from runtime.orchestrator.workspace_adapters import (
    format_repo_refresh_note,
    materialize_workspace_skills,
    refresh_workspace_repos,
    validate_workspace_skills_integrity,
)
from runtime.orchestrator.teams import TeamsRegistry

logger = logging.getLogger(__name__)
_memory_collection_invocation: ContextVar[InvocationObservation | None] = ContextVar("memory_collection_invocation", default=None)


def completion_report_from_result_row(
    task_id: str, row: dict, *, fallback_agent: str = "unknown",
) -> CompletionReport:
    """Reconstruct the authenticated completion carrier from one result row.

    All normal and recovery consumers remove the reserved self-evaluation
    and admission carriers before strict ``NextStep`` parsing, preserving the
    self-evaluation unchanged for the authority hook's bound validation.
    """
    decision: NextStep | None = None
    manager_self_evaluation = None
    raw_decision = row.get("decision_json")
    if raw_decision:
        try:
            parsed = json.loads(raw_decision)
            if isinstance(parsed, dict):
                manager_self_evaluation = parsed.pop(
                    "_manager_self_evaluation", None
                )
                parsed.pop("_authority_v2_admission", None)
                decision = NextStep(**parsed)
        except (json.JSONDecodeError, TypeError, ValueError, ValidationError):
            decision = None

    local_ci: LocalCiEvidence | None = None
    raw_local_ci = row.get("local_ci")
    if raw_local_ci:
        try:
            parsed_local_ci = json.loads(raw_local_ci)
            if isinstance(parsed_local_ci, dict):
                local_ci = LocalCiEvidence(**parsed_local_ci)
        except (json.JSONDecodeError, TypeError, ValueError, ValidationError):
            pass

    # Raw recovery rows and damaged ordinary rows must pass the same
    # reconstruction gate. A truncated list is not an empty list.
    risks = row.get("risks_flagged") or []
    if isinstance(risks, str):
        risks = json.loads(risks)

    waiting_on_job_ids = row.get("waiting_on_job_ids") or []
    if isinstance(waiting_on_job_ids, str):
        waiting_on_job_ids = json.loads(waiting_on_job_ids)

    return CompletionReport(
        task_id=task_id,
        agent=row.get("agent") or fallback_agent,
        status=row.get("status") or "completed",
        confidence=row.get("confidence_score") or 0,
        output_summary=row.get("output_summary") or "",
        verdict=row.get("verdict"),
        decision=decision,
        manager_self_evaluation=manager_self_evaluation,
        risks_flagged=risks,
        output_dir=row.get("output_dir"),
        waiting_on_job_ids=waiting_on_job_ids,
        local_ci=local_ci,
    )


class WorkspaceNotInitialized(RuntimeError):
    """Raised when an agent workspace is missing required skill files.

    Workspace bootstrap is an explicit, operator-driven step (`happyranch init-agent`)
    rather than an implicit side-effect of task runs. If the orchestrator
    discovers the workspace isn't ready, it fails fast with an actionable
    message instead of silently rejecting the task.
    """


class AgentUnavailableError(RuntimeError):
    """Raised when a task launch targets an agent with no active definition."""


class AgentTerminatedError(AgentUnavailableError):
    """Raised when a task launch targets an agent that has been terminated."""


def _indent(text: str, prefix: str) -> str:
    """Indent every line of text with prefix (for YAML block-literal emission)."""
    if not text:
        return prefix
    return "\n".join(prefix + line for line in text.splitlines())


class Orchestrator:
    def __init__(
        self,
        db: Database,
        settings: Settings,
        paths: OrgPaths,
        slug: str,
        teams: TeamsRegistry,
        authority_evaluator=None,
    ) -> None:
        self._db = db
        self._settings = settings
        self._paths = paths
        self._slug = slug
        from runtime.org_secrets.store import store_for
        self._org_secrets = store_for(paths.root)
        self._name_metadata_reader = None
        self._audit = AuditLogger(db)
        self._teams = teams
        from runtime.infrastructure.team_move_store import TeamMoveStore
        from runtime.orchestrator.team_move import TeamMoveCoordinator
        self._team_moves = TeamMoveCoordinator.for_org(TeamMoveStore(db, slug))
        self._team_moves.bind_teams(lambda: self._teams)
        self._team_moves.producers.root = paths.root
        # THR-181 Track A: deterministic injectable evaluator seam. The daemon
        # wires the production subprocess evaluator; CI wires the strict fake.
        # None disables evaluation (the hook fails closed to ESCALATE), which
        # is the deterministic posture for orchestrator unit tests.
        self._authority_evaluator = authority_evaluator
        self._queue: "TaskQueue | None" = None  # wired by daemon
        self._sessions: "SessionTracker | None" = None  # wired by daemon
        self._notifier = None  # wired by daemon
        self._thread_queue = None  # wired by daemon (ThreadQueue)
        self._main_loop = None    # wired by daemon (asyncio event loop for cross-thread enqueues)
        # Daemon-wide HostSessionSupervisor (THR-207 task-producer wiring):
        # wired by DaemonState.from_runtime alongside attach_queue/sessions;
        # None in tests/idle states — where the legacy uncontained launch
        # path (executor.run self-launch) remains byte-identical.
        self._host_supervisor = None

    @property
    def teams(self) -> TeamsRegistry:
        return self._teams

    @property
    def db(self) -> Database:
        """Read-only handle to the Database — used by the daemon's
        Dispatcher.heartbeat to stamp tasks.last_heartbeat for the
        currently-executing task without reaching into the private attribute."""
        return self._db

    def redeliver_team_move_tasks(self, *, native: Callable | None = None) -> Any:
        """Redeliver native deferred tasks under the historical method name."""
        if native is not None:
            return self._redeliver_team_move_tasks_native(native)
        from runtime.orchestrator.authority import enqueue_task_generation_aware
        if self._queue is None:
            from runtime.orchestrator.team_move import DeferredTeamMove
            raise DeferredTeamMove("team_move_task_queue_unavailable")
        def publish(task_id: str, metadata: dict | None) -> bool:
            return self._queue.enqueue_if_absent(self._slug, task_id, metadata=metadata,
                publisher=lambda: enqueue_task_generation_aware(self, self._queue, self._slug,
                    task_id, metadata=metadata))
        self._team_moves.redeliver_tasks(publish)

    async def _redeliver_team_move_tasks_native(self, native: Callable) -> None:
        from runtime.orchestrator.authority import _enqueue_task_generation_aware_native
        if self._queue is None:
            from runtime.orchestrator.team_move import DeferredTeamMove
            raise DeferredTeamMove("team_move_task_queue_unavailable")

        async def publish(task_id: str, metadata: dict | None) -> bool:
            return await self._queue._enqueue_if_absent_native(
                self._slug, task_id,
                publisher=lambda: _enqueue_task_generation_aware_native(
                    self, self._queue, self._slug, task_id, native=native, metadata=metadata,
                ),
            )

        await self._team_moves._redeliver_tasks_native(publish, native=native)

    def attach_queue(self, queue: "TaskQueue") -> None:
        """Daemon boot wires its TaskQueue so run_step can enqueue follow-ups.

        Decoupled from __init__ because tests construct an Orchestrator
        without a daemon, and because TaskQueue is owned by DaemonState, not
        the Orchestrator."""
        self._queue = queue

    def attach_sessions(self, tracker: "SessionTracker") -> None:
        """Daemon boot wires its SessionTracker so each spawned subprocess is
        registered as the active session for (task_id, agent) BEFORE the
        agent's `happyranch report-completion` callback can land. Without this, the
        completion endpoint rejects every callback as `unknown_session` (409)
        and the task fails silently with note="agent session failed"."""
        self._sessions = tracker
        self._team_moves.producers.sessions = tracker

    def attach_host_supervisor(self, supervisor) -> None:
        """Daemon boot wires the daemon-wide HostSessionSupervisor (THR-207
        task-producer wiring): task sessions then acquire a real admission
        lease, transfer atomic ownership at grant, launch through the selected
        capability backend, and register an opaque cancellation/cleanup
        control with SessionTracker. Tests/idle states leave it None and
        ``_run_agent`` keeps the legacy uncontained launch path."""
        self._host_supervisor = supervisor

    def attach_notifier(self, notifier) -> None:
        """Wire a notifier (mirrors attach_queue / attach_sessions)."""
        self._notifier = notifier

    def attach_thread_queue(self, thread_queue, main_loop, *, rediscover: bool = True) -> None:
        """Wire the per-org ThreadQueue and the daemon's main event loop.

        ``run_step`` runs on a thread-pool worker with no event loop of its
        own; ``asyncio.run_coroutine_threadsafe`` bridges the boundary.
        Decoupled from ``__init__`` for the same reason as ``attach_queue``
        — tests that build an Orchestrator without a daemon never call this
        and simply get the None-guarded skip path in ``_maybe_post_thread_followup``.
        """
        self._thread_queue = thread_queue
        self._main_loop = main_loop
        if rediscover:
            self._rediscover_returned()

    def _rediscover_returned(self, *, queue=None) -> None:
        """Original notification owner; dynamic attachment calls it natively."""
        from runtime.daemon.__main__ import _startup_span

        sequential = getattr(self, '_workflow_sequential_dispatch', None)
        if sequential is not None and sequential.org.slug == self._slug:
            from runtime.workflows.recovery import rediscover_returned
            try:
                with _startup_span('org_rediscover_sequential', org=self._slug):
                    rediscover_returned(sequential, queue=queue)
            except (ValueError, TypeError, sqlite3.Error):
                logger.exception('sequential caller notification rediscovery unavailable')
        continuation = getattr(self, '_workflow_continuation', None)
        if continuation is not None:
            try:
                with _startup_span('org_rediscover_continuation', org=self._slug):
                    continuation.rediscover(queue=queue, diagnostics=False)
            except (ValueError, TypeError, sqlite3.Error):
                logger.exception('workflow initiator continuation rediscovery unavailable')

    def notify_escalated(
        self, *, task_id: str, agent: str, reason: str, last_summary: str = "",
    ) -> None:
        """Schedule an out-of-band notification. Fire-and-forget — the
        orchestration loop never blocks on the network round-trip and never
        sees an exception from the notifier (the notifier swallows + audits
        its own errors)."""
        if self._notifier is None:
            return
        import asyncio
        import threading
        coro_factory = lambda: self._notifier.notify_escalated(
            task_id=task_id, agent=agent, reason=reason,
            last_summary=last_summary,
        )
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            # No running loop in this thread (typical: thread-pool worker
            # driven by run_step). Spawn a daemon thread that owns its own
            # event loop so the worker thread isn't blocked.
            threading.Thread(
                target=lambda: asyncio.run(coro_factory()),
                daemon=True,
            ).start()
        else:
            loop.create_task(coro_factory())

    def notify_failed(
        self, *, task_id: str, agent: str, failure_kind: str,
        failure_note: str, last_summary: str = "",
    ) -> None:
        """Fire-and-forget failure notification. Same threading model as
        notify_escalated: detect running loop, fall back to daemon thread."""
        if self._notifier is None:
            return
        import asyncio
        import threading
        coro_factory = lambda: self._notifier.send_failure(
            task_id=task_id, agent=agent, failure_kind=failure_kind,
            failure_note=failure_note, last_summary=last_summary,
        )
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            threading.Thread(
                target=lambda: asyncio.run(coro_factory()),
                daemon=True,
            ).start()
        else:
            loop.create_task(coro_factory())

    def notify_job_submitted(
        self,
        *,
        job_id: str,
        agent: str,
        task_id: str,
        title: str,
        rationale: str,
        script_text: str,
        interpreter: str,
        cwd_hint: str | None,
    ) -> None:
        """Fire-and-forget push notification for an agent's script request.

        Same threading model as notify_escalated / notify_failed: detect a
        running event loop and create_task on it; otherwise spawn a daemon
        thread that owns its own asyncio.run.
        """
        if self._notifier is None:
            return
        import asyncio
        import threading
        coro_factory = lambda: self._notifier.send_job_request(
            job_id=job_id, agent=agent, task_id=task_id,
            title=title, rationale=rationale, script_text=script_text,
            interpreter=interpreter, cwd_hint=cwd_hint,
        )
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            threading.Thread(
                target=lambda: asyncio.run(coro_factory()),
                daemon=True,
            ).start()
        else:
            loop.create_task(coro_factory())

    def notify_job_run_result(
        self,
        *,
        job_id: str,
        task_id: str,
        parent_message_id: str,
        status: str,
        exit_code: int | None,
        duration_ms: int,
        stdout_head: str | None,
        stderr_head: str | None,
        reason: str | None,
    ) -> None:
        """Fire-and-forget threaded reply with the SR run's terminal result."""
        if self._notifier is None:
            return
        import asyncio
        import threading
        coro_factory = lambda: self._notifier.send_job_run_result(
            job_id=job_id, task_id=task_id,
            parent_message_id=parent_message_id,
            status=status, exit_code=exit_code, duration_ms=duration_ms,
            stdout_head=stdout_head, stderr_head=stderr_head, reason=reason,
        )
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            threading.Thread(
                target=lambda: asyncio.run(coro_factory()),
                daemon=True,
            ).start()
        else:
            loop.create_task(coro_factory())

    def _build_session_id(self) -> str:
        return f"sess-{uuid.uuid4().hex}"

    @contextmanager
    def _task_selection(self, agent_name: str, deadline: float) -> Iterator[None]:
        """Serialize one worker snapshot with publication, including clean undo."""
        from runtime.infrastructure.team_move_store import TeamMoveError
        from runtime.orchestrator.canonical_roster import canonical_roster
        from runtime.orchestrator.team_move import DeferredTeamMove, selection_lock

        with self._team_moves.selection_window(agent_name, deadline):
            with selection_lock(self._db._lock, deadline):
                if agent_name in self._team_moves.threads.selection_changes:
                    raise DeferredTeamMove("task_selection_unsettled")
            try:
                with canonical_roster(self._paths.root, deadline=deadline):
                    yield
            except TeamMoveError as exc:
                raise DeferredTeamMove(exc.code) from exc

    def _resolve_agent_def(self, agent_name: str) -> AgentDef:
        """Load one canonical definition, refusing absent or terminated agents.

        Task executor/model/effort selection must use this same byte snapshot
        so an atomic save cannot combine separately saved configurations.
        """
        from runtime.orchestrator.prompt_loader import is_terminated, load_agent
        agent_def = load_agent(self._paths, agent_name)
        if agent_def is None:
            if is_terminated(self._paths, agent_name):
                raise AgentTerminatedError(
                    f"agent {agent_name!r} has been terminated"
                )
            raise AgentUnavailableError(
                f"agent {agent_name!r} has no active definition"
            )
        return agent_def

    def _resolve_executor_name(self, agent_name: str) -> str:
        """Resolve the executor from the canonical active AgentDef (THR-095).

        agent.yaml is not read. Absent or terminated agents fail closed rather
        than silently falling back to ``claude``.
        """
        return self._resolve_agent_def(agent_name).executor

    def _resolve_model_name(self, agent_name: str) -> str | None:
        """Resolve the per-agent model from org/agents/<name>.md frontmatter.

        THR-095: AgentDef.model is the SINGLE authoritative store.
        agent.yaml is no longer read for model resolution.
        Returns the model string if set, or None when absent.
        """
        return self._resolve_agent_def(agent_name).model

    def _resolve_session_timeout(self, agent_name: str, task_id: str | None = None) -> int:
        """Resolve the per-session timeout, walking task -> org_settings DB ->
        code default.

        Per-task override lives on the `tasks` row's `session_timeout_seconds`
        column — set by `happyranch revisit --session-timeout-seconds` and inherited
        from parent on delegate / from predecessor root on revisit.  The org-level
        override lives in the `org_settings` DB table (THR-095 single-store).
        Either being absent (or NULL) falls through to the next layer; the global
        Settings default is the final floor and is itself overridable via
        HAPPYRANCH_SESSION_TIMEOUT_SECONDS.

        ``agent_name`` is unused today but kept on the signature for callers
        and future per-agent overrides we don't have a mechanism for yet.
        """
        del agent_name  # see docstring
        if task_id is not None:
            task = self._db.get_task(task_id)
            if task is not None and task.session_timeout_seconds is not None:
                return task.session_timeout_seconds
        # THR-095: DB-backed org setting tier (replaces config.yaml read).
        from runtime.orchestrator.org_config import resolve_org_setting_session_timeout
        db_value = resolve_org_setting_session_timeout(
            self._db, code_default=None,
        )
        if db_value is not None:
            return db_value
        return self._settings.session_timeout_seconds

    def _readiness_marker(self, workspace: Path, provider: str) -> Path:
        """Return the readiness marker path for a registered executor profile."""
        profile = get_registry().get_profile(provider)
        if profile is not None:
            return workspace / profile.readiness_marker_fragment
        return workspace / "AGENTS.md"

    def _build_executor(self, provider: str):
        """Build an executor instance for a registered profile."""
        return build_executor(provider, self._settings, self._paths)

    def _current_time_line(self, now: Callable[[], datetime] | None) -> str:
        """Render the localized current-time value injected into every agent
        prompt: ISO-8601 with offset plus the zone label, e.g.
        ``2026-06-27T12:47+08:00 (Asia/Shanghai)`` or, when only an offset is
        derivable, ``2026-06-27T12:47+08:00 (UTC+08:00)``.

        ``now`` is injectable so prompt snapshot tests can freeze the wall
        clock; it must return a tz-aware UTC datetime. The zone is resolved from
        org config (org.timezone -> machine-local -> UTC), then rendered by the
        shared ``render_current_time_line`` reused across every prompt builder."""
        tz, label = resolve_org_timezone_display(load_org_config(self._paths))
        return render_current_time_line(tz, label, now)

    def read_name_metadata(self):
        """Presentation-only; unavailable org metadata supplies honest ID fallback."""
        reader = self._name_metadata_reader
        try:
            return reader() if reader is not None else {}
        except Exception:
            return {}

    def _build_agent_prompt(
        self,
        provider: str,
        agent_name: str,
        task_id: str,
        session_id: str,
        brief: str,
        prompt: str,
        now: Callable[[], datetime] | None = None,
        memory_digest: str | None = None,
        managed_skills_index: str = "",
        repo_refresh_note: str = "",
        attachments_block: str = "",
        active_policy_section: str = "",
        pending_proposals: int = 0,
    ) -> str:
        if provider == "codex":
            intro = (
                f"You are {agent_name}. Use the injected task parameters directly to handle this task.\n"
            )
        else:
            # Claude, opencode, and Pi have an in-context start-task skill —
            # Claude via auto-loaded ``.claude/skills/``, opencode via its
            # built-in ``skill`` tool that lists and loads skills from
            # ``.agents/skills/`` on demand, and Pi via AGENTS.md. The same
            # nudge works for all three.
            intro = (
                f"You are {agent_name}. Use the start-task skill to handle this task.\n"
            )
        from runtime.identities.presentation import prompt_name_context
        naming_context = prompt_name_context(self.read_name_metadata(), agent_name)
        # role_guidance is the per-task overlay (managers get the capabilities
        # block; workers only get a blocked-jobs resume header when applicable).
        # Empty prompt => omit the line so workers don't see a dangling block scalar.
        role_guidance_block = (
            f"  role_guidance: |\n{_indent(prompt, '    ')}\n"
            if prompt and prompt.strip()
            else ""
        )
        # current_time sits in the SHARED block so all providers (claude,
        # codex, opencode, pi) receive the local wall-clock + zone on every
        # spawn and wake.
        current_time = self._current_time_line(now)
        # THR-032 Phase 2: PUSH memory digest — task-relevant, directive bodies/pointers,
        # budgeted block injected after brief/role_guidance on every agent
        # spawn/wake. Harness-agnostic by construction: emitted as plain text
        # in the one literal prompt string shared by every executor.
        # Precedent: BLOCKED-JOBS-RESULTS in run_step.py.
        digest_block = f"\n{memory_digest}\n" if memory_digest else ""
        notice = ""
        if pending_proposals:
            noun = "suggestion" if pending_proposals == 1 else "suggestions"
            notice = f"{pending_proposals} memory {noun} pending - memory proposals list\n"
        # THR-055 managed skills index — compact manifest of eligible skills
        skills_block = f"\n{managed_skills_index}\n" if managed_skills_index else ""
        # Repository refresh warnings remain visible independently of skills.
        repo_refresh_block = f"\n{repo_refresh_note}\n" if repo_refresh_note else ""
        return (
            f"{intro}"
            f"\n"
            f"Parameters:\n"
            f"  task_id: {task_id}\n"
            f"  session_id: {session_id}\n"
            f"  current_time: {current_time}\n"
            f"  brief: {brief}\n"
            f"{role_guidance_block}"
            f"\n{naming_context}"
            f"{notice}"
            f"{digest_block}"
            f"{attachments_block}"
            f"{skills_block}"
            f"{repo_refresh_block}"
            f"{active_policy_section}"
        )

    def _materialize_task_attachments(
        self,
        *,
        workspace: Path,
        task_id: str,
        session_id: str,
    ) -> str:
        """Resolve inherited task attachments and materialize them.

        Returns the Attachments block string for prompt injection, or "" if
        no attachments were found.

        Uses deterministic collision-safe filenames:
        ``{storage_key}__{sanitized_display_name}__{id}`` where ``id`` is
        the immutable ``task_attachments.id`` row identity. This guarantees
        distinct per-row paths even when legacy duplicate rows share both
        ``storage_key`` and ``display_name``.
        The display label in the prompt still shows the human-readable name.
        """
        from runtime.infrastructure.task_attachment_store import (
            TaskAttachmentStore,
            sanitize_display_name,
        )

        # Resolve attachments up the parent_task_id chain.
        try:
            attachments = self._db.resolve_ancestor_attachments(task_id)
        except Exception:
            logger.warning(
                "Failed to resolve ancestor attachments for %s", task_id,
                exc_info=True,
            )
            return ""

        if not attachments:
            return ""

        # Materialize: write each attachment to the per-session dir.
        session_attachments_dir = (
            workspace / ".happyranch" / "attachments" / session_id
        )
        # Clean stale files from prior sessions.
        if session_attachments_dir.exists():
            import shutil
            shutil.rmtree(session_attachments_dir)
        session_attachments_dir.mkdir(parents=True, exist_ok=True)

        store = TaskAttachmentStore(self._paths.task_attachments_dir)

        lines: list[str] = [
            "Attachments (materialized to disk — load them by path with your"
            " own tools; how much you extract from an image depends on this"
            " CLI's abilities):",
        ]

        materialized_keys: list[str] = []
        for att in attachments:
            try:
                content = store.read(att.storage_key)
            except Exception:
                logger.warning(
                    "Failed to read attachment %s for task %s",
                    att.storage_key, task_id, exc_info=True,
                )
                continue

            # Deterministic collision-safe filename using the immutable
            # task_attachments.id row identity as the disambiguator.
            # This guarantees distinct per-row paths even for legacy
            # duplicate rows sharing both storage_key and display_name.
            # Sanitization at the materialization boundary ensures
            # malformed DB display names cannot escape the session dir.
            try:
                safe_name = sanitize_display_name(att.display_name)
            except Exception:
                logger.warning(
                    "Skipping attachment %s: invalid display name %r",
                    att.storage_key, att.display_name,
                )
                continue
            target = session_attachments_dir / (
                f"{att.storage_key}__{safe_name}__{att.id}"
            )
            # Containment guard: resolved path must stay inside the
            # session attachments directory.
            try:
                resolved_dir = session_attachments_dir.resolve()
                resolved_target = target.resolve()
            except (ValueError, OSError):
                logger.warning(
                    "Attachment path resolution failed for %s",
                    att.storage_key,
                )
                continue
            if not str(resolved_target).startswith(str(resolved_dir) + os.sep) \
                    and resolved_target != resolved_dir:
                logger.warning(
                    "Attachment path escapes session dir: %s", target,
                )
                continue
            target.write_bytes(content)
            materialized_keys.append(att.storage_key)

            size_str = (
                f"{att.size_bytes} bytes"
                if att.size_bytes
                else "unknown size"
            )
            ct = att.content_type or "application/octet-stream"
            # Prompt shows the original display_name for readability.
            lines.append(
                f"- {att.display_name} ({ct}, {size_str})"
                f" -> {target}"
            )

        if len(lines) == 1:
            # Only the header, no attachments materialized.
            return ""

        # Audit: attachments materialized for session spawn.
        try:
            self._audit.log_task_attachment_materialized(
                task_id=task_id,
                session_id=session_id,
                count=len(materialized_keys),
                materialized_keys=materialized_keys,
            )
        except Exception:
            logger.warning(
                "Failed to audit attachment materialization for %s",
                task_id, exc_info=True,
            )

        return "\n".join(lines) + "\n"

    def _read_completion_from_db(
        self, task_id: str, agent: str, session_id: str,
    ) -> CompletionReport | None:
        row = self._db.get_latest_task_result(task_id, agent, session_id)
        if row is None:
            return None
        return completion_report_from_result_row(
            task_id, row, fallback_agent=agent,
        )

    def create_task(self, brief: str, team: str | None = None) -> str:
        """Create an agent-managed root; human teams require explicit API owner."""
        team = team or self._teams.task_default_team
        owner = self._teams.executable_manager_for_team(team)
        if owner is None:
            raise ValueError("owner_required_for_human_team")
        from runtime.orchestrator.prompt_loader import load_agent
        definition = load_agent(self._paths, owner)
        if definition is None or definition.team != team or definition.role != "manager":
            raise ValueError("unknown_owner")
        task = self._db.insert_task(lambda: TaskRecord(id=self._db.next_task_id(), brief=brief, team=team),
                                    record_empty_admission=True)
        logger.info("Created task %s: %s", task.id, brief)
        return task.id

    def run_step(self, task_id: str, metadata: dict | None = None) -> None:
        """Advance a task one agent-subprocess worth.

        Contract: task MUST be pending or in_progress(delegated)-with-all-children-
        terminal. Anything else is a stale enqueue and is silently ignored.

        ``metadata`` is an optional trigger-context dict forwarded from the
        queue (e.g. ``{"trigger": "job_terminal", "triggering_job_id": "JOB-5"}``).
        It is passed directly to ``run_step_impl`` as a function parameter —
        no shared mutable state.
        """
        if not self._org_secrets.ready():
            self._team_moves.defer_task(task_id, metadata)
            logger.info('task %s held: org_secrets_locked', task_id)
            return
        from runtime.orchestrator.run_step import run_step_impl
        run_step_impl(self, task_id, metadata=metadata)

    def _parse_next_step(self, report: CompletionReport | None) -> NextStep:
        """Parse the task owner's decision from its completion report.

        Preferred path: ``report.decision`` is a structured NextStep supplied
        by the manager alongside a prose ``output_summary``. That separation
        eliminates the old double-encoding trap where ``output_summary``
        itself had to be a JSON decision envelope (see TASK-071 post-mortem).

        Legacy path: if ``decision`` is absent (in-flight workspaces on the
        old skill), we still attempt to parse ``output_summary`` as JSON for
        backwards compatibility. Prose-as-``output_summary`` escalates; we
        refuse to guess intent from prose — the silent-approve fallback was
        the root cause of TASK-013 / TASK-016.
        """
        if report is None:
            return NextStep(action="escalate", reason="No completion report from task owner")
        if report.decision is not None:
            return report.decision
        text = report.output_summary or ""
        stripped = text.strip()
        if not stripped:
            return NextStep(
                action="escalate",
                reason=(
                    "Task owner returned neither a `decision` field nor an "
                    "`output_summary`; no decision to act on."
                ),
            )
        try:
            data = json.loads(stripped)
        except (json.JSONDecodeError, TypeError, ValueError):
            preview = stripped.replace("\n", " ")[:200]
            return NextStep(
                action="escalate",
                reason=(
                    "Task owner omitted the `decision` field and its "
                    "`output_summary` is not JSON. The completion payload "
                    "must include a `decision` object "
                    "(delegate/done/escalate/fanout). "
                    f"Preview: {preview!r}"
                ),
            )
        if not isinstance(data, dict):
            return NextStep(
                action="escalate",
                reason=(
                    "Task owner legacy output_summary parsed as non-object "
                    f"JSON; expected a decision object. Got: {type(data).__name__}"
                ),
            )
        try:
            return NextStep(**data)
        except (KeyError, ValueError, ValidationError) as exc:
            return NextStep(
                action="escalate",
                reason=f"Malformed task-owner decision: {exc}",
            )

    def attach_memory_collection(self, observer: CollectionObserver) -> None:
        """Attach once from OrgState before workers; no launch/authority change."""
        if observer.db is not self._db or observer.org != self._slug or observer.root != str(self._paths.root.resolve()):
            raise ValueError("memory observer org mismatch")
        self._memory_collection = observer

    def _observe_memory_collection(self, phase: str, *, invocation: InvocationObservation | None = None, **facts: Any) -> None:
        invocation = invocation or _memory_collection_invocation.get()
        if invocation is None:
            return
        try:
            if phase == "expectation":
                invocation.observer.expectation(invocation, **facts)
            else:
                invocation.observer.observe(invocation, phase, **facts)
        except Exception:
            invocation.observer.unavailable(f"{phase}_observation_failed")

    def _run_agent(
        self,
        task_id: str,
        agent: str,
        prompt: str,
        on_session_started: Callable[[str, str, str], None] | None = None,
        *,
        runtime_session_id: str | None = None,
        resume_session_id: str | None = None,
        origin_runtime_session_id: str | None = None,
        timeout_seconds_override: int | None = None,
        recovery_deadline_monotonic: float | None = None,
        recovery: bool = False,
        recovery_origin=None,
    ) -> tuple[ExecutorResult, CompletionReport | None]:
        # Direct Orchestrator construction stays unobserved. Only the real
        # OrgState attachment supplies an independent per-org census owner.
        observer = getattr(self, "_memory_collection", None)
        invocation = None
        if observer is not None:
            try:
                invocation = observer.begin(task_id, agent, recovery=recovery)
            except Exception:
                observer.unavailable("intent_observation_failed")
        token = _memory_collection_invocation.set(invocation)
        result = None
        outcome = "raised"
        try:
            result, report = self._run_agent_impl(
                task_id, agent, prompt, on_session_started,
                runtime_session_id=runtime_session_id, resume_session_id=resume_session_id,
                origin_runtime_session_id=origin_runtime_session_id,
                timeout_seconds_override=timeout_seconds_override,
                recovery_deadline_monotonic=recovery_deadline_monotonic, recovery=recovery,
                recovery_origin=recovery_origin,
            )
            outcome = "returned"
            return result, report
        finally:
            from runtime.orchestrator.task_pause import current_invocation, DeferredRootPause
            from runtime.orchestrator.team_move import DeferredTeamMove
            original = current_invocation()
            if (original is not None and original.owner == 'sequential'
                    and not isinstance(sys.exception(), (DeferredRootPause, DeferredTeamMove))
                    and (result is None or not result.success)):
                from runtime.workflows.sequential_launch_failures import observe_failure
                observe_failure(original)
            try:
                self._observe_memory_collection(
                    "terminal", outcome=outcome,
                    success=result.success if result is not None else None,
                    returncode=result.returncode if result is not None else None,
                )
            finally:
                _memory_collection_invocation.reset(token)

    def _run_agent_impl(
        self,
        task_id: str,
        agent: str,
        prompt: str,
        on_session_started: Callable[[str, str, str], None] | None = None,
        *,
        runtime_session_id: str | None = None,
        resume_session_id: str | None = None,
        origin_runtime_session_id: str | None = None,
        timeout_seconds_override: int | None = None,
        recovery_deadline_monotonic: float | None = None,
        recovery: bool = False,
        recovery_origin=None,
    ) -> tuple[ExecutorResult, CompletionReport | None]:
        """Set up workspace and run an agent session.

        Returns a tuple ``(executor_result, completion_report_or_None)``.
        ``on_session_started`` is invoked with ``(task_id, agent_name, session_id)``
        before the subprocess starts so the daemon can register the active session.
        """
        from runtime.orchestrator.task_pause import current_invocation
        from runtime.orchestrator.team_move import DeferredTeamMove, selection_lock
        invocation = current_invocation()
        deadline = time.monotonic() + 5
        if recovery_deadline_monotonic is not None:
            deadline = min(deadline, recovery_deadline_monotonic)
        agent_name = agent
        workspace = self._paths.workspaces_dir / agent_name
        move = self._team_moves
        try:
            with selection_lock(move.gate, deadline), selection_lock(self._db._lock, deadline):
                reservation = invocation.move_reservation if invocation is not None else None
                if invocation is not None:
                    if (invocation.task.id != task_id or invocation.agent != agent
                            or reservation is None or reservation.session_id != invocation.session_id):
                        raise DeferredTeamMove("team_move_task_identity_unavailable")
                    reservation.before_fifo()
                task = self._db.get_task(task_id)
            with self._task_selection(agent_name, deadline):
                selection_def = self._resolve_agent_def(agent_name)
            if invocation is not None:
                with selection_lock(move.gate, deadline), selection_lock(self._db._lock, deadline):
                    if (invocation.move_reservation is not reservation or invocation.task.id != task_id
                            or invocation.agent != agent or invocation.session_id != reservation.session_id):
                        raise DeferredTeamMove("team_move_task_identity_unavailable")
                    reservation.before_fifo()
        except DeferredTeamMove as exc:
            if invocation is not None:
                raise
            # No Pause owner can adopt a deferral. In particular a spent
            # recovery claim must reach the existing failure/result arbiter.
            raise AgentUnavailableError(exc.code) from exc
        provider = selection_def.executor
        model_name = selection_def.model
        reasoning_effort = selection_def.reasoning_effort
        model_provider = selection_def.model_provider
        if model_provider is not None or (task is not None and (
                task.model_override is not None or task.reasoning_effort_override is not None)):
            from runtime.orchestrator.task_selection import TaskSelectionError, resolve_task_selection
            try:
                model_name, reasoning_effort = resolve_task_selection(
                    selection_def, task.model_override if task else None,
                    task.reasoning_effort_override if task else None,
                )
            except TaskSelectionError as exc:
                if recovery:
                    from runtime.orchestrator.task_pause import RecoveryRefused
                    raise RecoveryRefused("invalid effective model or reasoning effort") from exc
                # Deterministic selection refusal is a normal failed return, not
                # a native launch exception eligible for the three-attempt loop.
                return ExecutorResult(
                    success=False, duration_seconds=0,
                    session_id=runtime_session_id or (invocation.session_id if invocation is not None else self._build_session_id()),
                    error=f"saved model no longer valid for this agent: {exc}",
                    failure_category="pre_launch",
                ), None
        executor = self._build_executor(provider)

        # ── D7B: CustomAdapterExecutor invocation context ──────────────
        if hasattr(executor, 'set_invocation_context'):
            executor.set_invocation_context(
                agent=agent_name,
                org=self._slug,
                invocation_kind="task",
                task_id=task_id,
            )

        # Resolve agent team + managed-skill paths before the unified
        # materialization call.
        team = selection_def.team
        skills_root = self._settings.project_root / "runtime" / "skills"
        org_root = self._paths.root
        # A recovery has a new daemon invocation identity.  The provider's
        # opaque conversation identity is deliberately passed separately.
        session_id = runtime_session_id or self._build_session_id()
        from runtime.orchestrator.task_pause import current_invocation, task_preparation_effects
        pause_invocation = current_invocation()
        if pause_invocation is not None:
            session_id = pause_invocation.session_id

        from runtime.orchestrator.executors import CodexExecutor, _CodexOrigin
        from runtime.adapters.codex import CodexAdapter
        origin = None
        if provider == "codex":
            profile = get_registry().get_profile(provider)
            if (profile is not None and profile.kind == "builtin" and profile.command_adapter_id == provider
                    and type(executor) is CodexExecutor and executor._profile_name == provider
                    and type(executor._adapter) is CodexAdapter):
                origin = _CodexOrigin(self._slug, task_id, agent_name, session_id, model_provider)
        if recovery and (origin is None or not origin_runtime_session_id or not resume_session_id
                or origin_runtime_session_id == session_id
                or recovery_origin != _CodexOrigin(self._slug, task_id, agent_name,
                                                    origin_runtime_session_id, model_provider)):
            from runtime.orchestrator.task_pause import RecoveryRefused
            raise RecoveryRefused("executor or provider changed")

        dispatch = None
        if origin is not None and task is not None and (invocation is None or invocation.owner != "sequential"):
            from runtime.orchestrator.task_selection import _TaskCodexDispatch
            dispatch = _TaskCodexDispatch(
                self, task, invocation, origin, executor, workspace, model_name, reasoning_effort,
                resume_session_id, origin_runtime_session_id, recovery_deadline_monotonic,
            )
            executor._task_dispatch = dispatch

        self._observe_memory_collection(
            "identity", session_id=session_id, executor=provider, model=model_name,
            parent_task_id=task.parent_task_id if task is not None else None,
            task_type=task.task_type if task is not None else None,
            population=("recovery" if recovery else "unknown" if task is None else
                        "child" if task.parent_task_id else "root"),
            parent_known=task is not None,
            invocation_purpose=("unattributed" if recovery or task is None else
                                "manager_decision" if task.task_type == "task" else
                                "worker_execution" if task.task_type == "subtask" else "unattributed"),
        )

        with task_preparation_effects():
            refresh_session_instructions(
                workspace, self._settings, self._paths, selection_def,
                slug=self._slug, provider=provider,
            )

        # Issue #536: serialize the complete pre-spawn skill materialization
        # transaction under a process-local workspace lock so concurrent
        # task/thread/wake/dream/schedule callers targeting the same workspace
        # cannot race on the predictable .tmp.<name> cleanup/write/replace
        # window in _copy_skills_tree.
        #
        # This single call replaces the previous three separate calls:
        #   refresh_session_skills (wholesale when enabled)
        #   ensure_system_contracts_materialized (inject + verify)
        #   inject_managed_skills (managed-catalog + lifecycle)
        expected_specs = materialize_workspace_skills(
            workspace, self._settings,
            slug=self._slug,
            context="task",
            provider=provider,
            agent_name=agent_name,
            team=team,
            skills_root=skills_root,
            org_root=org_root,
            db=self.db,
            task_id=task_id,
            session_id=session_id,
        )

        # ── Pre-launch integrity validation ─────────────────────────
        # Validate workspace skill links and canonical package integrity
        # BEFORE executor launch. The executor shares the daemon's OS
        # identity — this is a detective check, not a preventive boundary.
        from runtime.orchestrator.workspace_adapters import (
            WorkspaceIntegrityError as _IntegrityError,
        )
        try:
            with task_preparation_effects():
                validate_workspace_skills_integrity(
                    workspace,
                    expected_specs,
                    settings=self._settings,
                    db=self.db,
                    agent_name=agent_name,
                    task_id=task_id,
                )
        except _IntegrityError:
            from runtime.orchestrator.run_step import _capture_root_worktree_transition, _RootWorktreeTransitions, _root_worktree_batch
            root_transitions = _RootWorktreeTransitions()
            # Integrity failure is terminal — no executor launch.
            with _capture_root_worktree_transition(self, task_id, '_run_agent_impl.integrity', root_transitions):
                self._db.update_task(
                    task_id,
                    note=(
                        "Pre-launch workspace skill integrity validation "
                        "failed — executor launch refused. "
                        "No automatic repair from same-UID local source. "
                        "Recovery: FIRST perform manual authoritative "
                        "external re-sync/redeploy of release/custom "
                        "artifacts. THEN: (a) for broken links only — "
                        "happyranch set-executor <agent> --executor "
                        "<current-executor> (re-materializes links, does "
                        "NOT recover corrupted bytes); (b) for corrupted "
                        "canonical bytes — happyranch skills recover "
                        "<slug> <version> <content_hash> (then restart "
                        "daemon; next materialization rebuilds from "
                        "ArtifactStore for B2, bundled release source for "
                        "system/release). Local same-UID sources are not "
                        "automatically repaired or trusted."
                    ),
                    status=TaskStatus.FAILED,
                )
            from runtime.orchestrator.run_step import (
                _reclaim_terminal_task_worktree,
            )
            tail_failed = False
            try:
                _reclaim_terminal_task_worktree(self, task_id, original_task=task)
            except BaseException:
                tail_failed = True
                raise
            finally:
                _root_worktree_batch(self, root_transitions, teardown_incomplete=tail_failed)
            return ExecutorResult(
                success=False,
                duration_seconds=0,
                session_id="",
                error=(
                    "Pre-launch workspace skill integrity validation "
                    "failed — executor launch refused."
                ),
            ), None

        # ── Per-retry launch validator closure ───────────────────────
        # Wrapped so throttle retries after rate-limited responses
        # re-validate integrity before the next Popen.
        def _recovery_launch_validator() -> None:
            """Fence recovery ownership/budget at its actual launch seam."""
            if recovery:
                if pause_invocation is not None and not pause_invocation.admitted:
                    pause_invocation.recovery_prelaunch()
                    return
                deadline = (pause_invocation.recovery_deadline if pause_invocation is not None
                            else recovery_deadline_monotonic)
                if deadline is not None and time.monotonic() >= deadline:
                    raise RuntimeError("completion recovery live budget expired")
                if not self._db.task_completion_recovery_launch_allowed(
                    task_id=task_id, agent=agent_name,
                    recovery_session_id=session_id,
                ):
                    raise RuntimeError(
                        "completion recovery launch ownership lost"
                    )
                if (
                    self._sessions is not None
                    and not self._sessions.is_recovery_session(
                        task_id, agent_name, session_id,
                    )
                ):
                    raise RuntimeError(
                        "completion recovery tracker ownership lost"
                    )

        def _pre_launch_integrity_validator() -> None:
            with task_preparation_effects():
                validate_workspace_skills_integrity(
                    workspace,
                    expected_specs,
                    settings=self._settings,
                    db=self.db,
                    agent_name=agent_name,
                    task_id=task_id,
                )
            adapter_error = getattr(executor, "verify_launch_ready", lambda: None)()
            if adapter_error:
                raise RuntimeError(adapter_error)
            _recovery_launch_validator()
            if dispatch is not None and recovery:
                try:
                    dispatch.check_prepared()
                except PrelaunchRefused as exc:
                    from runtime.orchestrator.task_pause import RecoveryRefused
                    raise RecoveryRefused(dispatch.refusal) from exc

        # The orchestrator relies on the start-task skill to bridge prompt →
        # agent work → completion callback. If the workspace was bootstrapped
        # before skills existed (or the user wiped it), the agent never calls
        # `happyranch report-completion` and the task silently rejects. Fail fast
        # with an actionable message instead.
        # THR-262 Slice B (founder seq59): every provider must present the
        # canonical instruction pair — regular ``AGENTS.md`` plus a raw
        # relative ``CLAUDE.md -> AGENTS.md`` resolving to that exact file —
        # before an executor is launched. Read-only refusal; no mutation and
        # no recovery. The single profile marker remains an additional check
        # below, never a substitute for the pair.
        from runtime.orchestrator.workspace_adapters import instruction_pair_refusal

        pair_refusal = instruction_pair_refusal(workspace)
        if pair_refusal is not None:
            raise WorkspaceNotInitialized(
                f"workspace for {agent_name!r} does not have the canonical "
                f"AGENTS.md/CLAUDE.md instruction pair ({pair_refusal}). Run "
                f"`happyranch init-agent {agent_name}` to complete it."
            )

        skill_marker = self._readiness_marker(workspace, provider)
        if not skill_marker.exists():
            raise WorkspaceNotInitialized(
                f"workspace for {agent_name!r} is not initialized "
                f"(missing {skill_marker}). Run `happyranch init-agent {agent_name}` "
                f"to bootstrap it."
            )

        # Bootstrap remains explicit; the canonical prompt is refreshed each session.
        # Brief is injected here:
        brief = task.brief if task else ""
        # THR-032 Phase 2: build the per-task memory digest from the agent's
        # MemoryStore. Ranking uses brief term matches, then recency; lineage
        # context remains an accepted input. Budget is configurable; 0 disables.
        memory_digest: str | None = None
        memory_render = None
        memory_directory_present = None
        org_config = load_org_config(self._paths)
        budget = org_config.memory_digest_budget
        if budget > 0:
            memory_dir = workspace / "memory"
            memory_directory_present = memory_dir.exists()
            if memory_directory_present:
                from runtime.infrastructure.learnings_store import MemoryStore
                store = MemoryStore(memory_dir)
                # Retain legacy lineage input; digest ranking no longer boosts it.
                try:
                    ancestors = self._db.walk_ancestors(task_id)
                except Exception:
                    ancestors = []
                ancestor_ids = {a.id for a in ancestors} if ancestors else None
                memory_render = store.render_memory_digest(
                    brief=brief,
                    budget=budget,
                    ancestor_task_ids=ancestor_ids,
                    scope="agent",
                )
                memory_digest = memory_render.text
        self._observe_memory_collection(
            "expectation", budget=budget, directory_present=memory_directory_present,
            render=memory_render,
        )

        managed_skills_index = resolve_managed_skills_index(
            paths=self._paths, agent_name=agent_name,
        )

        # THR-103: fast-forward-refresh every cloned repo so the agent has
        # fresh code regardless of executor (claude/codex/opencode/pi).
        # Must run BEFORE the executor subprocess starts. Failure is non-
        # blocking: offline / dirty / non-ff / timeout are swallowed.
        repo_refresh_results = refresh_workspace_repos(workspace,
            preparation=pause_invocation, host_supervisor=self._host_supervisor,
            materialization=(self._settings, expected_specs))

        # Repository refresh observations remain independent of skill guidance.
        repo_refresh_note = format_repo_refresh_note(repo_refresh_results)

        # THR-109: resolve inherited task attachments and materialize them
        # into the per-session attachment directory.
        with task_preparation_effects():
            attachments_block = self._materialize_task_attachments(
                workspace=workspace,
                task_id=task_id,
                session_id=session_id,
            )

        from runtime.orchestrator.active_authority_policy import (
            assert_no_reserved_team_policy_header,
            persist_session_policy_binding,
            render_selected_team_policy,
            resolve_active_team_policy_snapshot,
            resolve_policy_manager_team,
        )
        from runtime.orchestrator.authority_policy_store import AuthorityPolicyStore
        assert_no_reserved_team_policy_header(brief, source="task brief")
        assert_no_reserved_team_policy_header(prompt or "", source="role guidance")
        assert_no_reserved_team_policy_header(memory_digest or "", source="memory digest")
        assert_no_reserved_team_policy_header(managed_skills_index, source="managed skills index")
        assert_no_reserved_team_policy_header(repo_refresh_note, source="repository refresh note")
        assert_no_reserved_team_policy_header(attachments_block, source="attachment manifest")
        # One snapshot is resolved, rendered and persisted for this launch; the
        # resolved executor tuple is carried into both the rendered section and
        # the durable binding. A binding/audit failure raises before the
        # external launch, so no success is ever fabricated.
        from runtime.workflows.recovery import classify_task
        launch_ownership = classify_task(self._db, task_id, org_slug=self._slug)
        if launch_ownership.kind == 'reconciliation_required':
            raise RuntimeError('workflow_reconciliation_required')
        sequential_visit = launch_ownership.kind == 'seq_visit'
        # Read once for both prompt builds. Keep private state out of shared
        # workspace instructions, digest telemetry and recovery turns.
        pending_proposals = 0
        if launch_ownership.kind in ("legacy", "seq_source_wait_set") and not recovery:
            try:
                from runtime.daemon.dream_proposals import pending_count
                pending_proposals = pending_count(self._db, workspace, agent_name)
            except Exception:
                # The notice is optional. Store errors can contain private data.
                pass
        policy_team = None if sequential_visit else resolve_policy_manager_team(
            root=self._paths.root, agent_name=agent_name,
            teams=self._teams, team_hint=team,
        )
        policy_snapshot = None if sequential_visit else resolve_active_team_policy_snapshot(
            store=AuthorityPolicyStore(self._db), root=self._paths.root,
            teams=self._teams, team=team, agent_name=agent_name,
            eligible=policy_team == team,
        )
        active_policy_section = (
            render_selected_team_policy(
                policy_snapshot,
                provider_id=provider, executor_kind=provider,
                model_id=model_name or "default",
                root_task_id=task_id, manager_session_id=session_id,
            ) if policy_snapshot is not None else ""
        )
        if not sequential_visit and policy_team == team and pause_invocation is None:
            persist_session_policy_binding(
                db=self._db, task_id=task_id, session_id=session_id,
                agent_name=agent_name, snapshot=policy_snapshot,
                provider_id=provider, executor_kind=provider,
                model_id=model_name or "default",
            )
        if pause_invocation is not None and pause_invocation.owner == 'sequential' and not recovery:
            brief += pause_invocation.workflow_dispatcher.node_instruction(task_id, agent_name, session_id)
        full_prompt = self._build_agent_prompt(
            provider,
            agent_name,
            task_id,
            session_id,
            brief,
            prompt,
            memory_digest=memory_digest,
            pending_proposals=pending_proposals,
            managed_skills_index=managed_skills_index,
            repo_refresh_note=repo_refresh_note,
            attachments_block=attachments_block,
            active_policy_section=(f"\n{active_policy_section}" if active_policy_section else ""),
        )

        if pause_invocation is None:
            # Publish the durable invocation fence before exposing this generation
            # to callback routes.  A route can therefore never observe a tracker
            # generation that has no matching tasks.current_session_id yet.
            if recovery:
                publish = lambda: self._db.publish_task_completion_recovery_binding(
                    task_id=task_id, agent=agent_name,
                    # Provider conversation identity is not the daemon's
                    # invocation identity.  The durable claim compares the latter.
                    origin_session_id=origin_runtime_session_id or "",
                    recovery_session_id=session_id,
                )
                published = (
                    self._sessions.publish_recovery_session(
                        task_id, agent_name, session_id, org_slug=self._slug,
                        publish=publish, recovery_deadline_monotonic=recovery_deadline_monotonic,
                    ) if self._sessions is not None else publish()
                )
                if not published:
                    return ExecutorResult(
                        success=False, duration_seconds=0, session_id=session_id,
                        error="completion recovery ownership lost before publication",
                    ), None
            else:
                from runtime.workflows.recovery import classify_task
                ownership = classify_task(self._db, task_id, org_slug=self._slug)
                if ownership.kind != "legacy":
                    raise ValueError("workflow_reconciliation_required")
                else:
                    self._db.update_task(
                        task_id, assigned_agent=agent_name, current_session_id=session_id,
                    )
            if self._sessions is not None:
                if not recovery:
                    self._sessions.set_active(task_id, agent_name, session_id, org_slug=self._slug)
            self._observe_memory_collection("binding")
            if on_session_started is not None:
                on_session_started(task_id, agent_name, session_id)

            # THR-091 Slice 2: emit exactly one memory_digest_impression audit
            # event per non-empty digest injected into the agent prompt, AFTER
            # the trusted session binding exists but BEFORE executor launch.
            # The impression carries the shown digest's memory IDs plus agent,
            # task_id, and session_id.  No digest text, titles, or bodies.
            # Empty/None digest => no impression event.
            if memory_digest and memory_render is not None:
                digest_ids = list(memory_render.digest_ids)
                if digest_ids:
                    self._audit.log_memory_digest_impression(
                        agent=agent_name,
                        task_id=task_id,
                        session_id=session_id,
                        digest_ids=digest_ids,
                        budget=budget,
                        memory_telemetry_version=1,
                        pointer_ids=list(memory_render.pointer_ids),
                        full_body_ids=list(memory_render.full_body_ids),
                    )

            if recovery:
                invocation_purpose = "unattributed"
            elif task is not None and task.task_type == "task":
                invocation_purpose = "manager_decision"
            elif task is not None and task.task_type == "subtask":
                invocation_purpose = "worker_execution"
            else:
                invocation_purpose = "unattributed"
            self._audit.log_session_start(
                task_id,
                agent_name,
                str(workspace),
                session_id=session_id,
                invocation_purpose=invocation_purpose,
                executor=provider,
                model=model_name, reasoning_effort=reasoning_effort,
            )
            if not recovery:
                self._db.update_task(task_id, assigned_agent=agent_name)

        else:
            from runtime.orchestrator.active_authority_policy import _persist_session_policy_binding_uncommitted

            def _admission_effects() -> None:
                current_owner = classify_task(self._db, task_id, org_slug=self._slug)
                if (current_owner.kind == 'reconciliation_required'
                        or (current_owner.kind == 'seq_visit') != sequential_visit):
                    raise RuntimeError('workflow_reconciliation_required')
                if not sequential_visit and policy_team == team:
                    _persist_session_policy_binding_uncommitted(
                        db=self._db, task_id=task_id, session_id=session_id,
                        agent_name=agent_name, snapshot=policy_snapshot,
                        provider_id=provider, executor_kind=provider,
                        model_id=model_name or "default",
                    )
                purpose = ("unattributed" if recovery else "manager_decision" if task.task_type == "task"
                           else "worker_execution" if task.task_type == "subtask" else "unattributed")
                self._db.insert_audit_log_uncommitted(
                    task_id, agent_name, "session_start",
                    {"workspace": str(workspace), "session_id": session_id,
                     "invocation_purpose": purpose, "executor": provider, "model": model_name,
                     **({"reasoning_effort": reasoning_effort} if reasoning_effort is not None else {})},
                )
                if memory_digest and memory_render is not None and memory_render.digest_ids:
                    self._db.insert_audit_log_uncommitted(
                        task_id, agent_name, "memory_digest_impression",
                        {"agent": agent_name, "session_id": session_id,
                         "digest_ids": list(memory_render.digest_ids),
                         "digest_count": len(memory_render.digest_ids), "budget": budget,
                         "memory_telemetry_version": 1,
                         "pointer_ids": list(memory_render.pointer_ids),
                         "full_body_ids": list(memory_render.full_body_ids)},
                    )

            def _publish_binding() -> None:
                # commit() owns the existing binding lease. Reacquiring it
                # through set_active would deadlock; use its original primitive.
                if self._sessions is not None:
                    cancelled = self._sessions._set_active_locked(
                        task_id, agent_name, session_id, org_slug=self._slug, recovery=recovery,
                    )
                    if recovery:
                        with self._sessions._lock:
                            self._sessions._recovery_deadlines[session_id] = pause_invocation.recovery_deadline
                else:
                    cancelled = None
                self._observe_memory_collection("binding")
                if on_session_started is not None:
                    on_session_started(task_id, agent_name, session_id)
                return cancelled

            with pause_invocation.store.db._lock:
                pause_row = pause_invocation.store.row_uncommitted(pause_invocation.store.root_uncommitted(task_id)["id"])
                cleanup_facts = pause_invocation._entry(pause_row)["context"].get("cleanup")
            cleanup_done = cleanup_facts is not None
            cleanup_suffix = "".join(cleanup_facts["suffix_lines"]) if cleanup_done else ""

            def _final_prompt():
                nonlocal full_prompt, cleanup_done, cleanup_suffix
                nonlocal timeout_seconds, recovery_deadline_monotonic
                if recovery:
                    recovery_deadline_monotonic = pause_invocation.recovery_deadline
                    if recovery_deadline_monotonic is None or time.monotonic() >= recovery_deadline_monotonic:
                        raise RuntimeError("completion recovery live budget expired")
                    timeout_seconds = max(0, int(recovery_deadline_monotonic - time.monotonic()))
                from runtime.orchestrator.run_step import (
                    _build_agent_prompt, _prepare_workspace_cleanup_reclamation_context,
                )
                if pause_invocation.owner in {"ordinary", "v2"} and not cleanup_done:
                    pause_invocation.phase("action_started")
                    cleanup_suffix = _prepare_workspace_cleanup_reclamation_context(
                        self, pause_invocation.task, agent_name,
                        stale_orchestration_step_count=pause_invocation.task.orchestration_step_count,
                        claimed_next_step_count=pause_invocation.task.orchestration_step_count + 1,
                    )
                    cleanup_done = True
                    # The suffix contains bounded cleanup facts, never the
                    # complete prompt or user/provider output.
                    with pause_invocation.store.writer(task_id) as (_, row):
                        entry = pause_invocation._entry(row)
                        entry["context"]["cleanup"] = {"suffix_lines": cleanup_suffix.splitlines(keepends=True)}
                        entry["phase"] = "possible_launch"
                        pause_invocation.store.save_journal_uncommitted(row)
                if pause_invocation.owner in {"ordinary", "v2"}:
                    pause_invocation.price_launch()
                role = (_build_agent_prompt(self, pause_invocation.task, agent_name) + cleanup_suffix
                        if pause_invocation.owner in {"ordinary", "v2"} else prompt)
                if not recovery:
                    full_prompt = self._build_agent_prompt(
                        provider, agent_name, task_id, session_id, brief, role,
                        memory_digest=memory_digest, managed_skills_index=managed_skills_index,
                        pending_proposals=pending_proposals,
                        repo_refresh_note=repo_refresh_note, attachments_block=attachments_block,
                        active_policy_section=(f"\n{active_policy_section}" if active_policy_section else ""),
                    )
                return executor.build_launch_spec(
                    workspace=workspace, prompt=full_prompt, session_id=session_id,
                    model=model_name, reasoning_effort=reasoning_effort, org_slug=self._slug, timeout_seconds=timeout_seconds,
                    **({"model_provider": model_provider} if model_provider is not None else {}),
                    resume_session_id=resume_session_id,
                )

            pause_invocation.codex_original = origin is not None and not recovery
            pause_invocation.admission_effects = _admission_effects
            pause_invocation.publish_binding = _publish_binding
            pause_invocation.final_prompt = _final_prompt
            pause_invocation.prompt_reader = lambda: full_prompt
        # Capture pid into SessionTracker the moment Popen returns so the
        # /cancel route can cancel the subprocess mid-session without racing
        # the set_active() call above. Works for every executor because they
        # delegate to executors._run_command. THR-207: for wired (contained)
        # sessions the supervisor binds the RunningHandle BEFORE invoking this
        # hook (``running.root_pid``), so the PID is diagnostic/restart
        # evidence only — cancellation goes through the opaque control.
        launch_observation = _memory_collection_invocation.get()

        def _on_started(pid: int) -> None:
            if pause_invocation is not None:
                pause_invocation.started(pid)
            if self._sessions is not None:
                self._sessions.set_pid(task_id, agent_name, session_id, pid)
            # THR-079: persist executor OS pid for daemon-restart liveness probe.
            self._db.set_task_executor_pid_if_current(
                task_id=task_id, agent=agent_name, session_id=session_id, pid=pid,
            )
            self._observe_memory_collection("launched", invocation=launch_observation)

        # Layer-1 throttle audit surfacing (issue #85): the per-provider throttle
        # calls this on a slot wait or a throttle-owned 429 backoff.
        # Additive action+payload via the existing insert_audit_log — no new
        # columns, no row-shape change. Scoped to the task_id + agent in hand.
        def _on_throttle_event(action: str, payload: dict) -> None:
            self._db.insert_audit_log(task_id, agent_name, action, payload)

        timeout_seconds = timeout_seconds_override if timeout_seconds_override is not None else self._resolve_session_timeout(agent_name, task_id=task_id)
        scratch_creation = ScratchRootCreation()
        result = None
        try:
            try:
                try:
                    scratch = prepare_task_scratch(
                        workspace=workspace,
                        task_id=task_id,
                        producer_kind="agent",
                        producer_id=session_id,
                        creation=scratch_creation,
                    )
                except TaskScratchError as exc:
                    from runtime.workflows.recovery import SEQUENTIAL_HELD_KINDS, classify_task
                    # Sequential rows belong to their workflow writer; the existing
                    # audit records this refusal without a forbidden generic mutation.
                    if classify_task(self._db, task_id, org_slug=self._slug).kind not in SEQUENTIAL_HELD_KINDS:
                        self._db.update_task(task_id, note=f"Task scratch containment refused launch: {exc}")
                    self._db.insert_audit_log(
                        task_id, agent_name, "task_scratch_containment_failed", {"error": str(exc)}
                    )
                    return ExecutorResult(
                        success=False, duration_seconds=0, session_id=session_id, error=str(exc)
                    ), None
                from runtime.orchestrator.throttle import _recovery_dispatch
                scratch_token = activate_task_scratch(scratch)
                recovery_token = _recovery_dispatch.set(dispatch if recovery else None)
                try:
                    result = self._launch_agent_with_scratch(
                        task_id=task_id,
                        agent_name=agent_name,
                        workspace=workspace,
                        provider=provider,
                        model_name=model_name, reasoning_effort=reasoning_effort, model_provider=model_provider,
                        executor=executor,
                        session_id=session_id,
                        full_prompt=full_prompt,
                        timeout_seconds=timeout_seconds,
                        on_started=_on_started,
                        on_throttle_event=_on_throttle_event,
                        pre_launch_integrity_validator=_pre_launch_integrity_validator,
                        recovery_launch_validator=_recovery_launch_validator,
                        resume_session_id=resume_session_id,
                        recovery_deadline_monotonic=recovery_deadline_monotonic,
                        recovery=recovery,
                    )
                finally:
                    _recovery_dispatch.reset(recovery_token)
                    reset_task_scratch(scratch_token)
            finally:
                # Native admission commits session_start before any possible launch.
                # Legacy calls already logged it before scratch preparation. This
                # compensation never clears reservation or Pause uncertainty.
                scratch_creation.discard_if_unstarted(
                    session_started=pause_invocation is None or pause_invocation.admitted,
                )
                if (pause_invocation is not None and pause_invocation.owner == 'sequential'
                        and scratch_creation.removed_empty and not pause_invocation.admitted):
                    pause_invocation._discarded_scratch = scratch_creation.identity
            if pause_invocation is not None:
                pause_invocation.phase("unknown" if pause_invocation.unsettled else "result_processing",
                                       started_at=None, captured_generation=None)
            from runtime.skills.usage import observe_skill_use

            # Keep usage and session_end on the same invocation even if the agent
            # changes executors before the result reaches the step consumer.
            result.task_executor = provider
            if not recovery and result.provider_launched and result.session_id == session_id:
                result._codex_origin = origin
            observe_skill_use(
                self._db, result, org_slug=self._paths.root.name, agent_name=agent_name,
                task_id=task_id, session_context="task", executor=provider,
            )
            # Observation follows scratch-context teardown and is intentionally
            # outside completion/session/containment ownership.
            try:
                report_task_scratch(
                    db=self._db, sessions=self._sessions, task_id=task_id,
                    agent=agent_name, workspace=workspace, source="teardown",
                    observation_id=session_id,
                )
            except Exception:
                logger.exception("task scratch teardown report failed for %s", task_id)
            self._audit.log_session_end(
                task_id=task_id,
                agent=agent_name,
                duration_seconds=result.duration_seconds,
                token_usage=result.token_usage,
                executor=provider,
            )
        finally:
            # Dispatch discards the return pair. Count a delivered payload even
            # if teardown raises before session_end or executor assignment.
            # Ordinary and recovery returns remain owned by run_step.
            if sequential_visit and result is not None and result.token_usage is not None:
                self._record_sequential_usage(
                    task_id, agent_name, session_id, provider,
                    task.dispatched_from_thread_id if task is not None else None,
                    result.token_usage,
                )

        # THR-109: clean up the regenerable per-session materialized
        # attachment directory. Bytes of record live in the task-attachment
        # private store; the materialized files are a cache.
        _cleanup_session_attachments(workspace, session_id)

        report = self._read_completion_from_db(task_id, agent_name, session_id)
        if recovery and dispatch is not None and dispatch.refusal and report is None:
            from runtime.orchestrator.task_pause import RecoveryRefused
            raise RecoveryRefused(dispatch.refusal)
        return result, report

    def _record_sequential_usage(
        self, task_id: str, agent: str, session_id: str, executor: str,
        thread_id: str | None, usage: TokenUsage,
    ) -> None:
        # The shared writer commits its connection. Never borrow a transaction
        # or release the lock between the ownership check and failure cleanup.
        db = self._db
        try:
            with db._lock:
                if not db.in_transaction:
                    try:
                        db.insert_session_token_usage(
                            task_id=task_id, agent=agent, session_id=session_id, executor=executor,
                            token_usage=usage, scope_type="task", scope_id=task_id, thread_id=thread_id,
                        )
                        return
                    except Exception:
                        if db.in_transaction:
                            db.rollback()
                        raise
        except Exception:
            # Neither SQLite diagnostics nor the raw payload belong in logs.
            pass
        logger.warning("Sequential session usage write unavailable")

    def _custom_task_override(self, task_id: str, provider: str) -> bool:
        task = self._db.get_task(task_id)
        profile = get_registry().get_profile(provider)
        return bool(task is not None and profile is not None and profile.kind == "custom"
                    and (task.model_override is not None or task.reasoning_effort_override is not None))

    def _session_deadline_recorder(self, task_id: str, agent: str) -> Callable[[dict], None]:
        def record(payload: dict) -> None:
            self._db.insert_audit_log(
                task_id, agent, "session_communicate_deadline", {**payload, "task_id": task_id},
            )
        return record

    def _launch_agent_with_scratch(
        self, *, task_id: str, agent_name: str, workspace: Path, provider: str,
        model_name: str | None, reasoning_effort: str | None, executor, session_id: str, full_prompt: str,
        timeout_seconds: int, on_started: Callable[[int], None],
        on_throttle_event, pre_launch_integrity_validator: Callable[[], None],
        recovery_launch_validator: Callable[[], None],
        model_provider: str | None = None,
        resume_session_id: str | None = None,
        recovery_deadline_monotonic: float | None = None,
        recovery: bool = False,
    ) -> ExecutorResult:
        """Launch after the task scratch context has been installed."""
        if self._host_supervisor is not None:
            # THR-207 task-producer wiring: the session runs through the
            # daemon-wide HostSessionSupervisor (admission lease, atomic
            # ownership at grant, real backend launch, opaque cancellation,
            # containment cleanup before lease release).
            result = self._run_agent_launch_contained(
                task_id=task_id,
                agent_name=agent_name,
                workspace=workspace,
                provider=provider,
                model_name=model_name, reasoning_effort=reasoning_effort, model_provider=model_provider,
                executor=executor,
                session_id=session_id,
                full_prompt=full_prompt,
                timeout_seconds=timeout_seconds,
                on_started=on_started,
                on_throttle_event=on_throttle_event,
                pre_launch_integrity_validator=pre_launch_integrity_validator,
                recovery_launch_validator=recovery_launch_validator,
                resume_session_id=resume_session_id,
                recovery_deadline_monotonic=recovery_deadline_monotonic,
                recovery=recovery,
            )
        else:
            from runtime.workflows.recovery import classify_task
            # The lower host method also serves callers without a task store.
            # Actual persisted tasks are always classified, even when the
            # dispatcher or org identity is unavailable (which fences owners).
            task_db = getattr(self, "_db", None)
            if ((task_db is not None and classify_task(
                    task_db, task_id, org_slug=getattr(self, "_slug", None),
                ).kind != "legacy") or (task_db is None
                                       and getattr(self, "_workflow_sequential_dispatch", None) is not None)):
                # Workflow-owned work cannot silently self-launch without
                # actual supervisor identity/terminal evidence.
                return ExecutorResult(success=False, duration_seconds=0, session_id=session_id,
                                      error="workflow_host_unavailable")
            # Legacy uncontained path (tests / idle state): executor
            # self-launches exactly as before.
            try:
                result = executor.run(
                    workspace=workspace,
                    prompt=full_prompt,
                    session_id=session_id,
                    timeout_seconds=timeout_seconds,
                    on_started=on_started,
                    on_throttle_event=on_throttle_event,
                    on_deadline=(None if recovery else self._session_deadline_recorder(task_id, agent_name)),
                    model=model_name, reasoning_effort=reasoning_effort,
                    **({"model_provider": model_provider} if model_provider is not None else {}),
                    pre_launch_validator=pre_launch_integrity_validator,
                    org_slug=self._slug,
                    resume_session_id=resume_session_id,
                    # A server-authorized recovery is a single provider
                    # opportunity. Custom task overrides likewise use one
                    # launch so a rejected selection never retries on defaults.
                    # Ordinary resumes retain their configured retry policy.
                    throttle_backoff_seconds=() if recovery or self._custom_task_override(task_id, provider) else None,
                    # This is a recovery-only Codex contract extension.  The
                    # other concrete executors deliberately retain their
                    # ordinary run signatures.
                    # This is a Codex-only executor extension.  Recovery is
                    # an orchestrator policy, not a widened provider call
                    # contract: Claude, Opencode, Pi and custom adapters must
                    # keep receiving their ordinary signatures.
                    **({"recovery_deadline_monotonic": recovery_deadline_monotonic}
                       if recovery and provider == "codex" else {}),
                )
            finally:
                # Retire only this invocation after the executor's final
                # return/exception, including any internal 429 attempts.
                # Generation-safe cleanup preserves newer bindings and other
                # tasks; the contained supervisor owns its pre-release hook.
                if self._sessions is not None:
                    self._sessions.clear_if_active_session(
                        task_id, agent_name, session_id
                    )
        if (self._custom_task_override(task_id, provider) and result.provider_launched
                and result.returncode not in (None, 0)
                and self._read_completion_from_db(task_id, agent_name, session_id) is None):
            # AdapterOutput has no selection-specific rejection signal. The
            # approved fallback is an actual nonzero return before callback.
            result.terminal_error = f"custom executor {provider} rejected the model/effort setting"
            result.rate_limited = False
        return result

    def _run_agent_launch_contained(
        self,
        *,
        task_id: str,
        agent_name: str,
        workspace: Path,
        provider: str,
        model_name: str | None,
        reasoning_effort: str | None,
        executor,
        session_id: str,
        full_prompt: str,
        timeout_seconds: int,
        on_started: Callable[[int], None],
        on_throttle_event: "Callable[[str, dict], None] | None",
        pre_launch_integrity_validator: Callable[[], None],
        recovery_launch_validator: Callable[[], None],
        model_provider: str | None = None,
        resume_session_id: str | None = None,
        recovery_deadline_monotonic: float | None = None,
        recovery: bool = False,
    ) -> ExecutorResult:
        """THR-207 task-producer wiring: run one task session through the
        daemon-wide ``HostSessionSupervisor``.

        The invocation owns a real ``AdmissionRequest`` lease + cancellation
        token; ownership transfers atomically at admission grant; the existing
        supervisor generation/launch gate refuses the blocking body when a
        shutdown drained at/after grant; the subprocess launches through the
        selected capability backend; the ``RunningHandle`` is bound before
        ``on_started`` exposes the diagnostic PID; the opaque cancel control
        is registered with ``SessionTracker`` (the PID stays diagnostic/restart
        evidence only); and every terminal path (success/nonzero/timeout/
        cancel/spawn failure/429/daemon shutdown) finishes containment,
        reconciles residue, publishes the bounded receipt, and only then
        releases the lease.

        A rate-limited (429) attempt fully finishes/releases before sleeping
        and reacquires with the logical invocation's original enqueue age and
        a fresh backend handle (the supervisor's retry loop). When the
        selected backend is the honest passthrough (no containment capability)
        the launch body falls back to the executor's uncontained self-launch
        with the throttle's internal 429 retry disabled so the supervisor
        still owns the finish/release/sleep/reacquire.
        """
        from runtime.orchestrator.host_supervisor import (
            AdmissionRequest,
            CancellationToken,
            LaunchResult,
            SessionOutcome,
        )
        from runtime.platform.session_backend import PrelaunchRefused, RunningHandle
        from runtime.orchestrator.task_pause import current_invocation

        from runtime.workflows.recovery import WorkflowTaskOwnership, classify_task
        task_db = getattr(self, "_db", None)
        ownership = (classify_task(task_db, task_id, org_slug=getattr(self, "_slug", None))
                     if task_db is not None else WorkflowTaskOwnership(
                         "reconciliation_required" if getattr(self, "_workflow_sequential_dispatch", None) is not None
                         else "legacy"))
        drafts = (getattr(self, "_workflow_sequential_dispatch", None)
                  if ownership.kind == "seq_visit" else None)
        if ownership.kind not in ("legacy", "seq_source_wait_set") and drafts is None:
            return ExecutorResult(success=False, duration_seconds=0, session_id=session_id,
                                  error="workflow_reconciliation_required")

        dispatch = getattr(executor, "_task_dispatch", None)
        backend_name = self._host_supervisor.probe().backend if dispatch is not None else None
        linux_task = backend_name == "linux-systemd-cgroup-v2"
        if linux_task:
            from runtime.orchestrator._codex_attempt import TaskCancellation
            token = TaskCancellation(dispatch)
        else:
            token = CancellationToken()
        cancel = token.cancel
        if dispatch is not None:
            dispatch.token = token
        invocation = current_invocation()
        if invocation is not None:
            invocation.cancel_control = cancel
            def _register_committed_control() -> None:
                if self._sessions is not None:
                    self._sessions.set_cancel_control(task_id, agent_name, session_id, cancel)
                task = self._db.get_task(task_id)
                if task is None or task.cancelled_at is not None:
                    cancel()
            invocation.after_binding = _register_committed_control
        # Opaque cancellation/cleanup control registered BEFORE admission so
        # the cancel route can cancel a queued request (nothing launches) or
        # drive containment teardown for a running one. The PID is registered
        # by ``on_started`` (diagnostic/restart evidence only) AFTER the
        # supervisor binds the RunningHandle.
        if self._sessions is not None:
            self._sessions.set_cancel_control(
                task_id, agent_name, session_id, cancel
            )

        # THR-207 task-producer terminal cleanup: every final terminal path
        # of this invocation clears the SessionTracker opaque cancel control,
        # PID diagnostic, and active-session record — after the supervisor
        # finalized/reconciled/published and before the lease releases (the
        # ``on_terminal`` hook below), or immediately for pre-admission
        # failures that never reach the supervisor. Ownership-safe: only the
        # binding still owned by THIS session_id is cleared, so an older
        # invocation can never wipe a newer session of the same (task, agent).
        def _clear_tracker() -> None:
            if self._sessions is not None:
                self._sessions.clear_if_active_session(
                    task_id, agent_name, session_id
                )

        # Build the backend LaunchSpec via the executor (argv/stdio/env). A
        # spec-assembly failure (e.g. the prompt-transport argv gate, or an
        # executor without the contained-launch seam) fails closed with an
        # actionable category, mirroring the uncontained path's fail-closed
        # behavior.
        spec_builder = getattr(executor, "build_launch_spec", None)
        if spec_builder is None:
            _clear_tracker()
            return ExecutorResult(
                success=False,
                duration_seconds=0,
                session_id=session_id,
                error=(
                    f"executor {type(executor).__name__!r} does not support "
                    "contained launch (build_launch_spec missing)"
                ),
            )
        try:
            launch_spec = spec_builder(
                workspace=workspace,
                prompt=full_prompt,
                session_id=session_id,
                model=model_name, reasoning_effort=reasoning_effort,
                **({"model_provider": model_provider} if model_provider is not None else {}),
                org_slug=self._slug,
                timeout_seconds=timeout_seconds,
                resume_session_id=resume_session_id,
            )
        except Exception as exc:
            _clear_tracker()
            return ExecutorResult(
                success=False,
                duration_seconds=0,
                session_id=session_id,
                error=str(exc),
            )

        # Per-attempt pre-launch validator (runs for supervisor-level 429
        # retries too): the caller supplied validator performs workspace skill
        # integrity, adapter artifact readiness, then (for recovery) its final
        # durable/tracker ownership check. Runs BEFORE
        # backend.prepare/launch so a failing check never creates a scope.
        def _pre_launch_validator() -> None:
            pre_launch_integrity_validator()
            # Called once after each host grant, before prepare/registration.
            if linux_task and invocation is not None and invocation.admitted and not recovery:
                token.retry_granted = True

        # A provider wait can outlast an adapter upgrade. Recheck only the
        # artifact and its dependencies after admission, before either kind
        # of commitment. Passthrough verifies inside its own launch closure.
        contained_backend = (backend_name or self._host_supervisor.probe().backend) != "passthrough"
        verify_adapter = getattr(executor, "verify_launch_ready", None) if contained_backend else None

        def _validate_adapter() -> None:
            if verify_adapter is None:
                return
            try:
                error = verify_adapter()
            except OSError as exc:
                raise PrelaunchRefused("adapter verification failed") from exc
            if error:
                raise PrelaunchRefused(error)

        dispatch = getattr(executor, "_task_dispatch", None)

        def _validate_prepared() -> None:
            _validate_adapter()
            if dispatch is not None:
                dispatch.check_prepared()

        if invocation is not None:
            invocation.validate_before_commit = (
                _validate_prepared if dispatch is not None or verify_adapter is not None else None)

        def _final_prelaunch_validator() -> None:
            _validate_prepared()
            if recovery:
                recovery_launch_validator()
            if drafts is not None:
                drafts.reserve_launch(task_id, agent_name, session_id)

        def _on_terminal(outcome: Any) -> None:
            invocation = current_invocation()
            from runtime.orchestrator.run_step import (
                _defer_root_worktree_batches, _RootWorktreeTransitions, _root_worktree_batch,
            )
            root_transitions = _RootWorktreeTransitions()
            proof_first = False
            proof_error = None
            tail_failed = False
            try:
                with _defer_root_worktree_batches(self, root_transitions) as delivery:
                    try:
                        try:
                            if drafts is not None:
                                # Interim host retries do not own session-end proof.
                                proof_first = drafts.terminal_proof_first(invocation, outcome, expected_request=host_request)
                        except BaseException as exc:
                            proof_error = exc
                            raise
                        finally:
                            if invocation is not None:
                                invocation.host_terminal(outcome)
                        if drafts is not None and not proof_first:
                            drafts.terminal(task_id, agent_name, session_id, outcome, expected_request=host_request)
                    finally:
                        _clear_tracker()
            except BaseException:
                tail_failed = True
                raise
            finally:
                try:
                    disposition = _root_worktree_batch(self, root_transitions,
                        teardown_incomplete=tail_failed or delivery['teardown_incomplete'])
                    if disposition.kind == 'unknown' and invocation is not None:
                        invocation.move_reservation.failed_cleanup()
                finally:
                    # Native observation, tracker clearing and the root batch all
                    # run, even for BaseException. The original proof failure must
                    # reach the host's existing failed_cleanup handling unchanged.
                    if proof_error is not None:
                        raise proof_error

        def _launch_body(running: RunningHandle) -> LaunchResult:
            if drafts is not None:
                drafts.observed_handle(task_id, agent_name, session_id, running)
            # Real backend: the subprocess is already launched into
            # containment — the executor communicates + parses only (no
            # self-Popen, no on_started — the supervisor bound the PID).
            # Honest passthrough: no containment capability — the executor
            # self-launches exactly as the legacy path, with the throttle's
            # internal 429 retry disabled so the supervisor owns the
            # finish/release/sleep/reacquire lifecycle.
            contained = running.process is not None
            from runtime.orchestrator.task_pause import current_invocation
            invocation = current_invocation()
            if linux_task and not token.attempt.handoff(running):
                error = dispatch.refusal or "prepared launch changed"
                veto = ExecutorResult(success=False, duration_seconds=0, session_id=session_id,
                                      failure_category="pre_launch", error=error)
                return LaunchResult(success=False, duration_seconds=0, error=error, payload=veto)
            actual_prompt = invocation.prompt_reader() if invocation is not None else full_prompt
            result = executor.run(
                workspace=workspace,
                prompt=actual_prompt,
                session_id=session_id,
                timeout_seconds=timeout_seconds,
                on_started=on_started if not contained else None,
                on_throttle_event=on_throttle_event,
                on_deadline=(None if recovery else self._session_deadline_recorder(task_id, agent_name)),
                model=model_name, reasoning_effort=reasoning_effort,
                **({"model_provider": model_provider} if model_provider is not None else {}),
                pre_launch_validator=(
                    pre_launch_integrity_validator if not contained else None
                ),
                org_slug=self._slug,
                running=running if contained else None,
                throttle_backoff_seconds=() if not contained else None,
                resume_session_id=resume_session_id,
                # Keep recovery fencing at the producer boundary; ordinary
                # provider adapters must not receive a recovery-only kwarg.
                **({"recovery_deadline_monotonic": (invocation.recovery_deadline if invocation is not None
                                                     else recovery_deadline_monotonic)}
                   if recovery and provider == "codex" else {}),
            )
            return LaunchResult(
                success=result.success,
                duration_seconds=float(getattr(result, "duration_seconds", 0) or 0),
                returncode=getattr(result, "returncode", None),
                error=getattr(result, "error", None),
                rate_limited=bool(getattr(result, "rate_limited", False)),
                timed_out=_executor_result_timed_out(result),
                payload=result,
            )

        def _prelaunch_wrapper(launch: Callable[[], SessionOutcome]) -> SessionOutcome:
            from runtime.orchestrator.throttle import get_throttle

            # Match the key used by executor.run so it never waits again
            # between spawn and stdin. Custom adapters use the supplied name.
            profile = get_registry().get_profile(provider)
            key = profile.name if profile is not None and profile.kind == "builtin" else provider
            guarded = (lambda: token.attempt.admitted(launch)) if linux_task else launch
            return get_throttle().run_contained(key, guarded, on_throttle_event)

        host_request = AdmissionRequest(
            org=self._slug,
            invocation_kind="task",
            agent_id=agent_name,
            move_reservation=invocation.move_reservation if invocation is not None else None,
            logical_id=(current_invocation().draft_request_key if drafts is not None and current_invocation() is not None
                        else drafts.host_request_key(task_id, agent_name, session_id)
                        if drafts is not None else task_id),
            executor_profile=provider,
            enqueued_at=time.monotonic(),
            # The supervisor binds the RunningHandle before this fires;
            # the passthrough backend has no real PID (root_pid=0) and the
            # launch body's uncontained branch exposes the real one.
            on_started=(lambda pid: on_started(pid) if pid > 0 else None),
            cancellation=token,
        )
        if invocation is not None and invocation.owner == 'sequential':
            invocation.coding_request = host_request
        run = self._host_supervisor.run
        if linux_task:
            from functools import partial
            run = partial(token.supervise, run)
        outcome = run(
            host_request,
            launch_spec=launch_spec,
            launch_body=_launch_body,
            prelaunch_wrapper=_prelaunch_wrapper if contained_backend else None,
            pre_launch_validator=_pre_launch_validator,
            final_prelaunch_validator=(
                invocation or (_final_prelaunch_validator
                               if dispatch is not None or verify_adapter is not None or recovery or drafts is not None else None)
            ),
            on_terminal=_on_terminal,
            # The one-shot Codex completion recovery is one provider
            # opportunity. Custom override tasks also disable re-admission:
            # nonzero-before-callback is their bounded selection-failure signal.
            allow_retries=not recovery and drafts is None and not self._custom_task_override(task_id, provider),
        )
        launch = outcome.payload
        if launch is None:
            # Pre-launch terminal winner (daemon shutdown drained at/after
            # grant, or cancellation before launch): nothing ran — fail closed
            # with the durable first-wins reason so run_step's classifier and
            # the cancel-race guard handle the task exactly as today.
            return ExecutorResult(
                success=False,
                duration_seconds=0,
                session_id=session_id,
                error=f"session {outcome.terminal_reason.value} before launch",
            )
        return launch.payload

    def _log_review_verdicts(self, task_id: str, prior_steps: list[StepRecord]) -> None:
        """Log review verdicts for delegated agents into the audit log.

        Verdicts are the canonical record of delegation outcomes — the
        founder consults them to see which agents need attention.
        """
        task = self._db.get_task(task_id)
        reviewer_team = task.team if task else "engineering"
        try:
            reviewer = self._teams.manager_for_team(reviewer_team).name
        except KeyError:
            reviewer = "unknown_manager"
        for step in prior_steps:
            if step.agent in ("unknown", "orchestrator") or self._teams.is_team_manager(step.agent):
                continue
            verdict = "approved" if step.success else "rejected"
            self._audit.log_review_verdict(
                task_id=task_id,
                reviewer=reviewer,
                verdict=verdict,
                feedback=step.result_summary,
                reviewed_agent=step.agent,
            )

    _HISTORY_CAP = 50
    _HISTORY_HEADER = "# Task History"

    def _update_task_history(self, task_id: str) -> None:
        """Rebuild the assigned_agent's task_history.md from the DB.

        Newest-first, capped at ``_HISTORY_CAP`` entries. Silent no-op if
        the task has no assigned_agent or its workspace is missing.
        """
        task = self._db.get_task(task_id)
        if task is None or not task.assigned_agent:
            return
        ws = self._paths.workspaces_dir / task.assigned_agent
        if not ws.exists():
            return
        path = ws / "task_history.md"

        recent = self._db.list_agent_tasks(task.assigned_agent, limit=self._HISTORY_CAP)
        from runtime.org_secrets.output import current_snapshot, mask, mask_rendered
        snapshot = current_snapshot(self._paths.workspaces_dir.parent)
        parts: list[tuple[str, bool]] = [(f"{self._HISTORY_HEADER}: ", False),
                                        (task.assigned_agent, True), ("\n\n", False)]
        for t in recent:
            date = t.completed_at or t.updated_at or t.created_at
            date_str = date.date().isoformat() if hasattr(date, "date") else str(date)[:10]
            brief = mask(t.brief or "", snapshot).replace("\n", " ").strip()[:120]
            outcome = mask(t.note or "", snapshot).replace("\n", " ").strip()[:160]
            parts.extend([("- **", False), (t.id, True), ("** (", False), (date_str, True),
                          (", ", False), (t.status.value, True), (f") — {brief}\n", False)])
            parts.append((f"  - Outcome: {outcome}\n" if outcome else "  - Outcome: (none)\n", False))
            if t.final_output_dir:
                parts.append((f"  - Output: `{mask(t.final_output_dir, snapshot)}`\n", False))
        path.write_text(mask_rendered(parts, snapshot))

    def _completion_attribution(
        self, task_id: str, report: CompletionReport, result_row_id: int | None,
    ) -> dict:
        # A v2 manager result carries an admitted attempt or THR308 T-0
        # omission evidence bound to the immutable result. Attribute the
        # ordinary completion audit to that exact result/session so the later
        # settlement authenticates the CURRENT event instead of counting all
        # manager history.  The v1/legacy path is byte-identical (no
        # attribution, unchanged AuditLogger behavior).
        attribution: dict = {}
        if result_row_id is not None:
            attempt = self._db.get_authority_policy_v2_attempt_for_result(
                result_row_id
            )
            if attempt is not None:
                attribution = {
                    "_result_row_id": result_row_id,
                    "_result_session_id": attempt.manager_session_id,
                }
            else:
                stored = authenticated_omitted_result(
                    self._db, result_id=result_row_id, task_id=task_id, agent=report.agent,
                )
                if stored is not None:
                    attribution = {
                        "_result_row_id": result_row_id,
                        "_result_session_id": stored["session_id"],
                    }
        return attribution

    def _log_step_result(
        self,
        task_id: str,
        result: ExecutorResult,
        report: CompletionReport | None,
        *,
        result_row_id: int | None = None,
        defer_unattributed: bool = False,
    ) -> None:
        if report is None:
            return
        attribution = self._completion_attribution(task_id, report, result_row_id)
        if attribution:
            self._db.insert_audit_log(
                task_id=task_id,
                agent=report.agent,
                action="completion_report",
                payload={**report.model_dump(), **attribution},
            )
        elif defer_unattributed:
            return  # The accepted recovery writer includes this receipt in its transaction.
        elif result_row_id is not None and report.decision and report.decision.escalation:
            self._db.log_escalation_completion_once(report, result_row_id)
        else:
            self._audit.log_completion_report(report=report)
        self._reconcile_completion(result_row_id)

    def _reconcile_completion(self, result_row_id: int | None) -> None:
        try:
            observer = getattr(self, "_memory_collection", None)
            if observer is not None and type(result_row_id) is int and result_row_id > 0:
                observer.reconcile_acceptance(result_row_id)
        except Exception:
            logger.debug("memory collection reconciliation unavailable")


# ── Module-level helpers ──────────────────────────────────────────────────────


def _executor_result_timed_out(result: "ExecutorResult") -> bool:
    """True when an ExecutorResult is a session timeout (returncode None and
    the executor's 'timed out' error string). Mirrors ``dream_runner._is_timeout``
    so the supervisor freezes TIMEOUT (not FAILURE) for contained task
    sessions."""
    err = str(getattr(result, "error", "") or "").lower()
    return "timed out" in err or "timeout" in err


def _cleanup_session_attachments(workspace: Path, session_id: str) -> None:
    """Remove the per-session materialized task-attachment directory.

    This is a regenerable cache — bytes of record live in the
    task-attachment private store. Safe/idempotent for missing dirs
    and errors; failed cleanup retains the native task owner. Only removes
    the exact session's attachment dir,
    never the workspace itself, shared artifacts, or source private
    store bytes.
    """
    session_dir = workspace / ".happyranch" / "attachments" / session_id
    from runtime.orchestrator.task_pause import task_preparation_effects
    try:
        # ENOENT is affirmative no-effect/compensation evidence. exists(false)
        # could instead hide an inspection error or a dangling entry.
        with task_preparation_effects():
            try:
                session_dir.lstat()
            except FileNotFoundError:
                return
            import shutil
            shutil.rmtree(session_dir)
            try:
                session_dir.lstat()
            except FileNotFoundError:
                return
            raise OSError("session attachment cleanup did not remove the entry")
    except Exception:
        logging.getLogger(__name__).warning(
            "Failed to clean up session attachments dir: %s",
            session_dir, exc_info=True,
        )
