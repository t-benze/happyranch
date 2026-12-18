"""Read-only owner snapshot for a live cleanup task. No admission reservation."""
from __future__ import annotations

from typing import TYPE_CHECKING

from runtime.infrastructure.session_deadline import SessionDeadlineUnavailable, read_session_deadline
from runtime.infrastructure.task_pause_controls import decode_journal
from runtime.models import (
    BlockKind, DreamStatus, JobStatus, ScheduleStatus, TaskStatus, ThreadInvocationStatus, WorkHourStatus,
)

if TYPE_CHECKING:
    from runtime.daemon.org_state import OrgState


def _identifier(value: object) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("missing owner evidence")
    return value


def _persisted_task_sessions(org: OrgState, task_id: str, agent: str, session_id: str) -> set[tuple[str, str]]:
    """Reconcile durable owners in the caller's snapshot, even after registry loss."""
    db = org.db
    sessions: set[tuple[str, str]] = set()
    for row in db.execute(
        "SELECT id, status, block_kind, executor_pid FROM tasks WHERE assigned_agent=? AND id IS NOT ? "
        "AND (status IS NULL OR status NOT IN ('completed','failed','cancelled','superseded'))",
        (agent, task_id),
    ).fetchall():
        tid = _identifier(row["id"])
        status, block = TaskStatus(row["status"]), row["block_kind"]
        if status == TaskStatus.IN_PROGRESS and block is None:
            # Startup can retain a live executor without re-registering it.
            # A missing PID (including before publication) cannot prove closure.
            sessions.add(("task", tid))
            continue
        if row["executor_pid"] is not None:
            raise ValueError("unexpected executor on inactive task")
        if status == TaskStatus.IN_PROGRESS:
            if block not in (BlockKind.DELEGATED, BlockKind.BLOCKED_ON_JOB):
                raise ValueError("unknown task block")
        elif status not in (TaskStatus.PENDING, TaskStatus.ESCALATED) or block is not None:
            raise ValueError("inconsistent parked task")

    # A running visit normally has an executing native task. Engine 2 keeps
    # the visit running across a closed native job wait (sequential_jobs.outer_wait).
    for row in db.execute(
        "SELECT v.principal, v.state, v.session_id, v.engine_version, t.assigned_agent, "
        "t.status, t.block_kind, t.current_session_id FROM workflow_seq_visits v "
        "LEFT JOIN tasks t ON t.id=v.task_id WHERE (v.principal=? OR t.assigned_agent=?) "
        "AND (v.state IS NULL OR v.state NOT IN ('completed','failed','cancelled','held'))",
        (agent, agent),
    ).fetchall():
        if row["principal"] != row["assigned_agent"] or row["session_id"] != row["current_session_id"]:
            raise ValueError("inconsistent visit binding")
        if row["state"] == "queued" and row["session_id"] is None and row["status"] == TaskStatus.PENDING:
            continue
        if row["state"] != "running" or not row["session_id"] or row["status"] != TaskStatus.IN_PROGRESS:
            raise ValueError("unresolved visit")
        if row["block_kind"] is not None and (row["engine_version"], row["block_kind"]) != (2, BlockKind.BLOCKED_ON_JOB):
            raise ValueError("inconsistent visit wait")

    # An unclosed launch can outlive even a terminal task. Use the same
    # journal decoder as startup and skip only the two canonical empty forms.
    for row in db.execute(
        "SELECT root_task_id, admission_journal_json FROM task_pause_controls "
        "WHERE admission_journal_json IS NULL OR admission_journal_json NOT IN (?, ?)",
        ('{"version":1,"entries":[]}', '{"entries":[],"version":1}'),
    ).fetchall():
        for entry in decode_journal(row["admission_journal_json"])["entries"]:
            if entry["agent"] != agent or entry["owner"] == "job":
                continue
            if entry["org"] != org.slug or entry["root_task_id"] != row["root_task_id"]:
                raise ValueError("inconsistent preparation binding")
            if (entry["task_id"], entry["session_id"]) == (task_id, session_id):
                continue
            if entry["phase"] == "unknown" or entry["context"].get("execution_unknown"):
                raise ValueError("unresolved task preparation")
            sessions.add(("task", entry["task_id"]))
    return sessions


def _blockers(org: OrgState, task_id: str, agent: str, session_id: str) -> tuple[list[dict], list[str]]:
    """Caller holds the binding lease and coherent DB read (including the org RLock)."""
    db, tracker = org.db, org.sessions
    sessions = _persisted_task_sessions(org, task_id, agent, session_id)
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
