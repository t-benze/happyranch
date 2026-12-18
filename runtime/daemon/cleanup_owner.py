"""Read-only owner snapshot for a live cleanup task. No admission reservation."""
from __future__ import annotations

from typing import TYPE_CHECKING

from runtime.infrastructure.session_deadline import SessionDeadlineUnavailable, read_session_deadline
from runtime.models import DreamStatus, JobStatus, ScheduleStatus, ThreadInvocationStatus, WorkHourStatus

if TYPE_CHECKING:
    from runtime.daemon.org_state import OrgState


def _identifier(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("missing owner evidence")
    return value


def _blockers(org: OrgState, task_id: str, agent: str, session_id: str) -> tuple[list[dict], list[str]]:
    """Caller holds the binding lease and coherent DB read (including the org RLock)."""
    db, tracker = org.db, org.sessions
    sessions: set[tuple[str, str]] = set()
    jobs: set[str] = set()
    caller = (task_id, agent, session_id)
    active = tracker.iter_active()
    if len(active) != tracker.count_active() or active.count(caller) != 1:
        raise ValueError("incomplete session census")
    for tid, name, sid in active:
        if _identifier(name) == agent and (_identifier(tid), _identifier(sid)) != (task_id, session_id):
            sessions.add(("task", tid))

    # Preparation ownership brackets executor launch through actual return,
    # including workflow visits, recovery and callbacks consumed before exit.
    move = org.orchestrator._team_moves
    if (move is not db._team_move_coordinator or move.store.org_slug != org.slug
            or move.store.db is not db or move.threads.db is not db or move.producers.db is not db):
        raise ValueError("incomplete preparation ownership")
    for row in move.blockers():
        if _identifier(row["agent_id"]) != agent:
            continue
        identity = (_identifier(row["task_id"]), _identifier(row["session_id"]))
        if row["owner_live"] is not True or row["cleanup_failed"] is not False:
            raise ValueError("unsettled task preparation")
        if identity != (task_id, session_id):
            sessions.add(("task", identity[0]))
    for key, thread in move.threads.live.items():
        if _identifier(thread.inv.agent_name) != agent:
            continue
        if (key != thread.inv.id or move.threads.controls[key] is not thread.abort_control
                or thread.state.agent_id != agent or thread.state.org_slug != org.slug
                or thread.owner_live is not True):
            raise ValueError("inconsistent thread owner")
        sessions.add(("thread", _identifier(thread.inv.thread_id)))
    # Deferred invocations can retain a stop control after their owner exits.
    for key in move.threads.controls.keys() - move.threads.live.keys():
        control = move.threads.controls[key]
        if _identifier(control.key[1]) == agent:
            with control.lock:
                if control.worker_running or control.children or control.failure:
                    raise ValueError("unsettled thread control")
    for key, producer in move.producers.live.items():
        state = producer.state
        if key != (state.kind, state.source_id) or state.org_slug != org.slug:
            raise ValueError("inconsistent producer owner")
        if _identifier(state.agent_id) != agent:
            continue
        if producer.owner_live is not True:
            raise ValueError("unsettled producer")
        source = _identifier(state.source_id)
        if state.kind == "job":
            if _identifier(state.task_id) != task_id:
                jobs.add(source)
        elif state.kind in {"dream", "wake", "schedule"}:
            sessions.add((state.kind, source))
        else:
            raise ValueError("unrecognized producer")

    # Do not page presentation lists or filter out unrecognized states.
    for row in db.execute(
        "SELECT thread_id, status, started_at FROM thread_invocations WHERE agent_name = ? "
        "AND (status IS NULL OR status NOT IN ('consumed','declined','timeout','failed'))", (agent,),
    ).fetchall():
        if ThreadInvocationStatus(row["status"]) == ThreadInvocationStatus.PENDING and row["started_at"] is not None:
            sessions.add(("thread", _identifier(row["thread_id"])))
    for kind, table, running in (
        ("dream", "dreams", DreamStatus.RUNNING),
        ("wake", "work_hours", WorkHourStatus.RUNNING),
        ("schedule", "schedules", ScheduleStatus.FIRING),
    ):
        for row in db.execute(f"SELECT id, status FROM {table} WHERE agent_name = ?", (agent,)).fetchall():
            if type(running)(row["status"]) == running:
                sessions.add((kind, _identifier(row["id"])))
    for row in db.execute(
        "SELECT id, task_id, status FROM jobs WHERE agent_name = ? "
        "AND (status IS NULL OR status NOT IN (?, ?, ?))",
        (agent, JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.REJECTED),
    ).fetchall():
        JobStatus(row["status"])  # Unknown states must refuse even on a caller-owned job.
        if _identifier(row["task_id"]) != task_id:
            jobs.add(_identifier(row["id"]))
    return [{"kind": kind, "id": source} for kind, source in sorted(sessions)], sorted(jobs)


def owner_idle(org: OrgState, task_id: str, agent: str, session_id: str) -> dict:
    binding = dict(task_id=task_id, agent=agent, session_id=session_id)
    try:
        db, tracker = org.db, org.sessions
        read_session_deadline(db, tracker, org_slug=org.slug, **binding)
        # The deadline reader releases its lease. Recheck the exact live binding
        # under a new lease covering the entire census.
        with tracker.binding_lease(task_id, agent), db._memory_collection_read_budget(), db.coherent_read_view():
            task = db.execute(
                "SELECT 1 FROM tasks WHERE id=? AND assigned_agent=? AND current_session_id=? AND status='in_progress'",
                (task_id, agent, session_id),
            ).fetchone()
            if (task is None or tracker.get_context_by_session(session_id) != (org.slug, task_id, agent)
                    or tracker.is_recovery_session(task_id, agent, session_id)):
                raise SessionDeadlineUnavailable("session_task_or_agent_mismatch")
            sessions, jobs = _blockers(org, task_id, agent, session_id)
        reasons = []
        if sessions:
            reasons.append("owner_live_session")
        if jobs:
            reasons.append("owner_nonterminal_job")
        return dict(**binding, idle=not reasons, sessions=sessions, jobs=jobs, reasons=reasons)
    except SessionDeadlineUnavailable:
        raise
    except Exception:
        # Never publish partial results, exception text, or other sessions' proofs.
        return dict(**binding, idle=False, sessions=[], jobs=[], reasons=["owner_idle_unknown"])
