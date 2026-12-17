"""Discussion projections only. None of these reads confers dispatch authority."""
from __future__ import annotations

import json
from urllib.parse import quote

from runtime.infrastructure.database import Database
from runtime.infrastructure.db.task_discussions import resolve_task_discussions
from runtime.infrastructure.db.tasks import TaskThreadOriginUnavailable, _THREAD_ORIGIN_NODES
from runtime.models import ThreadMessage


def task_href(slug: str, task_id: str) -> str:
    return f"/orgs/{quote(slug, safe='')}/tasks/{quote(task_id, safe='')}"


def task_associations(db: Database, ids: list[str]) -> dict[str, dict]:
    """Batch inside the caller's bounded task selection snapshot."""
    origins = db.get_task_thread_origins(ids)
    discussions = resolve_task_discussions(db, ids)
    targets = {d.thread_id for d in discussions.values() if d.thread_id}
    roots = {d.root_id for d in discussions.values() if d.kind == "manual"}
    archived = {r[0] for r in db.execute(
        "SELECT id FROM threads WHERE id IN (SELECT value FROM json_each(?)) AND status='archived'",
        (json.dumps(list(targets)),),
    )}
    links = {r[0]: r for r in db.execute(
        "SELECT root_task_id, state, reason FROM task_thread_links "
        "WHERE root_task_id IN (SELECT value FROM json_each(?))", (json.dumps(list(roots)),),
    )}
    for key, d in discussions.items():
        view = {"kind": d.kind, "root_id": d.root_id}
        if d.kind == "unavailable":
            view["reason"] = "discussion_unavailable"
        if d.thread_id:
            view.update(thread_id=d.thread_id, archived=d.thread_id in archived)
        if d.kind == "manual":
            link = links[d.root_id]
            view.update(delivery=link["state"], reason=link["reason"])
        origins[key]["discussion"] = view
    return origins


def thread_tasks(db: Database, thread_id: str) -> list[dict]:
    """Native discovery finishes before adding safe manual root metadata."""
    rows = {r["id"]: r for r in db.list_tasks_by_thread(thread_id)}
    manual = db.execute(
        """SELECT t.id, t.status, t.assigned_agent, t.created_at, t.parent_task_id
           FROM task_thread_links l JOIN tasks t ON t.id=l.root_task_id
           WHERE l.thread_id=? LIMIT ?""", (thread_id, _THREAD_ORIGIN_NODES + 1),
    ).fetchall()
    if len(manual) > _THREAD_ORIGIN_NODES:
        raise TaskThreadOriginUnavailable("discussion_unavailable")
    resolved = resolve_task_discussions(db, [r["id"] for r in manual])
    for row in manual:
        d = resolved[row["id"]]
        if d.kind == "unavailable":
            raise TaskThreadOriginUnavailable("discussion_unavailable")
        if d.kind == "manual" and d.thread_id == thread_id and d.root_id == row["id"]:
            rows.setdefault(row["id"], dict(row, manual=True))
    if len(rows) > _THREAD_ORIGIN_NODES:
        raise TaskThreadOriginUnavailable("discussion_unavailable")
    return sorted(rows.values(), key=lambda row: (row["created_at"], row["id"]), reverse=True)


def message_cards(db: Database, thread_id: str, messages: list[ThreadMessage]) -> dict[int, dict]:
    ids = [m.id for m in messages if m.speaker == "founder" and m.kind.value == "message"]
    if not ids:
        return {}
    return {row[0]: json.loads(row[1]) for row in db.execute(
        """SELECT question_message_id, card_json FROM task_thread_links
           WHERE thread_id=? AND question_message_id IN (SELECT value FROM json_each(?))""",
        (thread_id, json.dumps(ids)),
    )}
