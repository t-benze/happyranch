"""Persisted workflow ownership before ordinary recovery effects."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from typing import Literal, Any

from runtime.infrastructure.workflow_schema import _schema_snapshot
from runtime.infrastructure.workflow_task_ownership import selected_owner
from runtime.workflows.coding_authority_history import _Budget
from runtime.workflows.sequential_dispatch import SequentialDispatcher


SEQUENTIAL_HELD_KINDS = frozenset({"seq_source_waiting", "seq_carrier", "seq_visit"})


@dataclass(frozen=True)
class WorkflowTaskOwnership:
    kind: Literal["legacy", "draft", "f5", "coding_source_waiting", "coding_carrier", "coding_attempt", "seq_source_waiting", "seq_carrier", "seq_visit", "reconciliation_required"]
    intent_id: str | None = None
    state: str | None = None


def classify_task(db: Any, task_id: str, *, org_slug: str | None,
                  budget: _Budget | None = None) -> WorkflowTaskOwnership:
    """Read the persisted mark and selected scalar bindings; never history.

    The optional existing allowance is not replenished or used to scan history.
    Full workflow validation remains with admission/mutation/recovery owners.
    Missing storage/record, dual bindings and read errors cannot become legacy.
    """
    if budget is not None and type(budget) is not _Budget:
        return WorkflowTaskOwnership("reconciliation_required")
    try:
        with db._lock, _schema_snapshot(db._conn):
            kind, reference, state = selected_owner(db._conn, task_id, org_slug)
            if kind in SEQUENTIAL_HELD_KINDS:
                service = getattr(db, "_workflow_sequential_dispatch", None)
                if (not isinstance(service, SequentialDispatcher)
                        or getattr(getattr(service, "org", None), "slug", None) != org_slug):
                    return WorkflowTaskOwnership("reconciliation_required", reference, state)
            return WorkflowTaskOwnership(kind, reference, state)
    except (ValueError, TypeError, sqlite3.DatabaseError):
        return WorkflowTaskOwnership("reconciliation_required")


def route_owned_task(orch: Any, task_id: str) -> bool:
    """Refuse all legacy effects for owned work, including completion decisions."""
    ownership = classify_task(orch._db, task_id, org_slug=getattr(orch, "_slug", None))
    if ownership.kind == "legacy":
        return False
    if ownership.kind == "seq_visit":
        sequential = getattr(orch, "_workflow_sequential_dispatch", None)
        if sequential is not None:
            sequential.dispatch(task_id)
        return True
    if ownership.kind in SEQUENTIAL_HELD_KINDS:
        return True  # Source/carrier have no execution ports attached.
    return True


def recover_owned_task(db: Any, queue: Any, slug: str, task_id: str, *, orchestrator: Any=None) -> bool:
    ownership = classify_task(db, task_id, org_slug=slug)
    if ownership.kind == "legacy":
        return False
    from runtime.daemon.coding_startup_validation import reason
    if reason(db) and (ownership.kind in SEQUENTIAL_HELD_KINDS or ownership.kind.startswith('coding_')):
        return True  # Retain the original owner; never fall through to ordinary recovery.
    if ownership.kind == 'seq_visit':
        service = getattr(db, '_workflow_sequential_dispatch', None)
        if service is not None:
            from runtime.workflows.sequential_jobs import notify
            notify(service, task_id, queue)
        return True
    if ownership.kind in SEQUENTIAL_HELD_KINDS:
        # Native retry/reconstruction remains unavailable. The separate U2
        # startup/periodic business sweep consumes only original closed proofs,
        # including terminal tasks that this ordinary enumeration never visits.
        return True
    return True


def rediscover_returned(sequential: Any, *, queue: Any = None) -> None:
    """Replay committed sequential caller notifications outside startup scans."""
    if not isinstance(sequential, SequentialDispatcher):
        raise ValueError('sequential_return_owner_required')
    from runtime.daemon.coding_startup_validation import reason
    if reason(sequential.org.db):
        return
    from runtime.workflows.sequential_return import notify_returned, returned_run_ids
    import logging
    for run_id in returned_run_ids(sequential):
        try:
            notify_returned(sequential, run_id, queue=queue)
        except Exception as exc:
            # The leaf still refuses and validates its own entire return. A
            # failing thread tail must not prevent another committed return.
            logging.getLogger('happyranch.workflows.sequential_settlement').warning(
                'return_publication_failed org=%s run=%s reason=%s',
                sequential.org.slug, run_id, type(exc).__name__)
