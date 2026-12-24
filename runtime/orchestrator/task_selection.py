"""Task-only composition of the existing executor selection contracts (THR-356)."""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
import time
import subprocess
import threading
from typing import TYPE_CHECKING

from runtime.orchestrator.executor_registry import (
    ModelShapeError, get_registry, reasoning_effort_values, validate_reasoning_selection,
)

if TYPE_CHECKING:
    from runtime.models import TaskRecord
    from runtime.orchestrator.agent_def import AgentDef


class TaskSelectionError(ValueError):
    def __init__(self, executor: str, reason: str, valid_options: tuple[str, ...]) -> None:
        super().__init__(reason)
        self.detail = {"code": "invalid_task_selection", "reason": reason,
                       "executor": executor, "valid_options": list(valid_options)}


def validate_agent_provider(agent: AgentDef) -> None:
    """Refuse explicit selections before any legacy fallback to a different CLI."""
    if agent.model_provider is not None:
        validate_reasoning_selection(agent.executor, agent.model, agent.reasoning_effort, agent.model_provider)


def resolve_task_selection(
    agent: AgentDef, model_override: str | None, reasoning_effort_override: str | None,
) -> tuple[str | None, str | None]:
    """Validate the effective pair; finite membership applies ONLY to task effort.

    Agent-default grammar, custom input versions and argv composition remain
    owned by their existing validators. Built-ins use coarse model shapes and
    configured exact-name exceptions, without a model availability catalog.
    """
    name = agent.executor
    valid: tuple[str, ...] = ()
    model = agent.model if model_override is None else model_override
    effort = agent.reasoning_effort if reasoning_effort_override is None else reasoning_effort_override
    try:
        valid = reasoning_effort_values(name)
        profile = get_registry().get_profile(name)
        if profile is None:
            raise ValueError(f"executor {name} is unavailable")
        if model_override is not None and (not isinstance(model_override, str) or not model_override.strip()):
            raise ValueError("model must be a non-empty string or null")
        if profile.kind == "custom":
            from runtime.orchestrator.adapter_store import get_adapter
            from runtime.orchestrator.adapter_contract import AdapterInputOptions
            entry = get_adapter((profile.command_adapter_id or "").removeprefix("custom-adapter:"))
            options = (AdapterInputOptions.model_validate(entry.input_options)
                       if entry is not None and entry.input_options is not None else None)
            if model_override is not None and (options is None or options.model_arg_template is None):
                raise ValueError(f"executor {name} does not support model")
            if reasoning_effort_override is not None and (options is None or options.effort_arg_template is None):
                raise ValueError(f"executor {name} does not support effort")
        if reasoning_effort_override is not None and reasoning_effort_override not in valid:
            raise ValueError(f"executor {name} reasoning_effort must be one of: {', '.join(valid) or '(none)'}")
        validate_reasoning_selection(name, model, effort, agent.model_provider)
    except ValueError as exc:
        raise TaskSelectionError(
            name, str(exc), exc.valid_options if isinstance(exc, ModelShapeError) else valid,
        ) from exc
    return model, effort


def override_fields(task: TaskRecord) -> dict:
    """Additive audit data only for a selected task; historical unset bytes stay."""
    fields = {}
    if task.model_override is not None:
        fields["model_override"] = task.model_override
    if task.reasoning_effort_override is not None:
        fields["reasoning_effort_override"] = task.reasoning_effort_override
    if fields:
        fields["override_source"] = task.override_source
    return fields


def resolve_handoff_selection(
    agent: AgentDef, changes: dict, predecessor: TaskRecord | None = None,
) -> dict:
    """Compose only a linked retry's pair, with per-field null clears.

    Omitted ordinary handoffs keep defaults unstored and unvalidated, as before.
    An explicit handoff edit adopts manager provenance for the resulting tuple.
    """
    model = changes.get("model", predecessor.model_override if predecessor else None)
    effort = changes.get("reasoning_effort", predecessor.reasoning_effort_override if predecessor else None)
    source = "manager" if changes else predecessor.override_source if predecessor else None
    if model is not None or effort is not None or changes or predecessor is not None:
        resolve_task_selection(agent, model, effort)
    if model is None and effort is None:
        source = None
    return {"model_override": model, "reasoning_effort_override": effort,
            "override_source": source}


def selection_view(task: TaskRecord, agent: AgentDef | None) -> dict:
    """Current effective settings; historical actually-run settings stay in audits."""
    return {
        "model_override": task.model_override,
        "reasoning_effort_override": task.reasoning_effort_override,
        "override_source": task.override_source,
        "effective_model": task.model_override if task.model_override is not None else agent.model if agent else None,
        "effective_reasoning_effort": (task.reasoning_effort_override if task.reasoning_effort_override is not None
                                       else agent.reasoning_effort if agent else None),
        "model_source": task.override_source if task.model_override is not None else "agent_default",
        "reasoning_effort_source": task.override_source if task.reasoning_effort_override is not None else "agent_default",
    }


class _TaskCodexDispatch:
    """One task executor instance. A CLI result cannot supply its own proof."""

    def __init__(self, orch, task, invocation, selection, executor, workspace, model, effort,
                 resume, origin_sid, deadline):
        self.orch, self.task, self.invocation = orch, task, invocation
        self.selection, self.executor, self.workspace = selection, executor, workspace
        self.model, self.effort = model, effort
        self.resume, self.origin_sid, self.deadline = resume, origin_sid, deadline
        self.argv = self._command()
        self.token = self.refusal = None
        self.submitted = self.creation_unknown = False
        self.worker = threading.get_ident()
        self.adapter = executor._adapter
        self.profile = get_registry().get_profile("codex")


    def wait_slice(self):
        if self.token is not None and self.token.cancelled:
            self._refuse("prepared launch changed")
        if self.invocation is not None and not self.invocation.admitted:
            from runtime.infrastructure.task_pause_controls import PauseControlError
            from runtime.orchestrator.task_pause import DeferredRootPause
            self.invocation.recovery_prelaunch()
            try:
                with self.invocation.store.db._lock:
                    self.invocation.store.held_uncommitted(self.task.id)
            except PauseControlError as exc:
                if exc.detail["code"] == "root_paused":
                    raise DeferredRootPause("root_paused") from exc
                raise
            return 0.1
        expiry = self.invocation.recovery_deadline if self.invocation else self.deadline
        remaining = (expiry or 0) - time.monotonic()
        if remaining <= 0:
            self._refuse("deadline expired")
        return min(0.1, remaining)

    def _command(self):
        return tuple(self.executor._build_argv(
            self.model, self.effort, self.resume, self.selection.requested_model_provider))

    def _refuse(self, reason):
        from runtime.orchestrator.task_pause import RecoveryRefused
        self.refusal = reason
        raise RecoveryRefused(reason)

    def _validate_selection(self, selected, task):
        if (selected.executor != "codex"
                or selected.model_provider != self.selection.requested_model_provider):
            self._refuse("executor or provider changed")
        try:
            effective = resolve_task_selection(selected, task.model_override, task.reasoning_effort_override)
        except TaskSelectionError:
            self._refuse("invalid effective model or reasoning effort")
        if (effective != (self.model, self.effort) or self._command() != self.argv
                or self.executor._adapter is not self.adapter or self.executor._profile_name != "codex"
                or self.profile != get_registry().get_profile("codex")):
            self._refuse("prepared launch changed")

    def check_prepared(self):
        from runtime.orchestrator.orchestrator import AgentUnavailableError
        from runtime.orchestrator.team_move import DeferredTeamMove
        from runtime.orchestrator.task_pause import RecoveryRefused
        from runtime.platform.session_backend import PrelaunchRefused
        agent = self.selection.agent
        try:
            with self.orch._task_selection(agent, min(time.monotonic() + 5, self.deadline or float("inf"))):
                self._validate_selection(self.orch._resolve_agent_def(agent), self.task)
        except (AgentUnavailableError, DeferredTeamMove, RecoveryRefused) as exc:
            self.refusal = self.refusal or "agent selection unavailable"
            raise PrelaunchRefused(self.refusal) from exc

    def _validate_owner(self, sid, cutoff, *, bound=False):
        """Called after binding, inside move and database exclusion."""
        db, inv = self.orch._db, self.invocation
        task_id, agent = self.task.id, self.selection.agent
        current = db.get_task(task_id)
        step = self.task.orchestration_step_count
        if inv is not None:
            if not inv.admitted or not inv.attempt_committed or inv.session_id != sid:
                self._refuse("prepared launch changed")
            row = inv.store.row_uncommitted(inv.store.root_uncommitted(task_id)["id"])
            entry = inv._entry(row)
            if (inv.store._live.get(inv.identity) is not inv or entry["phase"] != ("running" if bound else "possible_launch")
                    or entry["session_id"] != sid or entry["agent"] != agent
                    or entry["context"].get("recovery_return") != inv.recovery_proof
                    or inv.move_reservation is None or inv.move_reservation.session_id != sid
                    or inv.move_reservation.cleanup_failed or not inv.move_reservation.possible_launch
                    or self.orch._team_moves._reservations.get(inv.identity) is not inv.move_reservation
                    or not inv.move_reservation.owner_live or inv.commit_unknown):
                self._refuse("prepared launch changed")
            step = entry["fingerprint"]["count"] + (inv.owner != "recovery")
        if (current is None or current.cancelled_at is not None or current.status != "in_progress"
                or current.current_session_id != sid or current.assigned_agent != agent
                or current.block_kind is not None or current.orchestration_step_count != step
                or current.parent_task_id != self.task.parent_task_id
                or current.team != self.task.team or current.brief != self.task.brief
                or current.task_type != self.task.task_type
                or current.model_override != self.task.model_override
                or current.reasoning_effort_override != self.task.reasoning_effort_override
                or db.get_latest_task_result(task_id, agent, sid) is not None):
            self._refuse("prepared launch changed")
        sessions = self.orch._sessions
        if sessions and sessions.get_active(task_id, agent) != sid:
            self._refuse("prepared launch changed")
        if self.origin_sid:
            claim = db.get_claimed_task_completion_recovery(task_id=task_id, agent=agent)
            if (self.submitted or not claim or claim["origin_session_id"] != self.origin_sid
                    or claim["provider_session_id"] != self.resume or claim["recovery_session_id"] != sid
                    or db.get_latest_task_result(task_id, agent, self.origin_sid) is not None
                    or sessions and not sessions.is_recovery_session(task_id, agent, sid)):
                self._refuse("prepared launch changed")
            if datetime.now(timezone.utc) >= datetime.fromisoformat(claim["expires_at"]):
                self._refuse("deadline expired")
        if self.token is not None:
            control = self.token._control
            if control is None or self.token.cancelled or control._ctx.terminal_reason() is not None:
                self._refuse("prepared launch changed")
        if time.monotonic() >= cutoff:
            self._refuse("deadline expired")

    def check_scope(self, attempt, bound, final):
        """Revalidate after all waits and decide once on the original worker."""
        from runtime.orchestrator.canonical_roster import canonical_roster
        from runtime.orchestrator.team_move import selection_lock
        from runtime.orchestrator.task_pause import current_invocation

        agent, db, move = self.selection.agent, self.orch._db, self.orch._team_moves
        inv, token, ctx = self.invocation, self.token, attempt.control._ctx
        cutoff = min(attempt.deadline, attempt.gate.deadline)
        if self.origin_sid:
            expiry = inv.recovery_deadline if inv else self.deadline
            if expiry is None:
                self._refuse("deadline expired")
            cutoff = min(cutoff, expiry)
        if (self.worker != threading.get_ident() or self.submitted or self.refusal
                or attempt.window is None or inv is not current_invocation()
                or token.attempt is not attempt or attempt.dispatch is not self):
            self._refuse("prepared launch changed")
        with canonical_roster(self.orch._paths.root, deadline=cutoff):
            self._validate_selection(self.orch._resolve_agent_def(agent), self.task)
        sessions = self.orch._sessions
        lease = sessions.binding_lease(self.task.id, agent) if sessions else None
        with selection_lock(lease, cutoff) if lease else nullcontext():
            with selection_lock(move.gate, cutoff), selection_lock(db._lock, cutoff):
                if agent in move.threads.selection_changes:
                    self._refuse("agent selection unavailable")
                self._validate_owner(self.selection.session_id, cutoff, bound=bound)
                with selection_lock(token._lock, cutoff), selection_lock(ctx._lock, cutoff):
                    if (token._control is not attempt.control or token.cancelled or ctx._terminal_reason is not None
                            or ctx._running is not (attempt.running if bound else None)):
                        self._refuse("prepared launch changed")
                    if time.monotonic() >= cutoff:
                        self._refuse("deadline expired")
                    if final:
                        self.submitted = True

    def spawn(self, cmd, options, sid):
        """Last direct/self-launch boundary after environment and argv materialization."""
        if (threading.get_ident() != self.worker or options["cwd"] != str(self.workspace)
                or any(options[name] != subprocess.PIPE for name in ("stdin", "stdout", "stderr"))
                or not options["text"]):
            self._refuse("prepared launch changed")
        with self.submit(cmd, sid, self.workspace):
            self.creation_unknown = True
            process = subprocess.Popen(cmd, **options)
            self.creation_unknown = False
            return process

    @contextmanager
    def submit(self, cmd, sid, workspace):
        """Hold only logical publisher exclusion through Popen, never communicate."""
        from runtime.infrastructure.team_move_store import TeamMoveError
        from runtime.orchestrator.canonical_roster import canonical_roster
        from runtime.orchestrator.orchestrator import AgentUnavailableError
        from runtime.orchestrator.team_move import DeferredTeamMove, selection_lock
        from runtime.orchestrator.task_pause import current_invocation
        inv = self.invocation
        if (inv is not current_invocation() or tuple(cmd) != self.argv
                or sid != self.selection.session_id or workspace != self.workspace):
            self._refuse("prepared launch changed")
        cutoff = time.monotonic() + 5
        if self.origin_sid:
            expiration = inv.recovery_deadline if inv else self.deadline
            if expiration is None:
                self._refuse("deadline expired")
            cutoff = min(cutoff, expiration)
        agent, db, move = self.selection.agent, self.orch._db, self.orch._team_moves
        sessions = self.orch._sessions
        try:
            with move.selection_window(agent, cutoff, dispatch=self):
                with canonical_roster(self.orch._paths.root, deadline=cutoff):
                    self._validate_selection(self.orch._resolve_agent_def(agent), self.task)
                lease = sessions.binding_lease(self.task.id, agent) if sessions else None
                with selection_lock(lease, cutoff) if lease else nullcontext():
                    with selection_lock(move.gate, cutoff), selection_lock(db._lock, cutoff):
                        if agent in move.threads.selection_changes:
                            self._refuse("agent selection unavailable")
                        self._validate_owner(sid, cutoff)
                if tuple(cmd) != self.argv or self.refusal is not None:
                    self._refuse("prepared launch changed")
                if self.token is not None and self.token.cancelled:
                    self._refuse("prepared launch changed")
                if time.monotonic() >= cutoff:
                    self._refuse("deadline expired")
                self.submitted = True
                yield
        except (AgentUnavailableError, TeamMoveError, DeferredTeamMove):
            self._refuse("agent selection unavailable")
