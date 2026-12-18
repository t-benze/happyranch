"""Snapshot-only discussion lookup and one-shot manual result delivery."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from runtime.infrastructure.db.tasks import (
    _THREAD_ORIGIN_BATCH, _THREAD_ORIGIN_COLUMNS, _TaskThreadOrigins,
    TaskThreadOriginUnavailable,
)
from runtime.models import ThreadMessageKind

if TYPE_CHECKING:
    from runtime.infrastructure.database import Database


@dataclass(frozen=True)
class Discussion:
    kind: Literal["none", "native", "manual", "unavailable"]
    root_id: str | None = None
    thread_id: str | None = None


_UNAVAILABLE = Discussion("unavailable")
_MAX_RECORDS = 200


def _batch(view: _TaskThreadOrigins, ids: set[str], sql: str) -> list[dict]:
    keys = list(ids)
    rows = []
    for start in range(0, len(keys), _THREAD_ORIGIN_BATCH):
        batch = keys[start:start + _THREAD_ORIGIN_BATCH]
        marks = ",".join("?" for _ in batch)
        rows.extend(view.read(f"{sql} IN ({marks})", tuple(batch)))
    return rows


def _structural_root(view: _TaskThreadOrigins, start: str) -> str | None:
    """A missing row or an unfinished walk is never proof of a NULL edge."""
    current = start
    for _ in range(_MAX_RECORDS):
        row = view.rows.get(current)
        if row is None:
            return None
        if row["parent_task_id"] is None:
            return current
        current = row["parent_task_id"]
    return None


def _resolve(view: _TaskThreadOrigins, ids: set[str]) -> dict[str, Discussion]:
    # Fetch parents including hidden carriers. A child revisit is not a parent.
    parents = ids
    for _ in range(_MAX_RECORDS):
        if not parents:
            break
        view.track(list(parents))
        rows = _batch(view, parents, f"SELECT {_THREAD_ORIGIN_COLUMNS} FROM tasks WHERE id")
        view.remember(rows)
        parents = {r["parent_task_id"] for r in rows if r["parent_task_id"] is not None} - view.rows.keys()

    roots = {key: _structural_root(view, key) for key in ids}
    unique = {root for root in roots.values() if root is not None}
    view.ancestors(list(unique))
    manual = {r["root_task_id"]: r for r in _batch(
        view, unique, "SELECT root_task_id, selected_task_id, thread_id FROM task_thread_links WHERE root_task_id",
    )}
    resolved = {}
    for root in unique:
        native = view.origin(root)["originating_thread_id"]
        if native:
            resolved[root] = Discussion("native", root, native)
            continue
        # The native reader also returns null for broken evidence. Only a
        # complete root-only chain with no literal dispatch proves absence.
        current = root
        for _ in range(_MAX_RECORDS):
            row = view.rows.get(current)
            if row is None or row["parent_task_id"] is not None or row["dispatched_from_thread_id"] is not None:
                break
            if row["revisit_of_task_id"] is None:
                if root in manual:
                    resolved[root] = Discussion("manual", root, manual[root]["thread_id"])
                else:
                    resolved[root] = Discussion("none", root)
                break
            current = row["revisit_of_task_id"]

    # Validate destinations and sibling evidence too, not just the selected
    # path. Query each indexed parent frontier once across the whole batch.
    targets = {d.thread_id for d in resolved.values() if d.thread_id is not None}
    valid = {r["id"] for r in _batch(
        view, targets, "SELECT id FROM threads WHERE status IN ('open','archived') AND id",
    ) if r["id"]}
    # The recorded question must still point inside its own tree.
    selected = {root: manual[root]["selected_task_id"] for root, d in resolved.items()
                if d.kind == "manual" and manual[root]["selected_task_id"] != root}
    frontier = {root: root for root in resolved}
    for depth in range(1, _MAX_RECORDS + 1):
        if not frontier:
            break
        children = _batch(view, set(frontier),
                          "SELECT id, parent_task_id, dispatched_from_thread_id FROM tasks WHERE parent_task_id")
        view.track([r["id"] for r in children])
        next_level = {}
        for child in children:
            root = frontier[child["parent_task_id"]]
            if selected.get(root) == child["id"]:
                del selected[root]
            dispatch = child["dispatched_from_thread_id"]
            if depth == _MAX_RECORDS or (dispatch is not None and dispatch != resolved[root].thread_id):
                resolved[root] = _UNAVAILABLE
            next_level[child["id"]] = root
        frontier = next_level
    for root, result in resolved.items():
        if root in selected or (result.thread_id is not None and result.thread_id not in valid):
            resolved[root] = _UNAVAILABLE
    return {key: resolved.get(root, _UNAVAILABLE) for key, root in roots.items()}


def resolve_task_discussions(db: Database, task_ids: list[str]) -> dict[str, Discussion]:
    """Join the caller's snapshot or writer. Never feed this into native routing."""
    with db.coherent_read_view() as conn:
        try:
            return _resolve(_TaskThreadOrigins(conn), set(task_ids))
        except TaskThreadOriginUnavailable:
            return dict.fromkeys(task_ids, _UNAVAILABLE)


def _payload(root_id: str, status: str) -> dict[str, str]:
    # root_id is the task link. Native followup detection keys on task_id.
    return {"kind_tag": "task_discussion_result", "root_id": root_id, "status": status}


def _receipt(db: Database, root_id: str) -> tuple[str, int] | None:
    """Reconcile a possible lost commit acknowledgement by immutable message ID."""
    row = db.execute(
        """SELECT l.thread_id, l.delayed_seq, l.terminal_status, m.system_payload_json
           FROM task_thread_links l LEFT JOIN thread_messages m
             ON m.id=l.delayed_message_id AND m.thread_id=l.thread_id
             AND m.seq=l.delayed_seq AND m.kind='system'
           WHERE l.root_task_id=? AND l.state='posted'""", (root_id,),
    ).fetchone()
    if row is None:
        return None
    if json.loads(row["system_payload_json"] or "null") != _payload(root_id, row["terminal_status"]):
        raise ValueError("task_discussion_receipt_mismatch")
    return row["thread_id"], row["delayed_seq"]


def _deliver_uncommitted(db: Database, root_id: str) -> tuple[str, int] | None:
    row = db.execute(
        """SELECT l.thread_id, l.audience_json, t.status, h.status AS thread_status
           FROM task_thread_links l JOIN tasks t ON t.id=l.root_task_id
           JOIN threads h ON h.id=l.thread_id
           WHERE l.root_task_id=? AND l.state='pending' AND t.parent_task_id IS NULL
             AND t.status IN ('completed','failed','cancelled','superseded')""", (root_id,),
    ).fetchone()
    if row is None:
        return None
    thread_id = row["thread_id"]
    reason = None
    seq = None
    if row["thread_status"] == "archived":
        reason = "thread_archived"
    elif not db._task_thread_audience_matches_uncommitted(thread_id, row["audience_json"]):
        reason = "audience_changed"
    else:
        discussion = resolve_task_discussions(db, [root_id])[root_id]
        if discussion.kind == "native":
            reason = "native_thread"
        elif discussion != Discussion("manual", root_id, thread_id):
            raise ValueError("task_discussion_unavailable")
        else:
            seq = db._append_thread_message_uncommitted(
                thread_id=thread_id, speaker="daemon", kind=ThreadMessageKind.SYSTEM,
                system_payload=_payload(root_id, row["status"]),
            )
    if not db._settle_task_thread_link_uncommitted(
        root_id, reason=reason, delayed_seq=seq,
        terminal_status=row["status"] if seq is not None else None,
    ):
        raise RuntimeError("task_discussion_claim_lost")
    if reason is not None:
        db.insert_audit_log_uncommitted(root_id, "daemon", "task_discussion_withheld",
                                        {"thread_id": thread_id, "reason": reason})
        return None
    message_id = db.execute(
        "SELECT delayed_message_id FROM task_thread_links WHERE root_task_id=?", (root_id,),
    ).fetchone()[0]
    db.insert_audit_log_uncommitted(root_id, "daemon", "task_discussion_posted",
                                    {"thread_id": thread_id, "message_id": message_id})
    return thread_id, seq


def settle_task_discussion(db: Database, root_id: str) -> tuple[str, int] | None:
    """Return only committed thread invalidations. Never retry an uncertain write here."""
    if not re.fullmatch(r"TASK-[0-9]+", root_id):
        return None
    with db._lock:
        if db.in_transaction:
            raise RuntimeError("task_discussion_requires_own_writer")
        state = db.execute(
            "SELECT state FROM task_thread_links WHERE root_task_id=?", (root_id,),
        ).fetchone()
        if state is None or state[0] != "pending":
            if state and state[0] == "posted":
                _receipt(db, root_id)
            return None
        db.execute("BEGIN IMMEDIATE")
        event = None
        try:
            event = _deliver_uncommitted(db, root_id)
            db.commit()
            return event
        except BaseException as exc:
            if db.in_transaction:
                db.rollback()
            elif isinstance(exc, Exception) and event is not None and _receipt(db, root_id) == event:
                return event
            raise
