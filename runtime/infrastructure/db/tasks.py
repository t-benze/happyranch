from __future__ import annotations

from runtime.infrastructure.thread_archive import after_thread_invocations_commit

import hashlib
import json
import sqlite3
from contextlib import AbstractContextManager, closing, contextmanager
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Callable, Iterator

from runtime.infrastructure.db._shared import _task_move_admission, _late_database_now as _now, _synchronized
from runtime.task_attribute_admission import validate_initial_attributes, write_initial_attributes_uncommitted
from runtime.task_attribute_filters import AttributeFilter, attribute_numeric_range
from runtime.task_attributes import AttributeValidationError

from runtime.infrastructure.db.task_reconciliation import (
    ReconciliationError, TaskReconciliation, strict_json,
)
from runtime.models import (
    BlockKind,
    ScheduleStatus,
    WorkHourStatus,
    DreamStatus,
    TaskRecord,
    NextStep,
    TaskStatus,
    ThreadInvocationPurpose,
    ThreadInvocationStatus,
    ThreadMessageKind,
)


_ATTRIBUTES_ABSENT = object()


class LineageTooDeep(Exception):
    """Ancestor walk exceeded the safety bound; indicates data corruption."""


class RevisitSuccessorLive(Exception):
    """A founder revisit would duplicate a non-terminal successor."""

    def __init__(self, task_id: str, status: str) -> None:
        self.task_id, self.status = task_id, status
        super().__init__(f"Successor {task_id} is still {status}.")


class TaskThreadOriginUnavailable(ValueError):
    """The complete association read exceeded its finite acquisition limits."""


# Read-model-only limits, below the existing collection SQL/row/byte ceilings.
# No state survives the owning coherent read transaction.
_THREAD_ORIGIN_NODES = 4096
_THREAD_ORIGIN_ROWS = 8192
_THREAD_ORIGIN_BYTES = 16 * 1024 * 1024
_THREAD_ORIGIN_BATCH = 128
_THREAD_ORIGIN_COLUMNS = "id, parent_task_id, revisit_of_task_id, dispatched_from_thread_id"


class _TaskThreadOrigins:
    """One snapshot's indexed acquisition and shared suffix validation.

    Nodes include all referenced/missing IDs; rows/bytes include duplicate discovery
    and final summaries. SQL work, lock admission, per-row size and elapsed SQL
    are additionally bounded by the enclosing existing collection read scope.
    """

    def __init__(self, conn: sqlite3.Connection) -> None:
        self.conn = conn
        self.nodes: set[str] = set()
        self.rows: dict[str, dict | None] = {}
        self.fetched = 0
        self.byte_count = 0
        # A valid suffix stores its full distance, NOT a start's depth verdict.
        self.resolved: dict[str, tuple[str, str, int] | None] = {}

    def track(self, task_ids: list[str]) -> None:
        for task_id in task_ids:
            self.nodes.add(task_id)
            if len(self.nodes) > _THREAD_ORIGIN_NODES:
                raise TaskThreadOriginUnavailable("task_thread_origin_unavailable")

    def read(self, sql: str, params: tuple) -> list[dict]:
        # One extra sentinel detects exhaustion; a prefix is never returned.
        with closing(self.conn.execute(sql + " LIMIT ?", (*params, _THREAD_ORIGIN_ROWS - self.fetched + 1))) as cursor:
            result = []
            for row in cursor:
                self.fetched += 1
                self.byte_count += sum(len(v.encode("utf-8")) if isinstance(v, str)
                                       else len(v) if isinstance(v, bytes) else 8 for v in row)
                if self.fetched > _THREAD_ORIGIN_ROWS or self.byte_count > _THREAD_ORIGIN_BYTES:
                    raise TaskThreadOriginUnavailable("task_thread_origin_unavailable")
                result.append(dict(row))
        return result

    def remember(self, rows: list[dict]) -> None:
        for row in rows:
            self.track([row["id"]])
            self.rows[row["id"]] = row

    def ancestors(self, task_ids: list[str]) -> None:
        self.track(task_ids)
        frontier = set(task_ids)
        visited: set[str] = set()
        for _ in range(200):
            if not frontier:
                break
            pending = list(frontier - self.rows.keys())
            for offset in range(0, len(pending), _THREAD_ORIGIN_BATCH):
                batch = pending[offset:offset + _THREAD_ORIGIN_BATCH]
                marks = ",".join("?" for _ in batch)
                self.remember(self.read(f"SELECT {_THREAD_ORIGIN_COLUMNS} FROM tasks WHERE id IN ({marks})", tuple(batch)))
                for task_id in batch:
                    self.rows.setdefault(task_id, None)
            visited.update(frontier)
            predecessors = {row["revisit_of_task_id"] for task_id in frontier
                            if (row := self.rows[task_id]) is not None
                            and row["parent_task_id"] is None and row["revisit_of_task_id"] is not None}
            frontier = predecessors - visited
            self.track(list(frontier))

    def origin(self, task_id: str) -> dict:
        path: list[dict] = []
        seen: set[str] = set()
        current = task_id
        while current not in self.resolved:
            row = self.rows.get(current)
            if current in seen or row is None or row["parent_task_id"] is not None:
                # An unacquired tail after 200 acquisition rounds cannot be a
                # complete <=200-node suffix of ANY selected start in this batch.
                self.resolved[current] = None
                break
            seen.add(current)
            path.append(row)
            predecessor = row["revisit_of_task_id"]
            if predecessor is None:
                thread_id = row["dispatched_from_thread_id"]
                self.resolved[current] = (thread_id, current, 1) if thread_id else None
                path.pop()
                break
            current = predecessor
        suffix = self.resolved[current]
        for row in reversed(path):
            literal = row["dispatched_from_thread_id"]
            if suffix is not None and (literal is None or literal == suffix[0]):
                suffix = (suffix[0], suffix[1], suffix[2] + 1)
            else:
                suffix = None
            self.resolved[row["id"]] = suffix
        origin = self.resolved[task_id]
        if origin is None or origin[2] > 200:
            return {"originating_thread_id": None, "originating_task_id": None}
        return {"originating_thread_id": origin[0], "originating_task_id": origin[1]}


@dataclass(frozen=True)
class VerifiedRetry:
    """Read-only provenance result; final spawn must revalidate under its writer lock."""

    path: tuple[str, ...]


@dataclass(frozen=True)
class InvalidLineage:
    reason: str


@dataclass(frozen=True)
class RetryClaim:
    """Original report ownership, captured before preflight or preparation."""

    task_id: str
    assigned_agent: str | None
    team: str
    current_session_id: str | None
    step: int
    active_chain: str | None
    active_fanout: str | None
    revision: int
    note: str | None
    status: TaskStatus
    block_kind: BlockKind | None
    cancelled_at: str | None
    result_row_id: int | None = None

    @classmethod
    def from_task(cls, task: TaskRecord, *, result_row_id: int | None = None):
        return cls(task.id, task.assigned_agent, task.team, task.current_session_id,
                   task.orchestration_step_count, task.active_chain, task.active_fanout,
                   task.revision_count, task.note, task.status, task.block_kind,
                   task.cancelled_at, result_row_id)


@dataclass(frozen=True)
class Committed:
    child_ids: tuple[str, ...]


@dataclass(frozen=True)
class LostClaim:
    """No durable mutation or enqueue is permitted for this stale input."""


SpawnOutcome = Committed | InvalidLineage | LostClaim


@dataclass(frozen=True)
class PendingRetry:
    claim: RetryClaim
    result_id: int
    feedback: str


_ATTACHMENT_ERROR_CODES = frozenset({
    "too_many_attachments", "duplicate_attachment", "task_attachment_not_found",
    "attachment_already_claimed", "invalid_attachment_display_name",
    "unsupported_attachment_type",
})
_ATTACHMENT_STOP_FIELDS = (
    "id", "task_type", "parent_task_id", "assigned_agent", "team",
    "current_session_id", "orchestration_step_count", "revision_count", "note",
    "cancelled_at", "block_kind", "status", "active_chain", "active_fanout",
    "updated_at", "completed_at",
)


@dataclass(frozen=True)
class AttachmentCorrectionStopped:
    """Winning stop identity captured inside the writer, never a replay receipt."""

    claim: RetryClaim
    task_projection: tuple
    accepted_result_digest: str
    audit_pair: tuple[str, ...]
    active_envelope: str | None
    worktree_before: str | None
    worktree_after: str | None


def _attachment_material_digest(row) -> str:
    return hashlib.sha256(json.dumps(dict(row), sort_keys=True,
                                    ensure_ascii=True).encode("utf-8")).hexdigest()


def _attachment_history_require(condition: bool) -> None:
    if not condition:
        raise ValueError("attachment correction history is invalid; preserve evidence for owner remediation")


def _attachment_emitted_timestamp(value) -> None:
    _attachment_history_require(type(value) is str)
    parsed = datetime.fromisoformat(value)
    _attachment_history_require(parsed.utcoffset() == timezone.utc.utcoffset(parsed)
                                and parsed.isoformat() == value)


class _RetryEvidenceRefusal(Exception):
    """Internal control flow for invalid recorded evidence, never SQLite errors."""


# Closed repository-preparation evidence. These rows do not overlay old Pause
# history; only the original live owner can close its own new obligation.
_REPO_PREPARATION_FIELDS = frozenset({"version", "owner", "repository", "obligation", "sequence",
    "phase", "command", "probe", "request_ref", "handle_ref", "pid", "start_pin", "attempted", "started",
    "returncode", "consumed", "receipt", "complete", "cause", "inventory", "capture_complete", "capture_truncated", "state_digest"})
_REPO_PREPARATION_PHASES = frozenset({"opened", "intent", "attempted", "started", "consumed", "finished", "not_admitted",
    "worker_returned", "outer_closed", "closed"})
_REPO_PREPARATION_PROBES = frozenset({"identity_after_fetch", "source_after_fetch", "target_type",
    "ancestry_forward", "ancestry_reverse", "final_branch", "final_head"})


class RepositoryPreparationError(ValueError):
    def __init__(self, code: str, status: int = 409):
        self.code, self.status = code, status
        super().__init__(code)


def _repository_require(condition: bool, code: str = "conflicting_history", status: int = 409) -> None:
    if not condition:
        raise RepositoryPreparationError(code, status)


def repository_preparation_command(raw: bytes) -> dict:
    import re
    _repository_require(len(raw) <= 16384, "invalid_request", 422)
    def unique(pairs):
        result = {}
        for key, value in pairs:
            _repository_require(key not in result, "invalid_request", 422)
            result[key] = value
        return result
    try:
        body = json.loads(raw.decode("utf8", errors="strict"), object_pairs_hook=unique)
        _repository_require(type(body) is dict and set(body) == {"version", "operation_key",
            "expected_state_digest", "invocation_id", "attempt_id"}, "invalid_request", 422)
        _repository_require(type(body["version"]) is int and body["version"] == 1, "invalid_request", 422)
        for name, pattern in (("operation_key", r"[A-Za-z0-9._:-]{1,128}"),
                ("expected_state_digest", r"[a-f0-9]{64}"), ("invocation_id", r"[a-f0-9]{32}"),
                ("attempt_id", r"[a-f0-9]{32}")):
            _repository_require(type(body[name]) is str and re.fullmatch(pattern, body[name]) is not None,
                "invalid_request", 422)
        return body
    except (ValueError, UnicodeError, TypeError, RecursionError) as exc:
        if isinstance(exc, RepositoryPreparationError):
            raise
        raise RepositoryPreparationError("invalid_request", 422) from None


def repository_preparation_event(owner: dict, repository: dict, obligation: str, sequence: int, phase: str, **facts: Any) -> dict:
    body = {name: None for name in _REPO_PREPARATION_FIELDS}
    body.update(version=1, owner=owner, repository=repository, obligation=obligation,
        sequence=sequence, phase=phase, attempted=False, started=False, consumed=False, complete=False,
        capture_complete=False, capture_truncated=False)
    _repository_require(not facts.keys() - _REPO_PREPARATION_FIELDS)
    body.update(facts)
    validate_repository_preparation_event(body)
    return body


def validate_repository_preparation_owner(owner: dict) -> None:
    import re
    _repository_require(type(owner) is dict and set(owner) == {"org", "kind", "scope", "agent", "session_id",
        "invocation_id", "attempt_id", "boot_id", "native_id", "source"})
    _repository_require(owner["kind"] in {"task", "thread", "dream", "schedule", "wake"})
    for key in set(owner) - {"native_id", "source"}:
        _repository_require(type(owner[key]) is str and 0 < len(owner[key]) <= 256
            and all(c.isprintable() for c in owner[key]))
    _repository_require((type(owner["native_id"]) is int and owner["native_id"] > 0) if owner["kind"] == "thread"
        else type(owner["native_id"]) is str and 0 < len(owner["native_id"]) <= 256)
    if owner["kind"] == "task":
        _repository_require(owner["native_id"] == owner["scope"])
    for key in ("invocation_id", "attempt_id"):
        _repository_require(re.fullmatch(r"[a-f0-9]{32}", owner[key]) is not None)
    _repository_require(type(owner["source"]) is str and re.fullmatch(r"[a-f0-9]{64}", owner["source"]) is not None)


def validate_repository_preparation_event(body: dict) -> None:
    import re
    _repository_require(type(body) is dict and body.keys() == _REPO_PREPARATION_FIELDS)
    _repository_require(type(body["version"]) is int and body["version"] == 1)
    validate_repository_preparation_owner(body["owner"])
    _repository_require(type(body["obligation"]) is str and re.fullmatch(r"[a-f0-9]{32}", body["obligation"]) is not None)
    _repository_require(type(body["sequence"]) is int and 0 <= body["sequence"] < 512)
    _repository_require(body["phase"] in _REPO_PREPARATION_PHASES)
    _repository_require(body["command"] in {None, "probe", "fetch", "merge", "submodule"})
    _repository_require(body["probe"] is None or body["probe"] in _REPO_PREPARATION_PROBES)
    _repository_require(body["command"] in {None, "probe"} or body["probe"] is None)
    for key in ("attempted", "started", "consumed", "complete", "capture_complete", "capture_truncated"):
        _repository_require(type(body[key]) is bool)
    for key, pattern in (("request_ref", r"[a-f0-9]{32}"), ("handle_ref", r"[a-f0-9]{64}"),
            ("start_pin", r"[a-f0-9]{64}")):
        _repository_require(body[key] is None or type(body[key]) is str and re.fullmatch(pattern, body[key]) is not None)
    _repository_require(body["pid"] is None or type(body["pid"]) is int and body["pid"] > 0)
    _repository_require(body["returncode"] is None or type(body["returncode"]) is int and -(2**31) <= body["returncode"] < 2**31)
    phase = body["phase"]
    command_phase = phase in {"intent", "attempted", "started", "consumed", "finished", "not_admitted"}
    if command_phase:
        _repository_require(body["request_ref"] is not None and body["command"] is not None)
    else:
        _repository_require(body["request_ref"] is None and body["command"] is None)
    if phase == "closed":
        _repository_require(body["complete"] and body["state_digest"] is not None)
    _repository_require(not body["started"] or body["attempted"])
    _repository_require(not body["consumed"] or body["started"] and body["returncode"] is not None)
    _repository_require(body["consumed"] == (body["returncode"] is not None))
    _repository_require(body["started"] or all(body[k] is None for k in ("handle_ref", "pid", "start_pin")))
    _repository_require(phase == "finished" or body["receipt"] is None)
    _repository_require(phase == "outer_closed" or body["inventory"] is None)
    _repository_require(phase == "closed" or body["state_digest"] is None)
    if phase not in {"consumed", "finished"}:
        _repository_require(not body["capture_complete"] and not body["capture_truncated"] and body["cause"] is None)
    elif not body["started"]:
        _repository_require(not body["capture_complete"] and not body["capture_truncated"])
    # Phase facts are implications, not optional assertions a later suffix can
    # overwrite. Missing suffixes and truthful uncertain finishes remain valid.
    flags = {
        "opened": (False, False, False, False),
        "intent": (False, False, False, False),
        "attempted": (True, False, False, False),
        "started": (True, True, False, False),
        "consumed": (True, True, True, False),
        "not_admitted": (False, False, False, True),
    }
    if phase in flags:
        _repository_require(tuple(body[k] for k in ("attempted", "started", "consumed", "complete")) == flags[phase])
    elif phase == "finished":
        _repository_require(body["attempted"])
    else:
        _repository_require(not body["attempted"] and not body["started"] and not body["consumed"])
    if phase == "started":
        _repository_require(body["pid"] is not None and body["handle_ref"] is not None)
    _repository_require(body["state_digest"] is None or type(body["state_digest"]) is str
        and re.fullmatch(r"[a-f0-9]{64}", body["state_digest"]) is not None)
    repository = body["repository"]
    _repository_require(type(repository) is dict and set(repository) == {"path", "device", "inode"})
    _repository_require(type(repository["path"]) is str and 0 < len(repository["path"]) <= 4096
        and repository["path"].startswith("/") and "\0" not in repository["path"])
    _repository_require(all(type(repository[k]) is int and repository[k] >= 0 for k in ("device", "inode")))
    receipt = body["receipt"]
    if receipt is not None:
        _repository_require(type(receipt) is dict and set(receipt) == {"quiescent", "survivors", "cleanup_error", "cleanup_status"})
        _repository_require(receipt["quiescent"] is None or type(receipt["quiescent"]) is bool)
        _repository_require(receipt["survivors"] is None or type(receipt["survivors"]) is int and 0 <= receipt["survivors"] <= 65536)
        _repository_require(type(receipt["cleanup_error"]) is bool)
        _repository_require(receipt["cleanup_status"] in {None, "clean", "term", "kill", "incomplete"})
        _repository_require(receipt["quiescent"] is not True or receipt["survivors"] == 0)
    if phase == "finished" and body["complete"]:
        _repository_require(body["consumed"] and receipt is not None and receipt["quiescent"] is True
            and receipt["survivors"] == 0 and not receipt["cleanup_error"]
            and receipt["cleanup_status"] in {"clean", "term", "kill"})
    if body["cause"] is not None:
        from runtime.orchestrator.launch_refusals import validate_preparation_cause
        validate_preparation_cause(body["cause"])
        _repository_require(body["cause"]["stage"] == "repository_pull")
        if "returncode" in body["cause"]:
            _repository_require(body["cause"]["returncode"] == body["returncode"])
        if "refresh_probe" in body["cause"]:
            _repository_require(body["cause"]["refresh_probe"] == body["probe"])
    inventory = body["inventory"]
    if inventory is not None:
        _repository_require(type(inventory) is dict and set(inventory) == {"intervals", "retained", "outer_closed"})
        _repository_require(type(inventory["outer_closed"]) is bool and type(inventory["intervals"]) is list
            and len(inventory["intervals"]) <= 128 and type(inventory["retained"]) is list and len(inventory["retained"]) <= 128)
        for interval in inventory["intervals"]:
            _repository_require(type(interval) is dict and set(interval) == {"id", "kind", "closed", "failed"}
                and interval["kind"] in {"native", "scratch"}
                and type(interval["id"]) is int and interval["id"] >= 0
                and type(interval["closed"]) is bool and type(interval["failed"]) is bool)
        for effect in inventory["retained"]:
            _repository_require(type(effect) is dict and set(effect) == {"path", "disposition", "receipt"}
                and type(effect["path"]) is str and 0 < len(effect["path"]) <= 4096 and "\0" not in effect["path"]
                and effect["disposition"] == "retained" and type(effect["receipt"]) is str
                and re.fullmatch(r"[a-f0-9]{64}", effect["receipt"]) is not None)
    if phase == "outer_closed" and body["complete"]:
        _repository_require(inventory is not None and inventory["outer_closed"]
            and all(v["closed"] and not v["failed"] for v in inventory["intervals"])
            and [v["id"] for v in inventory["intervals"]] == list(range(len(inventory["intervals"]))))
    _repository_require(len(json.dumps(body, ensure_ascii=False).encode()) <= 16384, "evidence_unavailable", 503)


def repository_preparation_closed(events: list[dict]) -> bool:
    """Validate any prefix; only coherent original-command proof can close it.

    Consumed/finished records historically omit identity pins. Such omissions
    remain supported; supplied pins must equal the ORIGINAL started event and
    cannot supply an identity fact that was missing at start.
    """
    _repository_require(type(events) is list and len(events) <= 512)
    requests, returned, outer = {}, False, False
    worker_seen, outer_seen = False, False
    for ordinal, event in enumerate(events):
        validate_repository_preparation_event(event)
        _repository_require(event["sequence"] == ordinal)
        if ordinal == 0:
            _repository_require(event["phase"] == "opened")
        else:
            _repository_require(events[ordinal-1]["phase"] != "closed"
                and all(event[k] == events[0][k] for k in ("owner", "repository", "obligation")))
        phase, request = event["phase"], event["request_ref"]
        if phase == "opened":
            _repository_require(ordinal == 0)
        elif phase == "intent":
            _repository_require(not worker_seen)
            _repository_require(request is not None and request not in requests)
            _repository_require(all(v[-1]["phase"] in {"finished", "not_admitted"} for v in requests.values()))
            requests[request] = [event]
        elif phase == "not_admitted":
            _repository_require(not worker_seen and request in requests and requests[request][-1]["phase"] == "intent")
            _repository_require(all(event[k] == requests[request][0][k] for k in ("command", "probe")))
            requests[request].append(event)
        elif phase in {"attempted", "started", "consumed", "finished"}:
            _repository_require(not worker_seen and request in requests)
            prior = requests[request][-1]
            expected = {"attempted": "intent", "started": "attempted", "consumed": "started", "finished": "consumed"}[phase]
            _repository_require((prior["phase"] == expected or phase == "finished" and prior["phase"] in {"attempted", "started"})
                and all(event[k] == requests[request][0][k] for k in ("command", "probe")))
            started = next((v for v in requests[request] if v["phase"] == "started"), None)
            consumed = next((v for v in requests[request] if v["phase"] == "consumed"), None)
            if phase in {"consumed", "finished"}:
                _repository_require(event["started"] == (started is not None))
                for key in ("handle_ref", "pid", "start_pin"):
                    if event[key] is not None:
                        _repository_require(started is not None and event[key] == started[key])
            if phase == "finished":
                _repository_require(event["consumed"] == (consumed is not None))
                if consumed is not None:
                    _repository_require(all(event[k] == consumed[k] for k in
                        ("returncode", "capture_complete", "capture_truncated")))
                    if event["cause"] is not None and consumed["cause"] is not None:
                        _repository_require(event["cause"] == consumed["cause"])
            requests[request].append(event)
        elif phase == "worker_returned":
            _repository_require(not worker_seen)
            worker_seen = True
            returned = event["complete"]
            if returned:
                _repository_require(all(v[-1]["phase"] in {"finished", "not_admitted"}
                    and v[-1]["complete"] for v in requests.values()))
        elif phase == "outer_closed":
            _repository_require(not outer_seen and worker_seen)
            outer_seen = True
            outer = event["complete"]
        elif phase == "closed":
            _repository_require(worker_seen and outer_seen)
    complete = bool(returned and outer and requests)
    for phases in requests.values():
        end = phases[-1]
        receipt = end["receipt"]
        if len(phases) == 2 and end["phase"] == "not_admitted":
            continue
        complete &= bool(len(phases) == 5 and end["phase"] == "finished" and end["complete"]
            and end["consumed"] and phases[3]["consumed"] and phases[3]["returncode"] == end["returncode"]
            and phases[2]["pid"] is not None and phases[2]["handle_ref"] is not None and phases[2]["start_pin"] is not None
            and receipt is not None and receipt["quiescent"] is True and receipt["survivors"] == 0
            and not receipt["cleanup_error"] and receipt["cleanup_status"] in {"clean", "term", "kill"})
    if events and events[-1]["phase"] == "closed":
        _repository_require(complete, "unresolved_preparation")
    return complete


def _decode_task_result_row(row: sqlite3.Row | dict[str, Any], *, for_display: bool = False) -> dict:
    """Authority and cleanup reads stay strict. Only detail can show an unknown list."""
    decoded = dict(row)
    for key in ("risks_flagged", "waiting_on_job_ids"):
        if decoded.get(key):
            try:
                decoded[key] = json.loads(decoded[key])
            except (ValueError, RecursionError):
                if not for_display:
                    raise
                decoded[key] = None
    return decoded


def _recall_job_ids(raw: str | None) -> list[str] | None:
    """THR-358 read-only projection of ``tasks.blocked_on_job_ids``."""
    if not raw:
        return None
    try:
        ids = json.loads(raw)
    except (TypeError, ValueError):
        return None
    if isinstance(ids, list) and ids and all(isinstance(j, str) and j for j in ids):
        return ids
    return None


class TasksMixin:
    def repository_preparation_history_uncommitted(self, scope: str) -> list[dict]:
        """Bounded whole scoped stream; sentinel/invalid bytes refuse, never truncate."""
        with closing(self._conn.execute("SELECT id,agent,CASE WHEN typeof(payload)='text' AND "
            "length(CAST(payload AS BLOB))<=16384 THEN payload END AS payload FROM audit_log "
            "WHERE task_id=? AND action='repository_preparation' ORDER BY id LIMIT 4097", (scope,))) as rows:
            history, streams, total = [], {}, 0
            complete_streams = {}
            owners, requests = {}, set()
            for row in rows:
                _repository_require(len(history) < 4096 and type(row["payload"]) is str, "evidence_unavailable", 503)
                raw = row["payload"]
                total += len(raw.encode())
                _repository_require(total <= 2*1024*1024, "evidence_unavailable", 503)
                def unique(pairs):
                    result = {}
                    for key, value in pairs:
                        _repository_require(key not in result)
                        result[key] = value
                    return result
                try:
                    event = json.loads(raw, object_pairs_hook=unique)
                    validate_repository_preparation_event(event)
                except (ValueError, TypeError, RecursionError, KeyError):
                    raise RepositoryPreparationError("conflicting_history") from None
                _repository_require(event["owner"]["scope"] == scope and event["owner"]["agent"] == row["agent"])
                if event["phase"] == "intent":
                    _repository_require(event["request_ref"] not in requests)
                    requests.add(event["request_ref"])
                owner_key = (event["owner"]["invocation_id"], event["owner"]["attempt_id"])
                if owner_key in owners:
                    _repository_require(owners[owner_key] == event["owner"])
                owners[owner_key] = event["owner"]
                key = event["obligation"]
                previous = streams.get(key)
                if previous is None:
                    _repository_require(event["sequence"] == 0 and event["phase"] == "opened")
                else:
                    _repository_require(event["sequence"] == previous["sequence"]+1 and event["owner"] == previous["owner"]
                        and event["repository"] == previous["repository"] and previous["phase"] != "closed")
                streams[key] = event
                complete_streams.setdefault(key, []).append(event)
                history.append({"id": row["id"], "event": event})
        for stream in complete_streams.values():
            repository_preparation_closed(stream)
        return history

    def append_repository_preparation_uncommitted(self, body: dict) -> int:
        validate_repository_preparation_event(body)
        history = self.repository_preparation_history_uncommitted(body["owner"]["scope"])
        if body["phase"] == "intent":
            _repository_require(all(v["event"]["request_ref"] != body["request_ref"] for v in history))
        same = [row["event"] for row in history if row["event"]["obligation"] == body["obligation"]]
        _repository_require(body["sequence"] == len(same))
        if same:
            _repository_require(body["owner"] == same[0]["owner"] and body["repository"] == same[0]["repository"]
                and same[-1]["phase"] != "closed")
        else:
            _repository_require(body["phase"] == "opened")
        positive = repository_preparation_closed(same+[body])
        if body["phase"] == "closed":
            _repository_require(positive, "unresolved_preparation")
        _repository_require(len(history) < 4096, "evidence_unavailable", 503)
        return self.insert_audit_log_uncommitted(body["owner"]["scope"], body["owner"]["agent"],
            "repository_preparation", body)

    def repository_preparation_snapshot_uncommitted(self, task_id: str, invocation_id=None, attempt_id=None) -> dict:
        explicit_owner = invocation_id is not None or attempt_id is not None
        task = self.get_task(task_id)
        _repository_require(task is not None, "unknown_task", 404)
        history = self.repository_preparation_history_uncommitted(task_id)
        _repository_require(all(v["event"]["owner"]["kind"] == "task" for v in history))
        # Older optional first-cause records retain their literal interpretation.
        rows = self._conn.execute("SELECT id,payload FROM audit_log WHERE task_id=? "
            "AND action='task_native_launch_boundary' ORDER BY id DESC LIMIT 129", (task_id,)).fetchall()
        _repository_require(len(rows) <= 128, "evidence_unavailable", 503)
        native = []
        for row in rows:
            _repository_require(type(row["payload"]) is str and len(row["payload"].encode()) <= 8192,
                "evidence_unavailable", 503)
            try:
                native.append(json.loads(row["payload"]))
            except (ValueError, TypeError, RecursionError):
                raise RepositoryPreparationError("conflicting_history") from None
        if invocation_id is None:
            selected = history[-1]["event"]["owner"] if history else next((v for v in native
                if type(v) is dict and type(v.get("invocation_id")) is str and type(v.get("attempt_id")) is str), None)
            if selected is not None:
                invocation_id, attempt_id = selected["invocation_id"], selected["attempt_id"]
        events = [v["event"] for v in history if (v["event"]["owner"]["invocation_id"],
            v["event"]["owner"]["attempt_id"]) == (invocation_id, attempt_id)]
        if explicit_owner:
            authenticated = bool(events) or any(type(v) is dict and v.get("kind") == "refused"
                and v.get("invocation_id") == invocation_id and v.get("attempt_id") == attempt_id
                and type(v.get("first_cause")) is dict and v["first_cause"].get("stage") == "repository_pull"
                for v in native)
            _repository_require(authenticated, "unrecognized_scope", 422)
        owner = events[0]["owner"] if events else None
        cause = next((v.get("first_cause") for v in native if type(v) is dict
            and v.get("invocation_id") == invocation_id and v.get("attempt_id") == attempt_id), None)
        cause = next((v["cause"] for v in events if v["cause"] is not None), cause)
        if cause is not None:
            from runtime.orchestrator.launch_refusals import validate_preparation_cause
            validate_preparation_cause(cause)
        streams = {}
        for event in events:
            streams.setdefault(event["obligation"], []).append(event)
        missing = []
        if not owner:
            missing.extend(["original_tuple", "original_children", "original_receipts", "earlier_effects",
                "worker_return", "outer_intervals", "original_source_boot"])
        elif not streams or any(not repository_preparation_closed(v) or v[-1]["phase"] != "closed" for v in streams.values()):
            missing.append("complete_native_preparation")
        store = getattr(self, "_task_pause_store", None)
        live = None if store is None else store._live.get(invocation_id)
        from runtime.orchestrator.task_pause import TaskInvocation
        if type(live) is not TaskInvocation or live.refusal_attempt_id != attempt_id:
            live = None
            missing.append("original_owner")
        elif live.launch_observed or live.attempt_committed:
            missing.append("conflicting_started")
        elif getattr(live, "_repository_worker_active", False):
            missing.append("active_worker")
        elif getattr(live, "_repository_completion_active", False):
            missing.append("active_preparation")
        if live is not None and live.move_reservation.cleanup_failed:
            missing.append("native_cleanup_uncertainty")
        if live is not None and not all(live.move_reservation.repository_obligations.values()):
            missing.append("unsettled_obligation")
        if live is not None and streams:
            current_intervals = getattr(live, "_repository_effect_intervals", None)
            inventories = [e["inventory"] for e in events if e["phase"] == "outer_closed"]
            if (not inventories or inventories[-1]["intervals"] != current_intervals
                    or any(not v["closed"] or v["failed"] for v in current_intervals)):
                missing.append("outer_intervals")
        pause = None if store is None else store.row_uncommitted(store.root_uncommitted(task_id)["id"])
        if pause is None:
            missing.append("pause_control")
        elif pause["held"]:
            missing.append("held")
        # Digest binds raw historical bytes plus current native business/control
        # state; it is not evidence of process absence or a new-owner grant.
        state = {"task": dict(self._conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()),
            "history": history, "native": native, "pause": pause,
            "live": None if live is None else {"invocation": live.identity, "attempt": live.refusal_attempt_id,
                "worker": getattr(live, "_repository_worker_active", False),
                "completion": getattr(live, "_repository_completion_active", False),
                "intervals": getattr(live, "_repository_effect_intervals", None),
                "obligations": sorted(live.move_reservation.repository_obligations.items()),
                "unknown": live.move_reservation.cleanup_failed}}
        digest = hashlib.sha256(json.dumps(state, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
        return {"version": 1, "task_id": task_id, "invocation_id": invocation_id, "attempt_id": attempt_id,
            "owner": owner, "state_digest": digest, "eligible": not missing, "missing_predicates": missing,
            "first_cause": cause, "committed": False}

    def repository_preparation_operation_uncommitted(self, task_id: str, body: dict):
        import re
        from runtime.orchestrator.launch_refusals import validate_preparation_cause
        rows = self._conn.execute("SELECT id,agent,payload FROM audit_log WHERE task_id=? "
            "AND action='repository_preparation_reconciliation' ORDER BY id LIMIT 129", (task_id,)).fetchall()
        _repository_require(len(rows) <= 128, "evidence_unavailable", 503)
        matches = []
        for row in rows:
            _repository_require(row["agent"] == "founder" and type(row["payload"]) is str
                and len(row["payload"].encode()) <= 16384, "evidence_unavailable", 503)
            def unique(pairs):
                value = {}
                for key, item in pairs:
                    _repository_require(key not in value)
                    value[key] = item
                return value
            try:
                saved = json.loads(row["payload"], object_pairs_hook=unique)
                _repository_require(type(saved) is dict and set(saved) == {"command", "response"})
                command = repository_preparation_command(json.dumps(saved["command"]).encode())
                response = saved["response"]
                _repository_require(type(response) is dict and set(response) == {"version", "task_id", "invocation_id",
                    "attempt_id", "owner", "state_digest", "eligible", "missing_predicates", "first_cause", "committed", "code"})
                _repository_require(type(response["version"]) is int and response["version"] == 1
                    and response["task_id"] == task_id and response["invocation_id"] == command["invocation_id"]
                    and response["attempt_id"] == command["attempt_id"] and response["state_digest"] == command["expected_state_digest"]
                    and re.fullmatch(r"[a-f0-9]{64}", response["state_digest"]) is not None
                    and type(response["committed"]) is bool and type(response["eligible"]) is bool
                    and type(response["missing_predicates"]) is list and len(response["missing_predicates"]) <= 16
                    and all(v in {"original_tuple", "original_children", "original_receipts", "earlier_effects",
                        "worker_return", "outer_intervals", "original_source_boot", "complete_native_preparation",
                        "original_owner", "conflicting_started", "active_worker", "active_preparation", "native_cleanup_uncertainty", "unsettled_obligation", "pause_control", "held"}
                        for v in response["missing_predicates"]))
                if response["owner"] is not None:
                    validate_repository_preparation_owner(response["owner"])
                    _repository_require(response["owner"]["kind"] == "task" and response["owner"]["scope"] == task_id
                        and response["owner"]["invocation_id"] == command["invocation_id"]
                        and response["owner"]["attempt_id"] == command["attempt_id"])
                if response["first_cause"] is not None:
                    validate_preparation_cause(response["first_cause"])
                _repository_require(response["code"] in {None, "original_owner_unavailable", "held", "active_owner",
                    "unresolved_preparation", "stale_state"} and response["committed"] == (response["code"] is None))
                if response["committed"]:
                    _repository_require(response["eligible"] and not response["missing_predicates"])
                    history = self.repository_preparation_history_uncommitted(task_id)
                    streams = {}
                    for fact in history:
                        event = fact["event"]
                        if fact["id"] < row["id"] and event["owner"] == response["owner"]:
                            streams.setdefault(event["obligation"], []).append(event)
                    _repository_require(bool(streams) and all(repository_preparation_closed(v)
                        and v[-1]["phase"] == "closed" for v in streams.values()))
                if command["operation_key"] == body["operation_key"]:
                    _repository_require(command == body, "conflicting_history")
                    matches.append(response)
            except (ValueError, TypeError, KeyError, RecursionError):
                raise RepositoryPreparationError("conflicting_history") from None
        _repository_require(len(matches) <= 1)
        return matches[0] if matches else None

    def terminal_worktree_audit_high_watermark(self) -> int:
        row = self._conn.execute('SELECT COALESCE(MAX(id),0) FROM audit_log').fetchone()
        return row[0]

    def terminal_worktree_task_projection(self, task_id: str) -> dict | None:
        """Caller holds the bounded RLock; small immutable owner projection."""
        row = self._conn.execute(
            "SELECT id,parent_task_id,assigned_agent,status,created_at,updated_at,"
            "completed_at,current_session_id,orchestration_step_count,executor_pid "
            "FROM tasks WHERE id=?", (task_id,),
        ).fetchone()
        return None if row is None else dict(row)

    def terminal_worktree_children_page(self, parent: str, cursor: tuple[str, str] | None) -> list[dict]:
        """Raw keyset page plus sentinel; no supersession/revisit membership."""
        if cursor is None:
            rows = self._conn.execute(
                "SELECT id,parent_task_id,assigned_agent,status,created_at,updated_at,"
                "completed_at,current_session_id,orchestration_step_count,executor_pid "
                "FROM tasks WHERE parent_task_id=? ORDER BY created_at,id LIMIT 65", (parent,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT id,parent_task_id,assigned_agent,status,created_at,updated_at,"
                "completed_at,current_session_id,orchestration_step_count,executor_pid "
                "FROM tasks WHERE parent_task_id=? AND (created_at,id)>(?,?) "
                "ORDER BY created_at,id LIMIT 65", (parent, *cursor),
            ).fetchall()
        return [dict(row) for row in rows]

    def terminal_worktree_raw_audit(self, task_id: str) -> list[dict]:
        """Bound BEFORE action filtering/JSON decoding; caller owns RLock.

        Inspect raw lengths first so oversized stored payloads are never copied
        into Python. Both pages use the same task index and integer cursor.
        """
        lengths = self._conn.execute(
            "SELECT id,COALESCE(length(CAST(payload AS BLOB)),0) AS payload_bytes "
            "FROM audit_log WHERE task_id=? ORDER BY id DESC LIMIT 65", (task_id,),
        ).fetchall()
        if len(lengths) > 64 or sum(row['payload_bytes'] for row in lengths) > 262144:
            raise ValueError("prior_audit_closure_incomplete")
        rows = self._conn.execute(
            "SELECT id,task_id,agent,action,payload,timestamp FROM audit_log "
            "WHERE task_id=? ORDER BY id DESC LIMIT 65", (task_id,),
        ).fetchall()
        if [row['id'] for row in rows] != [row['id'] for row in lengths]:
            raise ValueError('prior_audit_changed')
        return [dict(row) for row in rows]

    def append_terminal_worktree_audit(self, task_id: str, agent: str, action: str, payload: dict) -> int:
        """Caller owns RLock; isolate only this cleanup append's transaction.

        Refuse pre-existing ownership. On a failed insert/commit, roll back
        only our still-uncommitted append so it cannot strand the shared
        connection or be committed by an unrelated terminal/report writer.
        A possibly committed row remains untouched and never permits retry.
        """
        if self._conn.in_transaction:
            raise ValueError('cleanup_audit_transaction_owned')
        try:
            return self.insert_audit_log(task_id, agent, action, payload)
        except BaseException:
            if self._conn.in_transaction:
                self._conn.rollback()
            raise

    def admit_terminal_worktree_root(self, transition: dict) -> tuple[str, int | None]:
        """Atomic raw history lookup + existing append-only committed start.

        No independent locking: the root owner first acquires the existing
        RLock with its shared allowance. Mutable task timestamps are provenance,
        never the event key. A prior interrupted start never authorizes retry.
        """
        if self._conn.in_transaction:
            return 'transaction_owned', None
        root = transition['after']
        current = self.terminal_worktree_task_projection(root['id'])
        if (current is None or current['created_at'] != root['created_at']
                or current['parent_task_id'] is not None or current['status'] != root['status']):
            return 'owner_changed', None
        rows = self.terminal_worktree_raw_audit(root['id'])
        starts, finishes = [], []
        for row in rows:
            if row['action'] not in ('root_worktree_reconciliation_started', 'root_worktree_reconciliation_finished'):
                continue
            payload = json.loads(row['payload'])
            if not isinstance(payload, dict) or payload.get('root_created_at') != root['created_at']:
                raise ValueError('root_receipt_identity_ambiguous')
            if row['action'] == 'root_worktree_reconciliation_started':
                if payload.get('transition', {}).get('after', {}).get('status') != root['status']:
                    raise ValueError('root_episode_conflict')
                starts.append(row)
            else:
                finishes.append((row, payload))
        if starts:
            if len(starts) != 1 or len(finishes) > 1:
                raise ValueError('root_receipts_ambiguous')
            event = starts[0]['id']
            if finishes and (finishes[0][1].get('event_id') != event or finishes[0][0]['id'] <= event):
                raise ValueError('root_receipt_identity_ambiguous')
            return ('replayed_finished' if finishes else 'interrupted_unknown'), event
        if finishes:
            raise ValueError('root_start_missing')
        if (transition['before']['status'] in ('completed', 'failed', 'cancelled', 'superseded')
                or any(current[key] != root[key] for key in
                       ('id', 'created_at', 'parent_task_id', 'assigned_agent', 'current_session_id', 'orchestration_step_count', 'status'))):
            return 'original_owner_unavailable', None
        event = self.append_terminal_worktree_audit(root['id'], root['assigned_agent'] or 'orchestrator',
            'root_worktree_reconciliation_started',
            {'root_created_at': root['created_at'], 'transition': transition})
        return 'admitted', event

    def terminal_worktree_protection(self, task_id: str) -> dict:
        """Bounded SELECT-only forward edges/jobs/recovery/intent projection.

        Edges protect only. They cannot contribute candidates to parent trees.
        Raw legacy audit successor evidence remains bounded and conservative.
        """
        audit = self.terminal_worktree_raw_audit(task_id)
        successors = set()
        for row in audit:
            if row['action'] == 'escalation_superseded':
                payload = json.loads(row['payload'])
                value = payload.get('successor_root') if isinstance(payload, dict) else None
                if not isinstance(value, str) or not value:
                    raise ValueError('successor_audit_ambiguous')
                successors.add(value)
        manager = self._conn.execute(
            'SELECT successor_task_id FROM manager_supersessions WHERE predecessor_task_id=? LIMIT 65',
            (task_id,),
        ).fetchall()
        revisit = self._conn.execute('SELECT id FROM tasks WHERE revisit_of_task_id=? ORDER BY id LIMIT 65',
                                     (task_id,)).fetchall()
        if len(manager) > 64 or len(revisit) > 64:
            raise ValueError('successor_projection_incomplete')
        successors.update(row[0] for row in manager)
        successors.update(row[0] for row in revisit)
        # Existing edges have different authenticated meanings. Any forward
        # reuse relationship conservatively holds the predecessor tree; no
        # note/title heuristic or optimistic ancestry reinterpretation.
        related = []
        for identity in sorted(successors):
            current = self.terminal_worktree_task_projection(identity)
            if current is None:
                raise ValueError('successor_owner_missing')
            related.append(current)
        jobs = self._conn.execute('SELECT id,status,cwd_resolved,finished_at FROM jobs WHERE task_id=? ORDER BY id LIMIT 65',
                                  (task_id,)).fetchall()
        recoveries = self._conn.execute('SELECT state,settled_at FROM task_completion_recoveries WHERE task_id=? LIMIT 65',
                                        (task_id,)).fetchall()
        if len(jobs) > 64 or len(recoveries) > 64:
            raise ValueError('work_projection_incomplete')
        intents = []
        if self._conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='workflow_draft_dispatch_intents'").fetchone():
            rows = self._conn.execute('SELECT state,host_launch_started FROM workflow_draft_dispatch_intents WHERE task_id=? LIMIT 65',
                                       (task_id,)).fetchall()
            if len(rows) > 64:
                raise ValueError('workflow_projection_incomplete')
            intents = [dict(row) for row in rows]
        if self._conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='workflow_request_task_bridges'").fetchone():
            reviews = self._conn.execute(
                'SELECT o.state,o.host_launch_started FROM workflow_request_task_bridges b '
                'JOIN workflow_dispatch_outbox o ON o.operation_id=b.operation_id WHERE b.task_id=? LIMIT 65',
                (task_id,),
            ).fetchall()
            if len(reviews) > 64:
                raise ValueError('review_projection_incomplete')
            intents.extend(dict(row) for row in reviews)
        return dict(successors=related, jobs=[dict(row) for row in jobs],
                    recoveries=[dict(row) for row in recoveries], intents=intents)

    def insert_revisit_task_uncommitted(self, task: TaskRecord) -> None:
        """Check live successors, including through terminal intermediates, in the link writer."""
        if not self._conn.in_transaction:
            raise RuntimeError("revisit requires an owned writer")
        if task.parent_task_id is not None or task.revisit_of_task_id is None:
            raise ValueError("founder revisit requires a root with a predecessor")
        live = self.execute(
            """WITH RECURSIVE successors(id) AS (
                   SELECT id FROM tasks WHERE revisit_of_task_id = ?
                   UNION
                   SELECT t.id FROM tasks t JOIN successors s
                     ON t.revisit_of_task_id = s.id
               )
               SELECT id, status FROM tasks WHERE id IN successors AND id != ?
                 AND status NOT IN ('completed', 'failed', 'cancelled', 'superseded')
               LIMIT 1""",
            (task.revisit_of_task_id, task.revisit_of_task_id),
        ).fetchone()
        if live is not None:
            raise RevisitSuccessorLive(live["id"], live["status"])
        self._insert_task_uncommitted(task)

    @_task_move_admission
    @_synchronized
    def insert_task(self, task: TaskRecord | Callable[[], TaskRecord], *, record_empty_admission: bool = False) -> TaskRecord:
        began = not self._conn.in_transaction
        if began:
            self._conn.execute("BEGIN IMMEDIATE")
        try:
            task = task() if callable(task) else task
            self._insert_task_uncommitted(task)
            if record_empty_admission:
                write_initial_attributes_uncommitted(self, task.id, {}, actor_id="daemon", actor_kind="system")
            self._conn.commit()
            return task
        except BaseException:
            if began:
                self._conn.rollback()
            raise

    def _insert_task_uncommitted(self, task: TaskRecord, *, ownership: tuple[str, str] | None = None) -> None:
        """Insert through the caller-owned synchronized transaction.

        The ordinary wrapper deliberately retains its self-commit boundary,
        including when the caller already opened a transaction. Workflow
        admission owns the lock, writer reservation and entire graph commit.
        """
        self._insert_task_row_uncommitted(task, ownership=ownership)

    def _insert_task_row_uncommitted(self, task: TaskRecord, *, ownership: tuple[str, str] | None = None,
                                     record_empty_admission: bool = False) -> None:
        """Private row primitive for a prechecked, caller-owned graph writer.

        Ordinary callers use _insert_task_uncommitted; PR-3a removes its move guard.
        Coding prechecks its complete prospective graph before inserting pins,
        so it never tries to classify a half-built cyclic workflow graph.
        """
        if not self._conn.in_transaction:
            raise RuntimeError('task row insertion requires an owned transaction')
        params = (
            task.id,
            task.status.value,
            task.assigned_agent,
            task.team,
            task.brief,
            task.revision_count,
            task.created_at.isoformat(),
            task.updated_at.isoformat(),
            task.completed_at.isoformat() if task.completed_at else None,
            task.parent_task_id,
            task.revisit_of_task_id,
            task.dispatched_from_thread_id,
            task.block_kind.value if task.block_kind else None,
            task.note,
            task.orchestration_step_count,
            task.session_timeout_seconds,
            task.model_override, task.reasoning_effort_override, task.override_source,
            task.task_type,
            task.active_fanout,
            task.current_session_id,
            task.zombie_flagged_at.isoformat() if task.zombie_flagged_at else None,
        )
        self._conn.execute(
            """INSERT INTO tasks (id, status, assigned_agent, team, brief,
               revision_count, created_at, updated_at, completed_at, parent_task_id,
               revisit_of_task_id, dispatched_from_thread_id,
               block_kind, note,
               orchestration_step_count, session_timeout_seconds,
               model_override, reasoning_effort_override, override_source, task_type, active_fanout,
               current_session_id, zombie_flagged_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            params,
        )
        self._insert_task_owner_uncommitted(task.id, ownership=ownership)
        self._record_task_overrides_uncommitted(task)
        if record_empty_admission:
            write_initial_attributes_uncommitted(self, task.id, {}, actor_id="daemon", actor_kind="system")

    def _record_task_overrides_uncommitted(self, task: TaskRecord) -> None:
        from runtime.orchestrator.task_selection import override_fields
        fields = override_fields(task)
        if fields:
            self.insert_audit_log_uncommitted(
                task.id, task.override_source or "manager", "task_created", fields,
            )

    def _insert_task_owner_uncommitted(self, task_id: str, *, ownership: tuple[str, str] | None = None) -> None:
        from runtime.infrastructure.workflow_task_ownership import insert_owner_uncommitted
        insert_owner_uncommitted(self, task_id, ownership=ownership)
        # Every native INSERT uses this primitive. A sequential carrier is
        # structural, even before its run row is inserted later in this writer.
        if ownership is None or ownership[0] != 'seq_carrier':
            child = self._conn.execute('SELECT parent_task_id FROM tasks WHERE id=?', (task_id,)).fetchone()
            if child is not None and child[0] is not None:
                self._refresh_chain_child_uncommitted(child[0], candidate_id=task_id)

    def _refresh_chain_child_uncommitted(self, parent_id: str, *, candidate_id: str | None = None) -> None:
        """Keep the native join pointer with main's newest ordinary child.

        Ordinary insertion, retries and recovery share this writer. Existing
        pointers permit a point comparison; pre-version chains and the explicit
        chain setter use main's historical selection once when written.
        """
        if not self._conn.in_transaction:
            raise RuntimeError('chain child update requires an owned transaction')
        parent = self._conn.execute('SELECT active_chain FROM tasks WHERE id=?', (parent_id,)).fetchone()
        if parent is None or parent[0] is None:
            return
        try:
            chain = json.loads(parent[0])
        except (ValueError, TypeError):
            return  # Preserve the native writer's historical malformed-state behavior.
        if type(chain) is not dict:
            return
        has_runs = self._conn.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='workflow_seq_runs'").fetchone() is not None
        ordinary = (' AND NOT EXISTS (SELECT 1 FROM workflow_seq_runs r WHERE r.carrier_task_id=tasks.id)'
                    if has_runs else '')
        current = chain.get('current_child_id')
        chosen = None
        if candidate_id is not None and type(current) is str:
            previous = self._conn.execute('SELECT id,created_at,rowid FROM tasks WHERE id=? AND parent_task_id=?' + ordinary,
                (current, parent_id)).fetchone()
            candidate = self._conn.execute('SELECT id,created_at,rowid FROM tasks WHERE id=? AND parent_task_id=?' + ordinary,
                (candidate_id, parent_id)).fetchone()
            if previous is not None and candidate is not None:
                chosen = max((previous, candidate), key=lambda row: (row[1], row[2]))[0]
        if chosen is None:
            latest = self._conn.execute('SELECT id FROM tasks WHERE parent_task_id=?' + ordinary +
                ' ORDER BY created_at DESC,rowid DESC LIMIT 1', (parent_id,)).fetchone()
            chosen = latest[0] if latest else None
        if chosen is None:
            chain.pop('current_child_id', None)
        else:
            chain['current_child_id'] = chosen
        if chain != json.loads(parent[0]):
            self._conn.execute('UPDATE tasks SET active_chain=? WHERE id=?', (json.dumps(chain), parent_id))

    @_synchronized
    def get_task(self, task_id: str) -> TaskRecord | None:
        row = self._conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            return None
        return TaskRecord(
            id=row["id"],
            status=row["status"],
            assigned_agent=row["assigned_agent"],
            team=row["team"],
            brief=row["brief"],
            revision_count=row["revision_count"],
            created_at=row["created_at"],
            updated_at=row["updated_at"],
            completed_at=row["completed_at"],
            parent_task_id=row["parent_task_id"],
            revisit_of_task_id=row["revisit_of_task_id"],
            dispatched_from_thread_id=row["dispatched_from_thread_id"],
            block_kind=row["block_kind"],
            blocked_on_job_ids=row["blocked_on_job_ids"],
            active_chain=row["active_chain"],
            active_fanout=row["active_fanout"],
            note=row["note"],
            orchestration_step_count=row["orchestration_step_count"] or 0,
            final_output_dir=row["final_output_dir"],
            cancelled_at=row["cancelled_at"],
            last_heartbeat=row["last_heartbeat"],
            session_timeout_seconds=row["session_timeout_seconds"],
            model_override=row["model_override"],
            reasoning_effort_override=row["reasoning_effort_override"],
            override_source=row["override_source"],
            task_type=row["task_type"],
            executor_pid=row["executor_pid"],
            current_session_id=row["current_session_id"],
            zombie_flagged_at=row["zombie_flagged_at"],
        )

    @_synchronized
    def list_cleanup_task_census(
        self, *, assigned_agent: str, limit: int, before_task_id: str | None = None,
    ) -> list[dict]:
        """Only the fields consumed by cleanup; no full brief/notes or tree joins."""
        if not assigned_agent or not 1 <= limit <= 1000:
            raise ValueError("cleanup_census_invalid_filter_or_limit")
        params: list = [assigned_agent]
        before = ""
        if before_task_id is not None:
            cursor = self._conn.execute(
                "SELECT created_at FROM tasks WHERE id = ? AND assigned_agent = ?",
                (before_task_id, assigned_agent),
            ).fetchone()
            if cursor is None:
                raise ValueError("cleanup_census_cursor_missing_or_changed")
            before = " AND (created_at, id) < (?, ?)"
            params.extend([cursor["created_at"], before_task_id])
        markers = (
            "HAPPYRANCH SYSTEM WORKSPACE CLEANUP RUN (manual-dispatch)",
            "HAPPYRANCH SYSTEM WORKSPACE CLEANUP RUN (daemon-triggered)",
        )
        # Four extra UTF-8 bytes distinguish an exact marker from a longer
        # first line and preserve all splitlines boundaries. BLOB substr keeps
        # embedded NULs (TEXT substr would silently misclassify marker+NUL).
        rows = self._conn.execute(
            "SELECT id AS task_id, assigned_agent, status, completed_at, "
            f"substr(CAST(brief AS BLOB), 1, {max(map(len, markers)) + 4}) AS marker_prefix "
            f"FROM tasks WHERE assigned_agent = ?{before} "
            "ORDER BY created_at DESC, id DESC LIMIT ?", (*params, limit),
        ).fetchall()
        result = []
        for row in rows:
            data = dict(row)
            lines = (data.pop("marker_prefix") or b"").decode("utf-8", errors="replace").splitlines()
            first = lines[0] if lines else ""
            data["cleanup_marker"] = first if first in markers else ""
            result.append(data)
        return result

    @_synchronized
    def list_tasks(
        self,
        limit: int = 20,
        assigned_agent: str | None = None,
        before_task_id: str | None = None,
        status: TaskStatus | str | None = None,
        block_kind: BlockKind | str | None = None,
        blocked_on_job_id: str | None = None,
    ) -> list[TaskRecord]:
        # Cursor pagination: callers pass the last task_id of the previous page
        # as `before_task_id`; we resolve its created_at and emit the next page
        # using (created_at, id) DESC for a stable tiebreak. `status` and
        # `block_kind` are optional equality filters (read-only backlog queries).
        # `blocked_on_job_id` is a DERIVE filter for the Jobs "if-approved"
        # cascade — finds tasks blocked on a specific job id.
        cursor_created_at: str | None = None
        if before_task_id is not None:
            row = self._conn.execute(
                "SELECT created_at FROM tasks WHERE id = ?", (before_task_id,),
            ).fetchone()
            if row is None:
                return []
            cursor_created_at = row["created_at"]

        # Assemble the WHERE clause dynamically: with four optional filter
        # dimensions (agent, status, block_kind, cursor) an if/elif tree would
        # be 2**4 branches. StrEnum members stringify to their value, so str()
        # accepts both the enum and a raw query-param string.
        conditions: list[str] = []
        params: list = []
        if assigned_agent is not None:
            conditions.append("assigned_agent = ?")
            params.append(assigned_agent)
        if status is not None:
            conditions.append("status = ?")
            params.append(str(status))
        if block_kind is not None:
            conditions.append("block_kind = ?")
            params.append(str(block_kind))
        if blocked_on_job_id is not None:
            # Mirror jobs_runner.py canonic pred: status + block_kind + LIKE.
            # Without the status/block_kind guard a task that was once
            # blocked on JOB-X but is now done/running leaks into the
            # "if approved" cascade. Path B changed the parked carrier
            # from blocked(blocked_on_job) to in_progress(blocked_on_job).
            conditions.append(
                "status = ? AND block_kind = ? AND blocked_on_job_ids LIKE ?"
            )
            params.extend([
                TaskStatus.IN_PROGRESS.value,
                BlockKind.BLOCKED_ON_JOB.value,
                f'%"{blocked_on_job_id}"%',
            ])
        if cursor_created_at is not None:
            conditions.append("(created_at, id) < (?, ?)")
            params.extend([cursor_created_at, before_task_id])
        where = f"WHERE {' AND '.join(conditions)} " if conditions else ""
        params.append(limit)
        rows = self._conn.execute(
            f"SELECT * FROM tasks {where}"
            "ORDER BY created_at DESC, id DESC LIMIT ?",
            tuple(params),
        ).fetchall()
        return [
            TaskRecord(
                id=row["id"],
                status=row["status"],
                assigned_agent=row["assigned_agent"],
                team=row["team"],
                brief=row["brief"],
                revision_count=row["revision_count"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                completed_at=row["completed_at"],
                parent_task_id=row["parent_task_id"],
                revisit_of_task_id=row["revisit_of_task_id"],
                dispatched_from_thread_id=row["dispatched_from_thread_id"],
                block_kind=row["block_kind"],
                blocked_on_job_ids=row["blocked_on_job_ids"],
                note=row["note"],
                orchestration_step_count=row["orchestration_step_count"] or 0,
                final_output_dir=row["final_output_dir"],
                cancelled_at=row["cancelled_at"],
                last_heartbeat=row["last_heartbeat"],
                session_timeout_seconds=row["session_timeout_seconds"],
                model_override=row["model_override"],
                reasoning_effort_override=row["reasoning_effort_override"],
                override_source=row["override_source"],
                task_type=row["task_type"],
                executor_pid=row["executor_pid"],
                current_session_id=row["current_session_id"],
                zombie_flagged_at=row["zombie_flagged_at"],
            )
            for row in rows
        ]

    @_synchronized
    def get_children(self, parent_task_id: str) -> list[str]:
        """Return direct children of a task, ordered by creation time."""
        rows = self._conn.execute(
            "SELECT id FROM tasks WHERE parent_task_id = ? ORDER BY created_at",
            (parent_task_id,),
        ).fetchall()
        return [row["id"] for row in rows]

    @_synchronized
    def get_descendant_task_ids(self, root_task_id: str) -> list[str]:
        """Return all descendant task IDs in the parent_task_id subtree
        (direct children, grandchildren, etc.). Excludes the root itself.

        Uses the same iterative get_children() walk as get_subtree_statuses().
        """
        ids: list[str] = []
        stack = list(self.get_children(root_task_id))
        while stack:
            child_id = stack.pop()
            ids.append(child_id)
            stack.extend(self.get_children(child_id))
        return ids

    # Severity ranking for subtree rollup: lower = worse.
    # escalated is the attention-grabbing worst (genuine founder attention);
    # superseded is the calmest. Under the Path-B stored model
    # (THR-037 Change B) a delegating/parked parent is in_progress (rank 2),
    # so a healthy delegating parent NO LONGER dominates its subtree to amber —
    # only a real escalated (0) or failed (1) descendant pulls the rollup up.
    # cancelled is a deliberate terminal stop with no pending work, so it ranks
    # calmer than completed. The deprecated 'blocked' value is intentionally
    # absent: any lingering blocked row falls to the default rank (99, calmest).
    _SEVERITY_RANK: dict[str, int] = {
        "escalated": 0,
        "failed": 1,
        "in_progress": 2,
        "pending": 3,
        "completed": 4,
        "cancelled": 5,
        "superseded": 6,
    }

    @_synchronized
    def get_subtree_statuses(self, root_task_id: str) -> list[str]:
        """Return the status values of all descendant tasks in the
        parent_task_id subtree (direct children, grandchildren, etc.).

        Walks the tree recursively via get_children(). Excludes the root
        task itself; only descendants are collected. An empty list means the
        root has no children (rollup = the root's own status).

        This is a DERIVE — no schema change; uses existing parent_task_id
        and get_children().
        """
        statuses: list[str] = []
        stack = list(self.get_children(root_task_id))
        while stack:
            child_id = stack.pop()
            child = self.get_task(child_id)
            if child is not None:
                statuses.append(child.status.value)
                stack.extend(self.get_children(child_id))
        return statuses

    def _worst_subtree_status(self, root_status: str, child_statuses: list[str]) -> str:
        """Return the worst status among a root's own status and its
        descendants' statuses.

        The rollup of a singleton subtree is the root's own status (P1: no
        guessed severity). Uses _SEVERITY_RANK — lowest rank wins.
        """
        worst = root_status
        worst_rank = self._SEVERITY_RANK.get(worst, 99)
        for s in child_statuses:
            rank = self._SEVERITY_RANK.get(s, 99)
            if rank < worst_rank:
                worst = s
                worst_rank = rank
        return worst

    def _get_subtree_tasks(self, root_task_id: str) -> list[TaskRecord]:
        """Cycle-safe, iterative parent_task_id descendant snapshot.

        Exact bounds: each reachable descendant id enters ``seen`` once, so the
        walk makes <= D get_task() calls and <= D + 1 get_children() calls and
        holds <= D TaskRecords, where D = reachable descendant count. A
        malformed parent_task_id cycle supplied directly to this private helper
        terminates on ``seen``; it cannot be reached from a NULL-parent
        list_roots root. The iterative walk also avoids recursion limits for
        ordinary deep trees.

        Private helper: left undecorated and called only under an existing
        synchronized public entry (``list_roots``). If ever exposed as a public
        ``Database`` method it must gain ``@_synchronized``.
        """
        seen = {root_task_id}
        out: list[TaskRecord] = []
        stack = list(self.get_children(root_task_id))
        while stack:
            tid = stack.pop()
            if tid in seen:
                continue
            seen.add(tid)
            task = self.get_task(tid)
            if task is None:
                continue
            out.append(task)
            stack.extend(self.get_children(tid))
        return out

    def _current_failed_contributions(
        self,
        desc: list[TaskRecord],
        by_id: dict[str, TaskRecord],
        succ: dict[str, list[str]],
    ) -> set[str]:
        """IDs of FAILED descendants that still contribute ``failed``.

        Mirrors ``run_step._current_unresolved_failed_leaves`` /
        ``_collect_leaf`` on the finite descendant snapshot without importing
        orchestration policy. ``_collect_leaf`` returns a node only at its
        no-successor base case, so across all FAILED seeds the contributing set
        is exactly the reachable terminal FAILED nodes: a FAILED descendant
        with a forward same-parent successor has no unresolved failed leaf of
        its own. A cycle (malformed lineage) is ambiguous, so it fails
        conservative and is KEPT, never silently retired.

        Exact bounds: one iterative colored DFS over the descendant nodes/edges
        is O(D + E) time and O(D) space; every node is colored once and every
        edge examined once. No recursion, so no RecursionError.
        """
        WHITE, GREY, BLACK = 0, 1, 2
        color = dict.fromkeys(by_id, WHITE)
        reaches_cycle: set[str] = set()
        for start in by_id:
            if color[start] != WHITE:
                continue
            color[start] = GREY
            stack = [(start, iter(succ.get(start, ())))]
            while stack:
                node, it = stack[-1]
                advanced = False
                for nxt in it:
                    if color[nxt] == GREY:              # back edge -> cycle
                        reaches_cycle.add(nxt)
                    elif color[nxt] == WHITE:
                        color[nxt] = GREY
                        stack.append((nxt, iter(succ.get(nxt, ()))))
                        advanced = True
                        break
                if advanced:
                    continue
                color[node] = BLACK
                if node in reaches_cycle or any(
                    n in reaches_cycle for n in succ.get(node, ())
                ):
                    reaches_cycle.add(node)             # ancestor of a cycle
                stack.pop()

        return {
            nid
            for nid, task in by_id.items()
            if task.status == TaskStatus.FAILED
            and (not succ.get(nid) or nid in reaches_cycle)
        }

    def _current_severity_rollup(self, root: TaskRecord) -> str:
        """Worst CURRENT status over the root's own status and its
        parent_task_id descendants. Only stale FAILED-descendant contributions
        are removed; every other status (escalated, active, cancelled,
        completed, superseded, legacy) contributes exactly as before.

        Forward links are only ``revisit_of_task_id`` where both endpoints are
        descendants inside this root and the successor shares the
        predecessor's parent. No timestamp or agent is ever consulted (no
        latest-wins). Cancellation removes a predecessor's stale ``failed``
        only because the lineage then has no unresolved failed leaf — never
        because cancellation is successful retirement.

        Private helper: called only under ``list_roots`` (see
        ``_get_subtree_tasks``).
        """
        desc = self._get_subtree_tasks(root.id)
        by_id = {d.id: d for d in desc}
        succ: dict[str, list[str]] = {}
        for d in desc:
            pred = d.revisit_of_task_id
            if (
                pred is not None
                and pred in by_id                              # predecessor is a descendant
                and by_id[pred].parent_task_id == d.parent_task_id   # same parent
            ):
                succ.setdefault(pred, []).append(d.id)
        failed_now = self._current_failed_contributions(desc, by_id, succ)
        current = [
            d.status.value
            for d in desc
            if d.status != TaskStatus.FAILED or d.id in failed_now
        ]
        return self._worst_subtree_status(root.status.value, current)

    def _build_roots_query(
        self, *, projection: str, limit: int, assigned_agent: str | None = None,
        before_task_id: str | None = None, status: TaskStatus | str | None = None,
        block_kind: BlockKind | str | None = None,
        attribute_filters: tuple[AttributeFilter, ...] = (),
    ) -> tuple[str, tuple]:
        """Single selection owner for list and export; caller holds the lock."""
        columns = {"list": "t.*", "export": "t.id,t.brief,t.status,t.assigned_agent,t.created_at"}[projection]
        conditions, params = ["t.parent_task_id IS NULL"], []
        for column, value in (("assigned_agent", assigned_agent), ("status", status), ("block_kind", block_kind)):
            if value is not None:
                conditions.append(f"t.{column} = ?")
                params.append(str(value))
        if before_task_id is not None:
            row = self._conn.execute("SELECT created_at FROM tasks WHERE id = ?", (before_task_id,)).fetchone()
            if row is None:
                conditions.append("0")
            else:
                conditions.append("(t.created_at,t.id) < (?,?)")
                params.extend((row["created_at"], before_task_id))
        if any(f.minimum is not None or f.maximum is not None for f in attribute_filters):
            self._conn.create_function("task_attribute_numeric_range", 3, attribute_numeric_range, deterministic=True)
        for item in attribute_filters:
            probe = ("SELECT 1 FROM task_attribute_values v WHERE v.task_id=t.id "
                     "AND v.definition_id=? AND v.present=1")
            params.append(item.definition_id)
            if item.minimum is not None or item.maximum is not None:
                probe += " AND task_attribute_numeric_range(v.value_json,?,?)"
                params.extend(None if bound is None else json.dumps(bound, allow_nan=False)
                              for bound in (item.minimum, item.maximum))
            conditions.append(("NOT EXISTS" if item.not_set else "EXISTS") + f"({probe})")
        params.append(limit)
        return (f"SELECT {columns} FROM tasks t WHERE {' AND '.join(conditions)} "
                "ORDER BY t.created_at DESC,t.id DESC LIMIT ?", tuple(params))

    def iter_roots_export(self, **filters: Any) -> Iterator[dict]:
        """Compact rows, consumed inside the request's coherent read view."""
        with self._lock:
            query, params = self._build_roots_query(projection="export", **filters)
            cursor = self._conn.execute(query, params)
            try:
                for row in cursor:
                    yield {"task_id": row["id"], "brief_excerpt": row["brief"][:200],
                           "status": row["status"], "assigned_agent": row["assigned_agent"],
                           "created_at": row["created_at"]}
            finally:
                cursor.close()

    @_synchronized
    def list_roots(
        self,
        limit: int = 20,
        assigned_agent: str | None = None,
        before_task_id: str | None = None,
        status: TaskStatus | str | None = None,
        block_kind: BlockKind | str | None = None,
        attribute_filters: tuple[AttributeFilter, ...] = (),
    ) -> list[TaskRecord]:
        """Return root tasks (parent_task_id IS NULL) with cursor pagination,
        same filter parameters as list_tasks(), plus a per-root _severity_rollup.

        The _severity_rollup attribute (str) is the worst CURRENT status among
        the root's own status and its parent_task_id subtree. Only a historical
        FAILED descendant contribution is curated: a FAILED descendant whose
        forward same-parent revisit lineage leaves no unresolved FAILED leaf
        (a COMPLETED/SUPERSEDED/active/cancelled successor, or a malformed
        cycle handled conservatively) no longer dominates. Every other status,
        the root's own severity, and all escalations are preserved; a root
        without children shows its own status. Set as a dynamic attribute on
        the TaskRecord (not a model field — DERIVE, no schema). See
        ``_current_severity_rollup``.
        """
        query, params = self._build_roots_query(
            projection="list", limit=limit, assigned_agent=assigned_agent,
            before_task_id=before_task_id, status=status, block_kind=block_kind,
            attribute_filters=attribute_filters,
        )
        rows = self._conn.execute(query, params).fetchall()
        results: list[TaskRecord] = []
        for row in rows:
            task = TaskRecord(
                id=row["id"],
                status=row["status"],
                assigned_agent=row["assigned_agent"],
                team=row["team"],
                brief=row["brief"],
                revision_count=row["revision_count"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                completed_at=row["completed_at"],
                parent_task_id=row["parent_task_id"],
                revisit_of_task_id=row["revisit_of_task_id"],
                dispatched_from_thread_id=row["dispatched_from_thread_id"],
                block_kind=row["block_kind"],
                blocked_on_job_ids=row["blocked_on_job_ids"],
                note=row["note"],
                orchestration_step_count=row["orchestration_step_count"] or 0,
                final_output_dir=row["final_output_dir"],
                cancelled_at=row["cancelled_at"],
                last_heartbeat=row["last_heartbeat"],
                session_timeout_seconds=row["session_timeout_seconds"],
                model_override=row["model_override"],
                reasoning_effort_override=row["reasoning_effort_override"],
                override_source=row["override_source"],
                task_type=row["task_type"],
                executor_pid=row["executor_pid"],
                current_session_id=row["current_session_id"],
                zombie_flagged_at=row["zombie_flagged_at"],
            )
            object.__setattr__(
                task, '_severity_rollup',
                self._current_severity_rollup(task),
            )
            results.append(task)
        return results

    @_synchronized
    def list_tasks_by_brief_prefix(
        self,
        brief_prefix: str,
        *,
        assigned_agent: str | None = None,
        limit: int = 200,
    ) -> list[TaskRecord]:
        """Tasks whose brief starts with ``brief_prefix``, newest-first.

        Authoritative SQL-side marker filter (THR-195 / TASK-6043): unlike a
        bounded scan of recent ordinary tasks, an SQL ``brief LIKE`` filter
        can never be exhausted by newer non-matching rows, so older
        marker-matched rows cannot be hidden. ``%`` and ``_`` in the prefix
        are escaped (treated literally). ``assigned_agent`` narrows to one
        agent's rows when given.
        """
        escaped = (
            brief_prefix.replace("\\", "\\\\")
            .replace("%", "\\%")
            .replace("_", "\\_")
        )
        conditions = ["brief LIKE ? ESCAPE '\\'"]
        params: list = [escaped + "%"]
        if assigned_agent is not None:
            conditions.append("assigned_agent = ?")
            params.append(assigned_agent)
        params.append(limit)
        rows = self._conn.execute(
            f"SELECT * FROM tasks WHERE {' AND '.join(conditions)} "
            "ORDER BY created_at DESC, id DESC LIMIT ?",
            tuple(params),
        ).fetchall()
        return [
            TaskRecord(
                id=row["id"],
                status=row["status"],
                assigned_agent=row["assigned_agent"],
                team=row["team"],
                brief=row["brief"],
                revision_count=row["revision_count"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                completed_at=row["completed_at"],
                parent_task_id=row["parent_task_id"],
                revisit_of_task_id=row["revisit_of_task_id"],
                dispatched_from_thread_id=row["dispatched_from_thread_id"],
                block_kind=row["block_kind"],
                blocked_on_job_ids=row["blocked_on_job_ids"],
                note=row["note"],
                orchestration_step_count=row["orchestration_step_count"] or 0,
                final_output_dir=row["final_output_dir"],
                cancelled_at=row["cancelled_at"],
                last_heartbeat=row["last_heartbeat"],
                session_timeout_seconds=row["session_timeout_seconds"],
                model_override=row["model_override"],
                reasoning_effort_override=row["reasoning_effort_override"],
                override_source=row["override_source"],
                task_type=row["task_type"],
                executor_pid=row["executor_pid"],
                current_session_id=row["current_session_id"],
                zombie_flagged_at=row["zombie_flagged_at"],
            )
            for row in rows
        ]

    def get_task_thread_origin(self, task_id: str) -> dict:
        """Single-task compatibility reader; no cache crosses its snapshot."""
        return self.get_task_thread_origins([task_id])[task_id]

    def get_task_thread_origins(self, task_ids: list[str]) -> dict[str, dict]:
        """Batch complete root lineage in the caller's coherent request view.

        Malformed/missing/cyclic/conflicting or >200-node chains yield null
        origin. Aggregate exhaustion raises, never masquerading as no origin.
        """
        if len(task_ids) > _THREAD_ORIGIN_NODES:
            raise TaskThreadOriginUnavailable("task_thread_origin_unavailable")
        with self._memory_collection_read_budget(), self.coherent_read_view():
            reader = _TaskThreadOrigins(self._conn)
            reader.ancestors(task_ids)
            return {task_id: reader.origin(task_id) for task_id in task_ids}

    def list_tasks_by_thread(self, thread_id: str) -> list[dict]:
        """Complete direct rows plus valid root revisits, or bounded refusal.

        Indexed breadth-first discovery deduplicates nodes at their shortest
        distance from any direct root. Only successful complete reads return
        summaries; literal direct rows survive every lineage validation failure.
        """
        with self._memory_collection_read_budget(), self.coherent_read_view():
            reader = _TaskThreadOrigins(self._conn)
            direct = reader.read(f"SELECT {_THREAD_ORIGIN_COLUMNS} FROM tasks WHERE dispatched_from_thread_id = ?", (thread_id,))
            reader.remember(direct)
            direct_ids = {row["id"] for row in direct}
            discovered = set(direct_ids)
            frontier = [row["id"] for row in direct if row["parent_task_id"] is None]
            for _ in range(199):
                if not frontier:
                    break
                following = []
                for offset in range(0, len(frontier), _THREAD_ORIGIN_BATCH):
                    batch = frontier[offset:offset + _THREAD_ORIGIN_BATCH]
                    marks = ",".join("?" for _ in batch)
                    rows = reader.read(f"SELECT {_THREAD_ORIGIN_COLUMNS} FROM tasks WHERE revisit_of_task_id IN ({marks}) AND parent_task_id IS NULL", tuple(batch))
                    reader.remember(rows)
                    for row in rows:
                        if row["id"] not in discovered:
                            discovered.add(row["id"])
                            following.append(row["id"])
                frontier = following
            # Reuse discovery rows and acquire only missing ancestor rows.
            reader.ancestors(list(discovered))
            origins = {task_id: reader.origin(task_id) for task_id in discovered}
            selected = [task_id for task_id in discovered if task_id in direct_ids
                        or origins[task_id]["originating_thread_id"] == thread_id]
            result = []
            for offset in range(0, len(selected), _THREAD_ORIGIN_BATCH):
                batch = selected[offset:offset + _THREAD_ORIGIN_BATCH]
                marks = ",".join("?" for _ in batch)
                rows = reader.read("SELECT id, status, brief, assigned_agent, created_at, parent_task_id,"
                                   f" dispatched_from_thread_id FROM tasks WHERE id IN ({marks})", tuple(batch))
                result.extend({**row, **origins[row["id"]]} for row in rows)
            result.sort(key=lambda row: (row["created_at"], row["id"]), reverse=True)
            return result

    @_synchronized
    def get_direct_revisits(self, task_id: str) -> list[str]:
        """Return IDs of tasks whose revisit_of_task_id points at this task,
        ordered by creation. Uses idx_tasks_revisit_of.
        """
        rows = self._conn.execute(
            "SELECT id FROM tasks WHERE revisit_of_task_id = ? ORDER BY created_at",
            (task_id,),
        ).fetchall()
        return [row["id"] for row in rows]

    @_synchronized
    def batch_get_direct_revisits(
        self, task_ids: list[str],
    ) -> dict[str, list[str]]:
        """Return direct revisits for multiple task_ids in a single query.

        Avoids the N+1 pattern when a list route needs direct_revisits for
        every returned item. Uses idx_tasks_revisit_of.
        """
        if not task_ids:
            return {}
        placeholders = ','.join(['?'] * len(task_ids))
        rows = self._conn.execute(
            f"SELECT revisit_of_task_id, id FROM tasks"
            f" WHERE revisit_of_task_id IN ({placeholders})"
            f" ORDER BY created_at",
            tuple(task_ids),
        ).fetchall()
        result: dict[str, list[str]] = {tid: [] for tid in task_ids}
        for row in rows:
            root_id = row["revisit_of_task_id"]
            result.setdefault(root_id, []).append(row["id"])
        return result

    @_synchronized
    def walk_ancestors(self, task_id: str, max_hops: int = 20) -> list[TaskRecord]:
        """Return [task, parent, ..., root] by following parent_task_id.

        Raises LineageTooDeep if the walk exceeds max_hops (defensive bound;
        real lineages are 2-4 deep). A missing intermediate task truncates the
        walk silently — callers see the chain they could reconstruct.
        """
        chain: list[TaskRecord] = []
        current_id: str | None = task_id
        for _ in range(max_hops):
            if current_id is None:
                return chain
            task = self.get_task(current_id)
            if task is None:
                return chain
            chain.append(task)
            current_id = task.parent_task_id
        if current_id is not None:
            raise LineageTooDeep(f"walk from {task_id} exceeded {max_hops} hops")
        return chain

    @_synchronized
    def walk_revisit_chain(
        self, task_id: str, max_hops: int = 20, truncate: bool = False,
    ) -> list[TaskRecord]:
        """Return [task, predecessor, ..., original] by following revisit_of_task_id.

        Sideways edge — does NOT cross into parent_task_id ancestor space.
        Non-revisit tasks return [task]. Missing task returns []. Overruns
        raise LineageTooDeep by default (same pattern as walk_ancestors); pass
        truncate=True to return the first max_hops entries instead — read
        paths use this because revisit history grows naturally over a task's
        lifetime and must not 500 once it exceeds the defensive bound.
        """
        chain: list[TaskRecord] = []
        current_id: str | None = task_id
        for _ in range(max_hops):
            if current_id is None:
                return chain
            task = self.get_task(current_id)
            if task is None:
                return chain
            chain.append(task)
            current_id = task.revisit_of_task_id
        if current_id is not None and not truncate:
            raise LineageTooDeep(
                f"revisit chain from {task_id} exceeded {max_hops} hops"
            )
        return chain

    @_synchronized
    def get_recall_payload(self, task_id: str) -> dict | None:
        """Return a flat dict suitable for the /recall endpoint, or None.

        ``children`` is the list of direct child task ids — the route layer
        promotes them to full payloads when ``tree=true``.

        ``verdict`` is the structured verdict from the latest persisted
        ``task_results`` row (deterministic: ``ORDER BY created_at DESC, id DESC LIMIT 1``
        — result-recency first with a stable id tie-breaker).
        Absent / ``None`` when no result row exists or the latest row has no verdict.
        """
        task = self.get_task(task_id)
        if task is None:
            return None
        created_at = (
            task.created_at.isoformat()
            if hasattr(task.created_at, "isoformat")
            else task.created_at
        )
        completed_at = (
            task.completed_at.isoformat()
            if hasattr(task.completed_at, "isoformat")
            else task.completed_at
        )
        # Latest structured verdict from persisted task_results, if any.
        verdict: str | None = None
        latest = self._conn.execute(
            "SELECT verdict FROM task_results WHERE task_id = ? "
            "ORDER BY created_at DESC, id DESC LIMIT 1",
            (task_id,),
        ).fetchone()
        if latest is not None:
            verdict = latest["verdict"] if "verdict" in latest.keys() else None
        children = self.get_children(task.id)
        return {
            "task_id": task.id,
            "parent_task_id": task.parent_task_id,
            "revisit_of_task_id": task.revisit_of_task_id,
            "assigned_agent": task.assigned_agent,
            "brief": task.brief,
            "status": task.status.value,
            "created_at": created_at,
            "completed_at": completed_at,
            "output_summary": task.note,
            "output_dir": task.final_output_dir,
            "verdict": verdict,
            "block_kind": str(task.block_kind) if task.block_kind else None,
            "blocked_on_job_ids": _recall_job_ids(task.blocked_on_job_ids),
            "children": children,
            "track": self._recall_track(task, children, has_result=latest is not None),
        }

    def _recall_track(
        self, task: TaskRecord, children: list[str], *, has_result: bool,
    ) -> dict | None:
        """THR-358 display-only projection of a persisted chain carrier.

        Read-only: it reads existing rows and never writes, repairs or
        reinterprets chain state. Existing no-result fan-out carriers retain
        their projection, including unavailable plans. A carrier's own session
        or result does not exclude it when a fitting persisted chain plan and
        its launch provenance prove the created legs.

        ``planned_agents`` is the step list (first leg agent, then each
        ``then`` leg agent).  ``plan_source`` names where it was read from, in
        this order: ``active_chain`` (the carrier's live chain), ``fanout``
        (the parent's live ``active_fanout`` entry for this child) or
        ``launch_history`` (the parent's persisted fan-out decision, mapped to
        the carrier through the ``fanout_spawned`` audit ``children_ids``).
        When none of these proves the plan, both are ``None`` (unavailable);
        the plan is never guessed.  ``step_index`` is the live chain's 0-based
        leg index, else ``None``.
        """
        if task.task_type != "subtask" or not children:
            return None
        first = self._conn.execute(
            "SELECT brief, assigned_agent FROM tasks WHERE id = ?",
            (children[0],),
        ).fetchone()
        if first is None:
            return None
        fanout_shape = (first["brief"] == task.brief
                        and first["assigned_agent"] == task.assigned_agent)
        delegate_plan: list[str] | None = None
        planned_agents: list[str] | None = None
        step_index: int | None = None
        plan_source: str | None = None
        if task.active_chain:
            try:
                chain = json.loads(task.active_chain)
                if has_result or not fanout_shape:
                    delegate_plan = self._recall_delegate_chain_plan(task, first, chain)
                legs = chain.get("legs") or []
                first_agent = delegate_plan[0] if delegate_plan else task.assigned_agent
                agents = [first_agent] + [leg.get("agent") for leg in legs]
                index = chain.get("step_index")
                if (
                    all(isinstance(a, str) and a for a in agents)
                    and type(index) is int
                    and 0 <= index < len(agents)
                ):
                    planned_agents, step_index = agents, index
                    plan_source = "active_chain"
            except (TypeError, ValueError, AttributeError):
                planned_agents, step_index = None, None
        if not fanout_shape and delegate_plan is None:
            return None
        if planned_agents is None:
            planned_agents, plan_source = self._recall_track_recorded_plan(task)
        if planned_agents is not None and not self._recall_plan_fits_legs(
            task, children, planned_agents,
        ):
            planned_agents, step_index, plan_source = None, None, None
        if has_result or not fanout_shape:
            if planned_agents is None or not (
                delegate_plan is not None
                or (fanout_shape and self._recall_fanout_launched(task))
            ):
                return None
        return {
            "planned_agents": planned_agents,
            "step_index": step_index,
            "plan_source": plan_source,
        }

    def _recall_fanout_launched(self, task: TaskRecord) -> bool:
        """A unique bounded fan-out launch names this carrier exactly once."""
        rows = self._conn.execute(
            "SELECT payload FROM audit_log WHERE task_id = ? AND action = 'fanout_spawned' "
            "ORDER BY id DESC LIMIT ?",
            (task.parent_task_id, self._RECALL_PLAN_AUDIT_LIMIT + 1),
        ).fetchall()
        if len(rows) > self._RECALL_PLAN_AUDIT_LIMIT:
            return False
        matches = []
        for row in rows:
            try:
                ids = json.loads(row["payload"]).get("children_ids")
            except (TypeError, ValueError, AttributeError):
                continue
            if isinstance(ids, list) and task.id in ids:
                matches.append(ids)
        return (len(matches) == 1 and matches[0].count(task.id) == 1
                and all(isinstance(cid, str) for cid in matches[0]))

    def _recall_delegate_chain_plan(
        self, task: TaskRecord, first: sqlite3.Row, chain: object,
    ) -> list[str] | None:
        """The chain's referenced delegate decision proves its implicit first leg."""
        if not isinstance(chain, dict) or type(chain.get("step_audit_id")) is not int:
            return None
        row = self._conn.execute(
            "SELECT payload FROM audit_log WHERE id = ? AND task_id = ? "
            "AND action = 'orchestration_step'",
            (chain["step_audit_id"], task.id),
        ).fetchone()
        if row is None:
            return None
        try:
            decision = json.loads(row["payload"]).get("decision")
            if not isinstance(decision, dict) or decision.get("action") != "delegate":
                return None
            if (decision.get("agent") != first["assigned_agent"]
                    or (decision.get("prompt") or "") != (first["brief"] or "")):
                return None
            then = decision.get("then") or []
            legs = chain.get("legs") or []
            if not isinstance(then, list) or not isinstance(legs, list) or len(then) != len(legs):
                return None
            if not then and decision.get("expect_verdict") is None:
                return None
            for declared, saved in zip(then, legs):
                if not isinstance(declared, dict) or not isinstance(saved, dict):
                    return None
                if any(declared.get(key) != saved.get(key) for key in ("agent", "prompt")):
                    return None
            return self._recall_child_plan(decision, decision.get("agent"))
        except (TypeError, ValueError, AttributeError):
            return None

    # Read bounds for the THR-358 plan recovery (per carrier, by parent id).
    # Each bounded stream reads one sentinel row past its bound; a stream that
    # exceeds 64 is truncated, so uniqueness/agreement cannot be proven
    # and the plan is unavailable (never inferred from a partial candidate set).
    _RECALL_PLAN_AUDIT_LIMIT = 64
    _RECALL_PLAN_RESULT_LIMIT = 64

    @staticmethod
    def _recall_child_plan(child: object, agent: str | None) -> list[str] | None:
        """Plan of one fan-out child dict: its agent, then each ``then`` leg."""
        if not isinstance(child, dict) or not isinstance(agent, str) or not agent:
            return None
        then = child.get("then") or []
        if not isinstance(then, list):
            return None
        agents = [agent] + [
            leg.get("agent") if isinstance(leg, dict) else None for leg in then
        ]
        if not all(isinstance(a, str) and a for a in agents):
            return None
        return agents

    def _recall_fanout_children_match(
        self, ids: list[str], details: object, briefs: dict[str, tuple],
    ) -> bool:
        """Every child dict maps 1:1, in order, onto the spawned task rows."""
        if not isinstance(details, list) or len(details) != len(ids):
            return False
        for cid, child in zip(ids, details):
            row = briefs.get(cid)
            if row is None or not isinstance(child, dict):
                return False
            if child.get("agent") != row[1] or (child.get("prompt") or "") != (row[0] or ""):
                return False
        return True

    def _recall_track_recorded_plan(
        self, task: TaskRecord,
    ) -> tuple[list[str] | None, str | None]:
        """Recover an ended carrier's plan from already-persisted rows only.

        Bounded lookups keyed by the parent task id.  Any ambiguity, missing
        provenance, malformed JSON or a stream that exceeds 64 rows
        (truncated history) returns ``(None, None)``.
        """
        parent_id = task.parent_task_id
        if not parent_id:
            return None, None
        parent = self._conn.execute(
            "SELECT active_fanout FROM tasks WHERE id = ?", (parent_id,),
        ).fetchone()
        if parent is None:
            return None, None
        # 1. The parent's live fan-out state (until its join clears it).
        if parent["active_fanout"]:
            try:
                fanout = json.loads(parent["active_fanout"])
                ids = list(fanout["children_ids"])
                details = fanout.get("children_details")
                if (
                    isinstance(details, list)
                    and len(details) == len(ids)
                    and ids.count(task.id) == 1
                ):
                    i = ids.index(task.id)
                    child = details[i]
                    if (
                        isinstance(child, dict)
                        and child.get("agent") == task.assigned_agent
                        and (child.get("prompt") or "") == (task.brief or "")
                    ):
                        plan = self._recall_child_plan(child, task.assigned_agent)
                        if plan is not None:
                            return plan, "fanout"
            except (TypeError, ValueError, KeyError, AttributeError):
                pass
        # 2. Launch history: the unique fanout_spawned audit naming this
        #    carrier fixes the children_ids order; a persisted fan-out decision
        #    of the parent must map onto those rows exactly (agent + prompt
        #    for every child) and all such decisions must agree on the plan.
        spawned = self._conn.execute(
            "SELECT payload FROM audit_log WHERE task_id = ? AND action = 'fanout_spawned' "
            "ORDER BY id DESC LIMIT ?",
            (parent_id, self._RECALL_PLAN_AUDIT_LIMIT + 1),
        ).fetchall()
        if len(spawned) > self._RECALL_PLAN_AUDIT_LIMIT:
            return None, None
        matches: list[list[str]] = []
        for row in spawned:
            try:
                ids = json.loads(row["payload"]).get("children_ids")
            except (TypeError, ValueError, AttributeError):
                continue
            if isinstance(ids, list) and task.id in ids:
                matches.append(ids)
        if len(matches) != 1:
            return None, None
        ids = matches[0]
        if ids.count(task.id) != 1 or not all(isinstance(c, str) for c in ids):
            return None, None
        index = ids.index(task.id)
        marks = ",".join("?" for _ in ids)
        briefs = {
            r["id"]: (r["brief"], r["assigned_agent"])
            for r in self._conn.execute(
                f"SELECT id, brief, assigned_agent FROM tasks WHERE id IN ({marks})",
                ids,
            ).fetchall()
        }
        step_rows = self._conn.execute(
            "SELECT payload FROM audit_log WHERE task_id = ? AND action = 'orchestration_step' "
            "ORDER BY id DESC LIMIT ?",
            (parent_id, self._RECALL_PLAN_AUDIT_LIMIT + 1),
        ).fetchall()
        if len(step_rows) > self._RECALL_PLAN_AUDIT_LIMIT:
            return None, None
        result_rows = self._conn.execute(
            "SELECT decision_json FROM task_results WHERE task_id = ? AND decision_json IS NOT NULL "
            "ORDER BY id DESC LIMIT ?",
            (parent_id, self._RECALL_PLAN_RESULT_LIMIT + 1),
        ).fetchall()
        if len(result_rows) > self._RECALL_PLAN_RESULT_LIMIT:
            return None, None
        decisions: list[object] = []
        for r in step_rows:
            try:
                decisions.append(json.loads(r["payload"]).get("decision"))
            except (TypeError, ValueError, AttributeError):
                continue
        for r in result_rows:
            try:
                decisions.append(json.loads(r["decision_json"]))
            except (TypeError, ValueError):
                continue
        plans: list[list[str]] = []
        for decision in decisions:
            if not isinstance(decision, dict) or decision.get("action") not in ("fanout", "parallel"):
                continue
            details = decision.get("children")
            if not self._recall_fanout_children_match(ids, details, briefs):
                continue
            plan = self._recall_child_plan(details[index], task.assigned_agent)
            if plan is None:
                return None, None
            plans.append(plan)
        if not plans or any(p != plans[0] for p in plans):
            return None, None
        return plans[0], "launch_history"

    def _recall_plan_fits_legs(
        self, task: TaskRecord, children: list[str], plan: list[str],
    ) -> bool:
        """The created legs (retries replace their leg) must be a plan prefix."""
        marks = ",".join("?" for _ in children)
        rows = self._conn.execute(
            f"SELECT id, assigned_agent, revisit_of_task_id FROM tasks WHERE id IN ({marks})",
            children,
        ).fetchall()
        by_id = {r["id"]: r for r in rows}
        legs: list[str] = []
        for cid in children:
            r = by_id.get(cid)
            if r is None:
                return False
            if r["revisit_of_task_id"] in legs:
                continue
            legs.append(cid)
        if len(legs) > len(plan):
            return False
        return all(by_id[c]["assigned_agent"] == plan[i] for i, c in enumerate(legs))

    @_synchronized
    def list_agent_tasks(self, agent: str, limit: int = 50) -> list[TaskRecord]:
        """Return tasks assigned to an agent, newest-first.

        Orders by the latest available timestamp (completed_at > updated_at >
        created_at) as a lexicographic string compare — our ISO-8601 values
        include microseconds and +00:00 which SQLite's ``datetime()`` parser
        rejects, but they sort correctly as raw strings.
        """
        rows = self._conn.execute(
            """SELECT * FROM tasks WHERE assigned_agent = ?
               ORDER BY COALESCE(completed_at, updated_at, created_at) DESC
               LIMIT ?""",
            (agent, limit),
        ).fetchall()
        return [
            TaskRecord(
                id=row["id"],
                status=row["status"],
                assigned_agent=row["assigned_agent"],
                team=row["team"],
                brief=row["brief"],
                revision_count=row["revision_count"],
                created_at=row["created_at"],
                updated_at=row["updated_at"],
                completed_at=row["completed_at"],
                parent_task_id=row["parent_task_id"],
                revisit_of_task_id=row["revisit_of_task_id"],
                dispatched_from_thread_id=row["dispatched_from_thread_id"],
                block_kind=row["block_kind"],
                blocked_on_job_ids=row["blocked_on_job_ids"],
                note=row["note"],
                orchestration_step_count=row["orchestration_step_count"] or 0,
                final_output_dir=row["final_output_dir"],
                cancelled_at=row["cancelled_at"],
                last_heartbeat=row["last_heartbeat"],
                session_timeout_seconds=row["session_timeout_seconds"],
                model_override=row["model_override"],
                reasoning_effort_override=row["reasoning_effort_override"],
                override_source=row["override_source"],
                task_type=row["task_type"],
                executor_pid=row["executor_pid"],
                current_session_id=row["current_session_id"],
                zombie_flagged_at=row["zombie_flagged_at"],
            )
            for row in rows
        ]

    def _guard_coding_task_mutation_uncommitted(self, task_id: str) -> None:
        from runtime.infrastructure.workflow_task_ownership import ownership_storage_present
        org = getattr(self, '_task_ownership_org', None)
        if org is None and not ownership_storage_present(self._conn):
            return  # Unattached generic Database has no workflow routing.
        from runtime.workflows.recovery import classify_task
        if classify_task(self, task_id, org_slug=org).kind not in ('legacy', 'seq_source_wait_set'):
            raise ValueError('workflow_task_ownership_mutation_refused')

    @contextmanager
    def _task_owner_mutation(self, task_id: str) -> Iterator[None]:
        began = not self._conn.in_transaction
        if began:
            self._conn.execute('BEGIN IMMEDIATE')
        try:
            self._guard_coding_task_mutation_uncommitted(task_id)
            yield
        except BaseException:
            if began:
                self._conn.rollback()
            raise
        finally:
            # Existing native wrappers self-commit. A no-op or refused write
            # must not strand a new writer transaction.
            if began and self._conn.in_transaction:
                self._conn.rollback()

    def claim_coding_step_uncommitted(self, *, task_id: str, before: dict) -> None:
        """Coding final native owner joins one caller-owned admission transaction."""
        from runtime.workflows.coding_saved_records import _check
        from runtime.workflows.coding_source_history import _TASK_COLUMNS
        _check(self._conn.in_transaction and before['id'] == task_id and before['status'] == 'pending'
               and before['block_kind'] is None and before['cancelled_at'] is None
               and before['current_session_id'] is None and before['orchestration_step_count'] == 0)
        _check(self._conn.execute("SELECT 1 FROM authority_policy_v2_root_dispatch WHERE root_task_id=? AND state='pending'", (task_id,)).fetchone() is None)
        where = ' AND '.join('"' + name + '" IS ?' for name in _TASK_COLUMNS)
        changed = self._conn.execute('UPDATE tasks SET status=?,orchestration_step_count=? WHERE ' + where,
            ('in_progress', before['orchestration_step_count'] + 1, *(before[k] for k in _TASK_COLUMNS)))
        _check(changed.rowcount == 1)

    def record_coding_heartbeat_uncommitted(self, *, task_id: str, before: dict, after: dict, payload: dict) -> None:
        """Actual native two-clock writer and its fixed audit commit together."""
        from runtime.workflows.coding_saved_records import _check
        from runtime.workflows.coding_start_history import same
        _check(self._lock._is_owned() and self.in_transaction
               and before['id'] == task_id and after['id'] == task_id
               and same(after, {**before, 'updated_at': payload['observed_at'], 'last_heartbeat': payload['observed_at']}))
        self.execute('UPDATE tasks SET updated_at=?,last_heartbeat=? WHERE id=?',
                     (after['updated_at'], after['last_heartbeat'], task_id))
        audit_id = self.insert_audit_log_uncommitted(task_id, 'orchestrator', 'coding_task_heartbeat', payload)
        from runtime.workflows.coding_saved_records import _canonical
        self.execute('UPDATE audit_log SET payload=? WHERE id=?', (_canonical(payload).decode('utf8'), audit_id))

    @_synchronized
    def update_task(self, task_id: str, **fields: object) -> None:
        began = not self._conn.in_transaction
        if began:
            self._conn.execute("BEGIN IMMEDIATE")
        try:
            self.update_task_uncommitted(task_id, **fields)
            self._conn.commit()
        except BaseException:
            if began:
                self._conn.rollback()
            raise

    def update_task_uncommitted(self, task_id: str, **fields: object) -> None:
        """Retain task-owner checks inside a caller-owned synchronized writer."""
        if not self._conn.in_transaction:
            raise RuntimeError("task update requires an owned transaction")
        with self._task_owner_mutation(task_id):
            allowed = {
                "status", "assigned_agent", "revision_count", "completed_at",
                "block_kind", "blocked_on_job_ids", "note", "orchestration_step_count",
                "final_output_dir", "cancelled_at", "last_heartbeat",
                "executor_pid", "current_session_id", "zombie_flagged_at",
            }
            # NOTE: filter on membership, not on None-ness — block_kind must be
            # resettable to NULL when a task unblocks.
            updates: dict[str, object] = {}
            for k, v in fields.items():
                if k not in allowed:
                    continue
                if hasattr(v, "value"):
                    updates[k] = v.value
                else:
                    updates[k] = v
            if not updates:
                return
            updates["updated_at"] = datetime.now(timezone.utc).isoformat()
            set_clause = ", ".join(f"{k} = ?" for k in updates)
            values = list(updates.values()) + [task_id]
            self.execute(f"UPDATE tasks SET {set_clause} WHERE id = ?", values)

    @_synchronized
    def update_task_active_chain(self, task_id: str, active_chain: str | None) -> None:
        """Set or clear tasks.active_chain. Pass None to clear (chain finished,
        aborted, or never declared)."""
        with self._task_owner_mutation(task_id):
            now = datetime.now(timezone.utc).isoformat()
            self._conn.execute(
                "UPDATE tasks SET active_chain = ?, updated_at = ? WHERE id = ?",
                (active_chain, now, task_id),
            )
            self._refresh_chain_child_uncommitted(task_id)
            self._conn.commit()

    @_synchronized
    def update_task_active_fanout(self, task_id: str, active_fanout: str | None) -> None:
        """Set or clear tasks.active_fanout. Pass None to clear (fan-out join
        claimed or parent terminal)."""
        with self._task_owner_mutation(task_id):
            now = datetime.now(timezone.utc).isoformat()
            self._conn.execute(
                "UPDATE tasks SET active_fanout = ?, updated_at = ? WHERE id = ?",
                (active_fanout, now, task_id),
            )
            self._conn.commit()

    @staticmethod
    def _retry_object(raw: str) -> dict:
        try:
            value = json.loads(raw)
        except (TypeError, ValueError) as exc:
            raise _RetryEvidenceRefusal("malformed_evidence") from exc
        if not isinstance(value, dict):
            raise _RetryEvidenceRefusal("malformed_evidence")
        return value

    def _retry_audits(self, task_id: str, action: str) -> list[tuple[str, dict]]:
        # These are the actual org-local records, without a CLI pagination cap.
        return [
            (row["agent"], self._retry_object(row["payload"]))
            for row in self._conn.execute(
                "SELECT agent, payload FROM audit_log WHERE task_id=? AND action=?",
                (task_id, action),
            )
        ]

    def _retry_require_audit(
        self, task_id: str, action: str, agent: str, expected: dict, *,
        decision: str | None = None,
    ) -> None:
        observations = self._retry_audits(task_id, action)
        if decision is not None:
            # Earlier manual continues belong to this root's history, but do
            # not describe its eventual supersession. Malformed JSON still
            # fails in _retry_audits, rather than silently losing evidence.
            observations = [(actor, payload) for actor, payload in observations
                            if payload.get("decision") != "continue"]
        if not observations or any(
            actual_agent != agent or any(payload.get(k) != v for k, v in expected.items())
            for actual_agent, payload in observations
        ):
            raise _RetryEvidenceRefusal("malformed_evidence")

    def _retry_manager_edge(self, predecessor, successor, records: list) -> None:
        normalized = {tuple(row) for row in records}
        if len(normalized) != 1:
            raise _RetryEvidenceRefusal("ambiguous_predecessor")
        row = records[0]
        actor = successor["assigned_agent"]
        evidence = self._retry_object(row["attestation_evidence"])
        attestation = evidence.get("attestation")
        fields = (
            "policy_product_intent_unchanged", "no_budget_or_external_commitment",
            "no_permission_or_cross_team_change",
            "no_schema_auth_security_privacy_or_data_access_change",
            "no_unresolved_founder_gate",
        )
        if (
            row["actor_agent"] != actor
            or row["original_root_task_id"] != predecessor["id"]
            or not isinstance(row["actor_session_id"], str) or not row["actor_session_id"]
            or evidence.get("rule_version") != "manager_supersession_attestation.v1"
            or evidence.get("actor_agent") != actor
            or evidence.get("actor_session_id") != row["actor_session_id"]
            or not isinstance(attestation, dict)
            or not isinstance(attestation.get("recovery_reason"), str)
            or not attestation["recovery_reason"].strip()
            or any(attestation.get(field) is not True for field in fields)
        ):
            raise _RetryEvidenceRefusal("malformed_evidence")
        for name in ("predecessor_brief", "successor_brief"):
            if (not isinstance(row[name], str)
                or hashlib.sha256(row[name].encode()).hexdigest() != row[name + "_sha256"]):
                raise _RetryEvidenceRefusal("malformed_evidence")
        payload = {key: row[key] for key in (
            "original_root_task_id", "actor_session_id", "rationale",
            "predecessor_brief_sha256", "successor_brief_sha256",
        )}
        payload["attestation_evidence"] = evidence
        for task, other in ((predecessor, successor), (successor, predecessor)):
            self._retry_require_audit(task["id"], "manager_supersession", actor, {
                **payload, "counterpart_task_id": other["id"],
            })

    def _retry_dispatch_edge(self, predecessor, successor, evidence: dict) -> None:
        thread_id = evidence.get("thread_id")
        actor = successor["assigned_agent"]
        if (
            not isinstance(thread_id, str) or not thread_id
            or successor["dispatched_from_thread_id"] != thread_id
            or successor["revisit_of_task_id"] is not None
            or evidence.get("founder_note") != f"thread {thread_id} dispatch by {actor}"
        ):
            raise _RetryEvidenceRefusal("invocation_binding")
        bindings = self._conn.execute(
            "SELECT i.invocation_token FROM thread_invocation_dispatches d "
            "JOIN thread_invocations i ON i.invocation_token=d.invocation_token "
            "WHERE d.task_id=? AND i.thread_id=? AND i.agent_name=?",
            (successor["id"], thread_id, actor),
        ).fetchall()
        if len(bindings) != 1:
            raise _RetryEvidenceRefusal("invocation_binding")
        try:
            inv = self.get_invocation_any_status(bindings[0]["invocation_token"])
        except ValueError as exc:
            raise _RetryEvidenceRefusal("invocation_binding") from exc
        if (
            inv is None
            or inv.thread_id != thread_id or inv.agent_name != actor
            or inv.purpose not in (ThreadInvocationPurpose.REPLY, ThreadInvocationPurpose.BOOTSTRAP)
            or inv.status not in (
                ThreadInvocationStatus.PENDING, ThreadInvocationStatus.CONSUMED,
                ThreadInvocationStatus.DECLINED, ThreadInvocationStatus.TIMEOUT,
                ThreadInvocationStatus.FAILED,
            )
            or self._conn.execute(
                "SELECT 1 FROM thread_messages WHERE thread_id=? AND seq=?",
                (thread_id, inv.triggering_seq),
            ).fetchone() is None
            or self._conn.execute("SELECT 1 FROM threads WHERE id=?", (thread_id,)).fetchone() is None
        ):
            raise _RetryEvidenceRefusal("invocation_binding")
        expected = {"task_id": successor["id"], "dispatcher": actor,
                    "target_agent": actor, "team": successor["team"]}
        # Other dispatches in this thread are unrelated to this edge.
        audits = self._conn.execute(
            "SELECT agent, payload FROM audit_log WHERE task_id=? AND action='thread_dispatch' "
            "AND CASE WHEN json_valid(payload) THEN json_extract(payload,'$.task_id') END=?",
            (thread_id, successor["id"]),
        ).fetchall()
        if not audits or any(
            row["agent"] != actor or any(self._retry_object(row["payload"]).get(k) != v
                                          for k, v in expected.items()) for row in audits
        ):
            raise _RetryEvidenceRefusal("invocation_binding")
        messages = self._conn.execute(
            "SELECT speaker, kind, seq, system_payload_json FROM thread_messages "
            "WHERE thread_id=? AND CASE WHEN json_valid(system_payload_json) "
            "THEN json_extract(system_payload_json,'$.task_id') END=?",
            (thread_id, successor["id"]),
        ).fetchall()
        messages = [row for row in messages if self._retry_object(row["system_payload_json"]).get("kind_tag") == "task_dispatched"]
        if not messages or any(
            row["speaker"] != actor or row["kind"] != "system" or row["seq"] <= inv.triggering_seq
            or any(self._retry_object(row["system_payload_json"]).get(k) != v for k, v in expected.items())
            for row in messages
        ):
            raise _RetryEvidenceRefusal("invocation_binding")

    def _retry_escalation_edge(self, predecessor, successor, evidence: dict) -> None:
        actor = evidence.get("actor")
        prior = evidence.get("prior_block_kind")
        if prior not in ("escalated", "delegated"):
            raise _RetryEvidenceRefusal("malformed_evidence")
        if actor == "thread-dispatch":
            self._retry_dispatch_edge(predecessor, successor, evidence)
        elif actor == "cli":
            if successor["revisit_of_task_id"] != predecessor["id"]:
                raise _RetryEvidenceRefusal("malformed_evidence")
            audits = self._retry_audits(successor["id"], "revisit_of")
            if not audits:
                raise _RetryEvidenceRefusal("malformed_evidence")
            for audit_actor, payload in audits:
                cascade = payload.get("cascade")
                if (
                    audit_actor != "founder" or payload.get("actor") != "cli"
                    or payload.get("predecessor_root") != predecessor["id"]
                    or payload.get("prior_status") != "blocked-" + prior
                    or not isinstance(cascade, list) or not cascade
                    or not all(isinstance(item, str) for item in cascade)
                    or len(set(cascade)) != len(cascade)
                    or cascade[0] != predecessor["id"] or cascade[-1] != payload.get("flagged")
                ):
                    raise _RetryEvidenceRefusal("malformed_evidence")
                for parent_id, child_id in zip(cascade, cascade[1:]):
                    child = self._conn.execute("SELECT parent_task_id FROM tasks WHERE id=?", (child_id,)).fetchone()
                    if child is None or child[0] != parent_id:
                        raise _RetryEvidenceRefusal("malformed_evidence")
            self._retry_require_audit(predecessor["id"], "revisit_spawned", "founder", {"new_root": successor["id"]})
        elif actor in ("founder", successor["assigned_agent"]):
            thread_id = evidence.get("thread_id")
            expected = {"decision": "supersede", "resolution_path": "manual_break_glass"}
            if actor != "founder":
                if (
                    not isinstance(thread_id, str) or not thread_id
                    or successor["dispatched_from_thread_id"] != thread_id
                    or predecessor["dispatched_from_thread_id"] != thread_id
                    or self._conn.execute("SELECT 1 FROM threads WHERE id=?", (thread_id,)).fetchone() is None
                ):
                    raise _RetryEvidenceRefusal("malformed_evidence")
                # Thread manual resolution has no stored token-to-successor join.
                # The actual producer's resolution and supersession rows are authority.
                expected.update(resolution_path="thread_manual_supersede", thread_id=thread_id)
            if prior != "escalated" or successor["revisit_of_task_id"] is not None:
                raise _RetryEvidenceRefusal("malformed_evidence")
            self._retry_require_audit(
                predecessor["id"], "escalation_resolved", actor, expected, decision="supersede",
            )
        else:
            raise _RetryEvidenceRefusal("malformed_evidence")

    @_synchronized
    def reconcile_failed_continuation(self, org: object, predecessor_id: str, body: dict) -> dict:
        """Caller holds the selected ordinary owner lease and sorted root gates."""
        return TaskReconciliation(self, body["version"]).reconcile(org, predecessor_id, body)

    def _retry_reconciliation_rows(self, *, incoming: str | None = None, outgoing: str | None = None) -> list[dict]:
        validator = TaskReconciliation(self)
        result = []
        try:
            for row, payload in validator.operations():
                semantic = strict_json(payload["canonical_command"])
                if (incoming == semantic.get("existing_successor_id")
                        or outgoing == semantic.get("predecessor_id")):
                    validator.receipt(payload["operation_key"])
                    result.append({"task_id": row["task_id"], "successor_root": semantic["existing_successor_id"],
                                   "audit_id": row["id"]})
        except ReconciliationError as exc:
            raise _RetryEvidenceRefusal(exc.code) from exc
        except (ValueError, TypeError, KeyError, IndexError, RecursionError) as exc:
            raise _RetryEvidenceRefusal("malformed_evidence") from exc
        return result

    @_synchronized
    def verify_retry_link(self, parent_id: str, target_agent: str, failed_id: str | None) -> VerifiedRetry | InvalidLineage:
        """Verify an explicit retry through recorded supersessions in this org DB.

        Inclusive limit: twenty root task records, at most nineteen edges.
        This read-only check is advisory until repeated inside the spawn transaction.
        Brief text, task numbering and arbitrary revisit links confer no authority.
        """
        try:
            local_failed = {row[0] for row in self._conn.execute(
                "SELECT id FROM tasks WHERE parent_task_id=? AND assigned_agent=? AND status='failed'",
                (parent_id, target_agent),
            )}
            if failed_id is None:
                if local_failed:
                    raise _RetryEvidenceRefusal("retry_link_required")
                return VerifiedRetry((parent_id,))
            failed = self._conn.execute("SELECT * FROM tasks WHERE id=?", (failed_id,)).fetchone()
            if failed is None:
                raise _RetryEvidenceRefusal("retry_not_found")
            if failed["status"] != "failed":
                raise _RetryEvidenceRefusal("retry_not_failed")
            if failed["assigned_agent"] != target_agent:
                raise _RetryEvidenceRefusal("retry_agent_mismatch")
            if failed["parent_task_id"] == parent_id:
                return VerifiedRetry((parent_id,))
            # A remote historical link cannot retire an unresolved local retry.
            retired = {row[0] for row in self._conn.execute(
                "SELECT revisit_of_task_id FROM tasks WHERE parent_task_id=? AND revisit_of_task_id IS NOT NULL",
                (parent_id,),
            )}
            if local_failed - retired:
                raise _RetryEvidenceRefusal("retry_link_required")
            current = self._conn.execute("SELECT * FROM tasks WHERE id=?", (parent_id,)).fetchone()
            if current is None:
                raise _RetryEvidenceRefusal("no_verified_supersession")
            team, manager = current["team"], current["assigned_agent"]
            path: list[str] = []
            while True:
                if current["id"] in path:
                    raise _RetryEvidenceRefusal("lineage_cycle")
                if len(path) == 20:
                    raise _RetryEvidenceRefusal("lineage_record_limit_20")
                if current["parent_task_id"] is not None or current["task_type"] != "task":
                    raise _RetryEvidenceRefusal("no_verified_supersession")
                if current["team"] != team:
                    raise _RetryEvidenceRefusal("team_mismatch")
                if current["assigned_agent"] != manager:
                    raise _RetryEvidenceRefusal("manager_mismatch")
                path.append(current["id"])
                if current["id"] == failed["parent_task_id"]:
                    return VerifiedRetry(tuple(path))
                if len(path) == 20:
                    raise _RetryEvidenceRefusal("lineage_record_limit_20")
                manager_rows = self._conn.execute(
                    "SELECT * FROM manager_supersessions WHERE successor_task_id=?", (current["id"],),
                ).fetchall()
                escalation_rows = self._conn.execute(
                    "SELECT task_id,agent,payload FROM audit_log WHERE action='escalation_superseded' "
                    "AND CASE WHEN json_valid(payload) THEN json_extract(payload,'$.successor_root') END=?",
                    (current["id"],),
                ).fetchall()
                reconciliation_rows = self._retry_reconciliation_rows(incoming=current["id"])
                predecessors = ({r["predecessor_task_id"] for r in manager_rows}
                                | {r["task_id"] for r in escalation_rows}
                                | {r["task_id"] for r in reconciliation_rows})
                if not predecessors:
                    raise _RetryEvidenceRefusal("no_verified_supersession")
                if len(predecessors) != 1:
                    raise _RetryEvidenceRefusal("ambiguous_predecessor")
                predecessor_id = predecessors.pop()
                if predecessor_id in path:
                    raise _RetryEvidenceRefusal("lineage_cycle")
                predecessor = self._conn.execute("SELECT * FROM tasks WHERE id=?", (predecessor_id,)).fetchone()
                if (predecessor is None or predecessor["status"] !=
                        ("failed" if reconciliation_rows else "superseded")):
                    raise _RetryEvidenceRefusal("predecessor_not_superseded")
                outgoing = {r[0] for r in self._conn.execute(
                    "SELECT successor_task_id FROM manager_supersessions WHERE predecessor_task_id=?", (predecessor_id,),
                )}
                outgoing_audits = self._retry_audits(predecessor_id, "escalation_superseded")
                for audit_actor, payload in outgoing_audits:
                    successor_id = payload.get("successor_root")
                    if audit_actor != "founder" or not isinstance(successor_id, str) or not successor_id:
                        raise _RetryEvidenceRefusal("malformed_evidence")
                    outgoing.add(successor_id)
                outgoing_reconciliations = self._retry_reconciliation_rows(outgoing=predecessor_id)
                outgoing.update(row["successor_root"] for row in outgoing_reconciliations)
                if len(outgoing) > 1:
                    raise _RetryEvidenceRefusal("competing_successors")
                if sum(bool(rows) for rows in (manager_rows, escalation_rows, reconciliation_rows)) > 1:
                    raise _RetryEvidenceRefusal("ambiguous_predecessor")
                if reconciliation_rows:
                    if len(reconciliation_rows) != 1 or outgoing_reconciliations != reconciliation_rows:
                        raise _RetryEvidenceRefusal("ambiguous_predecessor")
                elif manager_rows:
                    self._retry_manager_edge(predecessor, current, manager_rows)
                else:
                    normalized = {json.dumps(payload, sort_keys=True) for _, payload in outgoing_audits}
                    if len(normalized) != 1:
                        raise _RetryEvidenceRefusal("ambiguous_predecessor")
                    self._retry_escalation_edge(predecessor, current, outgoing_audits[0][1])
                current = predecessor
        except _RetryEvidenceRefusal as exc:
            return InvalidLineage(str(exc))

    def _retry_claim_matches(self, claim: RetryClaim, *, pending: bool = False) -> bool:
        if claim.status != TaskStatus.IN_PROGRESS or claim.block_kind is not None or claim.cancelled_at is not None:
            return False
        task = self.get_task(claim.task_id)
        if (task is None or task.status != (TaskStatus.PENDING if pending else TaskStatus.IN_PROGRESS)
                or task.block_kind is not None or task.cancelled_at is not None
                or not claim.current_session_id or not claim.assigned_agent
                or replace(RetryClaim.from_task(task, result_row_id=claim.result_row_id),
                           status=TaskStatus.IN_PROGRESS if pending else task.status) != claim):
            return False
        if claim.result_row_id is not None:
            row = self._conn.execute(
                "SELECT task_id, agent, session_id FROM task_results WHERE id = ?",
                (claim.result_row_id,),
            ).fetchone()
            if row is None or tuple(row) != (claim.task_id, claim.assigned_agent, claim.current_session_id):
                return False
        return True

    @_synchronized
    def complete_claimed_task(
        self, claim: RetryClaim, *, note: str, output_dir: str | None,
        capture: AbstractContextManager[None],
    ) -> bool:
        """Revalidate the ordinary result and capture only its own terminal write."""
        if self._conn.in_transaction:
            raise RuntimeError("ordinary completion requires its own writer")
        with self._task_owner_mutation(claim.task_id):
            if not self._retry_claim_matches(claim):
                return False
            with capture:
                now = datetime.now(timezone.utc).isoformat()
                with closing(self._conn.execute(
                    """UPDATE tasks SET status='completed', block_kind=NULL, note=?,
                              final_output_dir=?, completed_at=?, updated_at=?
                         WHERE id=? AND status='in_progress' AND block_kind IS NULL
                           AND cancelled_at IS NULL AND completed_at IS NULL
                           AND assigned_agent=? AND current_session_id=?
                           AND orchestration_step_count=?""",
                    (note, output_dir, now, datetime.now(timezone.utc).isoformat(),
                     claim.task_id, claim.assigned_agent, claim.current_session_id, claim.step),
                )) as update:
                    if update.rowcount != 1:
                        return False
            self._conn.commit()
            return True

    @_synchronized
    def cancelled_return_matches(self, claim: RetryClaim) -> bool:
        """Require the cancellation receipt for the live root that crossed Guard B.

        Escalation can enqueue a followup before Continue starts a new step.
        Only a receipt after cancellation can cover this terminal notice.
        """
        if (claim.status != TaskStatus.IN_PROGRESS or claim.block_kind is not None
                or claim.cancelled_at is not None or not claim.current_session_id
                or not claim.assigned_agent or type(claim.result_row_id) is not int):
            return False
        with closing(self._conn.execute(
            """SELECT 1 FROM tasks t JOIN task_results r ON r.task_id=t.id
                 WHERE t.id=? AND t.parent_task_id IS NULL AND t.status='cancelled'
                   AND t.cancelled_at IS NOT NULL AND t.completed_at=t.cancelled_at
                   AND t.block_kind IS NULL AND t.final_output_dir IS NULL
                   AND t.assigned_agent=? AND t.current_session_id=? AND t.orchestration_step_count=?
                   AND t.team=? AND t.revision_count=? AND t.active_chain IS ? AND t.active_fanout IS ?
                   AND r.id=? AND r.agent=t.assigned_agent AND r.session_id=t.current_session_id
                   AND r.status<>'blocked'
                   AND NOT EXISTS (SELECT 1 FROM task_results newer WHERE newer.task_id=t.id
                                   AND newer.agent=r.agent AND newer.session_id=r.session_id AND newer.id>r.id)
                   AND EXISTS (
                       SELECT 1 FROM audit_log cancel
                        WHERE cancel.task_id=t.id AND cancel.action='task_cancelled'
                          AND NOT EXISTS (
                              SELECT 1 FROM audit_log notice
                               WHERE notice.task_id=t.id AND notice.id>cancel.id
                                 AND notice.action='thread_task_followup_enqueued'))""",
            (claim.task_id, claim.assigned_agent, claim.current_session_id, claim.step,
             claim.team, claim.revision, claim.active_chain, claim.active_fanout, claim.result_row_id),
        )) as rows:
            return rows.fetchone() is not None

    def _retry_spawn_check(self, parent_id: str, children: list, claim: RetryClaim,
                           revision_delta: int = 0, revision_cap: int = 0,
                           *, ordinary: bool = False) -> InvalidLineage | LostClaim | None:
        if parent_id != claim.task_id or not self._retry_claim_matches(claim):
            return LostClaim()
        for child in children:
            if child.parent_task_id != parent_id:
                return InvalidLineage("child_parent_mismatch")
            outcome = self.verify_retry_link(parent_id, child.assigned_agent, child.revisit_of_task_id)
            if isinstance(outcome, InvalidLineage):
                return outcome
        delta = 0
        if ordinary:
            row = self._conn.execute(
                "SELECT assigned_agent FROM tasks WHERE parent_task_id = ? "
                "AND status IN ('completed', 'failed') ORDER BY created_at, id LIMIT 1",
                (parent_id,),
            ).fetchone()
            delta = int(row is not None and row[0] == children[0].assigned_agent
                        and row[0] != claim.assigned_agent)
        if delta != revision_delta or (delta and revision_cap > 0 and claim.revision >= revision_cap):
            return LostClaim()
        return None

    @_synchronized
    def try_park_on_jobs(
        self, expected_claim: RetryClaim, *, blocked_on_job_ids: str,
        note: str | None,
    ) -> bool:
        """Park only the same uncancelled decision owner; a lost claim is inert."""
        from runtime.infrastructure.audit_logger import AuditLogger

        with self.task_transition_transaction():
            self._guard_coding_task_mutation_uncommitted(expected_claim.task_id)
            if not self._retry_claim_matches(expected_claim) or expected_claim.result_row_id is None:
                return False
            result = self.get_callback_result_row(
                expected_claim.task_id, expected_claim.assigned_agent, expected_claim.current_session_id)
            ids = json.loads(blocked_on_job_ids)
            if (result is None or result["id"] != expected_claim.result_row_id or result["status"] != "blocked"
                    or (result["output_summary"] or "") != note or not ids
                    or json.loads(result["waiting_on_job_ids"] or "[]") != ids
                    or any(self.execute("SELECT 1 FROM jobs WHERE id=? AND task_id=? AND agent_name=?",
                                        (jid, expected_claim.task_id, expected_claim.assigned_agent)).fetchone() is None
                           for jid in ids)):
                return False
            self.update_task_uncommitted(expected_claim.task_id, block_kind=BlockKind.BLOCKED_ON_JOB,
                                         blocked_on_job_ids=blocked_on_job_ids, note=note)
            AuditLogger(self).log_task_blocked_on_jobs(
                expected_claim.task_id, expected_claim.assigned_agent, ids, (note or "")[:200], uncommitted=True)
            return True

    @_synchronized
    def try_retry_feedback(self, expected_claim: RetryClaim, feedback: str) -> PendingRetry | LostClaim:
        """A: commit existing feedback result/audit and PENDING as one owned write."""
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            if not self._retry_claim_matches(expected_claim):
                self._conn.rollback()
                return LostClaim()
            pending = self._retry_feedback_uncommitted(expected_claim, feedback)
            if isinstance(pending, LostClaim):
                self._conn.rollback()
                return pending
            self._conn.commit()
            return pending
        except BaseException:
            self._conn.rollback()
            raise

    def _retry_feedback_uncommitted(
        self, expected_claim: RetryClaim, feedback: str, correction: dict | None = None,
    ) -> PendingRetry | LostClaim:
        """Caller owns BEGIN/claim/commit and rollback on LostClaim."""
        self._insert_task_result(
            task_id=expected_claim.task_id, agent=expected_claim.assigned_agent,
            session_id="", status="completed", confidence_score=0,
            output_summary=feedback, risks_flagged=[],
        )
        result_id = self._conn.execute("SELECT last_insert_rowid()").fetchone()[0]
        self.insert_audit_log_uncommitted(
            task_id=expected_claim.task_id, agent="orchestrator", action="orchestration_step",
            payload={"step_number": expected_claim.step,
                     "decision": {"action": "feedback", "reason": feedback},
                     **({"attachment_correction": {**correction, "feedback_result_id": result_id}}
                        if correction is not None else {})},
        )
        cursor = self._conn.execute(
            """UPDATE tasks SET status = 'pending', block_kind = NULL, updated_at = ?
               WHERE id = ? AND status = ? AND block_kind IS ?
                   AND cancelled_at IS NULL""",
            (datetime.now(timezone.utc).isoformat(), expected_claim.task_id,
             expected_claim.status.value, expected_claim.block_kind),
        )
        if cursor.rowcount != 1:
            return LostClaim()
        return PendingRetry(expected_claim, result_id, feedback)

    def _attachment_correction_rows_txn(self, task_id: str) -> list:
        return self._conn.execute(
            "SELECT * FROM audit_log WHERE task_id=? AND action='orchestration_step' ORDER BY id",
            (task_id,),
        ).fetchall()

    def _attachment_initial_result_txn(self, task_id: str, result_id: int, step: int,
                                       audits: list, *, before_audit_id: int | None = None):
        _attachment_history_require(type(result_id) is int and result_id > 0
                                    and type(step) is int and step > 0)
        row = self._conn.execute("SELECT * FROM task_results WHERE id=?", (result_id,)).fetchone()
        _attachment_history_require(row is not None and row["task_id"] == task_id
                                    and row["status"] == "completed"
                                    and type(row["agent"]) is str and bool(row["agent"])
                                    and type(row["session_id"]) is str and bool(row["session_id"])
                                    and type(row["decision_json"]) is str and bool(row["decision_json"]))
        _attachment_emitted_timestamp(row["created_at"])
        try:
            raw = strict_json(row["decision_json"], allow_floats=True)
            decision = NextStep.model_validate(raw)
        except (ReconciliationError, ValueError) as exc:
            raise ValueError("attachment accepted decision evidence is invalid") from exc
        _attachment_history_require(decision.action in {"delegate", "fanout"})
        matching = []
        for audit, payload in audits:
            if payload["step_number"] != step or payload["decision"].get("action") == "feedback":
                continue
            # The exact contemporaneous initial action is required, with only
            # the existing parser's parallel alias/default interpretation.
            _attachment_history_require(before_audit_id is None or audit["id"] < before_audit_id)
            try:
                audited_decision = NextStep.model_validate(payload["decision"])
            except ValueError as exc:
                raise ValueError("attachment initial step evidence is invalid") from exc
            _attachment_history_require(audit["agent"] == "orchestrator"
                                        and audited_decision.model_dump() == decision.model_dump())
            matching.append(audit["id"])
        _attachment_history_require(len(matching) == 1)
        return row

    def _attachment_correction_history_txn(self, task_id: str) -> list[dict]:
        """Read ALL exact-task rows strictly, without repairing or charging legacy rows."""
        audits = []
        for row in self._attachment_correction_rows_txn(task_id):
            try:
                payload = strict_json(row["payload"], allow_floats=True)
            except ReconciliationError as exc:
                raise ValueError("attachment exact-task step history is undecodable") from exc
            _attachment_history_require(type(row["id"]) is int and row["id"] > 0
                                        and row["task_id"] == task_id
                                        and row["action"] == "orchestration_step"
                                        and type(payload.get("step_number")) is int
                                        and payload["step_number"] > 0
                                        and type(payload.get("decision")) is dict
                                        and type(payload["decision"].get("action")) is str)
            _attachment_history_require(payload["decision"]["action"] in
                                        {"delegate", "done", "escalate", "fanout", "parallel", "supersede", "feedback"})
            if payload["decision"]["action"] == "feedback":
                _attachment_history_require(type(payload["decision"].get("reason")) is str)
            else:
                try:
                    NextStep.model_validate(payload["decision"])
                except ValueError as exc:
                    raise ValueError("attachment exact-task decision history is invalid") from exc
            audits.append((row, payload))
        history, used_results, last_step = [], set(), 0
        for audit, payload in audits:
            if "attachment_correction" not in payload:
                continue
            marker = payload["attachment_correction"]
            _attachment_history_require(set(payload) == {"step_number", "decision", "attachment_correction"}
                                        and audit["agent"] == "orchestrator" and type(marker) is dict)
            _attachment_history_require(set(marker) == {"version", "opportunity", "accepted_result_id",
                "accepted_session_id", "feedback_result_id", "error_code"})
            _attachment_history_require(type(marker["version"]) is int and marker["version"] == 1
                and type(marker["opportunity"]) is int and marker["opportunity"] == len(history)+1
                and len(history) < 2 and payload["step_number"] > last_step
                and type(marker["error_code"]) is str and marker["error_code"] in _ATTACHMENT_ERROR_CODES
                and type(marker["accepted_session_id"]) is str and bool(marker["accepted_session_id"])
                and set(payload["decision"]) == {"action", "reason"}
                and payload["decision"]["action"] == "feedback"
                and type(payload["decision"]["reason"]) is str)
            accepted_id, feedback_id = marker["accepted_result_id"], marker["feedback_result_id"]
            _attachment_history_require(type(accepted_id) is int and type(feedback_id) is int
                and 0 < accepted_id < feedback_id and accepted_id not in used_results
                and feedback_id not in used_results)
            accepted = self._attachment_initial_result_txn(task_id, accepted_id, payload["step_number"],
                                                         audits, before_audit_id=audit["id"])
            _attachment_history_require(accepted["session_id"] == marker["accepted_session_id"])
            feedback = self._conn.execute("SELECT * FROM task_results WHERE id=?", (feedback_id,)).fetchone()
            _attachment_history_require(feedback is not None and feedback["task_id"] == task_id
                and feedback["agent"] == accepted["agent"] and feedback["session_id"] == ""
                and feedback["status"] == "completed" and type(feedback["confidence_score"]) is int
                and feedback["confidence_score"] == 0 and feedback["decision_json"] is None
                and feedback["output_summary"] == payload["decision"]["reason"]
                and feedback["risks_flagged"] == "[]"
                and all(feedback[field] is None for field in ("learnings", "duration_seconds", "token_count",
                    "estimated_cost", "output_dir", "waiting_on_job_ids", "verdict", "local_ci")))
            _attachment_emitted_timestamp(audit["timestamp"])
            _attachment_emitted_timestamp(feedback["created_at"])
            used_results.update((accepted_id, feedback_id))
            last_step = payload["step_number"]
            history.append(marker)
        return history

    @_synchronized
    def try_attachment_retry_feedback(
        self, expected_claim: RetryClaim, feedback: str, attachment_error: str,
    ) -> PendingRetry | LostClaim | AttachmentCorrectionStopped:
        """One original-claim reservation owns count and either A or the final stop."""
        if type(attachment_error) is not str or attachment_error not in _ATTACHMENT_ERROR_CODES:
            raise ValueError("unrecognized attachment correction code")
        if type(feedback) is not str or not feedback:
            raise ValueError("attachment correction feedback is required")
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            if not self._retry_claim_matches(expected_claim):
                self._conn.rollback()
                return LostClaim()
            task = self._conn.execute("SELECT * FROM tasks WHERE id=?", (expected_claim.task_id,)).fetchone()
            _attachment_history_require(task["task_type"] == "task")
            history = self._attachment_correction_history_txn(expected_claim.task_id)
            audits = [(row, strict_json(row["payload"], allow_floats=True))
                      for row in self._attachment_correction_rows_txn(expected_claim.task_id)]
            accepted = self._attachment_initial_result_txn(expected_claim.task_id,
                                                          expected_claim.result_row_id, expected_claim.step, audits)
            _attachment_history_require(accepted["agent"] == expected_claim.assigned_agent
                                        and accepted["session_id"] == expected_claim.current_session_id
                                        and all(accepted["id"] not in {m["accepted_result_id"], m["feedback_result_id"]}
                                                for m in history))
            if history:
                last_audit_step = max(payload["step_number"] for _, payload in audits
                                      if "attachment_correction" in payload)
                _attachment_history_require(expected_claim.step > last_audit_step)
            if len(history) < 2:
                pending = self._retry_feedback_uncommitted(expected_claim, feedback, {
                    "version": 1, "opportunity": len(history)+1,
                    "accepted_result_id": accepted["id"], "accepted_session_id": accepted["session_id"],
                    "error_code": attachment_error,
                })
                if isinstance(pending, LostClaim):
                    self._conn.rollback()
                    return pending
                self._conn.commit()
                return pending
            # Count2 never writes a third feedback or enters B.
            if not self._retry_claim_matches(expected_claim):
                self._conn.rollback()
                return LostClaim()
            now = datetime.now(timezone.utc).isoformat()
            note = "attachment correction opportunities exhausted (2): " + feedback
            before = self.terminal_worktree_task_projection(expected_claim.task_id)
            envelope = self.get_active_authority_continue_envelope(expected_claim.task_id)
            audit_pair = ()
            if task["parent_task_id"] is None:
                ids = self._escalate_runtime_uncommitted(
                    expected_claim.task_id, reason=note, agent="orchestrator",
                    reason_code="attachment_correction_exhausted", now=now,
                    state_predicate="status = ? AND block_kind IS NULL", state_args=("in_progress",),
                )
                _attachment_history_require(ids is not None)
                audit_pair = tuple(json.dumps(dict(self._conn.execute(
                    "SELECT * FROM audit_log WHERE id=?", (audit_id,)).fetchone()), sort_keys=True)
                    for audit_id in ids)
            else:
                self._conn.execute("UPDATE tasks SET status='failed', block_kind=NULL, note=?, "
                    "completed_at=?, updated_at=?, active_chain=NULL, active_fanout=NULL WHERE id=?",
                    (note, now, now, expected_claim.task_id))
            stopped_task = self._conn.execute("SELECT * FROM tasks WHERE id=?", (expected_claim.task_id,)).fetchone()
            stopped = AttachmentCorrectionStopped(
                expected_claim, tuple(stopped_task[key] for key in _ATTACHMENT_STOP_FIELDS),
                _attachment_material_digest(accepted), audit_pair,
                json.dumps(dict(envelope), sort_keys=True) if envelope is not None else None,
                json.dumps(before, sort_keys=True) if before is not None else None,
                json.dumps(self.terminal_worktree_task_projection(expected_claim.task_id), sort_keys=True),
            )
            self._conn.commit()
            return stopped
        except BaseException:
            self._conn.rollback()
            raise

    @_synchronized
    def admit_retry_feedback(self, pending: PendingRetry, enqueue) -> str | LostClaim:
        """B: no-write admission; hold the writer reservation through synchronous enqueue.

        Queue insertion is not a claim and is not crash-atomic with SQLite.
        Startup may enqueue PENDING again after either side of this boundary.
        A queue publication timeout must definitively refuse its pending put;
        it leaves this committed PENDING feedback intact for rediscovery. Keep
        the writer reservation until the synchronous insertion/refusal returns.
        """
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            if not self._retry_claim_matches(pending.claim, pending=True):
                return LostClaim()
            row = self._conn.execute(
                "SELECT task_id, agent, session_id, status, output_summary FROM task_results WHERE id = ?",
                (pending.result_id,),
            ).fetchone()
            if row is None or tuple(row) != (pending.claim.task_id, pending.claim.assigned_agent,
                                             "", "completed", pending.feedback):
                return LostClaim()
            if enqueue is None:
                return "not_configured"
            enqueue()
            return "enqueued"
        finally:
            self._conn.rollback()

    def _validate_decision_attributes(
        self, targets: list[tuple[str, Any]], actor_id: str | None,
    ) -> dict[str, dict]:
        """Inventory every map under the caller's writer, before allocation.

        Only omission becomes {}. PR3 owns all value/definition validation.
        Future maps are proposals: this read neither admits nor freezes them.
        """
        errors: dict[str, list[str]] = {}
        values: dict[str, dict] = {}
        for path, raw in targets:
            if not isinstance(actor_id, str) or not actor_id:
                errors[path] = ["missing_provenance"]
                continue
            if raw is _ATTRIBUTES_ABSENT:
                raw = {}
            if not isinstance(raw, dict):
                errors[path] = ["expected_object"]
                continue
            try:
                validate_initial_attributes(self, raw)
            except AttributeValidationError as exc:
                errors.update({f"{path}.{key}": reasons for key, reasons in exc.errors.items()})
            values[path] = raw
        if errors:
            raise AttributeValidationError(errors)
        return values

    @_task_move_admission
    @_synchronized
    def try_delegate_many(
        self, parent_id: str, children: list | Callable[[], dict], *, parent_note: str = "",
        active_fanout_json: str | None = None,
        children_attachments: list[list[dict] | None] | None = None,
        carrier_chains: list[dict] | None = None,
        uploaded_by: str = "orchestrator",
        expected_claim: RetryClaim,
        attribute_targets: list[tuple[str, Any]] | None = None,
    ) -> SpawnOutcome:
        """Atomic CAS: insert N child tasks + transition parent to
        IN_PROGRESS(DELEGATED) under a single explicit SQL transaction.

        All child inserts, parent status/block_kind/active_fanout update,
        note write, attachment links/audit rows, and pipeline carrier chain
        materialization (active_chain + first leg insert) happen in one
        transaction. On any exception the transaction rolls back — no partial
        children, no orphan rows, no orphan attachment links, no orphan
        carrier state.

        Same cancel-race semantics as try_delegate (single-child): if the
        parent is cancelled or already terminal at the time of the guarded
        SELECT, no children are inserted and the parent is not overwritten.

        When ``children_attachments`` is provided, it must be a list of the
        same length as ``children``; each element is either a list of
        attachment param dicts for that child, or None/empty.

        When ``carrier_chains`` is provided, it must be a list of dicts with
        keys ``child_index`` (int), ``active_chain_json`` (str), and
        ``first_leg`` (dict with keys: id, team, brief, assigned_agent,
        status, session_timeout_seconds, task_type). The first leg is
        inserted as a child of the carrier within the same transaction.

        Committed carries direct child/carrier IDs. InvalidLineage and
        LostClaim carry no writes; the original claim is checked before
        lineage. BEGIN IMMEDIATE precedes both authoritative rereads.

        Callable batches allocate records/ID-derived metadata only after the
        original claim and complete attribute inventory have been checked.
        """
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            if parent_id != expected_claim.task_id or not self._retry_claim_matches(expected_claim):
                self._conn.rollback()
                return LostClaim()
            attribute_values = (self._validate_decision_attributes(attribute_targets, expected_claim.assigned_agent)
                                if attribute_targets is not None else None)
            if callable(children):
                batch = children()
                children = batch["children"]
                parent_note = batch["parent_note"]
                active_fanout_json = batch["active_fanout_json"]
                carrier_chains = batch["carrier_chains"]
            refusal = self._retry_spawn_check(
                parent_id, children, expected_claim,

            )
            if refusal is not None:
                self._conn.rollback()
                return refusal
            now = now_ts = datetime.now(timezone.utc).isoformat()
            for i, child in enumerate(children):
                self._conn.execute(
                    """INSERT INTO tasks (id, status, assigned_agent, team, brief,
                       revision_count, created_at, updated_at, completed_at, parent_task_id,
                       revisit_of_task_id, dispatched_from_thread_id,
                       block_kind, note,
                       orchestration_step_count, session_timeout_seconds,
                       model_override, reasoning_effort_override, override_source, task_type, active_fanout)
                       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (
                        child.id,
                        child.status.value,
                        child.assigned_agent,
                        child.team,
                        child.brief,
                        child.revision_count,
                        child.created_at.isoformat(),
                        child.updated_at.isoformat(),
                        child.completed_at.isoformat() if child.completed_at else None,
                        child.parent_task_id,
                        child.revisit_of_task_id,
                        child.dispatched_from_thread_id,
                        child.block_kind.value if child.block_kind else None,
                        child.note,
                        child.orchestration_step_count,
                        child.session_timeout_seconds,
                        child.model_override, child.reasoning_effort_override, child.override_source,
                        child.task_type,
                        child.active_fanout,
                    ),
                )
                self._insert_task_owner_uncommitted(child.id)
                if attribute_values is not None:
                    write_initial_attributes_uncommitted(self, child.id,
                        attribute_values[f"children[{i}].attributes"],
                        actor_id=expected_claim.assigned_agent, actor_kind="agent")
                self._record_task_overrides_uncommitted(child)
                # Insert attachment links for this child if present.
                child_atts = None
                if children_attachments and i < len(children_attachments):
                    child_atts = children_attachments[i]
                if child_atts:
                    self._insert_task_attachments_txn(
                        child.id, child_atts, uploaded_by,
                    )
            # Materialize pipeline carrier chains within the same transaction.
            # active_chain on the carrier + first leg insert as child of carrier
            # are atomic with the fanout spawn — no partial carrier state.
            if carrier_chains:
                for cc in carrier_chains:
                    ci = cc["child_index"]
                    cid = children[ci].id
                    self._conn.execute(
                        "UPDATE tasks SET active_chain = ? WHERE id = ?",
                        (json.dumps({**json.loads(cc["active_chain_json"]), "current_child_id": cc["first_leg"]["id"]}), cid),
                    )
                    fl = cc["first_leg"]
                    self._conn.execute(
                        """INSERT INTO tasks (id, status, assigned_agent, team, brief,
                           revision_count, created_at, updated_at, completed_at,
                           parent_task_id, revisit_of_task_id, dispatched_from_thread_id,
                           block_kind, note,
                           orchestration_step_count, session_timeout_seconds,
                           model_override, reasoning_effort_override, override_source, task_type,
                           active_fanout)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            fl["id"],
                            fl["status"].value if isinstance(fl["status"], TaskStatus) else fl["status"],
                            fl["assigned_agent"],
                            fl["team"],
                            fl["brief"],
                            fl.get("revision_count", 0),
                            fl.get("created_at", now),
                            fl.get("updated_at", now),
                            None,
                            cid,
                            None,
                            None,
                            None,
                            None,
                            fl.get("orchestration_step_count", 0),
                            fl.get("session_timeout_seconds", 0),
                            fl.get("model_override"), fl.get("reasoning_effort_override"), fl.get("override_source"),
                            fl.get("task_type", "subtask"),
                            None,
                        ),
                    )
                    self._insert_task_owner_uncommitted(fl["id"])
                    if attribute_values is not None:
                        write_initial_attributes_uncommitted(self, fl["id"],
                            attribute_values[f"children[{ci}].first_leg.attributes"],
                            actor_id=expected_claim.assigned_agent, actor_kind="agent")
                    self._record_task_overrides_uncommitted(children[ci].model_copy(update={"id": fl["id"]}))
            self._conn.execute(
                """UPDATE tasks
                   SET status = ?, block_kind = ?, note = ?, active_fanout = ?, updated_at = ?
                   WHERE id = ?""",
                (TaskStatus.IN_PROGRESS.value, BlockKind.DELEGATED.value, parent_note,
                 active_fanout_json, now, parent_id),
            )
            self._conn.commit()
            return Committed(tuple(child.id for child in children))
        except BaseException:
            self._conn.rollback()
            raise

    @_task_move_admission
    @_synchronized
    def try_delegate(
        self, parent_id: str, child: TaskRecord | Callable[[], TaskRecord], *,
        parent_note: str | Callable[[TaskRecord], str],
        attachments: list[dict] | None = None,
        active_chain_json: str | None = None,
        uploaded_by: str = "orchestrator",
        expected_claim: RetryClaim,
        revision_delta: int = 0,
        revision_cap: int = 0,
        attribute_targets: list[tuple[str, Any]] | None = None,
    ) -> SpawnOutcome:
        """Commit the child, attachments, chain and ordinary revision atomically.

        BEGIN IMMEDIATE under RLock precedes original claim, callback binding,
        lineage and worker-of-record rereads. LostClaim takes precedence over
        InvalidLineage. Neither refusal writes; Committed alone permits enqueue.
        All actual write/serialization errors roll back and propagate, preserving
        prior callback results, decisions and parent state.
        """
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            if parent_id != expected_claim.task_id or not self._retry_claim_matches(expected_claim):
                self._conn.rollback()
                return LostClaim()
            attribute_values = (self._validate_decision_attributes(attribute_targets, expected_claim.assigned_agent)
                                if attribute_targets is not None else None)
            if callable(child):
                child = child()
            if callable(parent_note):
                parent_note = parent_note(child)
            refusal = self._retry_spawn_check(
                parent_id, [child], expected_claim,
                revision_delta, revision_cap, ordinary=True,
            )
            if refusal is not None:
                self._conn.rollback()
                return refusal
            now = now_ts = datetime.now(timezone.utc).isoformat()
            self._conn.execute(
                """INSERT INTO tasks (id, status, assigned_agent, team, brief,
                   revision_count, created_at, updated_at, completed_at, parent_task_id,
                   revisit_of_task_id, dispatched_from_thread_id,
                   block_kind, note,
                   orchestration_step_count, session_timeout_seconds,
                   model_override, reasoning_effort_override, override_source, task_type, active_fanout,
                   current_session_id, zombie_flagged_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    child.id,
                    child.status.value,
                    child.assigned_agent,
                    child.team,
                    child.brief,
                    child.revision_count,
                    child.created_at.isoformat(),
                    child.updated_at.isoformat(),
                    child.completed_at.isoformat() if child.completed_at else None,
                    child.parent_task_id,
                    child.revisit_of_task_id,
                    child.dispatched_from_thread_id,
                    child.block_kind.value if child.block_kind else None,
                    child.note,
                    child.orchestration_step_count,
                    child.session_timeout_seconds,
                    child.model_override, child.reasoning_effort_override, child.override_source,
                    child.task_type,
                    child.active_fanout,
                    child.current_session_id,
                    child.zombie_flagged_at.isoformat() if child.zombie_flagged_at else None,
                ),
            )
            self._insert_task_owner_uncommitted(child.id)
            if attribute_values is not None:
                write_initial_attributes_uncommitted(self, child.id, attribute_values["attributes"],
                    actor_id=expected_claim.assigned_agent, actor_kind="agent")
            self._record_task_overrides_uncommitted(child)
            if attachments:
                self._insert_task_attachments_txn(
                    child.id, attachments, uploaded_by,
                )
            # Write active_chain within the same transaction so a crash or
            # write failure rolls back child + parent + chain atomically.
            if active_chain_json is not None:
                self._conn.execute(
                    "UPDATE tasks SET active_chain = ? WHERE id = ?",
                    (json.dumps({**json.loads(active_chain_json), "current_child_id": child.id}), parent_id),
                )
            now = datetime.now(timezone.utc).isoformat()
            self._conn.execute(
                """UPDATE tasks
                   SET status = ?, block_kind = ?, note = ?, updated_at = ?, revision_count = revision_count + ?
                   WHERE id = ?""",
                (TaskStatus.IN_PROGRESS.value, BlockKind.DELEGATED.value, parent_note,
                 now, revision_delta, parent_id),
            )
            self._conn.commit()
            return Committed((child.id,))
        except BaseException:
            self._conn.rollback()
            raise

    @_task_move_admission
    @_synchronized
    def try_claim_for_step(
        self,
        task_id: str,
        expected_status: TaskStatus,
        expected_block_kind: BlockKind | None,
        new_count: int, *, expected: TaskRecord | None = None, metadata: dict | None = None,
    ) -> bool:
        """Atomic compare-and-swap for the run_step entry transition.

        Transitions the row to status=in_progress, clears block_kind/note, and
        sets orchestration_step_count=new_count under the writer. A waiting
        task also requires its observed owner, step, session, exact ID bytes
        and terminal jobs. Its wait and resume audit change together.

        Why this exists: two workers can pop the same task_id (e.g. a multi-
        child fan-in double-enqueued the parent). Without this CAS, both pass
        the check-then-update at run_step steps 1→3 and both spawn an agent
        subprocess. The writer rechecks the snapshot before spending the step.

        THR-229 C3d3b mandatory fallback fence: this ordinary claim is NOT
        generation admission.  In the SAME ``BEGIN IMMEDIATE`` that would claim
        the task, a root whose durable ``authority_policy_v2_root_dispatch``
        pointer is ``pending`` (a live v2 continuation generation) refuses --
        the task cannot win on status/block_kind alone.  An untagged or stale
        queue item therefore can never adopt today's generation: the tagged
        ``try_claim_v2_continuation_generation`` path is the only admission and
        it authenticates the exact metadata token G.  Roots with no pending
        pointer keep their unchanged ordinary behavior.
        """
        with self.task_transition_transaction():
            pause = getattr(self, "_task_pause_store", None)
            if pause is not None:
                pause.held_uncommitted(task_id)
            return self._try_claim_for_step_uncommitted(
                task_id, expected_status, expected_block_kind, new_count, expected=expected, metadata=metadata,
            )

    @_synchronized
    def ordinary_wait_outcomes(self, task: TaskRecord) -> dict[str, str] | None:
        """Check readiness before launch preparation and again in the claim writer."""
        if (task.status != TaskStatus.IN_PROGRESS or task.block_kind != BlockKind.BLOCKED_ON_JOB
                or not task.assigned_agent or not task.current_session_id or task.cancelled_at is not None):
            return None
        try:
            ids = json.loads(task.blocked_on_job_ids or "[]")
        except (TypeError, ValueError, RecursionError):
            return None
        if (not isinstance(ids, list) or not ids or any(not isinstance(j, str) or not j for j in ids)
                or ids != sorted(set(ids))):
            return None
        outcomes = {}
        for jid in ids:
            job = self.execute("SELECT task_id,agent_name,status FROM jobs WHERE id=?", (jid,)).fetchone()
            if (job is None or job["task_id"] != task.id or job["agent_name"] != task.assigned_agent
                    or job["status"] not in {"completed", "failed", "rejected"}):
                return None
            outcomes[jid] = job["status"]
        return outcomes

    def _try_claim_for_step_uncommitted(
        self, task_id: str, expected_status: TaskStatus,
        expected_block_kind: BlockKind | None, new_count: int, *,
        expected: TaskRecord | None, metadata: dict | None, audit_ids: list[int] | None = None,
    ) -> bool:
        """Join the admission writer. A prepared or direct loser spends no wait."""
        if not self._conn.in_transaction:
            raise RuntimeError("task admission requires a writer transaction")
        self._guard_coding_task_mutation_uncommitted(task_id)
        if self.execute(
            """SELECT 1 FROM authority_policy_v2_root_dispatch
               WHERE root_task_id=? AND state='pending'""", (task_id,),
        ).fetchone() is not None:
            return False
        current = self.get_task(task_id)
        if (current is None or current.cancelled_at is not None or current.status != expected_status
                or current.block_kind != expected_block_kind or current.orchestration_step_count + 1 != new_count
                or (expected is not None and (expected.id != task_id or expected.status != current.status
                    or expected.block_kind != current.block_kind or expected.cancelled_at is not None
                    or expected.assigned_agent != current.assigned_agent or expected.team != current.team
                    or expected.parent_task_id != current.parent_task_id or expected.task_type != current.task_type
                    or expected.current_session_id != current.current_session_id
                    or expected.orchestration_step_count != current.orchestration_step_count
                    or expected.blocked_on_job_ids != current.blocked_on_job_ids))):
            return False
        changes = {}
        outcomes = {}
        if current.block_kind == BlockKind.BLOCKED_ON_JOB:
            outcomes = self.ordinary_wait_outcomes(current)
            if expected is None or outcomes is None:
                return False
            # Legacy launch binds later. Never replay the previous blocking
            # callback as the new step if the process stops before that bind.
            changes.update(blocked_on_job_ids=None, current_session_id=None)
        elif (expected is not None and current.blocked_on_job_ids
              and self._spent_job_wait_uncommitted(current)):
            changes["blocked_on_job_ids"] = None
        self.update_task_uncommitted(task_id, status=TaskStatus.IN_PROGRESS, block_kind=None,
                                     note=None, orchestration_step_count=new_count, **changes)
        if outcomes:
            from runtime.infrastructure.audit_logger import AuditLogger
            md = metadata or {}
            receipt = AuditLogger(self).log_task_resumed_from_jobs(
                task_id, list(outcomes), md.get("trigger", "unknown"), md.get("triggering_job_id"),
                outcomes, uncommitted=True,
            )
            if audit_ids is not None:
                audit_ids.append(receipt)
        return True

    def _spent_job_wait_uncommitted(self, task: TaskRecord) -> bool:
        """Prove old residue only after independent ordinary admission, before rebinding.

        The old receipt did not carry a session ID. Require the consecutive
        real results, intervening native session start and its decision step.
        Uncertain history stays visible to every existing refusal guard.
        """
        from runtime.workflows.recovery import classify_task

        if (not task.current_session_id or not task.assigned_agent or task.parent_task_id is not None
                or (task.status, task.block_kind) not in {
                    (TaskStatus.PENDING, None), (TaskStatus.IN_PROGRESS, BlockKind.DELEGATED)}
                or task.task_type != "task" or task.orchestration_step_count < 2
                or getattr(self, "_task_pause_store", None) is None
                or classify_task(self, task.id, org_slug=self._task_pause_store.org_slug).kind != "legacy"):
            return False
        try:
            raw = task.blocked_on_job_ids
            ids = json.loads(raw)
            if (not isinstance(ids, list) or not ids or any(not isinstance(i, str) or not i for i in ids)
                    or raw != json.dumps(sorted(set(ids)))):
                return False
            waits = self.execute(
                """SELECT id,agent,action,payload FROM audit_log WHERE task_id=?
                   AND action IN ('task_blocked_on_jobs','task_resumed_from_jobs') ORDER BY id DESC LIMIT 3""",
                (task.id,)).fetchall()
            if len(waits) < 2 or (len(waits) == 3 and (
                    waits[2]["action"] != "task_resumed_from_jobs"
                    or strict_json(waits[2]["payload"])["blocking_job_ids"] == ids)):
                return False
            resume, park = waits[:2]
            if (park["action"] != "task_blocked_on_jobs" or park["agent"] != task.assigned_agent
                    or resume["action"] != "task_resumed_from_jobs" or resume["agent"] != "orchestrator"):
                return False
            results = self.execute(
                """SELECT agent,session_id,status,waiting_on_job_ids,substr(output_summary,1,200) AS excerpt
                   FROM task_results WHERE task_id=? AND session_id<>'' ORDER BY id DESC LIMIT 2""",
                (task.id,)).fetchall()
            if len(results) != 2:
                return False
            latest, blocked = results
            if (blocked["agent"] != task.assigned_agent or blocked["status"] != "blocked"
                    or blocked["waiting_on_job_ids"] != raw or not blocked["session_id"]
                    or blocked["session_id"] == task.current_session_id or latest["agent"] != task.assigned_agent
                    or latest["status"] != "completed" or latest["session_id"] != task.current_session_id
                    or strict_json(park["payload"]) != {"agent": task.assigned_agent, "blocking_job_ids": ids,
                                                       "output_summary_excerpt": blocked["excerpt"]}):
                return False
            start = self.execute(
                """SELECT agent,payload FROM audit_log WHERE task_id=? AND id<? AND action='session_start'
                   ORDER BY id DESC LIMIT 1""", (task.id, park["id"])).fetchone()
            if (start is None or start["agent"] != task.assigned_agent
                    or strict_json(start["payload"])["session_id"] != blocked["session_id"]):
                return False
            events = self.execute(
                """SELECT id,agent,action,payload FROM audit_log WHERE task_id=? AND id>?
                   AND action IN ('session_start','orchestration_step') ORDER BY id LIMIT 4""",
                (task.id, park["id"])).fetchall()
            if (len(events) not in (2, 3) or events[0]["action"] != "session_start"
                    or events[0]["agent"] != task.assigned_agent or events[0]["id"] < resume["id"]
                    or strict_json(events[0]["payload"])["session_id"] != task.current_session_id):
                return False
            for index, event in enumerate(events[1:]):
                step = strict_json(event["payload"])
                if (event["agent"] != "orchestrator" or event["action"] != "orchestration_step"
                        or step["step_number"] != task.orchestration_step_count
                        or (index and step["decision"]["action"] != "feedback")):
                    return False
            receipt = strict_json(resume["payload"])
            if (set(receipt) != {"blocking_job_ids", "trigger", "triggering_job_id", "job_outcomes"}
                    or receipt["blocking_job_ids"] != ids or not isinstance(receipt["job_outcomes"], dict)
                    or set(receipt["job_outcomes"]) != set(ids)):
                return False
            for jid in ids:
                job = self.execute("SELECT task_id,agent_name,status FROM jobs WHERE id=?", (jid,)).fetchone()
                if (job is None or job["task_id"] != task.id or job["agent_name"] != task.assigned_agent
                        or job["status"] != receipt["job_outcomes"][jid]):
                    return False
            # Use the complete existing native proof, including omitted jobs,
            # original submission/SID, all attempts, Pause and owner retirement.
            return self._retained_v2_jobs_eligible_uncommitted(
                self.execute("SELECT * FROM tasks WHERE id=?", (task.id,)).fetchone())
        except (KeyError, TypeError, ValueError, RecursionError, ReconciliationError):
            return False

    @_synchronized
    def try_fail_over_budget(
        self,
        task_id: str,
        *,
        expected_status: TaskStatus,
        expected_block_kind: BlockKind | None,
        note: str,
    ) -> bool:
        """Atomic CAS for the run_step max-steps budget guard — non-root variant.

        Mirror of ``try_escalate_over_budget`` (the root variant), but transitions
        the row to FAILED (block_kind NULL, completed_at set — FAILED is terminal,
        unlike the ESCALATED template) ONLY if it still matches
        (expected_status, expected_block_kind). Returns True iff it transitioned.

        Per THR-033 Change A a NON-root task that hits the step budget must not
        escalate directly to the founder — it fails and hands back to its parent
        (bounded failure-recovery carries it up). The CAS is required for the same
        reason as ``try_escalate_over_budget``: the budget guard runs BEFORE
        try_claim_for_step, so it has no upstream CAS. Two duplicate queue
        deliveries can both read the same stale at-cap eligible row; the
        conditional WHERE makes only the first writer win, so the parent enqueue +
        thread followup fire exactly once. A /cancel landing in the window moves
        the row out of the expected pre-state and the CAS rejects it for free.
        """
        now = datetime.now(timezone.utc).isoformat()
        if expected_block_kind is None:
            cursor = self._conn.execute(
                """UPDATE tasks
                   SET status = ?, block_kind = NULL, note = ?,
                       completed_at = ?, updated_at = ?
                   WHERE id = ? AND status = ? AND block_kind IS NULL""",
                (TaskStatus.FAILED.value, note, now, now,
                 task_id, expected_status.value),
            )
        else:
            cursor = self._conn.execute(
                """UPDATE tasks
                   SET status = ?, block_kind = NULL, note = ?,
                       completed_at = ?, updated_at = ?
                   WHERE id = ? AND status = ? AND block_kind = ?""",
                (TaskStatus.FAILED.value, note, now, now,
                 task_id, expected_status.value, expected_block_kind.value),
            )
        self._conn.commit()
        return cursor.rowcount == 1

    def _has_live_manager_supersession_family_work_uncommitted(
        self, task_id: str,
    ) -> bool:
        """Return whether a supersession family retains live task/job work."""
        return self._conn.execute(
            """WITH RECURSIVE family(id) AS (
                   SELECT ?
                   UNION ALL
                   SELECT t.id FROM tasks t JOIN family f ON t.parent_task_id = f.id
               )
               SELECT 1 FROM tasks
                WHERE id IN family AND id != ?
                  AND status NOT IN ('completed', 'failed', 'cancelled', 'superseded')
               UNION ALL
               SELECT 1 FROM jobs
                WHERE task_id IN family AND status IN ('pending', 'running')
               LIMIT 1""",
            (task_id, task_id),
        ).fetchone() is not None

    @_synchronized
    def try_fail_nonroot_manager_supersede(
        self,
        task_id: str,
        *,
        actor_agent: str,
        actor_session_id: str,
        expected_team: str,
        note: str,
    ) -> bool:
        """Fail one still-current non-root supersede claim atomically.

        Non-root identity is an explicit predicate, not an interpretation of
        ``try_manager_supersede`` returning ``None``.  A cancelled, replaced,
        blocked, terminal, root, or otherwise non-current row is untouched.
        The caller owns the ordinary FAILED terminal tail and parent handoff
        only after this transition succeeds.
        """
        now = datetime.now(timezone.utc).isoformat()
        cursor = self._conn.execute(
            """UPDATE tasks
                  SET status = ?, block_kind = NULL, note = ?, completed_at = ?,
                      updated_at = ?, active_chain = NULL, active_fanout = NULL
                WHERE id = ? AND parent_task_id IS NOT NULL
                  AND status = ? AND block_kind IS NULL
                  AND cancelled_at IS NULL AND task_type = 'task'
                  AND assigned_agent = ? AND team = ?
                  AND current_session_id = ?""",
            (
                TaskStatus.FAILED.value,
                note,
                now,
                now,
                task_id,
                TaskStatus.IN_PROGRESS.value,
                actor_agent,
                expected_team,
                actor_session_id,
            ),
        )
        self._conn.commit()
        return cursor.rowcount == 1

    @_task_move_admission
    @_synchronized
    def try_manager_supersede(
        self,
        task_id: str,
        *,
        actor_agent: str,
        actor_session_id: str,
        expected_team: str,
        successor_brief: str,
        rationale: str,
        attestation: dict[str, object],
    ) -> str | None:
        """Atomically replace one eligible claimed root with a pending successor.

        This intentionally has no generic target/actor override: callers supply
        only the server-derived current claim and the two decision fields.  A
        false return has no write side effects; exceptions roll the entire
        operation back.
        """
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            row = self._conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if row is None or (
                row["status"] != TaskStatus.IN_PROGRESS.value
                or row["block_kind"] is not None
                or row["cancelled_at"] is not None
                or row["task_type"] != "task"
                or row["parent_task_id"] is not None
                or row["assigned_agent"] != actor_agent
                or row["team"] != expected_team
                or row["current_session_id"] != actor_session_id
                or row["active_chain"] is not None
                or row["active_fanout"] is not None
                or row["blocked_on_job_ids"] is not None
                or row["dispatched_from_thread_id"] not in (None, "")
            ):
                self._conn.rollback()
                return None
            if self._has_live_manager_supersession_family_work_uncommitted(task_id):
                self._conn.rollback()
                return None
            predecessor = row["id"]
            prior = self._conn.execute(
                "SELECT original_root_task_id FROM manager_supersessions WHERE successor_task_id = ?",
                (predecessor,),
            ).fetchone()
            original_root = prior["original_root_task_id"] if prior else predecessor
            if self._conn.execute(
                "SELECT 1 FROM manager_supersessions WHERE original_root_task_id = ? LIMIT 1",
                (original_root,),
            ).fetchone() is not None:
                self._conn.rollback()
                return None
            successor_id = self.next_task_id()
            now = datetime.now(timezone.utc).isoformat()
            predecessor_brief = row["brief"]
            predecessor_hash = hashlib.sha256(predecessor_brief.encode()).hexdigest()
            successor_hash = hashlib.sha256(successor_brief.encode()).hexdigest()
            attestation_evidence = {
                "rule_version": "manager_supersession_attestation.v1",
                "actor_agent": actor_agent,
                "actor_session_id": actor_session_id,
                "attestation": attestation,
            }
            self._conn.execute(
                """INSERT INTO tasks (id, status, assigned_agent, team, brief, task_type,
                       revision_count, created_at, updated_at, parent_task_id,
                       orchestration_step_count, session_timeout_seconds)
                   VALUES (?, 'pending', ?, ?, ?, 'task', 0, ?, ?, NULL, 0, ?)""",
                (successor_id, actor_agent, row["team"], successor_brief, now, now,
                 row["session_timeout_seconds"]),
            )
            self._insert_task_owner_uncommitted(successor_id)
            write_initial_attributes_uncommitted(self, successor_id, {}, actor_id="daemon", actor_kind="system")
            self._conn.execute(
                """INSERT INTO manager_supersessions
                   (predecessor_task_id, successor_task_id, original_root_task_id,
                    actor_agent, actor_session_id, rationale, attestation_evidence, predecessor_brief,
                    successor_brief, predecessor_brief_sha256, successor_brief_sha256, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (predecessor, successor_id, original_root, actor_agent, actor_session_id,
                 rationale, json.dumps(attestation_evidence, sort_keys=True), predecessor_brief, successor_brief, predecessor_hash,
                 successor_hash, now),
            )
            self._conn.execute(
                """UPDATE tasks SET status = 'superseded', block_kind = NULL,
                       blocked_on_job_ids = NULL, active_chain = NULL, active_fanout = NULL,
                       note = ?, completed_at = ?, updated_at = ?
                   WHERE id = ? AND status = 'in_progress' AND block_kind IS NULL
                     AND current_session_id = ?""",
                (f"manager-superseded by {successor_id}", now, now, predecessor,
                 actor_session_id),
            )
            if self._conn.execute("SELECT changes()").fetchone()[0] != 1:
                raise RuntimeError("supersession claim became stale")
            payload = {
                "original_root_task_id": original_root,
                "actor_session_id": actor_session_id,
                "rationale": rationale,
                "attestation_evidence": attestation_evidence,
                "predecessor_brief_sha256": predecessor_hash,
                "successor_brief_sha256": successor_hash,
            }
            for audit_task_id, counterpart_task_id in (
                (predecessor, successor_id), (successor_id, predecessor),
            ):
                audit_payload = {**payload, "counterpart_task_id": counterpart_task_id}
                self._conn.execute(
                    "INSERT INTO audit_log (task_id, agent, action, payload, timestamp) VALUES (?, ?, ?, ?, ?)",
                    (audit_task_id, actor_agent, "manager_supersession", json.dumps(audit_payload), now),
                )
            self._conn.commit()
            return successor_id
        except Exception:
            self._conn.rollback()
            raise

    @_synchronized
    def try_reject_thread_origin_manager_supersede(
        self,
        task_id: str,
        *,
        actor_agent: str,
        actor_session_id: str,
        expected_team: str,
        reason: str,
        reason_code: str,
    ) -> bool:
        """Atomically escalate one currently claimed, thread-origin manager root.

        This is the ineligible counterpart to ``try_manager_supersede``.  Its
        complete claim predicate is evaluated under the same transaction as
        the state and audit writes, so a competing continuation, block, or
        cancellation wins without any rejection side effects.
        """
        now = datetime.now(timezone.utc).isoformat()
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            if self._has_live_manager_supersession_family_work_uncommitted(task_id):
                self._conn.rollback()
                return False
            cursor = self._conn.execute(
                """UPDATE tasks
                   SET status = ?, block_kind = NULL, note = ?, updated_at = ?
                   WHERE id = ?
                     AND status = 'in_progress'
                     AND block_kind IS NULL
                     AND cancelled_at IS NULL
                     AND task_type = 'task'
                     AND parent_task_id IS NULL
                     AND assigned_agent = ?
                     AND team = ?
                     AND current_session_id = ?
                     AND active_chain IS NULL
                     AND active_fanout IS NULL
                     AND blocked_on_job_ids IS NULL
                     AND dispatched_from_thread_id IS NOT NULL
                     AND dispatched_from_thread_id != ''""",
                (
                    TaskStatus.ESCALATED.value, reason, now, task_id,
                    actor_agent, expected_team, actor_session_id,
                ),
            )
            if cursor.rowcount != 1:
                self._conn.rollback()
                return False
            escalation_audit_id = self.insert_audit_log_uncommitted(
                task_id=task_id,
                agent=actor_agent,
                action="escalation",
                payload={"reason": reason},
            )
            self.insert_audit_log_uncommitted(
                task_id=task_id,
                agent=actor_agent,
                action="authority_hook",
                payload={
                    "outcome": "not_applicable",
                    "reason_code": reason_code,
                    "reason": "runtime-raised escalation is not an authority decision",
                    "causal_escalation_audit_id": escalation_audit_id,
                },
            )
            self._conn.commit()
            return True
        except Exception:
            self._conn.rollback()
            raise

    @_synchronized
    def try_clear_chain(
        self, parent_id: str, expected_active_chain_json: str, *,
        attributes_refusal: str | None = None,
        expected_owner: TaskRecord | None = None,
        expected_outer_owner: TaskRecord | None = None,
        recovery_current: Callable[[], bool] | None = None,
    ) -> bool:
        """Clear the exact chain; attribute refusal/failure commits with it.

        A carrier never exposes a committed cleared-but-live refusal state.
        The caller alone runs terminal effects and the outer barrier after commit.
        Default callers keep their existing chain-clear behavior.
        """
        with self._task_owner_mutation(parent_id):
            current = self.get_task(parent_id)
            if recovery_current is not None and not recovery_current():
                return False
            if attributes_refusal is not None:
                if (current is None or expected_owner is None
                        or RetryClaim.from_task(current) != RetryClaim.from_task(expected_owner)
                        or current.task_type != expected_owner.task_type
                        or current.parent_task_id != expected_owner.parent_task_id):
                    return False
                if expected_outer_owner is not None:
                    from runtime.orchestrator.fanout import FanoutState
                    outer = self.get_task(expected_outer_owner.id)
                    if (outer is None or current.task_type != "subtask"
                            or current.parent_task_id != outer.id
                            or RetryClaim.from_task(outer) != RetryClaim.from_task(expected_outer_owner)
                            or outer.status != TaskStatus.IN_PROGRESS
                            or outer.block_kind != BlockKind.DELEGATED or outer.cancelled_at is not None
                            or outer.active_fanout is None
                            or current.id not in FanoutState.child_ids(outer.active_fanout)):
                        return False
                    self._guard_coding_task_mutation_uncommitted(outer.id)
            cursor = self._conn.execute(
                """UPDATE tasks SET active_chain = NULL, updated_at = ?
                   WHERE id = ? AND status = ? AND block_kind = ?
                   AND cancelled_at IS NULL AND active_chain = ?""",
                (
                    datetime.now(timezone.utc).isoformat(), parent_id,
                    TaskStatus.IN_PROGRESS.value, BlockKind.DELEGATED.value,
                    expected_active_chain_json,
                ),
            )
            if cursor.rowcount != 1:
                self._conn.rollback()
                return False
            if attributes_refusal is not None:
                if expected_outer_owner is None:
                    self._insert_task_result(task_id=parent_id, agent=current.assigned_agent,
                        session_id="", status="completed", confidence_score=0,
                        output_summary=attributes_refusal, risks_flagged=[])
                self.insert_audit_log_uncommitted(parent_id, "orchestrator", "orchestration_step", {
                    "step_number": current.orchestration_step_count,
                    "decision": {"action": "feedback", "reason": attributes_refusal},
                })
                if expected_outer_owner is not None:
                    self._conn.execute("UPDATE tasks SET active_fanout = NULL WHERE id = ?", (parent_id,))
                    self.update_task_uncommitted(parent_id, status=TaskStatus.FAILED, block_kind=None,
                        note=attributes_refusal, completed_at=datetime.now(timezone.utc).isoformat())
                else:
                    self.update_task_uncommitted(parent_id, note=attributes_refusal)
            self._conn.commit()
            return True

    @_task_move_admission
    @_synchronized
    def try_advance_chain(
        self,
        parent_id: str,
        active_chain_json: str,
        next_child: TaskRecord | Callable[[], TaskRecord],
        *,
        expected_active_chain_json: str,
        attachments: list[dict] | None = None,
        uploaded_by: str = "orchestrator",
        attribute_targets: list[tuple[str, Any]] | None = None,
        attributes_actor_id: str | None = None,
        recovery_current: Callable[[], bool] | None = None,
    ) -> bool | None:
        """Atomically update parent active_chain + insert next child +
        attachment links/audit in a single explicit transaction.

        Replaces the prior two-step pattern (update_task_active_chain +
        insert_task_with_attachments) with a single transaction so a crash
        or child/link/audit write failure rolls back the chain advance.

        Returns True on success (parent chain advanced, child exists,
        attachments linked), False on write failure, or None when
        the parent is no longer uncancelled/in_progress/delegated with the
        expected prior chain. Both unsuccessful outcomes roll back all writes;
        a lost race must not trigger parent wake or terminal changes.
        AttributeValidationError propagates its keyed refusal after rollback.
        """
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            parent = self.get_task(parent_id)
            if (parent is None or parent.status != TaskStatus.IN_PROGRESS
                    or parent.block_kind != BlockKind.DELEGATED or parent.cancelled_at is not None
                    or parent.active_chain != expected_active_chain_json
                    or recovery_current is not None and not recovery_current()):
                self._conn.rollback()
                return None
            attribute_values = (self._validate_decision_attributes(attribute_targets, attributes_actor_id)
                                if attribute_targets is not None else None)
            if callable(next_child):
                next_child = next_child()
            cursor = self._conn.execute(
                """UPDATE tasks SET active_chain = ?
                   WHERE id = ? AND status = ? AND block_kind = ?
                   AND cancelled_at IS NULL AND active_chain = ?""",
                (
                    json.dumps({**json.loads(active_chain_json), "current_child_id": next_child.id}), parent_id, TaskStatus.IN_PROGRESS.value,
                    BlockKind.DELEGATED.value, expected_active_chain_json,
                ),
            )
            if cursor.rowcount != 1:
                self._conn.rollback()
                return None
            self._conn.execute(
                """INSERT INTO tasks (id, status, assigned_agent, team, brief,
                   revision_count, created_at, updated_at, completed_at, parent_task_id,
                   revisit_of_task_id, dispatched_from_thread_id,
                   block_kind, note,
                   orchestration_step_count, session_timeout_seconds,
                   model_override, reasoning_effort_override, override_source, task_type, active_fanout,
                   current_session_id, zombie_flagged_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    next_child.id,
                    next_child.status.value,
                    next_child.assigned_agent,
                    next_child.team,
                    next_child.brief,
                    next_child.revision_count,
                    next_child.created_at.isoformat(),
                    next_child.updated_at.isoformat(),
                    next_child.completed_at.isoformat() if next_child.completed_at else None,
                    next_child.parent_task_id,
                    next_child.revisit_of_task_id,
                    next_child.dispatched_from_thread_id,
                    next_child.block_kind.value if next_child.block_kind else None,
                    next_child.note,
                    next_child.orchestration_step_count,
                    next_child.session_timeout_seconds,
                    next_child.model_override, next_child.reasoning_effort_override, next_child.override_source,
                    next_child.task_type,
                    next_child.active_fanout,
                    next_child.current_session_id,
                    next_child.zombie_flagged_at.isoformat() if next_child.zombie_flagged_at else None,
                ),
            )
            self._insert_task_owner_uncommitted(next_child.id)
            if attribute_values is not None:
                write_initial_attributes_uncommitted(self, next_child.id,
                    next(iter(attribute_values.values())),
                    actor_id=attributes_actor_id, actor_kind="agent")
            else:
                write_initial_attributes_uncommitted(self, next_child.id, {},
                    actor_id="daemon", actor_kind="system")
            self._record_task_overrides_uncommitted(next_child)
            if attachments:
                self._insert_task_attachments_txn(
                    next_child.id, attachments, uploaded_by,
                )
            self._conn.commit()
            return True
        except BaseException as exc:
            from runtime.orchestrator.team_move import DeferredTeamMove
            if not isinstance(exc, Exception) or isinstance(exc, (DeferredTeamMove, AttributeValidationError)):
                self._conn.rollback()
                raise
            self._conn.rollback()
            return False

    @_synchronized
    def increment_revision_count(self, task_id: str) -> None:
        self._conn.execute(
            "UPDATE tasks SET revision_count = revision_count + 1, updated_at = ? WHERE id = ?",
            (datetime.now(timezone.utc).isoformat(), task_id),
        )
        self._conn.commit()

    @_synchronized
    def next_task_id(self) -> str:
        # Allocation is a projection, not a reservation. Production callers
        # allocate and insert under the same lock + BEGIN IMMEDIATE writer;
        # ordinary insert factories and workflow graph writers share this rule.
        # MAX(numeric_suffix) over TASK-NNN-shaped rows. Robust to gaps and
        # foreign-shape rows that a COUNT(*)-based allocator would mis-count
        # and then collide with on the next insert.
        cursor = self._conn.execute(
            "SELECT MAX(CAST(SUBSTR(id, 6) AS INTEGER)) AS m "
            "FROM tasks WHERE id GLOB 'TASK-[0-9]*'"
        )
        n = (cursor.fetchone()["m"] or 0) + 1
        return f"TASK-{n:03d}"

    @_synchronized
    def get_nonterminal_task_ids(self) -> list[str]:
        # Path B: blocked dropped (no live row is `blocked` after the boot
        # migration); escalated added so the restart sweep visits escalated
        # rows to leave them alone (§B Branch 5). cancelled is terminal →
        # excluded.
        nonterminal = (
            TaskStatus.PENDING.value,
            TaskStatus.IN_PROGRESS.value,
            TaskStatus.ESCALATED.value,
        )
        rows = self._conn.execute(
            f"SELECT id FROM tasks WHERE status IN ({','.join('?' * len(nonterminal))})",
            nonterminal,
        ).fetchall()
        return [row["id"] for row in rows]

    def health_task_counts(self, active_sessions: list[tuple[str, str, str, bool]]) -> dict:
        """Exclusive advisory states in one read snapshot; never admission authority."""
        states = dict.fromkeys(("internal_carrier", "executing", "parked_delegated",
            "human_waiting", "waiting_on_jobs", "waiting_control", "queued_eligible", "unknown"), 0)
        with self.coherent_read_view() as conn:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
            ownership = ("SELECT task_id,kind FROM workflow_task_ownership" if "workflow_task_ownership" in tables
                         else "SELECT NULL task_id,NULL kind WHERE 0")
            carriers = ("SELECT carrier_task_id task_id FROM workflow_seq_runs" if "workflow_seq_runs" in tables
                        else "SELECT NULL task_id WHERE 0")
            controls = ("SELECT root_task_id,held FROM task_pause_controls" if "task_pause_controls" in tables
                        else "SELECT NULL root_task_id,0 held WHERE 0")
            rows = conn.execute(f"""
                WITH RECURSIVE ownership AS ({ownership}), carriers AS ({carriers}), controls AS ({controls}),
                tree(id,held,depth) AS (
                    SELECT t.id,COALESCE(p.held,0),0 FROM tasks t
                    LEFT JOIN controls p ON p.root_task_id=t.id WHERE t.parent_task_id IS NULL
                    UNION ALL SELECT t.id,r.held,r.depth+1 FROM tasks t JOIN tree r ON t.parent_task_id=r.id
                    WHERE r.depth<64
                ), active AS (
                    SELECT json_extract(value,'$[0]') id, COUNT(*) n,
                        MAX(json_extract(value,'$[1]')) agent, MAX(json_extract(value,'$[2]')) session,
                        MAX(json_extract(value,'$[3]')) started
                    FROM json_each(?) GROUP BY json_extract(value,'$[0]')
                ), facts AS (
                    SELECT t.status,t.block_kind,r.held,r.depth,o.kind,a.started,
                        (o.kind IN ('seq_carrier','coding_carrier') OR c.task_id IS NOT NULL) carrier,
                        COALESCE(a.n,0) active,
                        (a.n=1 AND a.agent=t.assigned_agent AND a.session=t.current_session_id) matching,
                        (c.task_id IS NOT NULL AND o.kind IS NOT NULL AND o.kind!='seq_carrier') owner_conflict
                    FROM tasks t LEFT JOIN tree r ON r.id=t.id
                    LEFT JOIN ownership o ON o.task_id=t.id LEFT JOIN carriers c ON c.task_id=t.id
                    LEFT JOIN active a ON a.id=t.id
                    WHERE t.status IN ('pending','in_progress','escalated')
                ), conflicts AS (
                    SELECT *, CASE WHEN owner_conflict OR
                        (active>0 AND (carrier OR status!='in_progress' OR block_kind IS NOT NULL
                                     OR NOT COALESCE(matching,0))) OR
                        (status!='in_progress' AND block_kind IS NOT NULL)
                        THEN 1 ELSE 0 END conflicting FROM facts
                ), classified AS (
                    SELECT conflicting, CASE
                        WHEN conflicting OR depth IS NULL THEN 'unknown'
                        WHEN carrier THEN 'internal_carrier'
                        WHEN status='in_progress' AND block_kind IS NULL AND matching AND started
                             AND kind IS NOT NULL THEN 'executing'
                        WHEN status='in_progress' AND block_kind='delegated' THEN 'parked_delegated'
                        WHEN status='escalated' THEN 'human_waiting'
                        WHEN status='in_progress' AND block_kind='blocked_on_job' THEN 'waiting_on_jobs'
                        WHEN status='pending' AND held THEN 'waiting_control'
                        WHEN status='pending' AND kind IS NOT NULL THEN 'queued_eligible'
                        ELSE 'unknown' END state FROM conflicts
                ) SELECT state,COUNT(*) n,SUM(conflicting) conflicting FROM classified GROUP BY state
            """, (json.dumps(active_sessions),)).fetchall()
        for row in rows:
            states[row['state']] = row['n']
        return {"states": states, "population": sum(row['n'] for row in rows),
                "conflicting": sum(row['conflicting'] for row in rows)}

    @_synchronized
    def list_blocked_with_kind(self, kind) -> list[str]:
        """Return IDs of parked tasks with the given block_kind.

        Queries by in_progress + block_kind — the stored Path-B representation.
        """
        kind_value = kind.value if hasattr(kind, "value") else kind
        rows = self._conn.execute(
            "SELECT id FROM tasks "
            "WHERE status = 'in_progress' AND block_kind = ?",
            (kind_value,),
        ).fetchall()
        return [row["id"] for row in rows]

    @_synchronized
    def list_tasks_blocked_on_jobs(self) -> list[str]:
        """Return ids of tasks currently parked waiting on jobs (BLOCKED_ON_JOB).

        Used by startup recovery (spec §5.7) to re-evaluate the predicate after
        `recover_orphaned_running_jobs` force-fails any leftovers.
        """
        rows = self._conn.execute(
            "SELECT id FROM tasks "
            "WHERE status = ? AND block_kind = ?",
            (TaskStatus.IN_PROGRESS.value, BlockKind.BLOCKED_ON_JOB.value),
        ).fetchall()
        return [row["id"] for row in rows]

    @_task_move_admission
    @_synchronized
    def claim_task_completion_recovery(
        self, *, task_id: str, agent: str, origin_session_id: str,
        recovery_session_id: str, provider_session_id: str,
        claimed_at: str, expires_at: str,
    ) -> bool:
        """Durably spend the sole THR-247 recovery opportunity.

        This is intentionally a database transaction rather than a tracker
        lock: completion callbacks arrive on the event loop while the task
        runner executes on a worker thread.  A pre-existing exact origin
        result wins; after this claim an origin callback is no longer
        admissible and only the fresh recovery binding may report.
        """
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            store = getattr(self, "_task_pause_store", None)
            if store is not None:
                store.held_uncommitted(task_id)
            outcome = self._claim_task_completion_recovery_uncommitted(
                task_id=task_id, agent=agent, origin_session_id=origin_session_id,
                recovery_session_id=recovery_session_id, provider_session_id=provider_session_id,
                claimed_at=claimed_at, expires_at=expires_at,
            )
            if not outcome:
                self._conn.rollback()
                return False
            self._conn.commit()
            return outcome
        except BaseException:
            self._conn.rollback()
            raise

    @contextmanager
    def _recovery_refusal_writer(self) -> Iterator[None]:
        """Serialize no-store refusal against roster changes and callback admission."""
        with self._team_move_coordinator.gate, self._lock:
            if self._conn.in_transaction:
                raise RuntimeError("recovery refusal requires its own transaction")
            self._conn.execute("BEGIN IMMEDIATE").close()
            try:
                yield
                self._conn.commit()
            except BaseException:
                self._conn.rollback()
                raise

    def _refuse_recovery_uncommitted(self, task, agent, note):
        """Called under the original step's writer after result and claim arbitration."""
        if not self._conn.in_transaction:
            raise RuntimeError("recovery refusal requires an owned writer")
        with self._task_owner_mutation(task.id):
            now = datetime.now(timezone.utc).isoformat()
            with closing(self._conn.execute(
                """UPDATE tasks SET status='failed', completed_at=?, updated_at=?, note=?,
                   block_kind=NULL, active_chain=NULL, active_fanout=NULL
                   WHERE id=? AND assigned_agent=? AND current_session_id=?
                   AND orchestration_step_count=? AND status='in_progress'
                   AND block_kind IS NULL AND cancelled_at IS NULL""",
                (now, now, note, task.id, agent, task.current_session_id, task.orchestration_step_count))) as changed:
                if changed.rowcount != 1:
                    return False
            env = self.get_active_authority_continue_envelope(task.id)
            if env is not None and not self._abort_continue_uncommitted(
                    env, task.id, agent, "task failed without the permitted continued-turn decision", now):
                raise RuntimeError("continuation closure lost")
            self._refresh_chain_child_uncommitted(task.id)
            return True

    def _escalation_refusal(self, task_id: str, agent: str, sid: str, step: int) -> dict | None:
        """One bounded receipt for this invocation. Caller holds the database lock."""
        row = self._conn.execute(
            """SELECT id, payload, timestamp FROM audit_log
               WHERE task_id=? AND agent=? AND action='escalation_refused'
                 AND json_extract(payload,'$.session_id')=? AND json_extract(payload,'$.step')=?
               ORDER BY id DESC LIMIT 1""", (task_id, agent, sid, step),
        ).fetchone()
        return dict(id=row["id"], timestamp=row["timestamp"], **json.loads(row["payload"])) if row else None

    @_synchronized
    def escalate_unreadable_completion(self, task_id: str, row: dict) -> str | None:
        """Quarantine only the exact accepted root. Retain all result/receipt bytes."""
        if self._conn.in_transaction:
            raise RuntimeError("unreadable completion requires an independent writer")
        agent, sid = row["agent"], row["session_id"]
        with self._conn:
            self._conn.execute("BEGIN IMMEDIATE").close()
            # Recheck the same raw bytes under the writer. A recovery ledger
            # pins one immutable result even if a later row shares its SID.
            current = self.get_accepted_task_completion_recovery_result(task_id=task_id, agent=agent)
            if current is None:
                current = self.get_callback_result_row(task_id, agent, sid)
            if current != row:
                return None
            reason = (f"{task_id} accepted result {row['id']} at {row['created_at']} but could not "
                      "reconstruct the completion. Inspect the original result before resolving.")
            if self._escalate_runtime_uncommitted(task_id, reason=reason, agent=agent,
                    reason_code="unreadable_completion", now=datetime.now(timezone.utc).isoformat(),
                    state_predicate="""task_type='task' AND status='in_progress' AND cancelled_at IS NULL
                        AND block_kind IS NULL AND assigned_agent=? AND current_session_id=?
                        AND NOT EXISTS (SELECT 1 FROM authority_policy_v2_attempts WHERE result_id=?)""",
                    state_args=(agent, sid, row["id"])):
                return reason
        return None

    @_synchronized
    def settle_escalation_refusal(self, task_id: str, agent: str, sid: str, step: int,
                                  *, restart: bool = False) -> str | None:
        """A refusal is not omission. Only the still-unanswered owner can close it."""
        if self._conn.in_transaction:
            raise RuntimeError("escalation settlement requires an independent writer")
        with self._conn:
            self._conn.execute("BEGIN IMMEDIATE").close()
            return self._settle_escalation_refusal_uncommitted(task_id, agent, sid, step, restart=restart)

    def _settle_escalation_refusal_uncommitted(self, task_id: str, agent: str, sid: str, step: int,
                                                *, restart: bool) -> str | None:
        """Compose with the original Pause writer for an unknown producer."""
        if not self._conn.in_transaction:
            raise RuntimeError("escalation handoff requires a writer")
        refusal = self._escalation_refusal(task_id, agent, sid, step)
        if not refusal:
            return None
        if self.get_callback_result_id(task_id, agent, sid) is not None:
            return None
        claim = self.get_claimed_task_completion_recovery(task_id=task_id, agent=agent)
        if claim and claim["recovery_session_id"] != sid:
            return None
        now = datetime.now(timezone.utc).isoformat()
        reason = (f"{task_id} step {step} submitted an invalid escalation at {refusal['timestamp']}. "
                  f"Fields needing correction: {', '.join(refusal['fields'])}. "
                  "The session closed without a valid request. Founder intervention is required.")
        if not self._escalate_runtime_uncommitted(
                task_id, reason=reason, agent=agent, reason_code="invalid_escalation", now=now,
                state_predicate="""status='in_progress' AND cancelled_at IS NULL AND block_kind IS NULL
                    AND assigned_agent=? AND current_session_id=? AND orchestration_step_count=?""",
                state_args=(agent, sid, step), refusal_audit_id=refusal["id"]):
            return None
        if claim:
            state = ("expired" if now >= claim["expires_at"] else
                     "restart_settled" if restart else "superseded")
            changed = self._conn.execute(
                """UPDATE task_completion_recoveries SET state=?,settled_at=?
                   WHERE task_id=? AND agent=? AND recovery_session_id=? AND state='claimed'
                     AND accepted_result_id IS NULL AND accepted_result_session_id IS NULL""",
                (state, now, task_id, agent, sid))
            if changed.rowcount != 1:
                raise RuntimeError("unaccepted recovery changed")
            if restart:
                self._conn.execute(
                    """UPDATE jobs SET status='failed', reason='task_ended', finished_at=?,
                       duration_ms=COALESCE(duration_ms,0) WHERE task_id=? AND status='running'""",
                    (now, task_id))
        return reason

    def _claim_task_completion_recovery_uncommitted(
        self, *, task_id: str, agent: str, origin_session_id: str,
        recovery_session_id: str, provider_session_id: str,
        claimed_at: str, expires_at: str,
    ) -> bool:
        """Reuse original checks in a caller-owned admission transaction."""
        task = self._conn.execute(
            "SELECT status, cancelled_at, assigned_agent, current_session_id, orchestration_step_count "
            "FROM tasks WHERE id = ?", (task_id,)
        ).fetchone()
        if task is None or task["cancelled_at"] is not None or task["status"] != TaskStatus.IN_PROGRESS.value \
                or task["assigned_agent"] != agent or task["current_session_id"] != origin_session_id:
            return False
        if self._escalation_refusal(task_id, agent, origin_session_id, task["orchestration_step_count"]):
            return False
        existing = self._conn.execute(
            "SELECT 1 FROM task_results WHERE task_id = ? AND agent = ? AND session_id = ?",
            (task_id, agent, origin_session_id),
        ).fetchone()
        if existing is not None:
            return False
        prior = self._conn.execute(
            "SELECT 1 FROM task_completion_recoveries "
            "WHERE task_id = ? AND agent = ? AND origin_session_id = ?",
            (task_id, agent, origin_session_id),
        ).fetchone()
        live_episode = self._conn.execute(
            "SELECT 1 FROM task_completion_recoveries "
            "WHERE task_id = ? AND agent = ? AND state = 'claimed'",
            (task_id, agent),
        ).fetchone()
        if prior is not None or live_episode is not None:
            return False
        self._conn.execute(
            """INSERT INTO task_completion_recoveries
               (task_id, agent, origin_session_id, recovery_session_id,
                provider_session_id, claimed_at, expires_at)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (task_id, agent, origin_session_id, recovery_session_id,
             provider_session_id, claimed_at, expires_at),
        )
        return True

    @_synchronized
    def publish_task_completion_recovery_binding(
        self, *, task_id: str, agent: str, origin_session_id: str,
        recovery_session_id: str,
    ) -> bool:
        """Publish a claimed recovery only while its origin still owns the task."""
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            store = getattr(self, "_task_pause_store", None)
            if store is not None:
                store.held_uncommitted(task_id)
            outcome = self._publish_task_completion_recovery_binding_uncommitted(
                task_id=task_id, agent=agent, origin_session_id=origin_session_id,
                recovery_session_id=recovery_session_id,
            )
            self._conn.commit()
            return outcome
        except BaseException:
            self._conn.rollback()
            raise

    def _publish_task_completion_recovery_binding_uncommitted(
        self, *, task_id: str, agent: str, origin_session_id: str,
        recovery_session_id: str,
    ) -> bool:
        """Reuse original checks in a caller-owned admission transaction."""
        cursor = self._conn.execute(
            """UPDATE tasks SET assigned_agent = ?, current_session_id = ?
               WHERE id = ? AND status = ? AND cancelled_at IS NULL
                 AND assigned_agent = ? AND current_session_id = ?
                 AND EXISTS (
                   SELECT 1 FROM task_completion_recoveries
                   WHERE task_id = ? AND agent = ?
                     AND origin_session_id = ?
                     AND recovery_session_id = ? AND state = 'claimed'
                 )""",
            (agent, recovery_session_id, task_id, TaskStatus.IN_PROGRESS.value,
             agent, origin_session_id, task_id, agent, origin_session_id,
             recovery_session_id),
        )
        return cursor.rowcount == 1

    @_synchronized
    def task_completion_recovery_launch_allowed(
        self, *, task_id: str, agent: str, recovery_session_id: str,
    ) -> bool:
        """Whether a claimed recovery still owns the durable launch binding.

        This is deliberately a fresh, synchronous launch-time check rather
        than an earlier claim/publication observation.  It is called from the
        executor's per-attempt pre-launch seam (and the supervisor's matching
        pre-prepare seam), after any preparation/admission wait.  Cancellation
        and ordinary newer-generation publication therefore make a stale
        recovery fail closed before it can create a new subprocess.
        """
        row = self._conn.execute(
            """SELECT 1
               FROM tasks AS t
               JOIN task_completion_recoveries AS r
                 ON r.task_id = t.id AND r.agent = ?
               WHERE t.id = ? AND t.assigned_agent = ?
                 AND t.current_session_id = ?
                 AND t.status = ? AND t.cancelled_at IS NULL
                 AND r.recovery_session_id = ? AND r.state = 'claimed'""",
            (agent, task_id, agent, recovery_session_id,
             TaskStatus.IN_PROGRESS.value, recovery_session_id),
        ).fetchone()
        return row is not None

    @_synchronized
    def set_task_executor_pid_if_current(
        self, *, task_id: str, agent: str, session_id: str, pid: int,
    ) -> bool:
        """Publish a PID only for the still-current invocation generation."""
        from runtime.workflows.recovery import classify_task
        org = getattr(self, '_task_ownership_org', None)
        owner = classify_task(self, task_id, org_slug=org)
        if owner.kind == 'seq_visit':
            sequential = getattr(self, '_workflow_sequential_dispatch', None)
            if sequential is None or sequential.org.slug != org:
                return False
            return sequential.record_pid(task_id=task_id, agent=agent, session_id=session_id, pid=pid)
        if owner.kind not in ('legacy', 'seq_source_wait_set'):
            return False
        began = not self._conn.in_transaction
        if began:
            self._conn.execute('BEGIN IMMEDIATE')
        try:
            if classify_task(self, task_id, org_slug=org).kind not in ('legacy', 'seq_source_wait_set'):
                if began:
                    self._conn.rollback()
                return False
            cursor = self._conn.execute(
                """UPDATE tasks SET executor_pid = ?
                   WHERE id = ? AND assigned_agent = ? AND current_session_id = ?
                     AND status = ? AND cancelled_at IS NULL""",
                (pid, task_id, agent, session_id, TaskStatus.IN_PROGRESS.value),
            )
            self._conn.commit()
            return cursor.rowcount == 1
        except BaseException:
            if began:
                self._conn.rollback()
            raise

    @_synchronized
    def completion_recovery_callback_allowed(
        self, *, task_id: str, agent: str, session_id: str, now: str,
    ) -> bool:
        """Return whether a callback session remains the atomic winner.

        The caller holds the org route lock while it validates the payload and
        immediately persists it.  The durable ledger prevents an old origin
        callback from overtaking a spent recovery claim and closes admission at
        the persisted absolute deadline.
        """
        rows = self._conn.execute(
            """SELECT origin_session_id, recovery_session_id, expires_at, state
               FROM task_completion_recoveries
               WHERE task_id = ? AND agent = ?""",
            (task_id, agent),
        ).fetchall()
        if not rows:
            return True
        # Every historical origin/recovery binding remains fenced.  A fresh
        # ordinary generation is allowed once no episode is still claimed.
        for row in rows:
            if session_id == row["origin_session_id"]:
                return False
            if session_id == row["recovery_session_id"]:
                return row["state"] == "claimed" and now < row["expires_at"]
        return not any(row["state"] == "claimed" for row in rows)

    @_synchronized
    def selected_human_leaf_recovery_result(self, *, task_id: str, agent: str,
                                           session_id: str, result_row_id: int | None = None) -> dict | None:
        rows = self._conn.execute("""SELECT tr.* FROM task_completion_recoveries r
            JOIN task_results tr ON tr.id=r.accepted_result_id
            JOIN tasks t ON t.id=r.task_id
            WHERE r.task_id=? AND r.agent=? AND r.recovery_session_id=?
            AND r.state IN ('callback_accepted','callback_consumed')
            AND tr.task_id=r.task_id AND tr.agent=r.agent AND tr.session_id=r.recovery_session_id
            AND t.assigned_agent=r.agent AND t.current_session_id=r.recovery_session_id
            AND t.cancelled_at IS NULL""", (task_id, agent, session_id)).fetchall()
        if len(rows) != 1 or (result_row_id is not None and rows[0]["id"] != result_row_id):
            return None
        return dict(rows[0])

    @_synchronized
    def human_failed_recovery_context(self, *, task_id: str, agent: str,
                                     session_id: str, result_row_id: int,
                                     allow_unbound_live: bool = False) -> tuple[str, dict | None]:
        """Read uncapped selected-only causal history for a human failed leaf.

        The owning run_step driver holds publisher before this connection lock.
        No terminal note alone establishes cause; foreign history refuses.
        """
        from runtime.orchestrator.orchestrator import completion_report_from_result_row
        from runtime.orchestrator.run_step import _delegated_reviewer
        from runtime.orchestrator import prompt_loader
        from runtime.orchestrator._paths import OrgPaths
        from runtime.orchestrator.org_validation import validate_team_membership
        from runtime.workflows.recovery import classify_task

        org = getattr(getattr(self, "_workflow_sequential_dispatch", None), "org", None)
        task = self.get_task(task_id)
        if org is None or task is None:
            return "lost_owner", None
        try:
            team = org.teams.manager_for_team(task.team)
        except KeyError:
            return "lost_owner", None
        if team.kind != "human" or task.task_type != "subtask" or task.parent_task_id is None:
            return "not_applicable", None
        if (type(result_row_id) is not int or result_row_id <= 0
                or task.assigned_agent != agent or task.current_session_id != session_id
                or task.cancelled_at is not None):
            return "lost_owner", None
        episodes = self._conn.execute("SELECT * FROM task_completion_recoveries WHERE task_id=? ORDER BY id", (task_id,)).fetchall()
        results = self._conn.execute("SELECT * FROM task_results WHERE task_id=? ORDER BY id", (task_id,)).fetchall()
        if len(episodes) != 1 or len(results) != 1:
            return "ambiguous_history", None
        episode, row = dict(episodes[0]), dict(results[0])
        if (episode["agent"] != agent or episode["recovery_session_id"] != session_id
                or episode["accepted_result_id"] != result_row_id
                or episode["accepted_result_session_id"] != session_id
                or episode["state"] not in ("callback_accepted", "callback_consumed")
                or not episode["origin_session_id"] or not episode["provider_session_id"]
                or not episode["claimed_at"] or not episode["expires_at"]
                or episode["origin_session_id"] == session_id
                or row["id"] != result_row_id or row["agent"] != agent or row["session_id"] != session_id):
            return "lost_owner", None
        if row["status"] != "blocked":
            return "not_applicable", None
        for field in ("waiting_on_job_ids", "risks_flagged", "decision_json", "local_ci"):
            raw = row.get(field)
            if raw:
                decoded = json.loads(raw) if isinstance(raw, str) else raw
                if field == "waiting_on_job_ids" and decoded:
                    return "not_applicable", None
        report = completion_report_from_result_row(task_id, row, fallback_agent=agent)
        if report.waiting_on_job_ids or report.decision is not None:
            return "not_applicable", None
        if (task.active_chain is not None or task.active_fanout is not None
                or self._conn.execute("SELECT 1 FROM tasks WHERE parent_task_id=?", (task_id,)).fetchone()
                or classify_task(self, task_id, org_slug=org.slug).kind != "legacy"
                or self.authority_policy_v2_completion_dispatch_context(root_task_id=task_id, result_row_id=result_row_id).kind != "no_v2"):
            return "ambiguous_history", None
        validate_team_membership(OrgPaths(root=org.root), org.teams)
        active = {a.name: a for a in prompt_loader.list_agents(OrgPaths(root=org.root))}
        child = active.get(agent)
        if child is None or child.team != task.team or child.role != "worker" or agent not in team.workers:
            return "lost_owner", None
        reviewer = _delegated_reviewer(org.orchestrator, task)
        note = "self-blocked: " + report.output_summary
        verdict = report.verdict if report.verdict is not None else "rejected"
        logs = self.get_audit_logs(task_id)
        starts, bound, unbound, reviews = [], [], [], []
        informational = {"session_end", "progress", "zombie_flagged", "zombie_cleared",
                         "task_attachment_materialized", "executor_throttle", "task_scratch_report",
                         "task_scratch_reclaimed", "portability_reconciled",
                         # Native launch/refusal accounting observes attempts;
                         # it does not select or consume a recovery result.
                         "task_native_launch_boundary",
                         "native_launch_attempt_eligible", "native_launch_attempt_started",
                         "native_launch_attempt_failed_before_start",
                         # AuditLogger's native task-scoped memory observations.
                         # Other memory CRUD/read rows use AGENT- scope, outside
                         # get_audit_logs(task_id); collection controls are not
                         # informational observations of this failed episode.
                         "memory_added", "memory_digest_impression", "memory_search",
                         # CollectionObserver._record's six supported PHASES
                         # and its observational, task-scoped _seal checkpoint.
                         "memory_runtime_intent", "memory_runtime_identity",
                         "memory_runtime_expectation", "memory_runtime_binding",
                         "memory_runtime_launched", "memory_runtime_terminal",
                         "memory_collection_seal"}
        for log in logs:
            payload = log.get("payload")
            if not isinstance(payload, dict):
                return "ambiguous_history", None
            action = log["action"]
            if action == "session_start":
                required = {"workspace", "session_id", "invocation_purpose", "executor", "model"}
                if (log["agent"] != agent or set(payload) not in (required, required | {"reasoning_effort"})
                        or ("reasoning_effort" in payload and (
                            not isinstance(payload["reasoning_effort"], str) or not payload["reasoning_effort"]))
                        or payload["session_id"] not in (episode["origin_session_id"], session_id)
                        or payload["invocation_purpose"] != ("unattributed" if payload["session_id"] == session_id else "worker_execution")
                        or not isinstance(payload["workspace"], str) or not payload["workspace"]):
                    return "ambiguous_history", None
                starts.append(payload["session_id"])
            elif action in {"job_submitted", "job_auto_started", "job_run_started",
                            "job_run_completed", "job_run_failed"}:
                # Job observations are causal history, never informational.
                # Authenticate the row even for legacy audits without a SID.
                job_id = payload.get("script_request_id")
                if not isinstance(job_id, str) or not job_id:
                    return "ambiguous_history", None
                job_row = self._conn.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
                if (job_row is None or job_row["task_id"] != task_id or job_row["agent_name"] != agent):
                    return "ambiguous_history", None
                for source in (payload, dict(job_row)):
                    if ("submit_session_id" in source
                            and source["submit_session_id"] not in (episode["origin_session_id"], session_id)):
                        return "ambiguous_history", None
                try:
                    job = self._row_to_job(job_row)
                except (ValueError, TypeError):
                    return "ambiguous_history", None
                if (not isinstance(job.script_text, str)
                        or job_row["persistent"] not in (0, 1)
                        or job_row["review_required"] not in (0, 1)):
                    return "ambiguous_history", None
                # Validate the persisted lifecycle for every action, including
                # submissions read after a run. An audit cannot prove a launch
                # when the native running/terminal writers left no such state.
                stamps = {}
                try:
                    for field in ("created_at", "reviewed_at", "started_at", "finished_at"):
                        value = getattr(job, field)
                        stamp = None if value is None else datetime.fromisoformat(value)
                        if stamp is not None and stamp.utcoffset() is None:
                            return "ambiguous_history", None
                        stamps[field] = stamp
                except (ValueError, TypeError):
                    return "ambiguous_history", None
                if (stamps["created_at"] is None or job.reject_reason is not None
                        or (job_row["exit_code"] is not None and type(job_row["exit_code"]) is not int)
                        or (job_row["duration_ms"] is not None and (
                            type(job_row["duration_ms"]) is not int or job_row["duration_ms"] < 0))):
                    return "ambiguous_history", None
                prelaunch_failure = (job.status.value == "failed" and job.reason == "spawn_failed"
                    and job.started_at is None and job.reviewed_by is None and job.reviewed_at is None
                    and not job.review_required and job.exit_code is None and job.duration_ms == 0
                    and job.cwd_resolved is None and job.stdout_path is None and job.stderr_path is None
                    and stamps["finished_at"] is not None
                    and stamps["finished_at"] >= stamps["created_at"])
                if job.status.value == "pending" or prelaunch_failure:
                    if (job.started_at is not None or job.reviewed_at is not None or job.reviewed_by is not None
                            or job.cwd_resolved is not None or job.stdout_path is not None or job.stderr_path is not None
                            or job.exit_code is not None
                            or (not prelaunch_failure and (
                                job.finished_at is not None or job.duration_ms is not None or job.reason is not None))):
                        return "ambiguous_history", None
                else:
                    if (job.status.value not in {"running", "completed", "failed"}
                            or job.reviewed_by not in (agent, "founder")
                            or stamps["reviewed_at"] is None or stamps["started_at"] is None
                            or not stamps["created_at"] <= stamps["reviewed_at"] <= stamps["started_at"]
                            or any(not isinstance(value, str) or not value for value in (
                                job.cwd_resolved, job.stdout_path, job.stderr_path))):
                        return "ambiguous_history", None
                    if job.status.value == "running":
                        if (job.finished_at is not None or job.exit_code is not None
                                or job.duration_ms is not None or job.reason is not None):
                            return "ambiguous_history", None
                    elif (stamps["finished_at"] is None or stamps["finished_at"] < stamps["started_at"]
                            or (job.status.value == "completed" and (
                                job.reason is not None or type(job.exit_code) is not int or type(job.duration_ms) is not int))
                            or (job.status.value == "failed" and (not isinstance(job.reason, str) or not job.reason))):
                        return "ambiguous_history", None
                if action == "job_submitted":
                    expected = {"script_request_id": job_id, "title": job.title,
                                "interpreter": job.interpreter.value, "cwd_hint": job.cwd_hint,
                                "byte_size": len(job.script_text.encode("utf-8")),
                                "line_count": job.script_text.count("\n") + 1}
                    if "submit_session_id" in payload:
                        # Match routes/jobs.py:_job_submission_digest using
                        # persisted submission fields, never the audit's claim.
                        fields = ("id", "task_id", "agent_name", "title", "rationale", "script_text", "interpreter",
                                  "cwd_hint", "review_required", "persistent", "max_runtime_seconds", "created_at")
                        value = job.model_dump(mode="json")
                        digest = hashlib.sha256(json.dumps({key: value[key] for key in fields},
                            sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
                        expected.update(submit_session_id=payload["submit_session_id"], submission_digest=digest)
                    if (log["agent"] != agent or payload != expected
                            or type(payload["byte_size"]) is not int or type(payload["line_count"]) is not int):
                        return "ambiguous_history", None
                elif action in {"job_auto_started", "job_run_started"}:
                    # Automatic runs are worker-authored. The legacy internal
                    # founder trigger records founder as both actor and reviewer.
                    runner = agent if action == "job_auto_started" else "founder"
                    expected = {"script_request_id": job_id, "cwd_resolved": job.cwd_resolved,
                                "timeout_seconds": job.max_runtime_seconds, "interpreter": job.interpreter.value}
                    if action == "job_auto_started":
                        expected.update(agent=runner, persistent=job.persistent)
                    else:
                        expected["reviewer"] = runner
                    if (job.started_at is None or job.status.value not in {"running", "completed", "failed"}
                            or log["agent"] != runner or job.reviewed_by != runner or payload != expected
                            or not isinstance(payload["cwd_resolved"], str) or not payload["cwd_resolved"]
                            or (payload["timeout_seconds"] is not None and (
                                type(payload["timeout_seconds"]) is not int or not 0 < payload["timeout_seconds"] <= 86400))
                            or (action == "job_auto_started" and type(payload["persistent"]) is not bool)):
                        return "ambiguous_history", None
                else:
                    # The same runner publishes both terminal shapes. A native
                    # prelaunch spawn refusal has no reviewer and uses the worker.
                    runner = job.reviewed_by
                    if action == "job_run_failed" and prelaunch_failure:
                        runner = agent
                    expected = {"script_request_id": job_id, "exit_code": job.exit_code,
                                "duration_ms": job.duration_ms}
                    if action == "job_run_completed":
                        fields = {"stdout_bytes", "stderr_bytes", "truncated_stdout", "truncated_stderr"}
                        if (set(payload) != set(expected) | fields
                                or any(type(payload[k]) is not int or payload[k] < 0 for k in ("stdout_bytes", "stderr_bytes"))
                                or any(type(payload[k]) is not bool for k in ("truncated_stdout", "truncated_stderr"))
                                or type(job.exit_code) is not int or type(job.duration_ms) is not int):
                            return "ambiguous_history", None
                        expected.update({k: payload[k] for k in fields})
                        status = "completed"
                    else:
                        expected["reason"] = job.reason
                        status = "failed"
                        if not isinstance(job.reason, str) or not job.reason:
                            return "ambiguous_history", None
                    if (runner not in (agent, "founder") or log["agent"] != runner
                            or job.status.value != status or payload != expected
                            or (payload["exit_code"] is not None and type(payload["exit_code"]) is not int)
                            or (payload["duration_ms"] is not None and (
                                type(payload["duration_ms"]) is not int or payload["duration_ms"] < 0))):
                        return "ambiguous_history", None
            elif action == "completion_report":
                expected = report.model_dump()
                if log["agent"] != agent:
                    return "ambiguous_history", None
                if payload == expected:
                    unbound.append(log)
                elif payload == {**expected, "_recovery_session_id": session_id, "_result_row_id": result_row_id}:
                    bound.append(log)
                else:
                    return "ambiguous_history", None
            elif action == "review_verdict":
                reviews.append(log)
            elif action not in informational:
                return "ambiguous_history", None
        if (sorted(starts) != sorted([episode["origin_session_id"], session_id])
                or len(unbound) > 1 or len(bound) > 1 or len(reviews) > 1):
            return "ambiguous_history", None
        live = task.status == TaskStatus.IN_PROGRESS and task.block_kind is None
        failed = (task.status == TaskStatus.FAILED and task.block_kind is None
                  and task.completed_at is not None and task.note == note)
        if not live and not failed:
            return "lost_owner", None
        if not bound and not (allow_unbound_live and live and not reviews and episode["state"] == "callback_accepted"):
            return "ambiguous_history", None
        if reviews and (not bound or not failed or reviews[0]["id"] <= bound[0]["id"]
                        or reviews[0]["agent"] != reviewer
                        or reviews[0]["payload"] != {"verdict": verdict, "feedback": note, "reviewed_agent": agent}):
            return "ambiguous_history", None
        if episode["state"] == "callback_consumed" and (not failed or len(reviews) != 1):
            return "ambiguous_history", None
        return "eligible", dict(task=task, episode=episode, report=report,
                                reviewer=reviewer, note=note, verdict=verdict,
                                bound=bound, reviews=reviews, selected_row=row)

    @_synchronized
    def apply_human_failed_recovery_effect(self, *, task_id: str, agent: str,
                                          session_id: str, result_row_id: int,
                                          effect: str) -> str:
        """Each CAS commits separately; the selected driver owns ordering."""
        disposition, context = self.human_failed_recovery_context(
            task_id=task_id, agent=agent, session_id=session_id,
            result_row_id=result_row_id, allow_unbound_live=effect == "evidence")
        if disposition != "eligible":
            return disposition
        task, episode = context["task"], context["episode"]
        now = _now()
        params = dict(T=task_id, A=agent, S0=episode["origin_session_id"], S1=session_id,
                      R=result_row_id, parent=task.parent_task_id, team=task.team, now=now)
        guard = """id=:T AND assigned_agent=:A AND current_session_id=:S1
            AND cancelled_at IS NULL AND status='in_progress' AND block_kind IS NULL
            AND task_type='subtask' AND parent_task_id=:parent AND team=:team
            AND active_chain IS NULL AND active_fanout IS NULL
            AND NOT EXISTS (SELECT 1 FROM tasks c WHERE c.parent_task_id=:T)
            AND EXISTS (SELECT 1 FROM task_completion_recoveries r JOIN task_results tr ON tr.id=r.accepted_result_id
                WHERE r.task_id=:T AND r.agent=:A AND r.origin_session_id=:S0 AND r.recovery_session_id=:S1
                AND r.accepted_result_id=:R AND r.accepted_result_session_id=:S1 AND r.state='callback_accepted'
                AND tr.task_id=:T AND tr.agent=:A AND tr.session_id=:S1 AND tr.status='blocked')"""
        if effect == "evidence":
            if context["bound"]:
                return "progressed"
            payload = {**context["report"].model_dump(), "_recovery_session_id": session_id, "_result_row_id": result_row_id}
            params.update(payload=json.dumps(payload))
            cur = self._conn.execute("INSERT INTO audit_log(task_id,agent,action,payload,timestamp) SELECT :T,:A,'completion_report',:payload,:now WHERE EXISTS (SELECT 1 FROM tasks WHERE " + guard + ")", params)
        elif effect in ("chain", "fanout", "fail"):
            if task.status == TaskStatus.FAILED:
                return "progressed"
            setters = {"chain": "active_chain=NULL,updated_at=:now", "fanout": "active_fanout=NULL,updated_at=:now", "fail": "status='failed',block_kind=NULL,note=:note,completed_at=:now,updated_at=:now"}
            params["note"] = context["note"]
            cur = self._conn.execute("UPDATE tasks SET " + setters[effect] + " WHERE " + guard, params)
        elif effect == "review":
            if context["reviews"]:
                return "progressed"
            if task.status != TaskStatus.FAILED:
                return "lost_owner"
            params.update(reviewer=context["reviewer"], payload=json.dumps({"verdict": context["verdict"], "feedback": context["note"], "reviewed_agent": agent}), note=context["note"])
            cur = self._conn.execute("""INSERT INTO audit_log(task_id,agent,action,payload,timestamp)
                SELECT :T,:reviewer,'review_verdict',:payload,:now
                WHERE EXISTS (SELECT 1 FROM tasks WHERE id=:T AND assigned_agent=:A AND current_session_id=:S1
                AND cancelled_at IS NULL AND status='failed' AND note=:note AND parent_task_id=:parent AND team=:team)
                AND NOT EXISTS (SELECT 1 FROM audit_log WHERE task_id=:T AND action='review_verdict')""", params)
        elif effect == "marker":
            if episode["state"] == "callback_consumed":
                return "progressed"
            if task.status != TaskStatus.FAILED or not context["reviews"]:
                return "lost_owner"
            params["note"] = context["note"]
            cur = self._conn.execute("""UPDATE task_completion_recoveries SET state='callback_consumed',settled_at=:now
                WHERE task_id=:T AND agent=:A AND origin_session_id=:S0 AND recovery_session_id=:S1
                AND accepted_result_id=:R AND accepted_result_session_id=:S1 AND state='callback_accepted'
                AND EXISTS (SELECT 1 FROM tasks WHERE id=:T AND assigned_agent=:A AND current_session_id=:S1
                    AND status='failed' AND cancelled_at IS NULL AND note=:note AND team=:team AND parent_task_id=:parent)""", params)
        else:
            raise ValueError("unknown human failed-leaf effect")
        self._conn.commit()
        return "progressed" if cur.rowcount == 1 else "lost_owner"

    @_synchronized
    def mark_task_completion_recovery_callback_consumed(
        self, *, task_id: str, agent: str, session_id: str, result_row_id: int,
        settled_at: str,
    ) -> bool:
        """Spend only the still-current exact manager recovery receipt."""
        cursor = self._conn.execute(
            """UPDATE task_completion_recoveries
               SET state = 'callback_consumed', accepted_result_session_id = ?,
                   settled_at = ?
               WHERE task_id = ? AND agent = ? AND recovery_session_id = ?
                 AND accepted_result_id=? AND state = 'callback_accepted'
                 AND EXISTS (
                     SELECT 1 FROM tasks WHERE id=? AND assigned_agent=?
                       AND current_session_id=? AND cancelled_at IS NULL AND status=?
                 )""",
            (session_id, settled_at, task_id, agent, session_id, result_row_id,
             task_id, agent, session_id, TaskStatus.COMPLETED.value),
        )
        self._conn.commit()
        return cursor.rowcount == 1

    @_synchronized
    def reconcile_accepted_recovery_continued_same_root(
        self, *, task_id: str, agent: str, session_id: str, result_row_id: int,
        completion_payload: dict, settled_at: str,
    ) -> bool:
        """Settle a recovery receipt after its exact authority continuation.

        The authority continuation is already a committed, fenced transaction.
        This narrow recovery consumer only recognizes its immutable causal
        result/candidate/envelope tuple; it never evaluates policy or infers a
        continuation from ``pending`` alone.
        """
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            current = self._conn.execute(
                """SELECT status, assigned_agent, current_session_id, cancelled_at
                   FROM tasks WHERE id=?""", (task_id,),
            ).fetchone()
            continuation = self._conn.execute(
                """SELECT 1 FROM authority_candidates c
                   JOIN authority_continue_envelopes e ON e.candidate_id=c.id
                   WHERE c.root_task_id=? AND c.manager_session_id=?
                     AND c.causal_event_id=? AND c.lifecycle_state='consumed'
                     AND e.root_task_id=? AND e.manager_agent=?
                     AND e.manager_session_id=?""",
                (task_id, session_id, f"result:{result_row_id}", task_id, agent, session_id),
            ).fetchone()
            if not (
                current is not None and current["status"] == TaskStatus.PENDING.value
                and current["assigned_agent"] == agent
                and current["current_session_id"] == session_id
                and current["cancelled_at"] is None and continuation is not None
            ):
                self._conn.rollback()
                return False
            receipt = self._conn.execute(
                """SELECT 1 FROM audit_log WHERE task_id=? AND agent=?
                   AND action='completion_report'
                     AND json_extract(payload, '$._recovery_session_id')=?
                     AND json_extract(payload, '$._result_row_id')=?""",
                (task_id, agent, session_id, result_row_id),
            ).fetchone()
            if receipt is None:
                self.insert_audit_log_uncommitted(
                    task_id, agent, "completion_report", completion_payload,
                )
            marker = self._conn.execute(
                """UPDATE task_completion_recoveries
                   SET state='callback_consumed', accepted_result_session_id=?, settled_at=?
                   WHERE task_id=? AND agent=? AND recovery_session_id=?
                     AND accepted_result_id=? AND state='callback_accepted'""",
                (session_id, settled_at, task_id, agent, session_id, result_row_id),
            )
            if marker.rowcount != 1:
                self._conn.rollback()
                return False
            self._conn.commit()
            return True
        except Exception:
            self._conn.rollback()
            raise

    @_synchronized
    def complete_task_if_current_recovery_owner(
        self, *, task_id: str, agent: str, session_id: str, note: str,
        output_dir: str | None, completed_at: str, result_row_id: int,
    ) -> bool:
        """Complete only the still-current accepted recovery generation.

        This is deliberately a final effect CAS, rather than an entry check:
        another generation may replace the recovery owner while ordinary
        manager parsing/auditing is in progress.
        """
        cursor = self._conn.execute(
            """UPDATE tasks SET status=?, block_kind=NULL, note=?,
               final_output_dir=?, completed_at=?
               WHERE id=? AND assigned_agent=? AND current_session_id=?
                 AND cancelled_at IS NULL AND status=?
                 AND EXISTS (
                     SELECT 1 FROM task_completion_recoveries
                     WHERE task_id=? AND agent=? AND recovery_session_id=?
                       AND accepted_result_id=? AND state='callback_accepted'
                 )""",
            (TaskStatus.COMPLETED.value, note, output_dir, completed_at,
             task_id, agent, session_id, TaskStatus.IN_PROGRESS.value,
             task_id, agent, session_id, result_row_id),
        )
        self._conn.commit()
        return cursor.rowcount == 1

    @_synchronized
    def consume_accepted_blocked_task_completion_recovery(
        self, *, task_id: str, agent: str, session_id: str, result_row_id: int,
        blocked_on_job_ids: list[str], note: str, completion_payload: dict,
        settled_at: str,
    ) -> bool:
        """Atomically apply the accepted blocked-recovery durable effects.

        ``AuditLogger`` and ``update_task`` normally commit independently.
        That is correct for ordinary reports, but an accepted recovery callback
        needs one durable receipt boundary. A pre-upgrade completion audit
        may already be durable. All remaining writes commit or roll back
        together. Queue delivery remains deliberately outside this transaction;
        startup can reconstruct it from the parked carrier.
        """
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            recovery = self._conn.execute(
                """SELECT 1 FROM task_completion_recoveries
                   WHERE task_id=? AND agent=? AND recovery_session_id=?
                     AND accepted_result_id=? AND state='callback_accepted'""",
                (task_id, agent, session_id, result_row_id),
            ).fetchone()
            task = self._conn.execute(
                """SELECT 1 FROM tasks WHERE id=? AND assigned_agent=?
                   AND current_session_id=? AND cancelled_at IS NULL
                   AND status=?""",
                (task_id, agent, session_id, TaskStatus.IN_PROGRESS.value),
            ).fetchone()
            if recovery is None or task is None:
                self._conn.rollback()
                return False
            # The former inline logger committed json.dumps(report + attribution)
            # before parking. Compare its complete wire bytes, including JSON
            # types. A plain report or a policy refusal cannot identify this wait.
            prior = 0
            if (type(completion_payload.get("_result_row_id")) is int
                    and completion_payload["_result_row_id"] == result_row_id
                    and completion_payload.get("_result_session_id") == session_id):
                prior = self._conn.execute(
                    """SELECT COUNT(*) FROM audit_log INDEXED BY idx_audit_log_task_id
                       WHERE task_id=? AND agent=? AND action='completion_report' AND payload=?""",
                    (task_id, agent, json.dumps(completion_payload)),
                ).fetchone()[0]
                if prior > 1:
                    self._conn.rollback()
                    return False  # Ambiguous history cannot establish a single receipt.
            if not prior:
                self.insert_audit_log_uncommitted(
                    task_id, agent, "completion_report", completion_payload,
                )
            self._conn.execute(
                """UPDATE tasks SET status=?, block_kind=?, blocked_on_job_ids=?, note=?
                   WHERE id=?""",
                (TaskStatus.IN_PROGRESS.value, BlockKind.BLOCKED_ON_JOB.value,
                 json.dumps(blocked_on_job_ids), note, task_id),
            )
            self.insert_audit_log_uncommitted(
                task_id, agent, "task_blocked_on_jobs",
                {
                    "agent": agent,
                    "blocking_job_ids": blocked_on_job_ids,
                    "output_summary_excerpt": (note or "")[:200],
                },
            )
            self._conn.execute(
                """UPDATE task_completion_recoveries
                   SET state='callback_consumed', accepted_result_session_id=?, settled_at=?
                   WHERE task_id=? AND agent=? AND recovery_session_id=?
                     AND accepted_result_id=? AND state='callback_accepted'""",
                (session_id, settled_at, task_id, agent, session_id, result_row_id),
            )
            self._conn.commit()
            return True
        except Exception:
            self._conn.rollback()
            raise

    @_synchronized
    def consume_accepted_completed_task_completion_recovery(
        self, *, task_id: str, agent: str, session_id: str, result_row_id: int,
        note: str, output_dir: str | None, completion_payload: dict, settled_at: str,
        reviewer: str | None, verdict: str | None,
    ) -> bool:
        """Atomically apply the durable completed-recovery receipt.

        This is intentionally the small recovery-only counterpart of the
        blocked carrier transaction: the completion audit, delegated verdict,
        terminal task row, and exact accepted ledger marker must never be
        independently durable.  ``verdict`` is derived from this immutable
        accepted completion result, never a task-wide latest-result lookup.
        Post-commit in-memory delivery/cleanup remains reconstructible by the
        ordinary startup machinery.
        """
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            recovery = self._conn.execute(
                """SELECT 1 FROM task_completion_recoveries
                   WHERE task_id=? AND agent=? AND recovery_session_id=?
                     AND accepted_result_id=? AND state='callback_accepted'""",
                (task_id, agent, session_id, result_row_id),
            ).fetchone()
            task = self._conn.execute(
                """SELECT 1 FROM tasks WHERE id=? AND assigned_agent=?
                   AND current_session_id=? AND cancelled_at IS NULL
                   AND status=?""",
                (task_id, agent, session_id, TaskStatus.IN_PROGRESS.value),
            ).fetchone()
            if recovery is None or task is None:
                self._conn.rollback()
                return False
            self.insert_audit_log_uncommitted(task_id, agent, "completion_report", completion_payload)
            if reviewer is not None and verdict is not None:
                self.insert_audit_log_uncommitted(
                    task_id, reviewer, "review_verdict", {
                        "verdict": verdict,
                        "feedback": note,
                        "reviewed_agent": agent,
                    },
                )
            self._conn.execute(
                """UPDATE tasks SET status=?, block_kind=NULL, note=?, final_output_dir=?,
                   completed_at=? WHERE id=?""",
                (TaskStatus.COMPLETED.value, note, output_dir, settled_at, task_id),
            )
            self._conn.execute(
                """UPDATE task_completion_recoveries
                   SET state='callback_consumed', accepted_result_session_id=?, settled_at=?
                   WHERE task_id=? AND agent=? AND recovery_session_id=?
                     AND accepted_result_id=? AND state='callback_accepted'""",
                (session_id, settled_at, task_id, agent, session_id, result_row_id),
            )
            self._conn.commit()
            return True
        except Exception:
            self._conn.rollback()
            raise

    @_synchronized
    def consume_accepted_nonroot_escalation_recovery(
        self, *, task_id: str, agent: str, session_id: str, result_row_id: int,
        note: str, completion_payload: dict, settled_at: str,
    ) -> bool:
        """Fail a non-root manager escalation with its exact recovery receipt."""
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            recovery = self._conn.execute(
                """SELECT 1 FROM task_completion_recoveries
                   WHERE task_id=? AND agent=? AND recovery_session_id=?
                     AND accepted_result_id=? AND state='callback_accepted'""",
                (task_id, agent, session_id, result_row_id),
            ).fetchone()
            task = self._conn.execute(
                """SELECT 1 FROM tasks WHERE id=? AND assigned_agent=?
                   AND current_session_id=? AND cancelled_at IS NULL
                   AND status=? AND parent_task_id IS NOT NULL""",
                (task_id, agent, session_id, TaskStatus.IN_PROGRESS.value),
            ).fetchone()
            if recovery is None or task is None:
                self._conn.rollback()
                return False
            self.insert_audit_log_uncommitted(task_id, agent, "completion_report", completion_payload)
            self._conn.execute(
                """UPDATE tasks SET status=?, block_kind=NULL, note=?, completed_at=?
                   WHERE id=?""",
                (TaskStatus.FAILED.value, note, settled_at, task_id),
            )
            marker = self._conn.execute(
                """UPDATE task_completion_recoveries
                   SET state='callback_consumed', accepted_result_session_id=?, settled_at=?
                   WHERE task_id=? AND agent=? AND recovery_session_id=?
                     AND accepted_result_id=? AND state='callback_accepted'""",
                (session_id, settled_at, task_id, agent, session_id, result_row_id),
            )
            if marker.rowcount != 1:
                self._conn.rollback()
                return False
            self._conn.commit()
            return True
        except Exception:
            self._conn.rollback()
            raise

    @_synchronized
    def get_consumed_completed_task_completion_recovery_task_ids(self) -> list[str]:
        """Return only exact-current-owner completed recovery receipts.

        The startup cleanup consumer acts on a terminal task's jobs.  A
        historical consumed receipt is therefore not enough: its immutable
        accepted result, recovery generation, and current task owner must all
        still agree.  Otherwise a cancelled or reassigned task could cause an
        old recovery receipt to touch a newer winner's jobs.
        """
        rows = self._conn.execute(
            """SELECT r.task_id
               FROM task_completion_recoveries AS r
               JOIN task_results AS tr ON tr.id = r.accepted_result_id
               JOIN tasks AS t ON t.id = r.task_id
               WHERE r.state='callback_consumed'
                 AND t.status=? AND t.task_type IN ('subtask', 'task')
                 AND t.cancelled_at IS NULL
                 AND tr.task_id = r.task_id AND tr.agent = r.agent
                 AND tr.session_id = r.recovery_session_id
                 AND t.assigned_agent = r.agent
                 AND t.current_session_id = r.recovery_session_id
               ORDER BY r.id""",
            (TaskStatus.COMPLETED.value,),
        ).fetchall()
        return [row["task_id"] for row in rows]

    @_synchronized
    def get_consumed_nonroot_escalation_recovery_task_ids(self) -> list[str]:
        """Return exact-current-owner non-root manager recovery receipts.

        These rows are terminal only after the recovery transaction commits.
        Startup reconstructs their owned-job cleanup and parent wake; it does
        not re-run the ordinary manager authority path.
        """
        rows = self._conn.execute(
            """SELECT r.task_id
               FROM task_completion_recoveries AS r
               JOIN task_results AS tr ON tr.id = r.accepted_result_id
               JOIN tasks AS t ON t.id = r.task_id
               WHERE r.state='callback_consumed'
                 AND t.status=? AND t.task_type='task'
                 AND t.parent_task_id IS NOT NULL AND t.cancelled_at IS NULL
                 AND tr.task_id=r.task_id AND tr.agent=r.agent
                 AND tr.session_id=r.recovery_session_id
                 AND t.assigned_agent=r.agent
                 AND t.current_session_id=r.recovery_session_id
               ORDER BY r.id""",
            (TaskStatus.FAILED.value,),
        ).fetchall()
        return [row["task_id"] for row in rows]

    @_synchronized
    def get_consumed_task_completion_recovery_owners(self) -> list[dict]:
        """Snapshot terminal recovery owners for startup-owned effects.

        IDs alone are insufficient once the selector releases its lock: a
        newer generation can replace the task binding before startup reaches
        cleanup.  Keep the immutable result and recovery-session fingerprint
        so every post-selection effect can revalidate it independently.
        """
        rows = self._conn.execute(
            """SELECT r.task_id, r.agent, r.recovery_session_id,
                      r.accepted_result_id, t.status, t.parent_task_id, t.task_type,
                      r.origin_session_id, r.provider_session_id, r.settled_at,
                      p.current_session_id AS parent_sid, p.orchestration_step_count AS parent_step,
                      p.active_chain AS parent_chain, p.active_fanout AS parent_fanout
               FROM task_completion_recoveries AS r
               JOIN task_results AS tr ON tr.id=r.accepted_result_id
               JOIN tasks AS t ON t.id=r.task_id
               LEFT JOIN tasks AS p ON p.id=t.parent_task_id
               WHERE r.state='callback_consumed'
                 AND t.cancelled_at IS NULL
                 AND ((t.status=? AND t.task_type IN ('subtask', 'task'))
                      OR (t.status=? AND t.task_type IN ('task','subtask')
                          AND t.parent_task_id IS NOT NULL))
                 AND tr.task_id=r.task_id AND tr.agent=r.agent
                 AND tr.session_id=r.recovery_session_id
                 AND t.assigned_agent=r.agent
                 AND t.current_session_id=r.recovery_session_id
               ORDER BY r.id""",
            (TaskStatus.COMPLETED.value, TaskStatus.FAILED.value),
        ).fetchall()
        owners = []
        for row in rows:
            task = self.get_task(row["task_id"])
            if row["status"] == TaskStatus.FAILED.value and task is not None and task.task_type == "subtask":
                disposition, context = self.human_failed_recovery_context(
                    task_id=row["task_id"], agent=row["agent"], session_id=row["recovery_session_id"],
                    result_row_id=row["accepted_result_id"])
                if disposition != "eligible" or context["episode"]["state"] != "callback_consumed":
                    continue
            owners.append(dict(row))
        return owners

    @_synchronized
    def consumed_task_completion_recovery_owner_is_current(
        self, *, task_id: str, agent: str, recovery_session_id: str,
        result_row_id: int, terminal_status: str,
    ) -> bool:
        """Revalidate a selected owner at a startup effect boundary.

        This is deliberately separate from a job UPDATE: zero running rows is
        a valid no-op, not evidence that the selected receipt lost ownership.
        """
        if terminal_status not in (TaskStatus.COMPLETED.value, TaskStatus.FAILED.value):
            return False
        row = self._conn.execute(
            """SELECT 1 FROM task_completion_recoveries AS r
               JOIN task_results AS tr ON tr.id=r.accepted_result_id
               JOIN tasks AS t ON t.id=r.task_id
               WHERE r.task_id=? AND r.agent=? AND r.recovery_session_id=?
                 AND r.accepted_result_id=?
                 AND r.state='callback_consumed'
                 AND t.status=?
                 AND t.cancelled_at IS NULL
                 AND tr.task_id=r.task_id AND tr.agent=r.agent
                 AND tr.session_id=r.recovery_session_id
                 AND t.assigned_agent=r.agent
                 AND t.current_session_id=r.recovery_session_id""",
            (task_id, agent, recovery_session_id, result_row_id,
             terminal_status),
        ).fetchone()
        if row is not None and terminal_status == TaskStatus.FAILED.value:
            task = self.get_task(task_id)
            org = getattr(getattr(self, "_workflow_sequential_dispatch", None), "org", None)
            human = False
            if task is not None and org is not None:
                try:
                    human = org.teams.manager_for_team(task.team).kind == "human"
                except KeyError:
                    pass
            if task is not None and task.task_type == "subtask" and human:
                disposition, context = self.human_failed_recovery_context(
                    task_id=task_id, agent=agent, session_id=recovery_session_id, result_row_id=result_row_id)
                return disposition == "eligible" and context["episode"]["state"] == "callback_consumed"
        return row is not None

    @_synchronized
    def settle_expired_task_completion_recovery(
        self, *, task_id: str, agent: str, session_id: str, settled_at: str,
    ) -> bool:
        """Spend an unaccepted episode once its persisted deadline has passed.

        This is deliberately narrower than later startup/process cleanup.  It
        only arbitrates the durable callback winner: an accepted callback has
        already changed state and wins; otherwise settlement fences the
        recovery binding permanently.  It never changes the immutable result
        row or makes the origin eligible again.
        """
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            cursor = self._conn.execute(
                """UPDATE task_completion_recoveries
                   SET state = 'expired', settled_at = ?
                   WHERE task_id = ? AND agent = ? AND recovery_session_id = ?
                     AND state = 'claimed' AND expires_at <= ?""",
                (settled_at, task_id, agent, session_id, settled_at),
            )
            self._conn.commit()
            return cursor.rowcount == 1
        except Exception:
            self._conn.rollback()
            raise

    @_synchronized
    def settle_interrupted_task_completion_recovery(
        self, *, task_id: str, agent: str, settled_at: str, note: str,
    ) -> bool:
        """Fail closed an unaccepted recovery found after daemon restart.

        This is one transaction because the startup process has no trustworthy
        in-memory containment control.  It deliberately does not inspect or
        signal ``executor_pid``: a recovery PID can be unpublished or
        recycled.  An accepted callback, cancellation, or a newer binding
        wins by making the guarded update match no row.
        """
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            recovery = self._conn.execute(
                """SELECT origin_session_id, recovery_session_id
                   FROM task_completion_recoveries
                   WHERE task_id=? AND agent=? AND state='claimed'""",
                (task_id, agent),
            ).fetchone()
            if recovery is None:
                self._conn.rollback()
                return False
            cursor = self._conn.execute(
                """UPDATE tasks SET status=?, block_kind=NULL, note=?, completed_at=?
                   WHERE id=? AND assigned_agent=? AND status=?
                     AND cancelled_at IS NULL
                     AND current_session_id IN (?, ?)""",
                (TaskStatus.FAILED.value, note, settled_at, task_id, agent,
                 TaskStatus.IN_PROGRESS.value, recovery["origin_session_id"],
                 recovery["recovery_session_id"]),
            )
            if cursor.rowcount != 1:
                self._conn.rollback()
                return False
            self._conn.execute(
                """UPDATE task_completion_recoveries
                   SET state='restart_settled', settled_at=?
                   WHERE task_id=? AND agent=? AND state='claimed'""",
                (settled_at, task_id, agent),
            )
            # A restart may interrupt the ordinary fire-and-forget runner
            # cleanup after this terminal transition.  Reconcile only durable
            # rows for this terminal task here; without a live owned control,
            # row bookkeeping is safe but signalling a persisted PID is not.
            self._conn.execute(
                """UPDATE jobs
                   SET status='failed', reason='task_ended', finished_at=?,
                       duration_ms=COALESCE(duration_ms, 0)
                   WHERE task_id=? AND status='running'""",
                (settled_at, task_id),
            )
            self._conn.commit()
            return True
        except Exception:
            self._conn.rollback()
            raise

    @_synchronized
    def get_claimed_task_completion_recovery(self, *, task_id: str, agent: str) -> dict | None:
        """Return the sole unaccepted episode, if any, for restart routing."""
        row = self._conn.execute(
            """SELECT * FROM task_completion_recoveries
               WHERE task_id=? AND agent=? AND state='claimed'""",
            (task_id, agent),
        ).fetchone()
        return dict(row) if row is not None else None

    @_synchronized
    def get_accepted_task_completion_recovery_result(
        self, *, task_id: str, agent: str,
    ) -> dict | None:
        """Return the ledger-selected recovery result, never a session latest row.

        Recovery callback admission records the immutable ``task_results.id`` in
        the same transaction as ``callback_accepted``.  Consumers must use that
        identity: a prior or later result from the same task is not a substitute.
        """
        row = self._conn.execute(
            """SELECT tr.*
               FROM task_completion_recoveries AS r
               JOIN task_results AS tr ON tr.id = r.accepted_result_id
               JOIN tasks AS t ON t.id = r.task_id
               WHERE r.task_id = ? AND r.agent = ?
                 AND r.state = 'callback_accepted'
                 AND tr.task_id = r.task_id AND tr.agent = r.agent
                 AND tr.session_id = r.recovery_session_id
                 AND t.assigned_agent = r.agent
                 AND t.current_session_id = r.recovery_session_id
               ORDER BY r.id DESC LIMIT 1""",
            (task_id, agent),
        ).fetchone()
        return dict(row) if row is not None else None

    @_synchronized
    def get_accepted_task_completion_recovery_task_ids(self) -> list[str]:
        """Return exact-owner accepted recovery rows, including terminal tasks.

        A crash after the completion effects commit can make the task terminal
        before the recovery marker commits.  Those rows are intentionally not
        returned by the ordinary nonterminal startup iterator, but must be
        reconciled through the same exact ledger/result binding.
        """
        rows = self._conn.execute(
            """SELECT r.task_id
               FROM task_completion_recoveries AS r
               JOIN task_results AS tr ON tr.id = r.accepted_result_id
               JOIN tasks AS t ON t.id = r.task_id
               WHERE r.state = 'callback_accepted'
                 AND tr.task_id = r.task_id AND tr.agent = r.agent
                 AND tr.session_id = r.recovery_session_id
                 AND t.assigned_agent = r.agent
                 AND t.current_session_id = r.recovery_session_id
                 AND t.cancelled_at IS NULL
               ORDER BY r.id"""
        ).fetchall()
        return [row["task_id"] for row in rows]

    @_synchronized
    def handoff_consumed_task_completion_recovery_parent_effect(
        self, *, task_id: str, agent: str, recovery_session_id: str,
        result_row_id: int, terminal_status: str, effect: Callable[[], None],
    ) -> bool:
        """Run the bounded parent-state effect while this receipt is current.

        Recovery job termination deliberately happens before this method and
        outside the database lock.  The supplied effect is limited to the
        synchronous parent/chain wake; callers must run notification delivery
        after this method returns.  Keeping the final predicate and mutation in
        one re-entrant database critical section prevents a replacement owner
        from entering between them.
        """
        if not self.consumed_task_completion_recovery_owner_is_current(
            task_id=task_id, agent=agent,
            recovery_session_id=recovery_session_id,
            result_row_id=result_row_id, terminal_status=terminal_status,
        ):
            return False
        effect()
        return True

    @_synchronized
    def escalation_read_fits(self, task_id: str, *, result_id: int | None = None) -> bool:
        """Size one proof row or both complete detail histories before SELECT *.

        Count stored bytes (including JSON escaping), not characters in the
        decoded request. The caller holds the coherent task snapshot. Allow
        space for scalar columns, NULLs and record headers in each row.
        """
        from runtime.infrastructure.memory_collection import (
            MAX_CENSUS_READ_BYTES, MAX_CENSUS_READ_ROWS, MAX_CENSUS_ROW_BYTES, _census_budget,
        )
        columns = ("task_id agent session_id status output_summary decision_json learnings risks_flagged "
                   "output_dir created_at waiting_on_job_ids verdict local_ci")
        sources = [("task_results", columns)]
        if result_id is None:
            sources.append(("audit_log", "task_id agent action payload timestamp"))
        count = total = 0
        with _census_budget() as budget:
            for table, names in sources:
                # octet_length reads the record header on newer SQLite.
                widths = [f"octet_length({name})" if sqlite3.sqlite_version_info >= (3, 43)
                          else f"length(CAST({name} AS BLOB))" for name in names.split()]
                width = "256+" + "+".join(f"coalesce({value},0)" for value in widths)
                where = "task_id=?" if result_id is None else "task_id=? AND id=?"
                params = (task_id,) if result_id is None else (task_id, result_id)
                try:
                    n, amount, largest = self._conn.execute(
                        f"SELECT count(*),total(size),max(size) FROM "
                        f"(SELECT {width} AS size FROM {table} WHERE {where} LIMIT ?)",
                        (*params, MAX_CENSUS_READ_ROWS + 1)).fetchone()
                except sqlite3.DataError as exc:
                    if exc.sqlite_errorcode == sqlite3.SQLITE_TOOBIG:
                        return False
                    raise
                count += n
                total += int(amount)
                if (largest or 0) > MAX_CENSUS_ROW_BYTES:
                    return False
            return ((result_id is None or count == 1)
                    and count + budget.sql_rows <= MAX_CENSUS_READ_ROWS
                    and total + budget.sql_bytes <= MAX_CENSUS_READ_BYTES)

    @_synchronized
    def get_task_results(self, task_id: str, *, for_display: bool = False) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM task_results WHERE task_id = ? ORDER BY id", (task_id,)
        ).fetchall()
        return [_decode_task_result_row(row, for_display=for_display) for row in rows]

    @_synchronized
    def get_agent_task_results(self, agent: str, since: str | None = None) -> list[dict]:
        if since:
            rows = self._conn.execute(
                "SELECT * FROM task_results WHERE agent = ? AND created_at >= ? ORDER BY id",
                (agent, since),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM task_results WHERE agent = ? ORDER BY id", (agent,)
            ).fetchall()
        result = []
        for row in rows:
            d = dict(row)
            if d.get("risks_flagged"):
                d["risks_flagged"] = json.loads(d["risks_flagged"])
            if d.get("waiting_on_job_ids"):
                d["waiting_on_job_ids"] = json.loads(d["waiting_on_job_ids"])
            result.append(d)
        return result

    @_synchronized
    def get_latest_task_result(
        self, task_id: str, agent: str, session_id: str,
    ) -> dict | None:
        """Typed evidence, including cleanup. A malformed list must fail the read."""
        row = self.get_callback_result_row(task_id, agent, session_id)
        return _decode_task_result_row(row) if row is not None else None

    @_synchronized
    def get_callback_result_id(self, task_id: str, agent: str, session_id: str) -> int | None:
        """An accepted callback fences omission and retry even if its payload is unreadable."""
        with closing(self._conn.execute(
            """SELECT id FROM task_results WHERE task_id=? AND agent=? AND session_id=?
               ORDER BY id DESC LIMIT 1""", (task_id, agent, session_id),
        )) as rows:
            row = rows.fetchone()
            return row["id"] if row is not None else None

    @_synchronized
    def get_callback_result_row(self, task_id: str, agent: str, session_id: str) -> dict | None:
        """Raw exact callback for arbitration and reconstruction, never proof of success."""
        with closing(self._conn.execute(
            """SELECT * FROM task_results
               WHERE task_id = ? AND agent = ? AND session_id = ?
               ORDER BY id DESC LIMIT 1""",
            (task_id, agent, session_id),
        )) as rows:
            row = rows.fetchone()
            return dict(row) if row is not None else None

    @_synchronized
    def get_latest_completion_report(
        self, task_id: str, agent: str | None = None, session_id: str | None = None,
    ):
        """Return the most-recent task_results row for the given task as a
        CompletionReport, or None if no row exists.

        Used by the chain-advance logic in run_step to read the just-completed
        child's verdict without requiring the caller to know agent/session_id.

        THR-211: when ``agent`` AND ``session_id`` are both provided the lookup
        is scoped to the exact ``(task_id, agent, session_id)`` fingerprint
        (the same authority the boot sweep / zombie reaper use) so a newer
        unrelated row can never substitute for the authenticated report.
        Without the scope the most-recent row is returned (legacy behavior).

        THR-211 (TASK-5823): for the exact-fingerprint scope, a row whose
        persisted structured fields fail deserialization/structural
        validation (invalid JSON in ``risks_flagged`` / ``waiting_on_job_ids``,
        or values failing the strict ``CompletionReport`` contract) has NO
        acceptable authenticated report: it returns ``None`` so the caller's
        existing fail-closed path applies (chain cleared, parent woken once,
        task-wide evidence never consulted).  Only ``json.JSONDecodeError`` and
        ``pydantic.ValidationError`` are converted; SQLite, transaction, I/O,
        programming, and unrelated operational exceptions still propagate.
        The unscoped (legacy) read keeps its prior behavior.
        """
        from pydantic import ValidationError

        if agent is not None and session_id is not None:
            row = self._conn.execute(
                "SELECT * FROM task_results WHERE task_id = ? "
                "AND agent = ? AND session_id = ? "
                "ORDER BY id DESC LIMIT 1",
                (task_id, agent, session_id),
            ).fetchone()
        else:
            row = self._conn.execute(
                "SELECT * FROM task_results WHERE task_id = ? "
                "ORDER BY id DESC LIMIT 1",
                (task_id,),
            ).fetchone()
        if row is None:
            return None
        try:
            return self._row_to_completion_report(task_id, row)
        except (json.JSONDecodeError, ValidationError):
            if agent is None or session_id is None:
                # Unscoped (legacy) read: preserve prior behavior — a
                # structurally malformed newest row still surfaces as an
                # error rather than silently degrading the fallback.
                raise
            # Exact modern fingerprint: no acceptable authenticated report.
            return None

    def _row_to_completion_report(self, task_id: str, row) -> "CompletionReport":
        """Build a CompletionReport from a task_results row dict.

        ``risks_flagged`` / ``waiting_on_job_ids`` are persisted as JSON text
        and re-deserialized here; malformed JSON or a value failing the strict
        ``CompletionReport`` contract raises ``json.JSONDecodeError`` /
        ``pydantic.ValidationError``, which the exact-scope caller converts to
        the no-acceptable-report fail-closed outcome.  ``local_ci`` degrades
        to None (documented behavior).
        """
        from runtime.models import CompletionReport, LocalCiEvidence

        keys = row.keys()
        # Safely parse local_ci from the task_results row.
        # A missing legacy column, NULL, empty/malformed JSON, wrong shape,
        # or JSON failing the strict LocalCiEvidence contract → None.
        _local_ci_raw = row["local_ci"] if "local_ci" in keys else None
        _local_ci: LocalCiEvidence | None = None
        if _local_ci_raw:
            try:
                _parsed = json.loads(_local_ci_raw)
                if isinstance(_parsed, dict):
                    _local_ci = LocalCiEvidence(**_parsed)
            except Exception:
                pass
        manager_self_evaluation = None
        raw_decision = row["decision_json"] if "decision_json" in keys else None
        if raw_decision:
            parsed_decision = json.loads(raw_decision)
            if isinstance(parsed_decision, dict):
                manager_self_evaluation = parsed_decision.get(
                    "_manager_self_evaluation"
                )
        return CompletionReport(
            task_id=task_id,
            agent=row["agent"],
            status=row["status"] or "completed",
            confidence=row["confidence_score"] or 0,
            output_summary=row["output_summary"] or "",
            verdict=row["verdict"] if "verdict" in keys else None,
            manager_self_evaluation=manager_self_evaluation,
            output_dir=row["output_dir"] if "output_dir" in keys else None,
            risks_flagged=(
                json.loads(row["risks_flagged"])
                if row["risks_flagged"]
                else []
            ),
            waiting_on_job_ids=(
                json.loads(row["waiting_on_job_ids"])
                if "waiting_on_job_ids" in keys and row["waiting_on_job_ids"]
                else []
            ),
            local_ci=_local_ci,
        )

    @_task_move_admission
    @_synchronized
    def insert_task_with_attachments(
        self,
        task: TaskRecord | Callable[[], TaskRecord],
        attachments: list[dict],
        uploaded_by: str,
        *, attributes: dict | None = None,
    ) -> TaskRecord:
        """Atomically insert a task + its private attachment links + audit rows.

        A lazy task factory permits plain HTTP attribute validation before ID
        allocation in this writer. Existing task-record callers retain their
        behavior; attributes=None means an unsupported/legacy producer. The
        plain HTTP caller always supplies a map, including {}. Trusted initial
        actor remains Founder, independent of the attachment uploader label.

        Everything within one BEGIN IMMEDIATE / COMMIT transaction so a
        duplicate-storage-key UNIQUE violation, a link-write error, or an
        audit-write error rolls back the task row and every prior link.

        Caller MUST hold ``org.db_lock`` — the claimability re-check
        (SELECT by storage_key) runs inside the same serialized boundary.

        Raises ``sqlite3.IntegrityError`` when a storage_key has already
        been claimed by another task — the caller must translate this to a
        conflict response.
        """
        if self._conn.in_transaction:
            raise RuntimeError("attachment submission requires its own transaction")
        now = _now().isoformat()
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            if attributes is not None:
                validate_initial_attributes(self, attributes)
            task = task() if callable(task) else task
            self._conn.execute(
                """INSERT INTO tasks (id, status, assigned_agent, team, brief,
                   revision_count, created_at, updated_at, completed_at, parent_task_id,
                   revisit_of_task_id, dispatched_from_thread_id,
                   block_kind, note,
                   orchestration_step_count, session_timeout_seconds,
                   model_override, reasoning_effort_override, override_source, task_type, active_fanout,
                   current_session_id, zombie_flagged_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    task.id,
                    task.status.value,
                    task.assigned_agent,
                    task.team,
                    task.brief,
                    task.revision_count,
                    task.created_at.isoformat(),
                    task.updated_at.isoformat(),
                    task.completed_at.isoformat() if task.completed_at else None,
                    task.parent_task_id,
                    task.revisit_of_task_id,
                    task.dispatched_from_thread_id,
                    task.block_kind.value if task.block_kind else None,
                    task.note,
                    task.orchestration_step_count,
                    task.session_timeout_seconds,
                    task.model_override, task.reasoning_effort_override, task.override_source,
                    task.task_type,
                    task.active_fanout,
                    task.current_session_id,
                    task.zombie_flagged_at.isoformat() if task.zombie_flagged_at else None,
                ),
            )
            self._insert_task_owner_uncommitted(task.id)
            self._record_task_overrides_uncommitted(task)
            for att in attachments:
                # Reject if storage_key is already claimed — including by
                # legacy duplicate rows excluded from the partial unique index.
                existing = self._conn.execute(
                    "SELECT 1 FROM task_attachments WHERE storage_key = ?",
                    (att["storage_key"],),
                ).fetchone()
                if existing is not None:
                    raise sqlite3.IntegrityError(
                        "UNIQUE constraint failed: "
                        f"task_attachments.storage_key: {att['storage_key']}"
                    )
                self._conn.execute(
                    "INSERT INTO task_attachments "
                    "(task_id, ordinal, storage_key, display_name, size_bytes, "
                    "content_type, uploaded_by, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    (
                        task.id,
                        att["ordinal"],
                        att["storage_key"],
                        att["display_name"],
                        att["size_bytes"],
                        att["content_type"],
                        uploaded_by,
                        now,
                    ),
                )
                # Audit row for each linked attachment.
                audit_ts = _now().isoformat()
                audit_payload = json.dumps({
                    "storage_key": att["storage_key"],
                    "display_name": att["display_name"],
                    "content_type": att["content_type"],
                    "uploaded_by": uploaded_by,
                })
                self._conn.execute(
                    "INSERT INTO audit_log (task_id, agent, action, payload, timestamp) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (task.id, uploaded_by, "task_attachment_added", audit_payload, audit_ts),
                )
            if attributes is not None:
                write_initial_attributes_uncommitted(self, task.id, attributes, actor_id="founder", actor_kind="founder")
            self._conn.commit()
            return task
        except BaseException:
            self._conn.rollback()
            raise

    @_synchronized
    def superseded_tasks_for_successor(self, successor_id: str) -> list[str]:
        """Recover the exact committed predecessor/family publication set."""
        return [row['task_id'] for row in self._conn.execute(
            """SELECT task_id FROM audit_log WHERE action = 'escalation_superseded'
                AND json_extract(payload, '$.successor_root') = ? ORDER BY id""",
            (successor_id,),
        ).fetchall()]

    def get_continue_snapshot(self, task_id: str) -> tuple[TaskRecord | None, int | None]:
        """Read one task and its current escalation ID in the same SQLite snapshot.

        A later episode can have the identical row and reason. Legacy tasks
        without an escalation receipt must still match absence at write time.
        The read view joins the resolution writer when rechecking.
        """
        with self.coherent_read_view():
            task = self.get_task(task_id)
            event = self.execute(
                """SELECT id FROM audit_log WHERE task_id = ? AND action = 'escalation'
                   ORDER BY id DESC LIMIT 1""", (task_id,),
            ).fetchone()
            return task, event["id"] if event is not None else None

    @contextmanager
    def thread_continuation_transaction(self) -> Iterator[None]:
        """Own successor, supersession and replay proof under one writer lock.

        Only uncommitted primitives belong here; wakes/followups run after commit.
        Preserve move-gate-before-DB ordering for attached task producers.
        """
        from contextlib import nullcontext
        move = getattr(self, "_team_move_coordinator", None)
        with move.gate if move is not None else nullcontext(), self.task_transition_transaction():
            yield

    @contextmanager
    def task_transition_transaction(self) -> Iterator[None]:
        """Own a synchronous task mutation and all its receipts, without publishing."""
        with self._lock:
            if self._conn.in_transaction:
                raise RuntimeError("task transition requires its own transaction")
            self._conn.execute("BEGIN IMMEDIATE").close()
            try:
                yield
                self._conn.commit()
            except BaseException:
                self._conn.rollback()
                raise

    def dispatch_thread_task(
        self, *, token: str, thread_id: str, dispatcher: str,
        task: TaskRecord, request_digest: str,
    ) -> dict:
        """Commit the root, message, audit and invocation binding together."""
        with self.thread_continuation_transaction():
            return self._dispatch_thread_task_uncommitted(
                token=token, thread_id=thread_id, dispatcher=dispatcher,
                task=task, request_digest=request_digest,
            )

    def _dispatch_thread_task_uncommitted(
        self, *, token: str, thread_id: str, dispatcher: str,
        task: TaskRecord, request_digest: str, applied_settings: dict | None = None,
    ) -> dict:
        """Join the continuation owner's transaction, including supersession."""
        if not self._conn.in_transaction:
            raise RuntimeError("thread dispatch requires an owned transaction")
        move = getattr(self, "_team_move_coordinator", None)
        if move is not None:
            move.threads.callback_uncommitted(token)
        inv = self.get_pending_invocation(token)
        thread = self.get_thread(thread_id)
        if (inv is None or inv.thread_id != thread_id or inv.agent_name != dispatcher
                or inv.purpose not in (ThreadInvocationPurpose.REPLY, ThreadInvocationPurpose.BOOTSTRAP)
                or thread is None or thread.status.value != "open"):
            return {"ok": False, "code": "invocation_token_consumed"}
        replay = self.get_thread_dispatch(token, request_digest)
        if replay is not None:
            return {"ok": True, "replayed": True, **replay}
        self._insert_task_uncommitted(task)
        seq = self._append_thread_message_uncommitted(
            thread_id=thread_id, speaker=dispatcher, kind=ThreadMessageKind.SYSTEM,
            system_payload={
                "kind_tag": "task_dispatched", "task_id": task.id,
                "dispatcher": dispatcher, "target_agent": task.assigned_agent,
                "team": task.team, "brief_preview": task.brief[:160],
                **(applied_settings or {}),
            },
        )
        self._record_dispatch_on_invocation_uncommitted(
            token, task_id=task.id, request_digest=request_digest,
        )
        self.insert_audit_log_uncommitted(
            task_id=thread_id, agent=dispatcher, action="thread_dispatch",
            payload={"task_id": task.id, "dispatcher": dispatcher,
                     "target_agent": task.assigned_agent, "team": task.team,
                     **(applied_settings or {})},
        )
        return {"ok": True, "replayed": False, "task_id": task.id,
                "system_message_seq": seq}

    @_task_move_admission
    @_synchronized
    def dispatch_task_followup_replacement(
        self,
        *,
        token: str,
        thread_id: str,
        dispatcher: str,
        task: TaskRecord,
        team: str,
        request_digest: str,
        applied_settings: dict | None = None,
        attributes: dict[str, Any] | None = None,
    ) -> dict:
        """Atomically admit replacements from the same task follow-up turn.

        The triggering SYSTEM message and the dedicated audit row are the
        existing persisted authority for the causal-root/replacement relation.
        No task column is repurposed.  The caller must hold the teams registry
        lock after establishing that ``dispatcher`` is the team's manager.
        With attributes, validate and allocate the task ID inside this writer;
        None preserves the existing internal producer contract.
        """
        now = _now().isoformat()
        try:
            self._conn.execute("BEGIN IMMEDIATE")
            move = getattr(self, "_team_move_coordinator", None)
            if move is not None:
                move.threads.callback_uncommitted(token)
            row = self._conn.execute(
                """SELECT i.triggering_seq, i.dispatched_task_id,
                          m.system_payload_json
                     FROM thread_invocations i
                     JOIN threads t ON t.id = i.thread_id
                     LEFT JOIN thread_messages m
                       ON m.thread_id = i.thread_id AND m.seq = i.triggering_seq
                    WHERE i.invocation_token = ? AND i.thread_id = ?
                      AND i.agent_name = ? AND i.purpose = 'task_followup'
                      AND i.status = 'pending' AND t.status = 'open'""",
                (token, thread_id, dispatcher),
            ).fetchone()
            if row is None:
                self._conn.rollback()
                return {"ok": False, "code": "task_followup_dispatch_stale"}
            replay = self.get_thread_dispatch(token, request_digest)
            if replay is not None:
                self._conn.rollback()
                return {"ok": True, "replayed": True, **replay}
            try:
                payload = json.loads(row["system_payload_json"] or "null")
            except (TypeError, json.JSONDecodeError):
                payload = None
            if not isinstance(payload, dict):
                self._conn.rollback()
                return {"ok": False, "code": "task_followup_dispatch_cause_invalid"}
            original_id = payload.get("original_task_id")
            source_id = payload.get("task_id")
            if (
                payload.get("kind_tag") not in {"task_completed", "task_failed", "task_escalated"}
                or not isinstance(original_id, str) or not original_id
                or not isinstance(source_id, str) or not source_id
            ):
                self._conn.rollback()
                return {"ok": False, "code": "task_followup_dispatch_cause_invalid"}
            source = self._conn.execute(
                "SELECT status FROM tasks WHERE id = ?", (source_id,),
            ).fetchone()
            expected_status = payload.get("status")
            if (
                source is None
                or expected_status != source["status"]
                or source["status"] not in {
                    "completed", "failed", "cancelled", "superseded", "escalated",
                }
            ):
                self._conn.rollback()
                return {"ok": False, "code": "task_followup_dispatch_cause_invalid"}
            in_lineage = self._conn.execute(
                """WITH RECURSIVE lineage(id, parent_task_id, revisit_of_task_id, depth) AS (
                       SELECT id, parent_task_id, revisit_of_task_id, 0
                         FROM tasks WHERE id = ?
                       UNION
                       SELECT t.id, t.parent_task_id, t.revisit_of_task_id, l.depth + 1
                         FROM lineage l JOIN tasks t
                           ON t.id = l.parent_task_id OR t.id = l.revisit_of_task_id
                        WHERE l.depth < 399
                   ) SELECT 1 FROM lineage WHERE id = ?""",
                (source_id, original_id),
            ).fetchone()
            if in_lineage is None:
                self._conn.rollback()
                return {"ok": False, "code": "task_followup_dispatch_cause_invalid"}

            # The causal root must either be the original root dispatched from
            # this thread, or a root previously created by this exact contract.
            causal = self._conn.execute(
                "SELECT dispatched_from_thread_id FROM tasks WHERE id = ? AND parent_task_id IS NULL",
                (original_id,),
            ).fetchone()
            prior_replacement = self._conn.execute(
                """SELECT 1 FROM audit_log
                    WHERE task_id = ?
                      AND action = 'thread_task_followup_replacement_dispatched'""",
                (original_id,),
            ).fetchone()
            original_dispatch = self._conn.execute(
                """SELECT 1 FROM audit_log
                    WHERE task_id = ? AND action = 'thread_dispatch'
                      AND json_extract(payload, '$.task_id') = ?
                      AND json_extract(payload, '$.dispatcher') = ?""",
                (thread_id, original_id, dispatcher),
            ).fetchone()
            if causal is None or (
                causal["dispatched_from_thread_id"] != thread_id
                and prior_replacement is None
            ) or (prior_replacement is None and original_dispatch is None):
                self._conn.rollback()
                return {"ok": False, "code": "task_followup_dispatch_cause_invalid"}

            spent = self._conn.execute(
                """SELECT 1 FROM audit_log a
                    LEFT JOIN thread_invocation_dispatches d
                      ON d.task_id = json_extract(a.payload, '$.replacement_root_task_id')
                    WHERE a.action = 'thread_task_followup_replacement_dispatched'
                      AND (a.task_id = ? OR json_extract(a.payload, '$.original_root_task_id') = ?)
                      AND (d.invocation_token IS NULL OR d.invocation_token != ?)""",
                (original_id, original_id, token),
            ).fetchone() is not None
            if spent:
                self._conn.rollback()
                return {"ok": False, "code": "task_followup_dispatch_already_used"}

            if attributes is not None:
                validate_initial_attributes(self, attributes)
                task = task.model_copy(update={"id": self.next_task_id()})
            params = (
                task.id, task.status.value, task.assigned_agent, task.team,
                task.brief, task.revision_count, task.created_at.isoformat(),
                task.updated_at.isoformat(), None, None, None,
                task.dispatched_from_thread_id, None, task.note,
                task.orchestration_step_count, task.session_timeout_seconds,
                task.model_override, task.reasoning_effort_override, task.override_source,
                task.task_type, task.active_fanout, task.current_session_id, None,
            )
            self._conn.execute(
                """INSERT INTO tasks (id, status, assigned_agent, team, brief,
                   revision_count, created_at, updated_at, completed_at, parent_task_id,
                   revisit_of_task_id, dispatched_from_thread_id, block_kind, note,
                   orchestration_step_count, session_timeout_seconds,
                   model_override, reasoning_effort_override, override_source, task_type,
                   active_fanout, current_session_id, zombie_flagged_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                params,
            )
            self._insert_task_owner_uncommitted(task.id)
            self._record_task_overrides_uncommitted(task)
            if attributes is not None:
                write_initial_attributes_uncommitted(
                    self, task.id, attributes, actor_id=dispatcher, actor_kind="agent",
                )
            sys_seq = self._append_thread_message_uncommitted(
                thread_id=thread_id, speaker=dispatcher,
                kind=ThreadMessageKind.SYSTEM,
                system_payload={
                    "kind_tag": "task_dispatched", "task_id": task.id,
                    "dispatcher": dispatcher, "target_agent": dispatcher,
                    "team": team, "brief_preview": task.brief[:160],
                    "replacement_for_task_id": original_id,
                    **(applied_settings or {}),
                },
            )
            self._record_dispatch_on_invocation_uncommitted(
                token, task_id=task.id, request_digest=request_digest,
            )
            audit_payload = {
                "thread_id": thread_id,
                "original_root_task_id": original_id,
                "replacement_root_task_id": task.id,
                "invocation_token_prefix": token[:8],
                "dispatcher": dispatcher,
                "team": team,
                "rule_version": "thr-225-v1",
            }
            self._conn.execute(
                "INSERT INTO audit_log (task_id, agent, action, payload, timestamp) VALUES (?, ?, ?, ?, ?)",
                (task.id, dispatcher,
                 "thread_task_followup_replacement_dispatched",
                 json.dumps(audit_payload), now),
            )
            self._conn.execute(
                "INSERT INTO audit_log (task_id, agent, action, payload, timestamp) VALUES (?, ?, ?, ?, ?)",
                (thread_id, dispatcher, "thread_dispatch", json.dumps({
                    "task_id": task.id, "dispatcher": dispatcher,
                    "target_agent": dispatcher, "team": team,
                    "replacement_for_task_id": original_id,
                    **(applied_settings or {}),
                }), now),
            )
            self._conn.commit()
            return {"ok": True, "replayed": False, "task_id": task.id,
                    "system_message_seq": sys_seq,
                    "original_root_task_id": original_id}
        except Exception:
            self._conn.rollback()
            raise

    @after_thread_invocations_commit("agent_name")
    @_synchronized
    def terminate_agent_cleanups(
        self, agent_name: str,
        *,
        audit_scope_id: str | None = None,
        audit_agent: str | None = None,
    ) -> None:
        """Atomically cancel/skip/decline all future work for ``agent_name``.

        Runs every cleanup DML statement and each audit write inside ONE
        explicit SQLite transaction (``BEGIN IMMEDIATE`` / ``COMMIT``). On any
        exception the COMPLETE transaction is rolled back BEFORE the exception
        propagates, so control returns to the caller with no open transaction
        and no partial cancellation or audit residue. The caller is responsible
        for archiving the AgentDef/workspace and removing team membership first
        (or rolling them back if this method raises).

        THR-200: when ``audit_scope_id`` is given, the provider-session reset
        (every thread participant row owned by the agent -> id NULL, watermark
        0) and its ``thread_session_invalidated`` audit run inside the SAME
        transaction — a terminated agent must never resume a provider session,
        and a reset/audit failure rolls back the complete cleanup so the agent
        stays fully active with prior session state intact.
        """
        now_iso = _now().isoformat()
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            # Cancel armed schedules.
            schedule_rows = self._conn.execute(
                "SELECT id FROM schedules WHERE agent_name = ? AND status = ?",
                (agent_name, ScheduleStatus.ARMED.value),
            ).fetchall()
            if schedule_rows:
                self._conn.execute(
                    "UPDATE schedules SET status = ?, active = 0, updated_at = ? "
                    "WHERE agent_name = ? AND status = ?",
                    (ScheduleStatus.CANCELLED.value, now_iso, agent_name, ScheduleStatus.ARMED.value),
                )
                for row in schedule_rows:
                    self.insert_audit_log_uncommitted(
                        task_id=row["id"],
                        agent=agent_name,
                        action="schedule_cancelled",
                        payload={"reason": "agent_terminated"},
                    )

            # Skip pending work-hours wakes.
            wake_rows = self._conn.execute(
                "SELECT id FROM work_hours WHERE agent_name = ? AND status = ?",
                (agent_name, WorkHourStatus.PENDING.value),
            ).fetchall()
            if wake_rows:
                self._conn.execute(
                    "UPDATE work_hours SET status = ?, ended_at = ?, error = ? "
                    "WHERE agent_name = ? AND status = ?",
                    (WorkHourStatus.SKIPPED.value, now_iso, "agent_terminated", agent_name, WorkHourStatus.PENDING.value),
                )
                for row in wake_rows:
                    self.insert_audit_log_uncommitted(
                        task_id=row["id"],
                        agent=agent_name,
                        action="work_hour_skipped",
                        payload={"reason": "agent_terminated"},
                    )

            # Skip pending dreams.
            dream_rows = self._conn.execute(
                "SELECT id FROM dreams WHERE agent_name = ? AND status = ?",
                (agent_name, DreamStatus.PENDING.value),
            ).fetchall()
            if dream_rows:
                self._conn.execute(
                    "UPDATE dreams SET status = ?, ended_at = ?, error = ? "
                    "WHERE agent_name = ? AND status = ?",
                    (DreamStatus.SKIPPED.value, now_iso, "agent_terminated", agent_name, DreamStatus.PENDING.value),
                )
                for row in dream_rows:
                    self.insert_audit_log_uncommitted(
                        task_id=row["id"],
                        agent=agent_name,
                        action="dream_skipped",
                        payload={"reason": "agent_terminated"},
                    )

            # Decline not-yet-started thread invocations.
            self._conn.execute(
                "UPDATE thread_invocations "
                "SET status = ?, decline_reason = ?, consumed_at = ? "
                "WHERE agent_name = ? AND status = ? AND started_at IS NULL",
                (
                    ThreadInvocationStatus.DECLINED.value,
                    "agent_terminated",
                    now_iso,
                    agent_name,
                    ThreadInvocationStatus.PENDING.value,
                ),
            )

            # Retirement preserves participant IDs, so the stored audience
            # alone cannot detect this loss of access.
            with closing(self._conn.execute(
                """SELECT l.root_task_id, l.thread_id FROM thread_participants p
                   JOIN task_thread_links l ON l.thread_id=p.thread_id
                   WHERE p.agent_name=? AND l.state='pending'""", (agent_name,),
            )) as cursor:
                pending_links = cursor.fetchall()
            for link in pending_links:
                root_id = link["root_task_id"]
                if not self._settle_task_thread_link_uncommitted(root_id, reason="audience_changed"):
                    raise RuntimeError("task_discussion_claim_lost")
                self.insert_audit_log_uncommitted(
                    root_id, "daemon", "task_discussion_withheld",
                    {"thread_id": link["thread_id"], "reason": "audience_changed"},
                )

            # THR-200: a terminated agent must never resume a thread provider
            # session. Clear every participant row it owns and record the
            # invalidation audit inside this same transaction — a failure here
            # rolls back the whole cleanup, leaving the agent fully active
            # with prior session state intact.
            session_rows = self._reset_thread_sessions_for_agent_uncommitted(
                agent_name,
            )
            if session_rows and audit_scope_id is not None:
                self.insert_audit_log_uncommitted(
                    task_id=audit_scope_id,
                    agent=audit_agent,
                    action="thread_session_invalidated",
                    payload={
                        "reason": "termination",
                        "rows": session_rows,
                        "name": agent_name,
                    },
                )

            self._conn.commit()
        except Exception:
            self._conn.rollback()
            raise
