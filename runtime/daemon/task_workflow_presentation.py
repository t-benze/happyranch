"""Read-only native classification for carrier-free task-detail presentation.

This is deliberately independent of workflow projections and their authority/history
reads. It reveals no run metadata and never changes native children or recall.
"""
from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict

from runtime.infrastructure.workflow_task_ownership import selected_owner


class TaskWorkflowPresentation(BaseModel):
    model_config = ConfigDict(extra='forbid')
    task_ids: list[str]
    carrier_task_ids: list[str]
    step_task_ids: list[str]
    parent_task_id: str | None
    is_step: bool
    is_carrier: bool


class TaskDetailPresentationResponse(BaseModel):
    # The established task envelope remains open; only the additive field is typed.
    model_config = ConfigDict(extra='allow')
    task: dict[str, Any]
    workflow_presentation: TaskWorkflowPresentation | None


def task_workflow_presentation(db: Any, task_id: str, org_slug: str) -> TaskWorkflowPresentation:
    """Called inside the task GET's coherent, budgeted native read snapshot.

    Missing/invalid ownership refuses classification instead of exposing a carrier
    as an ordinary task. The existing memory-collection SQL/time budget also applies.
    """
    pending = [task_id]
    seen: set[str] = set()
    carriers: list[str] = []
    steps: list[str] = []
    while pending:
        current = pending.pop()
        if current in seen or len(seen) >= 10000:
            raise ValueError('task_presentation_tree_unavailable')
        seen.add(current)
        kind, _, _ = selected_owner(db._conn, current, org_slug, targeted=True)
        if kind == 'seq_carrier':
            carriers.append(current)
        elif kind == 'seq_visit':
            steps.append(current)
        pending.extend(db.get_children(current))
    task = db.get_task(task_id)
    parent = task.parent_task_id
    is_step, is_carrier = task_id in steps, task_id in carriers
    if is_step:
        if parent is None or selected_owner(db._conn, parent, org_slug, targeted=True)[0] != 'seq_carrier':
            raise ValueError('task_presentation_parent_unavailable')
        carriers.append(parent)
        parent = db.get_task(parent).parent_task_id
    return TaskWorkflowPresentation(task_ids=sorted(seen), carrier_task_ids=sorted(carriers),
        step_task_ids=sorted(steps), parent_task_id=parent,
        is_step=is_step, is_carrier=is_carrier)
