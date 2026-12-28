"""Prior-boot task closure, bounded evidence and existing failure handoff.

Legacy v1 spool owners have no task ID. Started tasks require a captured
launch boundary. Only a preparation closure can identify an unlaunched
ordinary task's Git child. Unit names and absent PIDs alone authorize neither.
"""
from __future__ import annotations

from collections import OrderedDict
from contextlib import closing, contextmanager, nullcontext
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
import sqlite3
import time
from pathlib import Path
from typing import Annotated, Any, Callable, Iterator, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from runtime.infrastructure.host_cleanup_store import CleanupOwner, HostCleanupRecord
from runtime.infrastructure.thread_admission import PreviousDaemonProof, cleanup_target_digest
from runtime.models import TaskStatus
from runtime.platform.session_backend import CleanupIdentity, CleanupObservation, CleanupTarget

ACTION = "task_original_producer_closed"
BOUNDARY = "task_native_launch_boundary"
ID = Annotated[str, Field(min_length=1, max_length=128)]
DIGEST = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
TERMINAL = {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED, TaskStatus.SUPERSEDED}


class StartedBoundary(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    kind: Literal["started"]
    logical_owner: DIGEST
    attempt_id: ID
    invocation_id: ID
    session_id: ID
    count: Annotated[int, Field(ge=0, le=0)]


class TaskProducerClosure(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    version: Annotated[int, Field(ge=1, le=1)] = 1
    task_id: ID
    owner: CleanupOwner
    launch_audit_id: Annotated[int, Field(gt=0)]
    launch_digest: DIGEST
    task_digest: DIGEST
    step_count: Annotated[int, Field(ge=0)]
    cleanup_record_id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
    target: CleanupTarget
    descriptor_digest: DIGEST
    remembered_processes: Annotated[tuple[CleanupIdentity, ...], Field(max_length=1024)]
    remembered_complete: Literal[True]
    observation: CleanupObservation
    daemon_exclusion: PreviousDaemonProof
    handoff: Literal["existing_dead_session_recovery"] = "existing_dead_session_recovery"

    @model_validator(mode="after")
    def proof(self) -> TaskProducerClosure:
        if self.descriptor_digest != cleanup_target_digest(self.target):
            raise ValueError("incomplete task native proof")
        _check_native(self.owner, self.target, self.remembered_processes, self.observation)
        return self

    @property
    def key(self) -> tuple[str, str, str]:
        return self.task_id, self.owner.attempt_id, self.cleanup_record_id


def _check_native(owner: CleanupOwner, t: CleanupTarget, remembered: tuple[CleanupIdentity, ...],
                  o: CleanupObservation) -> None:
    """Both started executors and prepared repository children need complete host proof."""
    survivors = tuple(p for p in remembered if p not in t.original_processes)
    if (owner.thread_id is not None or owner.invocation_id is not None
            or o.unit != t.unit or not o.quiescent or not o.boot_id
            or len(set(remembered)) != len(remembered)
            or not set(t.original_processes) <= set(remembered)
            or tuple(p.original for p in o.original_checks) != t.original_processes
            or tuple(p.original for p in o.survivor_checks) != survivors):
        raise ValueError("incomplete task native proof")
    absent = o.unit_result == "not_found" and o.cgroup_result == "absent"
    if t.invocation_id is None and not absent:
        raise ValueError("unbound task target is not absent")
    if not absent and (o.boot_id != t.boot_id or o.invocation_id != t.invocation_id
            or o.control_group != t.expected_cgroup or o.cgroup_result == "present"
            and (o.cgroup_device, o.cgroup_inode) != (t.cgroup_device, t.cgroup_inode)):
        raise ValueError("changed task target")


def _decode(raw: Any, model: type[BaseModel]) -> Any:
    if type(raw) is not str or len(raw.encode()) > 16384:
        raise ValueError("task cleanup fact bytes")

    def unique(pairs: list[tuple[str, Any]]) -> dict:
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate task cleanup key")
            result[key] = value
        return result

    json.loads(raw, object_pairs_hook=unique)
    return model.model_validate_json(raw, strict=True)


def _digest(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


@dataclass
class _CleanupUnknownOwner:
    """Exact journal custody for this cleanup path, never Pause recovery authority."""
    store: Any
    task: Any
    owner: CleanupOwner
    boundary_id: int
    entries: list[dict]

    def current_entries(self, task: Any, row: dict | None) -> list[dict]:
        from runtime.orchestrator.task_pause import _ordinary_unknown_entries
        if row is None:
            return []
        entries = [e for e in row["journal"]["entries"]
            if e["task_id"] == task.id and not e["context"].get("producer_settled")]
        if len(entries) != 1 or entries[0]["id"] != self.owner.preparation_id:
            return []
        retry = entries[0]["retry"]
        if retry:
            # The host initializes this BEFORE its first launch. Ordinal >0,
            # provider retry and a scheduled future retry remain ineligible.
            if retry["boundary"] != "host" or retry["ordinal"] != 0:
                return []
            launch = self.store.db._conn.execute("SELECT timestamp FROM audit_log WHERE id=?",
                (self.boundary_id,)).fetchone()
            try:
                if launch is None or not (datetime.fromisoformat(retry["enqueued_at"])
                        <= datetime.fromisoformat(retry["not_before"])
                        <= datetime.fromisoformat(launch["timestamp"])):
                    return []
            except (TypeError, ValueError, OverflowError):
                return []
        # Validate every existing ordinary-owner guard using a read-only copy.
        # Only the already-qualified first-launch retry is projected out; the
        # persisted row and the snapshot used by writer/settle retain all bytes.
        projected = deepcopy(row)
        for entry in projected["journal"]["entries"]:
            if entry["id"] == self.owner.preparation_id:
                entry["retry"] = {}
        return deepcopy(entries) if _ordinary_unknown_entries(self.store, task, projected) else []

    @contextmanager
    def writer(self, *, require_dead: bool = True) -> Iterator[bool]:
        with self.store.writer(self.task.id) as (_, row):
            current = self.store.db.get_task(self.task.id)
            # Only fail_dead_session's supplied exact native proof may replace
            # the ordinary PID probe. This owner grants no standalone death proof.
            yield (not require_dead and current == self.task
                and self.current_entries(current, row) == self.entries
                and self.store.db.get_callback_result_id(current.id,
                    current.assigned_agent, current.current_session_id) is None)

    def settle(self, *, escalation_handoff: bool = False) -> None:
        with self.store.writer(self.task.id) as (_, row):
            current = self.store.db.get_task(self.task.id)
            outcomes = {TaskStatus.ESCALATED} if escalation_handoff else TERMINAL
            if (current is None or current.status not in outcomes
                    or current.assigned_agent != self.task.assigned_agent
                    or current.current_session_id != self.task.current_session_id
                    or self.current_entries(current, row) != self.entries):
                return
            for entry in row["journal"]["entries"]:
                if entry in self.entries:
                    entry["context"].update(execution_unknown=True, producer_settled=True)
            self.store.save_journal_uncommitted(row)


def _cleanup_unknown_owner(db: Any, task: Any, owner: CleanupOwner, boundary_id: int) -> Any:
    store = getattr(db, "_task_pause_store", None)
    if (store is None or task.status != TaskStatus.IN_PROGRESS or task.block_kind is not None
            or task.cancelled_at is not None):
        return None
    with db._lock:
        root = store.root_uncommitted(task.id)
        result = _CleanupUnknownOwner(store, task, owner, boundary_id, [])
        result.entries = result.current_entries(task, store.row_uncommitted(root["id"]))
        return result if result.entries else None


def fail_dead_session(db: Any, orchestrator: Any, task: Any, reason: str,
                      unknown_owner: Any, transitions: Any, *, proof: Callable[[], bool] | None = None) -> bool:
    """The existing startup FAILED/audit/parent tail, with an exact owner fence.

    A supplied proof replaces only the old PID probe, never lifecycle admission.
    No job is signalled or settled here; its existing independent contract owns it.
    """
    from runtime.infrastructure.audit_logger import AuditLogger
    from runtime.orchestrator.run_step import (
        _capture_root_worktree_transition, _enqueue_parent_if_waiting, _reclaim_terminal_task_worktree,
    )
    writer = (unknown_owner.writer(require_dead=proof is None) if unknown_owner is not None
              else nullcontext(True))
    with writer as current_owner, db._lock:
        current = db.get_task(task.id)
        if (not current_owner or current != task or proof is not None and not proof()
                or current.status != TaskStatus.IN_PROGRESS or current.block_kind is not None):
            return False
        handoff = None
        if (task.task_type == "task" and task.parent_task_id is None
                and task.current_session_id and task.assigned_agent):
            owner = task.id, task.assigned_agent, task.current_session_id, task.orchestration_step_count
            if db.get_callback_result_id(*owner[:3]) is not None:
                return False  # The exact result must be consumed instead.
            settle = (db._settle_escalation_refusal_uncommitted if unknown_owner is not None
                      else db.settle_escalation_refusal)
            handoff = settle(*owner, restart=True)
        if not handoff:
            with _capture_root_worktree_transition(orchestrator, task.id, '_sweep_on_startup.failure', transitions):
                db.update_task(task.id, status=TaskStatus.FAILED, note=reason)
            AuditLogger(db).log_daemon_restart_failure(task.id, task.assigned_agent or "daemon")
    if handoff:
        if unknown_owner is not None:
            unknown_owner.settle(escalation_handoff=True)
        if orchestrator is not None:
            from runtime.orchestrator.run_step import _surface_invalid_escalation
            _surface_invalid_escalation(orchestrator, task, handoff)
        # This is not terminal failure. Do not release custody or wake a parent.
        return False
    if unknown_owner is not None:
        unknown_owner.settle()
    if orchestrator is not None:
        _enqueue_parent_if_waiting(orchestrator, task.id, root_auto_revisit_spawned=False)
        _reclaim_terminal_task_worktree(orchestrator, task.id, original_task=task)
    return True


class TaskCleanupPublisher:
    def __init__(self, org: Any, runtime: str, exclusion: PreviousDaemonProof | None) -> None:
        self.org, self.db, self.runtime, self.exclusion = org, org.db, runtime, exclusion
        self.database = str(Path(org.db.db_path).resolve(strict=True))
        self._cutoff: int | None = 0 if exclusion is None else None
        self.previous: OrderedDict[tuple[str, ...], tuple[int, str, StartedBoundary, str] | Literal[False]] = OrderedDict()
        self._scanning: tuple[str, ...] | None = None
        self._before = 0
        self._match: tuple[int, str, StartedBoundary, str] | None = None

    @property
    def startup_audit_cutoff(self) -> int | None:
        """Shared pre-admission high water for this exact org and database."""
        return self._cutoff

    def capture_boundary(self) -> None:
        # The coordinator keeps this org's admission cause until capture; an
        # unaccounted startup org inventory additionally keeps a host cause.
        # A known failed org retains its existing org-admission fence.
        # Failed captures retry without admitting this org's current-boot launch.
        if self._cutoff is None:
            with self.db._lock:
                self._cutoff = self.db._conn.execute("SELECT MAX(id) FROM audit_log").fetchone()[0] or 0

    def _previous(self, owner: CleanupOwner) -> tuple[int, str, StartedBoundary, str] | Literal[False, "no_session"] | None:
        if self._cutoff is None:
            return None
        owner_key = (owner.agent_id, owner.session_id, owner.preparation_id, owner.attempt_id)
        with self.db._lock:
            # Legacy spool owners have no task ID. Recheck current session
            # custody even for cached proof; multiple candidates always refuse.
            tasks = self.db._conn.execute("SELECT id FROM tasks WHERE assigned_agent=? "
                "AND current_session_id=? LIMIT 2", owner_key[:2]).fetchall()
            if len(tasks) != 1:
                if self._scanning is not None and self._scanning[1:] == owner_key:
                    self._scanning = None
                return False if tasks else "no_session"
            key = (tasks[0]["id"], *owner_key)
            if key in self.previous:
                self.previous.move_to_end(key)
                return self.previous[key]
            # One active cursor cannot be evicted by rotating >64 owners. The
            # bounded completed cache also serves same-turn retirement checks.
            if self._scanning is not None and self._scanning[1:] == owner_key and self._scanning != key:
                self._scanning = None
            if self._scanning is None:
                self._scanning, self._before, self._match = key, self._cutoff, None
            if self._scanning != key:
                return None
            deadline, count, refused = time.monotonic() + 0.1, 0, False
            # Page ALL task audit rows, filtering action in Python: SQL work
            # cannot grow unbounded while searching for sparse launch rows.
            rows = self.db._conn.execute("SELECT id,agent,action,CASE WHEN action=? "
                "AND typeof(payload)='text' AND length(CAST(payload AS BLOB))<=16384 "
                "THEN payload END AS payload FROM audit_log INDEXED BY idx_audit_log_task_id "
                "WHERE task_id=? AND id<=? ORDER BY id DESC LIMIT 128",
                (BOUNDARY, key[0], self._before))
            try:
                for row in rows:
                    if time.monotonic() >= deadline:
                        return None
                    if row["action"] == BOUNDARY:
                        raw = row["payload"]
                        try:
                            if type(raw) is not str:
                                raise ValueError("task launch page bytes")
                            value = json.loads(raw)
                            if type(value) is not dict:
                                raise ValueError("task launch page shape")
                            if row["agent"] == owner.agent_id and value.get("kind") == "started":
                                boundary = _decode(raw, StartedBoundary)
                                if (boundary.session_id, boundary.invocation_id, boundary.attempt_id) == owner_key[1:]:
                                    if self._match is not None:
                                        refused = True
                                        break
                                    self._match = (row["id"], key[0], boundary, _digest(raw))
                        except ValueError:
                            refused = True
                            break
                    self._before = row["id"] - 1
                    count += 1
            finally:
                rows.close()
            if not refused and count == 128 and self._before > 0:
                return None  # Resume next turn, with no lifetime history limit.
            result = False if refused or self._match is None else self._match
            self.previous[key] = result
            if len(self.previous) > 64:
                self.previous.popitem(last=False)
            self._scanning, self._match = None, None
            return result

    def _facts(self, task_id: str) -> list[TaskProducerClosure]:
        result, size = [], 0
        rows = self.db._conn.execute("SELECT agent,CASE WHEN typeof(payload)='text' AND "
            "length(CAST(payload AS BLOB))<=16384 THEN payload END AS payload FROM audit_log "
            "WHERE task_id=? AND action=? ORDER BY id LIMIT 129", (task_id, ACTION))
        with closing(rows):
            for row in rows:
                fact = _decode(row["payload"], TaskProducerClosure)
                size += len(row["payload"].encode())
                if len(result) >= 128 or size > 2 * 1024 * 1024:
                    raise ValueError("task closure history bound")
                if (fact.task_id != task_id or fact.owner.agent_id != row["agent"]
                        or fact.owner.org != self.org.slug or fact.owner.runtime != self.runtime
                        or fact.owner.database != self.database):
                    raise ValueError("task closure history owner")
                if any(v.key == fact.key for v in result):
                    raise ValueError("duplicate task closure key")
                result.append(fact)
        return result

    def _current(self, task_id: str, record: HostCleanupRecord, boundary_id: int, digest: str,
                 *, v2_refusal: bool = False) -> Any:
        o = record.owner
        task = self.db.get_task(task_id)
        if (task is None or task.assigned_agent != o.agent_id or task.current_session_id != o.session_id
                or task.cancelled_at is not None and task.status not in TERMINAL):
            return None
        row = self.db._conn.execute("SELECT id,CASE WHEN typeof(payload)='text' AND length(CAST(payload AS BLOB))<=16384 "
            "THEN payload END AS payload FROM audit_log INDEXED BY idx_audit_log_task_id WHERE task_id=? AND action=? "
            "ORDER BY id DESC LIMIT 1", (task_id, BOUNDARY)).fetchone()
        if row is None or type(row["payload"]) is not str or row["id"] != boundary_id or _digest(row["payload"]) != digest:
            return None  # A later attempt, even within the same SID, cannot be presumed dead.
        store = getattr(self.db, "_task_pause_store", None)
        if store is not None and any(v.task.id == task_id for v in store._live.values()):
            return None
        from runtime.workflows.recovery import classify_task
        from runtime.orchestrator.task_pause import pause_deferred_owner
        if classify_task(self.db, task_id, org_slug=self.org.slug).kind != "legacy":
            return None
        if task.status not in TERMINAL:
            if store is not None:
                root = store.root_uncommitted(task_id)
                control = store.row_uncommitted(root["id"])
                if control is not None and control["held"]:
                    return None
            from runtime.orchestrator.active_authority_policy import load_session_policy_binding
            binding = load_session_policy_binding(db=self.db, task_id=task_id,
                session_id=o.session_id, agent_name=o.agent_id)
            if v2_refusal:
                # Separate from normal death and terminal release. The same
                # native fact can prove closure only for this preparation.
                if (not binding or binding.get("mode") != "v2" or store is None
                        or task.status != TaskStatus.IN_PROGRESS or task.block_kind is not None
                        or task.parent_task_id is not None or task.task_type != "task"
                        or self.db.get_callback_result_id(task_id, o.agent_id, o.session_id) is not None):
                    return None
                from runtime.orchestrator.task_pause import _ordinary_unknown_entries
                entries = _ordinary_unknown_entries(store, task, control, refusal_only=True)
                return task if entries and entries[0]["id"] == o.preparation_id else None
            if binding is not None and binding.get("mode") == "v2":
                return None
            if self.db._conn.execute("SELECT 1 FROM task_completion_recoveries WHERE task_id=? "
                    "AND (origin_session_id=? OR recovery_session_id=?) LIMIT 1",
                    (task_id, o.session_id, o.session_id)).fetchone() is not None:
                return None
            if (task.status != TaskStatus.IN_PROGRESS or task.block_kind is not None
                    or self.db.get_callback_result_id(task_id, o.agent_id, o.session_id) is not None
                    or pause_deferred_owner(self.db, task_id)
                    and _cleanup_unknown_owner(self.db, task, o, boundary_id) is None):
                return None
        return task

    def publish(self, record: HostCleanupRecord, observation: CleanupObservation) -> bool | None:
        o = record.owner
        if self.exclusion is None or record.target is None:
            return False
        if self._cutoff is None:
            return None  # Evidence pending; False remains a definitive refusal.
        captured = self._previous(o)
        if captured is None:
            return None  # A bounded task-history page is still pending.
        if captured is False:
            return False
        if captured == "no_session":
            # A Git child may have started before its task session was committed.
            # Never turn an absent session into a started producer or a task failure.
            from runtime.daemon.preparation_recovery import startup_child_closed
            from runtime.infrastructure.memory_collection import CensusReadUnavailable
            from runtime.infrastructure.task_pause_controls import PauseControlError
            if (not record.remembered_complete or record.latest_observation != observation
                    or record.phase not in ("publish_pending", "retiring") or record.prelaunch_closed
                    or self.org.orchestrator._db is not self.db
                    or o.runtime != self.runtime or o.org != self.org.slug or o.database != self.database):
                return False
            try:
                _check_native(o, record.target, record.remembered_processes, observation)
                return startup_child_closed(self.org.orchestrator, record, self._cutoff)
            except (ValueError, TypeError, KeyError, RecursionError, sqlite3.Error, OSError,
                    CensusReadUnavailable, PauseControlError):
                return False
        boundary_id, task_id, _, boundary_digest = captured
        with self.db._lock:
            task = self._current(task_id, record, boundary_id, boundary_digest)
            refusal_only = task is None
            if refusal_only:
                task = self._current(task_id, record, boundary_id, boundary_digest, v2_refusal=True)
                if task is None:
                    return False
            fact = TaskProducerClosure(task_id=task_id, owner=o, launch_audit_id=boundary_id,
                launch_digest=boundary_digest, task_digest=_digest(task.model_dump_json()),
                step_count=task.orchestration_step_count, cleanup_record_id=record.record_id,
                target=record.target, descriptor_digest=cleanup_target_digest(record.target),
                remembered_processes=record.remembered_processes, remembered_complete=record.remembered_complete,
                observation=observation, daemon_exclusion=self.exclusion)
            facts = self._facts(task_id)
            existing = [v for v in facts if v.key == fact.key]
            if not existing and len(facts) >= 128:
                return False
            if existing:
                # Fresh native proof is still mandatory. A committed fact keeps
                # its original observation, exclusion and pre-failure row digest.
                expected = existing[0].model_copy(update={"observation": observation,
                    "daemon_exclusion": self.exclusion, "task_digest": fact.task_digest})
                if expected != fact:
                    return False
                fact = existing[0]
            else:
                raw = json.dumps(json.loads(fact.model_dump_json()))
                if _decode(raw, TaskProducerClosure) != fact:
                    return False
                self.db._conn.execute("BEGIN IMMEDIATE")
                try:
                    self.db.insert_audit_log_uncommitted(task_id=task_id, agent=o.agent_id,
                        action=ACTION, payload=json.loads(raw))
                    self.db._conn.commit()
                except BaseException:
                    self.db._conn.rollback()
                    # Resolve an uncertain COMMIT using the SAME key below.
            if [v for v in self._facts(task_id) if v.key == fact.key] != [fact]:
                return False
        if refusal_only:
            from runtime.orchestrator.task_pause import close_unknown_refusal, ordinary_unknown_owner
            owner = ordinary_unknown_owner(self.db, task, refusal_only=True)
            close_unknown_refusal(self.org.orchestrator, owner, native_proof=lambda:
                self._current(task_id, record, boundary_id, boundary_digest, v2_refusal=True) == task)
            return False  # Never authorize native retirement from an escalation.
        if task.status not in TERMINAL:
            from runtime.orchestrator.run_step import _RootWorktreeTransitions, _root_worktree_batch
            transitions = _RootWorktreeTransitions()
            failed = True
            try:
                if not fail_dead_session(self.db, self.org.orchestrator, task,
                        "session died on daemon restart -- exact host cleanup proof",
                        _cleanup_unknown_owner(self.db, task, o, boundary_id), transitions,
                        proof=lambda: self._current(task_id, record, boundary_id, boundary_digest) == task):
                    return False
                failed = False
            finally:
                if transitions:
                    _root_worktree_batch(self.org.orchestrator, transitions, teardown_incomplete=failed)
        # Retiring/unlink retries must also revalidate the owner after handoff.
        with self.db._lock:
            current = self._current(task_id, record, boundary_id, boundary_digest)
            if current is None or current.status not in TERMINAL:
                return False
        # A crash between FAILED and parent wake is reconciled on retry/startup.
        from runtime.orchestrator.run_step import _enqueue_parent_if_waiting
        _enqueue_parent_if_waiting(self.org.orchestrator, task_id, root_auto_revisit_spawned=False)
        return True
