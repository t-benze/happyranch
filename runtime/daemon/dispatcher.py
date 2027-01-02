"""Worker-side dispatcher: pop (slug, task_id), route to the right Orchestrator."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from runtime.daemon.org_state import OrgState
from runtime.daemon.state import DaemonState

logger = logging.getLogger("happyranch.daemon.dispatcher")


class Dispatcher:
    """Resolves ``(slug, task_id)`` to ``OrgState.orchestrator.run_step``.

    Built once per daemon lifetime. DaemonState captures map membership under
    its short native fence; queue submission retains the actual OrgState and
    its existing native-user admission through final worker retirement.
    """

    def __init__(self, state: DaemonState) -> None:
        self._state = state

    def task_attachment(self, slug: str) -> OrgState | None:
        """Capture the immutable OrgState before native queue submission."""
        try:
            return self._state.get_org(slug)
        except KeyError:
            return None

    def task_dispatch_scope(
        self, slug: str, task_id: str, metadata: dict | None = None, *, attachment: OrgState,
    ) -> tuple[str, str] | None:
        """Read an ordinary launch candidate, never claim or authorize it.

        Sequential dispatch supplies a different logical key. Passive owners,
        callback consumption and stale deliveries still need their normal path.
        """
        from runtime.infrastructure.task_pause_controls import PauseControlError
        from runtime.models import TaskStatus
        from runtime.orchestrator.run_step import _default_agent_for_root
        from runtime.orchestrator.task_pause import DeferredRootPause, deferred_invocation, eligible
        from runtime.orchestrator.task_terminal_readers import _is_carrier
        from runtime.workflows.recovery import classify_task

        org = attachment
        if org.slug != slug or self.task_attachment(slug) is not org:
            return None
        if not org.orchestrator._org_secrets.ready():
            return None
        with org.db.coherent_read_view():
            task = org.db.get_task(task_id)
            if (task is None or task.id != task_id or task.cancelled_at is not None
                    or classify_task(org.db, task_id, org_slug=slug).kind != "legacy"):
                return None
            # Plain pending tasks need no workflow inbox or join scan. Leave
            # passive chain work and non-launch continuations to run_step.
            retry_candidate = task.status == TaskStatus.IN_PROGRESS and task.block_kind is None
            if task.status == TaskStatus.PENDING or retry_candidate:
                if task.active_chain is not None or (
                    _is_carrier(org.orchestrator, task) and org.db.get_children(task.id)
                ):
                    return None
                if retry_candidate:
                    # A retained retry already owns its step. Match the queued
                    # generation without adopting it or consuming a callback.
                    if getattr(org.db, "_task_pause_store", None) is None:
                        return None
                    try:
                        owner = deferred_invocation(org.orchestrator, task, metadata, adopt=False)
                    except (DeferredRootPause, PauseControlError):
                        return None
                    if (owner is None or not owner.admitted or owner.consumer_only
                            or owner.owner not in {"ordinary", "v2"}):
                        return None
                    return owner.agent, task.id
            elif not eligible(org.orchestrator, task):
                return None
        agent = task.assigned_agent or _default_agent_for_root(org.orchestrator, task)
        return (agent, task.id) if agent and agent.strip() else None

    def run_step(self, slug: str, task_id: str, metadata: dict | None = None, *, attachment: OrgState | None = None) -> None:
        try:
            org = attachment if attachment is not None else self._state.get_org(slug)
        except KeyError:
            logger.warning(
                "dropping run_step for unknown org %r (task %s) — "
                "org may have been unloaded",
                slug,
                task_id,
            )
            return
        from runtime.orchestrator.team_move import DeferredTeamMove
        from runtime.infrastructure.team_move_store import TeamMoveError
        try:
            org.orchestrator.run_step(task_id, metadata=metadata)
        except (DeferredTeamMove, TeamMoveError):
            org.orchestrator._team_moves.defer_task(task_id, metadata)

    def task_admission_allowed(self, slug: str, task_id: str, metadata: dict | None = None, *, attachment: OrgState | None = None) -> bool:
        try:
            org = attachment if attachment is not None else self._state.get_org(slug)
        except KeyError:
            return False
        if not org.orchestrator._org_secrets.ready():
            org.orchestrator._team_moves.defer_task(task_id, metadata)
            logger.info('task %s/%s held: org_secrets_locked', slug, task_id)
            return False
        from runtime.workflows.recovery import classify_task
        ownership = classify_task(org.db, task_id, org_slug=slug)
        if ownership.kind == 'seq_visit':
            return org.workflow_sequential_dispatch.queue_admission_allowed(task_id)
        if ownership.kind not in ('legacy', 'seq_source_wait_set'):
            return False
        return True

    def select_join(self, task_id: str, overlap: tuple, *, attachment: OrgState):
        """Select an overlapping untagged join without entering preparation."""
        from runtime.orchestrator.task_pause import TaskInvocation, eligible
        from runtime.workflows.recovery import classify_task

        org = attachment
        if classify_task(org.db, task_id, org_slug=org.slug).kind != 'seq_source_wait_set':
            return None
        task = org.db.get_task(task_id)
        if (not task or task.status != 'in_progress' or task.block_kind != 'delegated'
                or task.active_chain is not None or not task.assigned_agent):
            return None
        orch = org.orchestrator
        candidate = TaskInvocation(orch, task, task.assigned_agent, orch._build_session_id())
        candidate.join_overlap = overlap
        try:
            allowed = eligible(orch, task, invocation=candidate)
        finally:
            candidate.join_overlap = ()
        if not candidate.selecting_original:
            return None
        # A failed original proof must not fall through and try again as
        # a different take if the conflicting owner disappears meanwhile.
        if not allowed and not (candidate.join_pending and candidate.join_owner):
            candidate.join_owner = None
            candidate.join_pending = ()
        return candidate

    def worker_started(self, slug: str, task_id: str, *, attachment: OrgState | None = None) -> object:
        try:
            org = attachment if attachment is not None else self._state.get_org(slug)
        except KeyError:
            return None
        from runtime.workflows.recovery import classify_task
        ownership = classify_task(org.db, task_id, org_slug=slug)
        if ownership.kind == 'seq_visit':
            sequential = org.workflow_sequential_dispatch
            return sequential, sequential.queue_started(task_id)
        return None

    def worker_finished(self, slug: str, task_id: str, owner: object) -> None:
        coding, identity = owner
        coding.queue_finished(task_id, identity)

    def heartbeat(self, slug: str, task_id: str, queue_owner: object = None, *, attachment: OrgState | None = None) -> None:
        """Stamp ``tasks.last_heartbeat`` on the per-org DB.

        Called against the queue's captured org while ``run_step`` is in
        flight. Unbound legacy callers still no-op for an unloaded slug.
        """
        try:
            org = attachment if attachment is not None else self._state.get_org(slug)
        except KeyError:
            return
        from runtime.workflows.recovery import classify_task
        owner = classify_task(org.db, task_id, org_slug=slug)
        if owner.kind not in ('legacy', 'seq_source_wait_set'):
            return
        now = datetime.now(timezone.utc).isoformat()
        org.db.update_task(task_id, last_heartbeat=now)
