"""Org-owned root controls and bounded invocation evidence (THR-292).

This module is deliberately absent from generic Database initialization.
Installation belongs to OrgState, before recovery or admission. Old binaries
cannot enforce these controls; rollback requires a compatible reader.
"""
from __future__ import annotations

import json
import math
import re
import sqlite3
import threading
import time
from copy import deepcopy
from contextlib import closing, contextmanager, nullcontext
from datetime import datetime, timezone
from typing import TYPE_CHECKING, Any, Iterator

if TYPE_CHECKING:
    from runtime.models import TaskRecord


PAUSE_SCHEMA_SQL = """CREATE TABLE task_pause_controls (
    root_task_id TEXT NOT NULL PRIMARY KEY REFERENCES tasks(id),
    schema_version INTEGER NOT NULL CHECK (schema_version = 1),
    held INTEGER NOT NULL CHECK (held IN (0, 1)),
    generation INTEGER NOT NULL CHECK (typeof(generation) = 'integer' AND generation >= 0 AND generation <= 9223372036854775807),
    paused_at TEXT,
    resumed_at TEXT,
    updated_at TEXT NOT NULL,
    actor TEXT NOT NULL,
    release_pending_generation INTEGER CHECK (release_pending_generation >= 0),
    admission_journal_json TEXT NOT NULL
)"""
TERMINAL = frozenset({"completed", "failed", "cancelled", "superseded"})
MAX_ENTRIES = 256
MAX_JOURNAL_BYTES = 1024 * 1024
MAX_GENERATION = 2**63 - 1
PHASES = frozenset({"prepared", "possible_launch", "action_started", "running",
                    "result_processing", "retry_deferred", "recovery_deferred",
                    "pending_job", "unknown"})
OWNERS = frozenset({"ordinary", "v2", "draft", "coding", "sequential", "recovery", "job"})
ENTRY_KEYS = frozenset({"id", "org", "root_task_id", "task_id", "agent", "session_id",
                        "owner", "owner_identity", "fingerprint", "generation", "phase",
                        "retry", "context", "started_at", "captured_generation"})
FINGERPRINT_KEYS = frozenset({"status", "block_kind", "count", "session_id", "agent",
                              "fanout", "jobs", "parent", "brief_digest"})
OWNER_IDENTITY_KEYS = frozenset({"authority_v2_generation", "trigger", "triggering_job_id", "job_id"})
RETRY_KEYS = frozenset({"ordinal", "budget", "enqueued_at", "not_before", "boundary", "schedule"})


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def normal_session_entry(conn: sqlite3.Connection, entry: dict) -> bool:
    """Read actual admitted session purpose, independently of its claim owner.

    A v2 continuation can execute an ordinary manager turn. Workflow authors
    and completion recovery never acquire this entitlement. The journal and
    exact server session-start audit must agree; stored owner labels alone
    are insufficient. Call under the existing database ownership.
    """
    if entry["owner"] not in {"ordinary", "v2"}:
        return False
    rows = conn.execute("SELECT agent,payload FROM audit_log WHERE task_id=? AND action='session_start'",
                        (entry["task_id"],)).fetchall()
    matches = []
    for row in rows:
        try:
            payload = json.loads(row["payload"])
        except (ValueError, TypeError):
            return False
        if not isinstance(payload, dict):
            return False
        if payload.get("session_id") == entry["session_id"]:
            matches.append((row["agent"], payload.get("invocation_purpose")))
    return (len(matches) == 1 and matches[0][0] == entry["agent"]
            and matches[0][1] in {"manager_decision", "worker_execution"})


class PauseControlError(Exception):
    def __init__(self, code: str, *, root_task_id: str | None = None,
                 generation: int | None = None) -> None:
        super().__init__(code)
        self.detail = {"code": code}
        if root_task_id is not None:
            self.detail["root_task_id"] = root_task_id
        if generation is not None:
            self.detail["generation"] = generation


def _recovery_shape(proof: dict) -> bool:
    legacy = {"origin_session_id", "provider_session_id", "duration_seconds",
              "recovery_session_id", "deadline_at"}
    if set(proof) == legacy:
        return True
    if (set(proof) != legacy | {"selection_version", "origin_executor", "requested_model_provider"}
            or type(proof["selection_version"]) is not int or proof["selection_version"] != 2
            or proof["origin_executor"] != "codex"):
        return False
    if proof["requested_model_provider"] is not None:
        from runtime.adapters.model_provider import validate_provider_id
        validate_provider_id("config", proof["requested_model_provider"])
    return True


def decode_journal(raw: str) -> dict[str, Any]:
    try:
        if len(raw.encode()) > MAX_JOURNAL_BYTES:
            raise ValueError("journal overflow")
        def unique_object(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate journal key")
                result[key] = value
            return result
        journal = json.loads(raw, object_pairs_hook=unique_object)
        if (not isinstance(journal, dict) or set(journal) != {"version", "entries"}
                or type(journal["version"]) is not int or journal["version"] != 1
                or not isinstance(journal["entries"], list)
                or len(journal["entries"]) > MAX_ENTRIES):
            raise ValueError("journal shape")
        identities = set()
        for e in journal["entries"]:
            if not isinstance(e, dict) or set(e) != ENTRY_KEYS:
                raise ValueError("entry shape")
            for key in ("id", "org", "root_task_id", "task_id", "agent", "session_id"):
                if key == "session_id" and e.get("owner") == "job" and e[key] is None:
                    continue  # Founder launch may have no submitting session.
                if not isinstance(e[key], str) or not e[key] or len(e[key]) > 256:
                    raise ValueError("entry identity")
            if e["id"] in identities:
                raise ValueError("duplicate identity")
            identities.add(e["id"])
            if (e["phase"] not in PHASES or e["owner"] not in OWNERS
                    or type(e["generation"]) is not int or e["generation"] < 0
                    or not isinstance(e["fingerprint"], dict)
                    or not isinstance(e["owner_identity"], dict)
                    or not isinstance(e["context"], dict)
                    or not isinstance(e["retry"], dict)):
                raise ValueError("entry fields")
            capture = e["captured_generation"]
            if capture is not None and (type(capture) is not int or capture < 1):
                raise ValueError("capture generation")
            if e["started_at"] is not None:
                if datetime.fromisoformat(e["started_at"]).tzinfo is None:
                    raise ValueError("naive running time")
            f = e["fingerprint"]
            if (set(f) != FINGERPRINT_KEYS or f["status"] not in TERMINAL | {"pending", "in_progress", "escalated"}
                    or f["block_kind"] not in (None, "delegated", "blocked_on_job")
                    or type(f["count"]) is not int or f["count"] < 0
                    or not isinstance(f["brief_digest"], str) or re.fullmatch(r"[0-9a-f]{64}", f["brief_digest"]) is None
                    or any(f[k] is not None and (not isinstance(f[k], str) or len(f[k]) > MAX_JOURNAL_BYTES)
                           for k in ("session_id", "agent", "fanout", "jobs", "parent"))):
                raise ValueError("fingerprint shape")
            if not set(e["owner_identity"]) <= OWNER_IDENTITY_KEYS:
                raise ValueError("owner identity shape")
            if any(v is not None and not isinstance(v, str) for v in e["owner_identity"].values()):
                raise ValueError("owner identity value")
            retry = e["retry"]
            if retry:
                if (set(retry) != RETRY_KEYS or retry["boundary"] not in {"host", "provider"}
                        or type(retry["ordinal"]) is not int or type(retry["budget"]) is not int
                        or not 0 <= retry["ordinal"] <= retry["budget"]):
                    raise ValueError("retry shape")
                if (not isinstance(retry["schedule"], list) or len(retry["schedule"]) > 256
                        or any(type(v) not in (int, float) or not math.isfinite(v) or v < 0 for v in retry["schedule"])
                        or retry["budget"] != len(retry["schedule"])
                        or datetime.fromisoformat(retry["enqueued_at"]).tzinfo is None
                        or datetime.fromisoformat(retry["not_before"]).tzinfo is None
                        or e["owner"] in {"draft", "recovery", "job"}):
                    raise ValueError("retry owner/time")
            context = e["context"]
            if not set(context) <= {"audit_ids", "cleanup", "recovery_return", "execution_unknown", "producer_settled", "job_submission"}:
                raise ValueError("context shape")
            if "job_submission" in context:
                proof = context["job_submission"]
                if (e["owner"] != "job" or not isinstance(proof, dict)
                        or set(proof) != {"audit_id", "digest"}
                        or type(proof["audit_id"]) is not int or proof["audit_id"] <= 0
                        or not isinstance(proof["digest"], str)
                        or re.fullmatch(r"[0-9a-f]{64}", proof["digest"]) is None):
                    raise ValueError("job submission proof")
            if "producer_settled" in context and (context["producer_settled"] is not True or context.get("execution_unknown") is not True):
                raise ValueError("settled producer uncertainty")
            if "execution_unknown" in context and context["execution_unknown"] is not True:
                raise ValueError("execution uncertainty")
            if "audit_ids" in context and (not isinstance(context["audit_ids"], list)
                    or any(type(i) is not int or i <= 0 for i in context["audit_ids"])):
                raise ValueError("context audit identity")
            if "recovery_return" in context:
                proof = context["recovery_return"]
                if (not isinstance(proof, dict)
                        or not _recovery_shape(proof) or proof["recovery_session_id"] != e["session_id"]
                        or proof["origin_session_id"] == proof["recovery_session_id"]
                        or e["owner"] != "recovery"
                        or (proof["deadline_at"] is None and e["phase"] in {"possible_launch", "running"})
                        or any(not isinstance(proof[k], str) or not proof[k] or len(proof[k]) > 1024
                               for k in ("origin_session_id", "provider_session_id", "recovery_session_id"))
                        or (proof["deadline_at"] is not None and
                            (not isinstance(proof["deadline_at"], str)
                             or datetime.fromisoformat(proof["deadline_at"]).tzinfo is None))
                        or type(proof["duration_seconds"]) not in (int, float)
                        or not math.isfinite(proof["duration_seconds"]) or proof["duration_seconds"] < 0):
                    raise ValueError("recovery return proof")
            if "cleanup" in context:
                cleanup = context["cleanup"]
                if (not isinstance(cleanup, dict) or set(cleanup) != {"suffix_lines"}
                        or not isinstance(cleanup["suffix_lines"], list)
                        or any(not isinstance(line, str) for line in cleanup["suffix_lines"])
                        or sum(len(line.encode()) for line in cleanup["suffix_lines"]) > 65536):
                    raise ValueError("cleanup facts")
        return journal
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError) as exc:
        raise PauseControlError("pause_control_unavailable") from exc


def validate_pause_schema(conn: sqlite3.Connection, *, org_slug: str | None = None,
                          allow_absent: bool = False) -> bool:
    """Compare the entire owned layout to independently constructed literals."""
    objects = conn.execute(
        "SELECT type,name,tbl_name,sql FROM sqlite_master "
        "WHERE tbl_name='task_pause_controls' OR name='task_pause_controls' ORDER BY name"
    ).fetchall()
    if not objects and allow_absent:
        return False
    with sqlite3.connect(":memory:") as reference:
        reference.execute("CREATE TABLE tasks(id TEXT PRIMARY KEY)")
        reference.execute(PAUSE_SCHEMA_SQL)
        expected = reference.execute(
            "SELECT type,name,tbl_name,sql FROM sqlite_master "
            "WHERE tbl_name='task_pause_controls' ORDER BY name"
        ).fetchall()
        if [tuple(r) for r in objects] != expected:
            raise PauseControlError("pause_control_unavailable")
        for pragma in ("table_xinfo", "foreign_key_list", "index_list"):
            actual = [tuple(r) for r in conn.execute(f"PRAGMA {pragma}(task_pause_controls)")]
            wanted = reference.execute(f"PRAGMA {pragma}(task_pause_controls)").fetchall()
            if actual != wanted:
                raise PauseControlError("pause_control_unavailable")
    with closing(conn.execute("SELECT * FROM task_pause_controls")) as cursor:
        columns = [item[0] for item in cursor.description]
        for row in cursor:
            d = dict(zip(columns, row))
            root = conn.execute("SELECT parent_task_id FROM tasks WHERE id=?", (d["root_task_id"],)).fetchone()
            if (root is None or root[0] is not None or d["schema_version"] != 1
                    or d["held"] not in (0, 1) or type(d["generation"]) is not int
                    or not 0 <= d["generation"] <= MAX_GENERATION or not isinstance(d["actor"], str) or not d["actor"]
                    or d["held"] != d["generation"] % 2
                    or (d["generation"] == 0 and (d["paused_at"] is not None or d["resumed_at"] is not None))
                    or (d["generation"] > 0 and d["paused_at"] is None)
                    or (d["generation"] > 1 and d["resumed_at"] is None)):

                raise PauseControlError("pause_control_unavailable")
            journal = decode_journal(d["admission_journal_json"])
            for key in ("paused_at", "resumed_at", "updated_at"):
                if d[key] is not None:
                    try:
                        if datetime.fromisoformat(d[key]).tzinfo is None:
                            raise ValueError("naive timestamp")
                    except (ValueError, TypeError) as exc:
                        raise PauseControlError("pause_control_unavailable") from exc
            release = d["release_pending_generation"]
            if release is not None and (type(release) is not int or release != d["generation"] or d["held"]):
                raise PauseControlError("pause_control_unavailable")
            for entry in journal["entries"]:
                if (entry["root_task_id"] != d["root_task_id"]
                        or (org_slug is not None and entry["org"] != org_slug)
                        or entry["generation"] > d["generation"]):
                    raise PauseControlError("pause_control_unavailable")
                task_id = entry["task_id"]
                seen: set[str] = set()
                for _ in range(1024):
                    if task_id in seen:
                        raise PauseControlError("pause_control_unavailable")
                    seen.add(task_id)
                    task = conn.execute("SELECT parent_task_id FROM tasks WHERE id=?", (task_id,)).fetchone()
                    if task is None:
                        raise PauseControlError("pause_control_unavailable")
                    if task[0] is None:
                        if task_id != d["root_task_id"]:
                            raise PauseControlError("pause_control_unavailable")
                        break
                    task_id = task[0]
                else:
                    raise PauseControlError("pause_control_unavailable")
    return True


def install_pause_schema(db: Any, *, org_slug: str) -> None:
    with db._lock:
        if db._conn.in_transaction:
            raise PauseControlError("pause_control_unavailable")
        db._conn.execute("BEGIN IMMEDIATE")
        try:
            if not validate_pause_schema(db._conn, org_slug=org_slug, allow_absent=True):
                db._conn.execute(PAUSE_SCHEMA_SQL)
            validate_pause_schema(db._conn, org_slug=org_slug)
            db._conn.commit()
        except BaseException:
            db._conn.rollback()
            raise


class JournalCapacity(PauseControlError):
    """A well-formed proposal cannot fit alongside retained obligations."""

    def __init__(self):
        super().__init__("pause_control_unavailable")


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


_STAMP = "9999-12-31T23:59:59.999999+00:00"
_CONVERSATION_BYTES = 1024 * 12


def _closure_peak(entry, *, reclaim=False, settled=False):
    # ASCII-escaped JSON. One diagnostic append uses at most two bytes per
    # source byte (including the quotes, backslashes and literal newlines).
    ctx = entry["context"]
    lines = ctx.setdefault("cleanup", {"suffix_lines": []})["suffix_lines"]
    remaining = 65536 - sum(len(line.encode()) for line in lines)
    extra = 2 * remaining + 3 if remaining else 0
    if reclaim:
        # Before splitlines(keepends=True), allow six escaped bytes plus
        # framing for every source byte. A later diagnostic shares that cap.
        extra = 9 * remaining
    if settled:
        extra = 0
    ctx.update(execution_unknown=True, producer_settled=True)
    entry.update(phase="result_processing", captured_generation=MAX_GENERATION,
                 started_at=_STAMP, generation=MAX_GENERATION)
    if len(ctx.get("audit_ids", ())) <= 2:
        ctx["audit_ids"] = [MAX_GENERATION, MAX_GENERATION]
    if entry["retry"]:
        entry["retry"]["ordinal"] = entry["retry"]["budget"]
        if len(entry["retry"]["not_before"]) < len(_STAMP):
            entry["retry"]["not_before"] = _STAMP
    proof = ctx.get("recovery_return")
    if proof is not None and proof["deadline_at"] is None:
        proof["deadline_at"] = _STAMP
    return len(_canonical(entry)) + extra


def _journal_peak(entries, promises):
    """Count materialized entries once, replacing each by its own worst case."""
    count = len(entries)
    size = len('{"entries":[],"version":1}') + max(0, count - 1)
    for entry in entries:
        width = len(_canonical(entry))
        ctx = entry["context"]
        key = (entry["id"], entry["session_id"])
        split, reclaim, _ = promises.get(key, (False, False, False))
        if (entry["owner"] != "job" and not ctx.get("producer_settled")
                and (entry["phase"] != "unknown" or key in promises)):
            single = _closure_peak(deepcopy(entry), reclaim=reclaim and "cleanup" not in ctx)
            width = max(width, single)
            if split and entry["owner"] in {"ordinary", "v2"}:
                count += 1
                # A returned original can leave an independent unknown.
                # Its replacement carries the post-step fingerprint and
                # copied suffix, but not the original retry schedule.
                old = deepcopy(entry)
                old["id"] = "0" * 32
                new = deepcopy(entry)
                new.update(owner="recovery", session_id="sess-" + "0" * 32, retry={})
                fp = new["fingerprint"]
                fp.update(status="in_progress", count=fp["count"] + 1,
                          agent=entry["agent"], session_id=entry["session_id"], block_kind=None)
                for name in ("jobs", "fanout"):
                    if len(_canonical(fp[name])) < 4:
                        fp[name] = None
                new["context"]["recovery_return"] = dict(
                    origin_session_id=entry["session_id"], provider_session_id="",
                    recovery_session_id=new["session_id"], deadline_at=_STAMP,
                    duration_seconds=0, selection_version=2, origin_executor="codex",
                    requested_model_provider="a" * 64)
                # The retained producer has settled. Only the replacement
                # can append a diagnostic, but BOTH copy the captured lines.
                # Reserve the split even before the business claim.
                capturing = reclaim and "cleanup" not in ctx
                split_size = (_closure_peak(old, settled=True) + 1
                              + _closure_peak(new, settled=capturing)
                              + _CONVERSATION_BYTES + 31)
                if capturing:
                    # Up to five single-line facts and three header lines.
                    # Six escaped bytes per UTF-8 byte plus JSON framing.
                    # Each unused byte frees twelve across the two copies,
                    # more than the two needed for a later diagnostic.
                    split_size += 2 * (6 * 65536 + 3 * 8)
                width = max(width, split_size)
        size += width
    return count, size


class TaskPauseStore:
    def __init__(self, db: Any, org_slug: str) -> None:
        self.db, self.org_slug = db, org_slug
        self._gates_lock = threading.Lock()
        self._gates: dict[str, threading.RLock] = {}
        # Only live upgrades need extra memory. Single preparations and
        # deferred returns reconstruct their closure costs from the row.
        self._promises: dict[tuple[str, str], tuple[bool, bool, bool]] = {}
        self._live: dict[str, Any] = {}
        self._live_tasks: dict[str, dict[str, Any]] = {}

    def register_live(self, invocation: Any) -> None:
        """Maintain the selected-task lookup beside the original identity map."""
        with self.db._lock:
            self._live[invocation.identity] = invocation
            self._live_tasks.setdefault(invocation.task.id, {})[invocation.identity] = invocation

    def remove_live(self, invocation: Any) -> None:
        with self.db._lock:
            self._live.pop(invocation.identity, None)
            selected = self._live_tasks.get(invocation.task.id)
            if selected is not None:
                selected.pop(invocation.identity, None)
                if not selected:
                    self._live_tasks.pop(invocation.task.id)

    def live_for_task(self, task_id: str) -> tuple[tuple[str, Any], ...]:
        with self.db._lock:
            selected = tuple(self._live_tasks.get(task_id, {}).items())
            if any(inv.task.id != task_id or inv.identity != identity or self._live.get(identity) is not inv
                   for identity, inv in selected):
                raise PauseControlError('pause_control_unavailable')
            return selected

    def root_uncommitted(self, task_id: str) -> dict:
        seen: set[str] = set()
        for _ in range(1024):
            if task_id in seen:
                break
            seen.add(task_id)
            row = self.db._conn.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone()
            if row is None:
                raise PauseControlError("unknown_task" if len(seen) == 1 else "pause_control_unavailable")
            task = dict(row)
            if task["parent_task_id"] is None:
                return task
            task_id = task["parent_task_id"]
        raise PauseControlError("pause_control_unavailable")

    def _projection_root_uncommitted(self, task_id: str, tasks: dict[str, dict]) -> dict:
        """Resolve read-only ancestry without fetching task payload columns."""
        seen: set[str] = set()
        for _ in range(1024):
            if task_id in seen:
                break
            seen.add(task_id)
            if task_id not in tasks:
                row = self.db._conn.execute(
                    "SELECT id, parent_task_id, status, block_kind FROM tasks WHERE id=?", (task_id,),
                ).fetchone()
                if row is None:
                    raise PauseControlError("unknown_task" if len(seen) == 1 else "pause_control_unavailable")
                tasks[task_id] = dict(row)
            task = tasks[task_id]
            if task["parent_task_id"] is None:
                return task
            task_id = task["parent_task_id"]
        raise PauseControlError("pause_control_unavailable")

    def gate(self, root_id: str) -> threading.RLock:
        with self._gates_lock:
            return self._gates.setdefault(root_id, threading.RLock())

    def row_uncommitted(self, root_id: str) -> dict | None:
        from runtime.infrastructure.task_pause_journal import read_journal, sharing_journal
        shared = sharing_journal(self.db._conn)
        columns = ('root_task_id,schema_version,held,generation,paused_at,resumed_at,updated_at,actor,'
            'release_pending_generation') if shared else '*'
        row = self.db._conn.execute('SELECT ' + columns + ' FROM task_pause_controls WHERE root_task_id=?', (root_id,)).fetchone()
        if row is None:
            return None
        result = dict(row)
        if shared:
            acquired = read_journal(self.db._conn, root_id)
            if acquired is None:
                raise PauseControlError('pause_control_unavailable')
            result['admission_journal_json'], data = acquired
            # Native callers edit a private working copy before save; never
            # expose the shared decoded tree to a prospective writer.
            result['journal'] = deepcopy(data)
        else:
            result["journal"] = decode_journal(result["admission_journal_json"])
        if (result["schema_version"] != 1 or type(result["generation"]) is not int
                or not 0 <= result["generation"] <= MAX_GENERATION
                or result["held"] not in (0, 1) or result["held"] != result["generation"] % 2
                or any(e["org"] != self.org_slug or e["root_task_id"] != root_id
                       or e["generation"] > result["generation"] for e in result["journal"]["entries"])):
            raise PauseControlError("pause_control_unavailable")
        return result

    def held_uncommitted(self, task_id: str) -> tuple[dict, dict | None]:
        root = self.root_uncommitted(task_id)
        row = self.row_uncommitted(root["id"])
        if row and row["held"] and root["status"] not in TERMINAL:
            raise PauseControlError("root_paused", root_task_id=root["id"], generation=row["generation"])
        return root, row

    def _writer_image(self, root_id, task_id):
        # Read raw values rather than a journal cache or selected task fields.
        # Row identity includes audit ids, attempt, SIDs and the exact proof.
        db = self.db
        return (
            db.execute("SELECT * FROM task_pause_controls WHERE root_task_id=?", (root_id,)).fetchone(),
            db.execute("SELECT * FROM tasks WHERE id=?", (task_id,)).fetchone(),
            db.execute("SELECT * FROM task_completion_recoveries WHERE task_id=? ORDER BY id DESC LIMIT 1",
                       (task_id,)).fetchone(),
            db.execute("SELECT id FROM audit_log WHERE task_id=? ORDER BY id DESC LIMIT 1", (task_id,)).fetchone(),
        )

    def _commit_owner(self, task_id, root_id, before, invocation):
        """Resolve a lost COMMIT return before publishing any in-memory swap."""
        after = self._writer_image(root_id, task_id)
        try:
            self.db.commit()
        except BaseException as failure:
            try:
                self.db.rollback()
                self.db.execute("BEGIN IMMEDIATE")
                actual = self._writer_image(root_id, task_id)
                self.db.rollback()
                if actual != before and actual != after:
                    raise PauseControlError("pause_control_unavailable")
            except BaseException:
                invocation.commit_unknown = True
                if invocation.move_reservation is not None:
                    invocation.move_reservation.failed_cleanup()
                raise
            if actual == before:
                # Only initial preparation reserves before COMMIT. The original
                # move and DB gates still exclude a successor. Never release
                # the earlier owner of an aborted conversion or retry.
                if (before != after and invocation.reserve_entered
                        and not invocation.prepare_complete and not invocation.admitted
                        and not invocation.preparation_effects_entered
                        and invocation.identity not in self._live
                        and invocation.move_reservation is not None):
                    invocation.orch._team_moves.release_task(invocation)
                raise
            # Publish a positively identified after-image exactly once. Never
            # swallow interruption or give a later attempt a fresh deadline.
            if not isinstance(failure, Exception):
                return failure
        return None

    @contextmanager
    def writer(self, task_id: str, *, commit_guard: Any = None, committed: Any = None, admission: bool = False,
               invocation: Any = None) -> Iterator[tuple[dict, dict | None]]:
        with self.db._lock:
            root_id = self.root_uncommitted(task_id)["id"]
        move = getattr(self.db, "_team_move_coordinator", None)
        # Terminal/journal settlement deliberately does not acquire this gate.
        # Existing producer/root ownership precedes move gate, DB and terminal.
        with self.gate(root_id), move.gate if admission and move is not None else nullcontext(), self.db._lock:
            if self.db._conn.in_transaction:
                raise PauseControlError("pause_control_unavailable")
            self.db._conn.execute("BEGIN IMMEDIATE")
            with commit_guard if commit_guard is not None else nullcontext():
                try:
                    root = self.root_uncommitted(task_id)
                    if root["id"] != root_id:
                        raise PauseControlError("pause_control_unavailable")
                    reconcile = invocation is not None and invocation.owner in {"ordinary", "v2", "recovery"}
                    if reconcile:
                        before = self._writer_image(root_id, task_id)
                    yield root, self.row_uncommitted(root_id)
                    interrupted = None
                    if reconcile:
                        interrupted = self._commit_owner(task_id, root_id, before, invocation)
                    else:
                        self.db._conn.commit()
                    if committed is not None:
                        committed()
                    if interrupted is not None:
                        raise interrupted
                except BaseException:
                    self.db._conn.rollback()
                    raise

    def ensure_uncommitted(self, root_id: str) -> dict:
        row = self.row_uncommitted(root_id)
        if row is None:
            self.write_control_uncommitted(
                "INSERT INTO task_pause_controls VALUES (?,1,0,0,NULL,NULL,?,'runtime',NULL,?)",
                (root_id, now(), '{"version":1,"entries":[]}'),
            )
            row = self.row_uncommitted(root_id)
        return row

    def write_control_uncommitted(self, sql: str, args: tuple) -> sqlite3.Cursor:
        """Lowest native writer for every control-row creation/update."""
        from runtime.infrastructure.task_pause_journal import invalidate_journal
        invalidate_journal(self.db._conn)
        return self.db._conn.execute(sql, args)

    def price_uncommitted(self, row, *, upgrade=None, shrinking=False):
        journal = row["journal"]
        raw = _canonical(journal)
        promises = self._promises if upgrade is None else {**self._promises, **upgrade}
        count, size = _journal_peak(journal["entries"], promises)
        if count > MAX_ENTRIES or size > MAX_JOURNAL_BYTES:
            if not shrinking:
                raise JournalCapacity()
            prior = decode_journal(row["admission_journal_json"])
            old_count, old_size = _journal_peak(prior["entries"], self._promises)
            if count > old_count or size > old_size:
                raise JournalCapacity()
        decode_journal(raw)
        return raw

    def save_journal_uncommitted(self, row: dict) -> None:
        """Persist canonical bytes only when different, under the caller's writer."""
        raw = self.price_uncommitted(row, shrinking=True)
        self.write_control_uncommitted("UPDATE task_pause_controls SET admission_journal_json=? WHERE root_task_id=? AND admission_journal_json<>?",
                              (raw, row["root_task_id"], raw))

    def control(self, task_id: str, *, held: bool, expected_generation: int,
                actor: str, sessions: Any) -> bool:
        if type(expected_generation) is not int or not 0 <= expected_generation <= MAX_GENERATION or not actor:
            raise PauseControlError("pause_control_unavailable")
        running: set[tuple[str, str, str]] = set()
        # iter_active() is advisory: admission/binding/running can move before
        # root arbitration. Read current bindings only after acquiring the
        # root/DB writer, and freeze publication/clear through its COMMIT.
        # This leaf tracker mutex never acquires a binding lease in reverse.
        capture_guard = sessions._pause_capture_guard(running) if held else None
        with self.writer(task_id, commit_guard=capture_guard) as (root, row):
            if root["id"] != task_id:
                raise PauseControlError("root_task_required", root_task_id=root["id"])
            if root["status"] in TERMINAL:
                raise PauseControlError("task_terminal", root_task_id=task_id)
            generation = row["generation"] if row else 0
            current = bool(row and row["held"])
            if generation != expected_generation:
                if (generation == expected_generation + 1 and row
                        and row["actor"] == actor and current == held):
                    return False
                raise PauseControlError("control_generation_conflict", root_task_id=task_id, generation=generation)
            if held and not current and root["status"] != "in_progress":
                raise PauseControlError("task_not_in_progress", root_task_id=task_id)
            if current == held:
                return False
            if generation == MAX_GENERATION:
                raise PauseControlError("pause_control_unavailable")
            row = row or self.ensure_uncommitted(task_id)
            generation += 1
            stamp = now()
            if held:
                for entry in row["journal"]["entries"]:
                    entry["captured_generation"] = None
                    if (entry["phase"] == "running" and normal_session_entry(self.db._conn, entry)
                            and (entry["task_id"], entry["agent"], entry["session_id"]) in running):
                        task = self.db._conn.execute("SELECT assigned_agent,current_session_id,status,cancelled_at FROM tasks WHERE id=?",
                                                     (entry["task_id"],)).fetchone()
                        if (task is not None and tuple(task[:2]) == (entry["agent"], entry["session_id"])
                                and task[2] == "in_progress" and task[3] is None):
                            entry["captured_generation"] = generation
                self.save_journal_uncommitted(row)
            self.write_control_uncommitted(
                "UPDATE task_pause_controls SET held=?,generation=?,actor=?,updated_at=?,"
                "paused_at=CASE WHEN ? THEN ? ELSE paused_at END,"
                "resumed_at=CASE WHEN ? THEN resumed_at ELSE ? END,release_pending_generation=? WHERE root_task_id=?",
                (int(held), generation, actor, stamp, int(held), stamp, int(held), stamp,
                 None if held else generation, task_id),
            )
            self.db.insert_audit_log_uncommitted(task_id, actor, "task_paused" if held else "task_resumed",
                                                {"generation": generation, "held": held})
            return True

    def projection(self, task_id: str, *, deadline: float | None = None) -> dict:
        """A coherent read; never reconcile, probe a PID or write."""
        with self.db.coherent_read_view() as conn:
            root = self._projection_root_uncommitted(task_id, {})
            stamp = now()
            deadline = deadline if deadline is not None else time.monotonic() + 0.25
            blockers: list[dict] = []
            complete = True

            def block(kind: str, identity: str, owner: str, reason: str, job_id: str | None = None) -> None:
                nonlocal complete
                if kind == "unknown":
                    complete = False
                if len(blockers) >= 100:
                    complete = False
                    blockers[-1] = {"kind": "unknown", "task_id": root["id"], "job_id": None,
                                    "owner_kind": "scan", "reason": "scan_incomplete", "observed_at": stamp}
                    return
                blockers.append({"kind": kind, "task_id": identity,
                                 "job_id": job_id, "owner_kind": owner,
                                 "reason": reason, "observed_at": stamp})

            try:
                row = self.row_uncommitted(root["id"])
            except PauseControlError:
                row = None
                block("unknown", root["id"], "control", "pause_control_unavailable")
            tasks = {root["id"]: root}
            frontier = [root["id"]]
            while frontier:
                if time.monotonic() >= deadline:
                    block("unknown", root["id"], "tree", "scan_incomplete")
                    break
                parent = frontier.pop()
                children = conn.execute(
                    "SELECT id, parent_task_id, status, block_kind FROM tasks WHERE parent_task_id=? LIMIT 10001",
                    (parent,),
                ).fetchall()
                for child in children:
                    task = dict(child)
                    if task["id"] in tasks or len(tasks) >= 10000:
                        block("unknown", root["id"], "tree", "scan_incomplete")
                        frontier.clear()
                        break
                    tasks[task["id"]] = task
                    frontier.append(task["id"])
            covered: set[str] = set()
            if row:
                for entry in row["journal"]["entries"]:
                    if entry["context"].get("execution_unknown"):
                        block("unknown", entry["task_id"], entry["owner"], "execution_tree_evidence_unavailable")
                    if entry["phase"] in {"prepared", "pending_job", "retry_deferred", "recovery_deferred"}:
                        if entry["owner"] != "job":
                            covered.add(entry["task_id"])
                            sid = (entry["context"]["recovery_return"]["origin_session_id"]
                                   if entry["phase"] == "recovery_deferred" else entry["session_id"])
                            if conn.execute("SELECT 1 FROM task_results WHERE task_id=? AND agent=? AND session_id=?",
                                            (entry["task_id"], entry["agent"], sid)).fetchone():
                                block("result_processing", entry["task_id"], entry["owner"], "deferred_callback_pending")
                        continue
                    if entry["task_id"] not in tasks:
                        block("unknown", root["id"], "journal", "owner_tree_unavailable")
                    covered.add(entry["task_id"])
                    phase = entry["phase"]
                    kind = {"running": "task_session", "possible_launch": "launch",
                            "action_started": "result_processing", "result_processing": "result_processing"}.get(phase, "unknown")
                    if entry["owner"] == "job":
                        kind = "launch" if phase == "possible_launch" else "job" if phase == "running" else "unknown"
                    block(kind, entry["task_id"], entry["owner"], phase,
                          entry["owner_identity"].get("job_id"))
            for tid, task in tasks.items():
                if time.monotonic() >= deadline:
                    block("unknown", root["id"], "scan", "scan_incomplete")
                    break
                if tid not in covered and task["status"] == "in_progress" and task["block_kind"] is None:
                    block("unknown", tid, "legacy", "execution_evidence_unavailable")
                with closing(conn.execute("SELECT id FROM jobs WHERE task_id=? AND status='running' LIMIT 101", (tid,))) as statement_rows:
                    for job in statement_rows:
                        if len(blockers) >= 100:
                            block("unknown", root["id"], "scan", "scan_incomplete")
                            break
                        blockers.append({"kind": "job", "task_id": tid, "job_id": job[0],
                                         "owner_kind": "job", "reason": "running_or_committed_job",
                                         "observed_at": stamp})
                if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='workflow_draft_dispatch_intents'").fetchone():
                    with closing(conn.execute("SELECT state FROM workflow_draft_dispatch_intents WHERE task_id=?", (tid,))) as intents:
                        for intent in intents:
                            if intent[0] == "uncertain":
                                block("unknown", tid, "draft", "workflow_host_evidence_unavailable")
            if len(blockers) > 100:
                blockers = blockers[:99]
                block("unknown", root["id"], "scan", "scan_incomplete")
            stored_held = bool(row and row["held"])
            effective = stored_held and root["status"] not in TERMINAL
            return {"org_slug": self.org_slug, "root_task_id": root["id"],
                    "lifecycle_status": root["status"], "held": stored_held,
                    "effective_hold": effective, "generation": row["generation"] if row else 0,
                    "control_state": "unheld" if not effective else "pausing" if blockers or not complete else "paused",
                    "paused_at": row["paused_at"] if row else None,
                    "resumed_at": row["resumed_at"] if row else None,
                    "blockers": blockers, "evidence_complete": complete, "observed_at": stamp}


class TaskPauseListReader:
    """Request-local reuse, owned by the task list's one coherent read view.

    Fully scanned observations, including unknown evidence, are reused.
    Truncated scans retain their ordinary retry/refusal behavior; no cached
    value survives the request.
    """

    def __init__(self, store: TaskPauseStore, tasks: list[TaskRecord]) -> None:
        self.store = store
        self.tasks = {task.id: {"id": task.id, "parent_task_id": task.parent_task_id,
                               "status": task.status.value, "block_kind": task.block_kind}
                      for task in tasks}
        self.roots: dict[str, dict] = {}

    def projection(self, task_id: str) -> dict:
        root = self.store._projection_root_uncommitted(task_id, self.tasks)
        root_id = root["id"]
        if root_id not in self.roots:
            result = self.store.projection(root_id)
            if not any(blocker["reason"] == "scan_incomplete" for blocker in result["blockers"]):
                self.roots[root_id] = result
            return result
        result = self.roots[root_id]
        stamp = now()
        return {**result, "observed_at": stamp,
                "blockers": [{**blocker, "observed_at": stamp} for blocker in result["blockers"]]}
