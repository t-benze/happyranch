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
        if not allowed:
            candidate.join_owner = None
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
