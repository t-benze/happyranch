"""Native fanout decision dispatch, atomic child allocation and parent join."""
from __future__ import annotations

import sqlite3
from typing import TYPE_CHECKING, Any

from runtime.infrastructure.database import Committed, InvalidLineage, LostClaim, RetryClaim, SpawnOutcome
from runtime.infrastructure.db.tasks import _ATTRIBUTES_ABSENT
from runtime.models import TaskStatus
from runtime.orchestrator.fanout import (
    FanoutState,
    build_fanout_join_context,
    collect_child_join_info,
    fanout_child_targets,
    validate_fanout_decision,
)
from runtime.orchestrator.org_config import OrgConfigError
from runtime.org_secrets.content import command_scope
from runtime.task_attributes import AttributeValidationError

if TYPE_CHECKING:
    from runtime.models import NextStep, TaskRecord
    from runtime.orchestrator.orchestrator import Orchestrator


def _handle_fanout_decision(
    orch: Orchestrator, task: TaskRecord, task_id: str, agent: str,
    decision: NextStep, next_count: int, *,
    expected_claim: RetryClaim, reclaim_terminal_worktree: bool,
) -> None:
    """Validate the admitted decision before allocating any children."""
    # Resolve shared hooks through run_step at call time for existing patch targets.
    from runtime.orchestrator import run_step

    def fail_invalid(reason: str) -> None:
        reclaim_kwargs = (
            {} if reclaim_terminal_worktree
            else {"reclaim_terminal_worktree": False}
        )
        run_step._fail(orch, task_id, note=f"invalid fanout: {reason}", **reclaim_kwargs)
        run_step._enqueue_parent_if_waiting(orch, task_id)
        run_step._maybe_post_thread_followup(
            orch, task_id, status=TaskStatus.FAILED, auto_revisit_spawned=False,
        )

    if any(child.then or child.expect_verdict is not None for child in decision.children):
        run_step._feedback_and_reenqueue(orch, expected_claim, run_step.THEN_RETIRED)
        return

    err = validate_fanout_decision(decision)
    if err is not None:
        return fail_invalid(err)

    try:
        run_step._reviewer_agents_for(orch)
    except (OrgConfigError, sqlite3.Error, OSError) as exc:
        return fail_invalid(f"reviewer configuration unavailable: {exc}")
    for i, child in enumerate(decision.children):
        child_err = run_step._validate_one_leg(
            orch, agent=child.agent, where=f"fanout child {i + 1}",
        )
        if child_err is not None:
            return fail_invalid(child_err)

    out_of_scope = run_step._targets_out_of_scope(orch, agent, fanout_child_targets(decision))
    if out_of_scope:
        parts = [f"{name!r} ({reason})" for name, reason in out_of_scope]
        if orch.teams.is_team_manager(agent):
            caller_team = orch.teams.team_for_manager(agent)
            feedback = (
                f"Invalid fan-out: you are on team {caller_team!r}, but "
                f"{'; '.join(parts)}. Pick agents on your own team or "
                "yourself, or escalate."
            )
        else:
            feedback = (
                f"Invalid fan-out: {'; '.join(parts)}. You may only "
                f"fan-out sub-tasks to yourself ({agent!r}), or escalate."
            )
        run_step._feedback_and_reenqueue(orch, expected_claim, feedback)
        return

    for i, child in enumerate(decision.children):
        retry_link_err = run_step._check_retry_link_required(
            orch,
            task_id,
            target_agent=child.agent,
            revisit_of_task_id=child.revisit_of_task_id,
        )
        if retry_link_err is not None:
            run_step._reject_retry_link_decision(
                orch,
                task_id,
                agent,
                next_count,
                f"fanout child {i + 1}: {retry_link_err}",
                expected_claim=expected_claim,
            )
            return

    from runtime.orchestrator.task_selection import TaskSelectionError
    try:
        selections = run_step._validate_handoff_selections(orch, decision)
    except TaskSelectionError as exc:
        run_step._feedback_and_reenqueue(orch, expected_claim, str(exc))
        return
    width = len(decision.children)
    children_payload = []
    for c in decision.children:
        cd = {"agent": c.agent, "prompt": c.prompt}
        cd.update(c.model_dump(include={"model", "reasoning_effort", "attributes"}, exclude_unset=True))
        if c.revisit_of_task_id is not None:
            cd["revisit_of_task_id"] = c.revisit_of_task_id
        if c.attachments:
            cd["attachments"] = [ref.model_dump(exclude_none=True) for ref in c.attachments]
        children_payload.append(cd)
    try:
        outcome = run_step._spawn_fanout_children(
            orch, task, task_id, next_count,
            children=children_payload,
            width=width,
            manager_agent=agent,
            join_summary=decision.join_summary,
            expected_claim=expected_claim,
            selections=selections,
        )
    except AttributeValidationError as exc:
        run_step._feedback_and_reenqueue(orch, expected_claim, f"Invalid task attributes: {exc}")
        return
    except run_step._PreChildDecisionAttachmentError as exc:
        run_step._attachment_feedback_and_reenqueue(
            orch, expected_claim, exc.detail, location=exc.location,
            reclaim_terminal_worktree=reclaim_terminal_worktree,
        )
        return
    if isinstance(outcome, InvalidLineage):
        run_step._reject_retry_link_decision(
            orch, task_id, agent, next_count, outcome.reason, expected_claim=expected_claim,
        )


@command_scope()
def _spawn_fanout_children(
    orch: "Orchestrator",
    parent: "TaskRecord",
    task_id: str,
    next_count: int,
    *,
    expected_claim: RetryClaim,
    children: list[dict],
    width: int,
    manager_agent: str,
    join_summary: str | None = None,
    selections: list[dict],
) -> SpawnOutcome:
    """Allocate child IDs, build TaskRecords, atomically insert all N children
    and park the parent in in_progress(delegated) with active_fanout set.

    Only Committed writes fanout_spawned and enqueues direct children.
    InvalidLineage is returned to the consumer for owned retry feedback;
    LostClaim drops stale input. Transaction exceptions propagate.
    """
    from runtime.models import TaskRecord
    from runtime.orchestrator import run_step

    # Children/attachments belong to the already-admitted decision.
    db = orch._db

    # Validate per-child refs and reject duplicate keys across the whole fanout.
    children_att_params: list[list[dict] | None] = []
    if any(child.get("attachments") for child in children):
        from runtime.infrastructure.task_attachment_store import (
            TaskAttachmentStore,
            validate_task_attachment_refs,
        )
        from runtime.models import TaskAttachmentRef
        store = TaskAttachmentStore(orch._paths.task_attachments_dir)

        # One fanout-wide key ledger for all declared refs.
        per_child_prevalidated: list[list[dict]] = []
        all_keys: set[str] = set()
        try:
            for child_index, child_info in enumerate(children):
                location = f"children[{child_index}].attachments"
                child_refs_raw = child_info.get("attachments") or []
                refs = [TaskAttachmentRef(
                    storage_key=r["storage_key"],
                    display_name=r.get("display_name"),
                ) for r in child_refs_raw]
                # Per-child count limit + intra-child duplicates + existence
                # + claim status, AND global duplicate vs all_keys.
                child_pv = validate_task_attachment_refs(
                    store=store, db=db, refs=refs,
                    external_seen_keys=all_keys,
                )
                for pva in child_pv:
                    all_keys.add(pva["storage_key"])

                per_child_prevalidated.append(child_pv)
        except ValueError as e:
            detail = run_step._classify_attachment_error(e)
            if detail is not None:
                raise run_step._PreChildDecisionAttachmentError(detail, location) from e
            import json as _json
            error_detail = _json.loads(str(e))
            note = (
                f"fanout attachment validation failed: "
                f"{error_detail.get('code', 'unknown')} "
                f"({error_detail.get('storage_key', '')})"
            )
            run_step._fail(orch, task_id, note=note)
            run_step._enqueue_parent_if_waiting(orch, task_id)
            run_step._maybe_post_thread_followup(
                orch, task_id,
                status=TaskStatus.FAILED, auto_revisit_spawned=False,
            )
            return LostClaim()

        # Build per-child params from the per-child prevalidated lists.
        for child_index, child_pv in enumerate(per_child_prevalidated):
            if not child_pv:
                children_att_params.append(None)
            else:
                try:
                    child_params = run_step._prepare_attachment_params(orch, child_pv)
                except ValueError as exc:
                    detail = run_step._classify_attachment_error(exc)
                    if detail is None:
                        raise
                    raise run_step._PreChildDecisionAttachmentError(
                        detail, f"children[{child_index}].attachments",
                    ) from exc
                children_att_params.append(child_params)
    else:
        children_att_params = [None] * len(children)

    children_ids: list[str] = []

    def build_batch() -> dict:
        nonlocal children_ids
        # Allocate sequential child IDs.
        child_records: list[TaskRecord] = []
        children_ids = []
        base_id = db.next_task_id()
        base_num = int(base_id.split("-")[-1])
        for i, child_info in enumerate(children):
            cid = f"TASK-{base_num + i:03d}"
            children_ids.append(cid)
            # Manager targets own decisions inside their branch.
            is_manager = (
                orch.teams is not None
                and bool(orch.teams.is_team_manager(child_info["agent"]))
            )
            child_task_type = "task" if is_manager else "subtask"
            child_records.append(TaskRecord(
                id=cid,
                team=parent.team,
                brief=child_info["prompt"] or "",
                assigned_agent=child_info["agent"],
                parent_task_id=task_id,
                status=TaskStatus.PENDING,
                session_timeout_seconds=parent.session_timeout_seconds,
                task_type=child_task_type,
                revisit_of_task_id=child_info.get("revisit_of_task_id"),
                **selections[i],
            ))

        # Build FanoutState BEFORE the atomic insert so it's ready to persist.
        fanout_state = FanoutState(
            children_ids=children_ids,
            children_details=children,
            width=width,
            manager_agent=manager_agent,
            join_summary=join_summary,
            status="spawned",
        )
        parent_note = (
            f"Fan-out to {width} children: "
            + ", ".join(
                f"{c['agent']}={cid}"
                for c, cid in zip(children, children_ids)
            )
        )

        return {"children": child_records, "parent_note": parent_note,
                "active_fanout_json": fanout_state.serialize()}

    attribute_targets = []
    for i, child in enumerate(children):
        attribute_targets.append((f"children[{i}].attributes", child.get("attributes", _ATTRIBUTES_ABSENT)))

    # Child inserts, parent park, fanout state and attachments commit together.
    outcome = db.try_delegate_many(
        task_id, build_batch,
        children_attachments=children_att_params,
        uploaded_by=manager_agent,
        attribute_targets=attribute_targets,
        expected_claim=expected_claim,
    )
    if not isinstance(outcome, Committed):
        run_step.logger.debug(
            "run_step %s: cancelled between re-check and fanout spawn, dropping",
            task_id,
        )
        return outcome

    orch._audit.log_fanout_spawned(
        task_id=task_id,
        agent=manager_agent,
        width=width,
        children_ids=children_ids,
    )

    for cid in children_ids:
        run_step._enqueue_task_generation_aware(orch, cid)

    return outcome


def fanout_join_ready(orch: Any, task: Any) -> bool:
    from runtime.orchestrator.task_terminal_readers import _child_landed_terminal_report
    for task_id in FanoutState.child_ids(task.active_fanout):
        child = orch._db.get_task(task_id)
        if child is None or (child.status not in {'completed', 'failed', 'cancelled', 'superseded'}
                and _child_landed_terminal_report(orch, child) is None):
            return False
    return True


@command_scope()
def _prepare_fanout_join_payload(
    orch: "Orchestrator", task_id: str, active_fanout_json: str,
    *, for_injection: bool = False,
) -> dict | None:
    """Collect one join payload for final admission or an already claimed wake."""
    try:
        fanout = FanoutState.deserialize(active_fanout_json)
    except Exception:
        if not for_injection:
            raise
        from runtime.orchestrator import run_step
        run_step.logger.debug("run_step %s: active_fanout unparseable, skipping join", task_id)
        return None
    if not for_injection and fanout.status != "spawned":
        raise ValueError("fanout is not ready for final admission")

    db = orch._db
    # Collect child results for all children in the fan-out.
    children = []
    child_reports: dict[str, dict | None] = {}
    for cid in fanout.children_ids:
        child = db.get_task(cid)
        if child is not None:
            children.append(child)
        # Fetch the latest completion report for verdict/confidence.
        report = db.get_latest_completion_report(cid)
        if report is not None:
            child_reports[cid] = {
                "verdict": report.verdict,
                "confidence_score": report.confidence,
            }
        else:
            child_reports[cid] = None

    join_infos = collect_child_join_info(children, child_reports=child_reports)
    join_context = build_fanout_join_context(
        parent_task_id=task_id,
        fanout=fanout,
        child_results=join_infos,
    )

    return {"width": fanout.width, "children_ids": fanout.children_ids,
            "context_markdown": join_context}


@command_scope()
def _inject_fanout_join_context(
    orch: "Orchestrator", task_id: str, active_fanout_json: str,
) -> None:
    """Write the join audit row for the prompt. The caller clears active_fanout."""
    from runtime.orchestrator import run_step

    payload = run_step._prepare_fanout_join_payload(
        orch, task_id, active_fanout_json, for_injection=True,
    )
    if payload is not None:
        orch._audit.log_fanout_join(task_id=task_id, **payload)
