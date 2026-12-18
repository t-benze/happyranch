"""Read-only owner snapshot for a live cleanup task. No admission reservation."""
from __future__ import annotations

from datetime import datetime
import json
from typing import TYPE_CHECKING

from runtime.daemon.zombie_reaper import _pid_is_dead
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


def _exited(pid: object) -> bool:
    # No durable birth identity here. An occupied (even recycled) PID, EPERM
    # or any other inconclusive probe must refuse. Signal 0 only checks existence.
    return type(pid) is int and pid > 0 and _pid_is_dead(pid)


def _result_id(org: OrgState, tid: str, agent: str, sid: str) -> int | None:
    rows = org.db.execute(
        "SELECT id, status FROM task_results WHERE task_id=? AND agent=? AND session_id=? LIMIT 2",
        (tid, agent, _identifier(sid)),
    ).fetchall()
    if not rows:
        return None
    if len(rows) != 1 or rows[0]["status"] not in ("completed", "blocked"):
        raise ValueError("ambiguous producer result")
    return rows[0]["id"]


def _returned(org: OrgState, entry: dict) -> bool:
    # The orchestrator records returned only after _run_agent_impl returns.
    # A newer SID's PID cannot establish exit of this earlier executor.
    rows = org.db.execute(
        "SELECT agent, payload FROM audit_log INDEXED BY idx_audit_log_task_id "
        "WHERE task_id=? AND action='memory_runtime_terminal' ORDER BY id LIMIT 257",
        (entry["task_id"],),
    ).fetchall()
    if len(rows) > 256:
        return False
    found = False
    for row in rows:
        record = json.loads(row["payload"])
        if record["session_id"] != entry["session_id"]:
            continue
        if (found or row["agent"] != entry["agent"]
                or any(record[k] != entry[k] for k in ("org", "task_id", "agent"))
                or record["binding_known"] is not True or record["outcome"] != "returned"
                or type(record["launched_callbacks"]) is not int or record["launched_callbacks"] != 1
                or type(record["returncode"]) is not int):
            return False
        found = True
    return found


def _launch_boundary(org: OrgState, entry: dict, kind: str) -> bool:
    rows = org.db.execute(
        "SELECT id, agent, payload FROM audit_log WHERE task_id=? AND action='task_native_launch_boundary' "
        "LIMIT 2", (entry["task_id"],),
    ).fetchall()
    if len(rows) != 1 or rows[0]["agent"] != entry["agent"]:
        return False
    boundary = json.loads(rows[0]["payload"])
    if (boundary["invocation_id"] != entry["id"] or boundary["session_id"] != entry["session_id"]
            or boundary["kind"] != kind or type(boundary["count"]) is not int):
        return False
    if kind == "refused":
        return boundary["disposition"] == "unclosed_preparation" and boundary["count"] == 1
    return boundary["count"] == 0 and org.db.execute(
        "SELECT 1 FROM audit_log WHERE task_id=? AND agent=? AND action='zombie_cancelled' AND id>? LIMIT 1",
        (entry["task_id"], entry["agent"], rows[0]["id"]),
    ).fetchone() is not None


def _closed_producer(org: OrgState, entry: dict) -> bool:
    """Prove ordinary producer exit only. Never settle Pause or infer tree cleanup."""
    if (entry["owner"] != "ordinary" or entry["phase"] != "unknown"
            or entry["started_at"] is not None or entry["captured_generation"] is not None
            or entry["retry"].get("ordinal", 0) != 0):
        return False
    identity = entry["owner_identity"]
    if identity and not (set(identity) == {"trigger", "triggering_job_id"} and (
            (identity["trigger"] == "block_submit" and identity["triggering_job_id"] is None)
            or (identity["trigger"] == "job_terminal" and identity["triggering_job_id"]))):
        return False
    tid, agent, sid = entry["task_id"], entry["agent"], entry["session_id"]
    prior = entry["fingerprint"]
    task = org.db.execute(
        "SELECT status, current_session_id, executor_pid, orchestration_step_count, "
        "zombie_flagged_at, cancelled_at FROM tasks WHERE id=? AND assigned_agent=? "
        "AND parent_task_id IS ? AND block_kind IS NULL AND status IN ('completed','failed','cancelled','superseded')",
        (tid, agent, prior["parent"]),
    ).fetchone()
    if (task is None or prior["agent"] != agent or type(task["orchestration_step_count"]) is not int
            or prior["status"] not in (TaskStatus.PENDING, TaskStatus.IN_PROGRESS)):
        return False
    current, pid = task["current_session_id"], task["executor_pid"]
    steps = task["orchestration_step_count"] - prior["count"]
    settled = entry["context"].get("producer_settled") is True
    result = _result_id(org, tid, agent, sid)
    if current is None:
        # Native admission refused before binding. No missing-PID inference.
        return (settled and task["status"] == TaskStatus.FAILED and prior["status"] == TaskStatus.PENDING
                and prior["session_id"] is None and pid is None and result is None and steps == prior["count"] == 0
                and _launch_boundary(org, entry, "refused"))
    if not _exited(pid):
        return False
    if current != sid:
        later = _result_id(org, tid, agent, current)
        return (settled and steps >= 2 and result is not None and later is not None
                and result < later and _returned(org, entry))
    if steps != 1:
        return False
    if result is not None:
        return True
    if task["status"] == TaskStatus.FAILED:
        return settled and _returned(org, entry)
    return (task["status"] == TaskStatus.CANCELLED and prior["count"] == 0 and task["zombie_flagged_at"] is not None
            and task["cancelled_at"] is not None and _launch_boundary(org, entry, "started"))


def _persisted_task_sessions(org: OrgState, task_id: str, agent: str, session_id: str) -> tuple[
        set[tuple[str, str]], set[tuple[str, str, str]]]:
    """Reconcile durable owners in the caller's snapshot, even after registry loss."""
    db = org.db
    sessions: set[tuple[str, str]] = set()
    closed: set[tuple[str, str, str]] = set()
    for row in db.execute(
        "SELECT id, status, block_kind, executor_pid, current_session_id FROM tasks WHERE assigned_agent=? AND id IS NOT ? "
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
        if status == TaskStatus.IN_PROGRESS:
            if block not in (BlockKind.DELEGATED, BlockKind.BLOCKED_ON_JOB):
                raise ValueError("unknown task block")
        elif status not in (TaskStatus.PENDING, TaskStatus.ESCALATED) or block is not None:
            raise ValueError("inconsistent parked task")
        if row["executor_pid"] is not None and (
                status == TaskStatus.PENDING or not _exited(row["executor_pid"])
                or _result_id(org, tid, agent, row["current_session_id"]) is None):
            raise ValueError("unresolved parked executor")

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
                if not _closed_producer(org, entry):
                    raise ValueError("unresolved task preparation")
                closed.add((entry["id"], entry["task_id"], entry["session_id"]))
                continue
            sessions.add(("task", entry["task_id"]))
    return sessions, closed


def _thread_exits(org: OrgState, agent: str, sessions: set[tuple[str, str]]) -> None:
    threads = org.orchestrator._team_moves.threads
    # Group once per snapshot. Replaying every sibling for every invocation
    # can exhaust the census budget on a long-running thread.
    histories = {}
    rows = org.db.execute(
        "SELECT id, task_id, agent, payload FROM audit_log INDEXED BY idx_audit_log_action "
        "WHERE action='thread_move_lifecycle' AND agent=? ORDER BY id LIMIT 32769", (agent,),
    ).fetchall()
    if len(rows) > 32768:
        raise ValueError("thread history overflow")
    for row in rows:
        (_, state), = threads.store._decode_states(row["task_id"], (row,), check=lambda: None)
        histories.setdefault(state.invocation_id, []).append((row, state))

    for row in org.db.execute("SELECT * FROM thread_invocations WHERE agent_name=?", (agent,)).fetchall():
        inv = org.db._row_to_invocation(row)
        history = histories.pop(inv.id, ())
        if inv.status == ThreadInvocationStatus.PENDING and inv.started_at is not None:
            sessions.add(("thread", _identifier(inv.thread_id)))
            continue
        if inv.id in threads.live:
            if threads.live[inv.id].state.agent_id != agent:
                raise ValueError("conflicting thread owner")
            continue  # Already a veto, including before claim.
        if not history:
            if (inv.started_at is not None or inv.session_id is not None) and not (
                    threads._pre_lifecycle_settled_uncommitted(inv, threads.controls.get(inv.id))):
                raise ValueError("missing thread history")
            continue
        item, state = list(threads.store._replay_selected(inv, history, check=lambda: None))[-1]
        if state.thread_id != inv.thread_id:
            raise ValueError("conflicting thread binding")
        # Claim and possible launch commit together. An unclaimed, empty
        # preparation never got as far as an executor.
        if not state.attempts and inv.started_at is None and inv.session_id is None:
            continue
        if (not state.attempts or inv.session_id != state.session_id or inv.started_at is None
                or not state.producer_settled or state.failed_cleanup
                or any(not a.settled for a in state.attempts)):
            raise ValueError("unresolved thread attempt")
        if inv.status in (ThreadInvocationStatus.CONSUMED, ThreadInvocationStatus.DECLINED) and not any(
                a.launched for a in state.attempts):
            raise ValueError("missing thread launch")
        if all(a.quiescent for a in state.attempts):
            continue
        # THR-407 seq88 records failed pre-launch retirement separately,
        # without rewriting the non-quiescent final attempt.
        last = state.attempts[-1]
        facts = threads.store.spawn_failure_evidence_uncommitted(inv)
        if len(facts) != 1:
            raise ValueError("missing or ambiguous spawn retirement")
        audit_id, fact = facts[0]
        if (inv.status != ThreadInvocationStatus.FAILED or state.deferred or last.launched
                or last.boundary != "host" or last.no_launch_deferred or not last.possible_launch
                or last.quiescent or not all(a.quiescent for a in state.attempts[:-1])
                or audit_id <= item["id"] or fact.lifecycle_audit_id != item["id"]
                or fact.owner.preparation_id != state.preparation_id or fact.owner.attempt_id != last.attempt_id):
            raise ValueError("unproven thread exit")
    if histories:
        raise ValueError("orphan thread history")


def _schedule_callbacks(org: OrgState, row, history, first) -> None:
    """Match each spawn to the launch open at that point in audit order."""
    sid, count = row["id"], row["fire_count"]
    tasks = json.loads(row["spawned_task_ids"])
    last = datetime.fromisoformat(row["last_fired_at"]) if row["last_fired_at"] is not None else None
    if (type(count) is not int or not isinstance(tasks, list) or count != len(tasks)
            or len({_identifier(task) for task in tasks}) != count
            or (count == 0) != (last is None) or (last is not None and last.tzinfo is None)):
        raise ValueError("inconsistent schedule dispatches")
    # Both stale and failed final recurrences can end without a callback.
    # Neither case exempts a claimed occurrence from producer reconciliation.
    if not count and row["status"] == ScheduleStatus.FIRED and (
            row["kind"] != "recurring" or row["end_reason"] != "date_ended"
            or row["active"] != 0 or row["session_id"] is not None):
        raise ValueError("unproven schedule end")

    # Project only the open occurrence ID from the already validated lifecycle
    # sequence. A terminal event clears it, including failed fires that did
    # not advance the count. The shared 100k-row meter also covers this read.
    events = org.db.execute(
        "SELECT id, agent, action, CASE WHEN action='producer_move_lifecycle' THEN "
        "CASE WHEN json_extract(payload, '$.attempts[#-1].launched') "
        "AND NOT json_extract(payload, '$.attempts[#-1].settled') "
        "THEN json_extract(payload, '$.occurrence_id') END ELSE payload END AS evidence "
        "FROM audit_log INDEXED BY idx_audit_log_task_id WHERE task_id=? "
        "AND action IN ('schedule_claimed','schedule_spawned','producer_move_lifecycle') "
        "ORDER BY id LIMIT 100001", (sid,),
    ).fetchall()
    if len(events) > 100000:
        raise ValueError("schedule history overflow")
    claimed = launched = None
    dispatched = 0
    used = set()
    for event in events:
        if event["agent"] != row["agent_name"]:
            raise ValueError("conflicting schedule owner")
        evidence = event["evidence"]
        if event["action"] == "producer_move_lifecycle":
            launched = evidence
            continue
        payload = json.loads(evidence)
        modern = first is None or event["id"] >= first["id"]
        if event["action"] == "schedule_claimed":
            # The native epoch uses the successful count BEFORE this fire.
            claimed = org.orchestrator._team_moves.producers.occurrence("schedule", dict(
                id=sid, fire_count=dispatched, fire_at=_identifier(payload["fire_at"])))
            if modern and ("schedule", sid, claimed) not in history:
                raise ValueError("missing claimed schedule history")
            launched = None
            continue
        if dispatched >= count or payload["spawned_task_ids"] != [tasks[dispatched]]:
            raise ValueError("conflicting schedule callback")
        dispatched += 1
        if modern:
            if (not launched or launched in used or (claimed is not None and claimed != launched)
                    or ("schedule", sid, launched) not in history):
                raise ValueError("missing schedule launch")
            used.add(launched)
        elif dispatched == count and last >= datetime.fromisoformat(first["timestamp"]):
            raise ValueError("conflicting legacy schedule callback")
        claimed = launched = None
    if dispatched != count:
        raise ValueError("missing schedule callback")


def _native_exits(org: OrgState, agent: str, sessions: set[tuple[str, str]]) -> None:
    producers = org.orchestrator._team_moves.producers
    # One strict replay under the caller's cumulative row/byte/VM/time
    # budget. A schedule callback advances the occurrence before exit.
    sources = set()
    callbacks = {}
    for kind, table, running in (
        ("dream", "dreams", DreamStatus.RUNNING),
        ("wake", "work_hours", WorkHourStatus.RUNNING),
    ):
        for row in org.db.execute(
            f"SELECT id, status, ended_at AS finished FROM {table} WHERE agent_name=?", (agent,),
        ).fetchall():
            key = (kind, _identifier(row["id"]))
            sources.add(key)
            status = type(running)(row["status"])
            if status == running:
                sessions.add(key)
            elif status == "completed":
                callbacks[key] = datetime.fromisoformat(row["finished"])
    history = producers.history_uncommitted()
    first = org.db.execute(
        "SELECT id, timestamp FROM audit_log WHERE action='producer_move_lifecycle' ORDER BY id LIMIT 1",
    ).fetchone()
    for row in org.db.execute(
        "SELECT id, agent_name, kind, status, active, end_reason, session_id, fire_count, "
        "last_fired_at, spawned_task_ids FROM schedules WHERE agent_name=?", (agent,),
    ).fetchall():
        key = ("schedule", _identifier(row["id"]))
        sources.add(key)
        if ScheduleStatus(row["status"]) == ScheduleStatus.FIRING:
            sessions.add(key)
        elif key not in sessions:
            _schedule_callbacks(org, row, history, first)
    for state in history.values():
        if state.kind not in {"dream", "wake", "schedule"}:
            continue
        key = (state.kind, state.source_id)
        if (state.agent_id == agent) != (key in sources):
            raise ValueError("conflicting producer binding")
        if state.agent_id != agent:
            continue
        if state.kind != "schedule" and state.occurrence_id != state.source_id:
            raise ValueError("conflicting producer occurrence")
        if any(a.launched for a in state.attempts):
            callbacks.pop(key, None)
        if key in sessions:
            continue  # A running source or registered producer already vetoes removal.
        if (not state.producer_settled or state.failed_cleanup
                or any(not a.settled or not a.quiescent for a in state.attempts)):
            raise ValueError("unresolved native attempt")
    if callbacks:
        # Legacy callbacks can predate native lifecycle recording. Never
        # interpret a missing current launch history as a closed producer.
        if first is None or max(callbacks.values()) >= datetime.fromisoformat(first["timestamp"]):
            raise ValueError("missing native callback history")


def _blockers(org: OrgState, task_id: str, agent: str, session_id: str) -> tuple[list[dict], list[str]]:
    """Caller holds the binding lease and coherent DB read (including the org RLock)."""
    db, tracker = org.db, org.sessions
    sessions, closed = _persisted_task_sessions(org, task_id, agent, session_id)
    for owner_id, tid, _ in closed:
        if owner_id in db._task_pause_store._live or db._task_pause_store.live_for_task(tid):
            raise ValueError("preparation still owned")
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
        # release_task can retain descendant uncertainty after actual return.
        if (row["owner_live"] is False and row["cleanup_failed"] is False
                and (row["owner_id"], *identity) in closed):
            continue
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

    _thread_exits(org, agent, sessions)
    _native_exits(org, agent, sessions)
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
