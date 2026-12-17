"""Private C2 lifecycle evidence in the EXISTING thread audit scope.

No schema install, invocation credential, token mutation or task-Pause journal.
The full bounded snapshots are strict, append-only evidence, not process proof.
"""
from __future__ import annotations

import json
import hashlib
import time
from collections import OrderedDict
from collections.abc import Callable, Iterable, Mapping, Sequence
from contextlib import closing
from datetime import datetime
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from runtime.infrastructure.host_cleanup_store import CleanupOwner
from runtime.platform.session_backend import CleanupObservation, CleanupTarget


class Closed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


ID = Annotated[str, Field(min_length=1, max_length=256)]


class ThreadAttempt(Closed):
    attempt_id: ID
    phase: Literal["initial", "fallback", "nudge"]
    boundary: Literal["host", "provider"]
    ordinal: Annotated[int, Field(ge=0, le=64)]
    executor: ID | None = None
    model: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    possible_launch: bool = False
    launched: bool = False
    no_launch_deferred: bool = False
    settled: bool = False
    quiescent: bool = False


class ThreadLifecycle(Closed):
    version: Literal[1] = 1
    org_slug: ID
    invocation_id: Annotated[int, Field(gt=0)]
    thread_id: ID
    agent_id: ID
    session_id: ID
    preparation_id: ID
    phase: Literal["initial", "fallback", "nudge"] = "initial"
    boundary: Literal["host", "provider"] = "host"
    # Old missing facts remain readable, never a new retry initialization grant.
    retry_initialized: bool | None = None
    ordinal: Annotated[int, Field(ge=0, le=64)] = 0
    schedule: Annotated[tuple[Annotated[float, Field(ge=0, le=86400)], ...], Field(max_length=64)] = ()
    attempts: Annotated[tuple[ThreadAttempt, ...], Field(max_length=64)] = ()
    deferred: bool = False
    producer_settled: bool = False
    failed_cleanup: bool = False

    @model_validator(mode="after")
    def validate_state(self) -> ThreadLifecycle:
        if type(self.version) is not int or self.ordinal > len(self.schedule):
            raise ValueError("thread lifecycle retry/version bound")
        if self.retry_initialized is False and (self.schedule or self.ordinal
                or any(a.phase == self.phase for a in self.attempts)):
            raise ValueError("uninitialized thread retry evidence")
        if self.retry_initialized is not None and any(a.phase == self.phase
                and (a.boundary != self.boundary or a.ordinal > self.ordinal) for a in self.attempts):
            raise ValueError("thread attempt budget owner")
        if len({a.attempt_id for a in self.attempts}) != len(self.attempts):
            raise ValueError("duplicate thread attempt")
        if any(a.launched and a.no_launch_deferred for a in self.attempts):
            raise ValueError("launched attempt cannot be a no-launch deferral")
        if any(a.quiescent and not a.settled for a in self.attempts):
            raise ValueError("thread attempt quiescence without settlement")
        return self

    @property
    def unknown(self) -> bool:
        return self.failed_cleanup or any(a.possible_launch and not (a.settled and a.quiescent) for a in self.attempts)


ATTESTATION_ACTION = "thread_abort_predecessor_attested"
CLOSURE_ACTION = "thread_original_producer_closed"
QUIESCENT_ACTION = "thread_abort_predecessor_quiescent"
SPAWN_FAILURE_ACTION = "thread_spawn_failure_quiescent"
NO_LAUNCH_ACTION = "thread_no_launch_closed"


class ClosedEffect(Closed):
    id: Annotated[int, Field(ge=0)]
    kind: Literal["native", "scratch"]
    closed: Literal[True]
    failed: Literal[False]


class RetainedEffect(Closed):
    path: Annotated[str, Field(min_length=1, max_length=4096)]
    disposition: Literal["retained"]
    receipt: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class ClosedInventory(Closed):
    intervals: Annotated[tuple[ClosedEffect, ...], Field(max_length=128)]
    retained: Annotated[tuple[RetainedEffect, ...], Field(max_length=128)]
    outer_closed: Literal[True]

    @model_validator(mode="after")
    def ordered_intervals(self) -> ClosedInventory:
        if tuple(v.id for v in self.intervals) != tuple(range(len(self.intervals))):
            raise ValueError("incomplete original effect inventory")
        return self


class ThreadCleanupBinding(Closed):
    attempt_id: ID
    record_id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
    descriptor_digest: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class ThreadProducerClosure(Closed):
    version: Annotated[int, Field(ge=1, le=1)] = 1
    org_slug: ID
    thread_id: ID
    invocation_id: Annotated[int, Field(gt=0)]
    agent_id: ID
    session_id: ID
    preparation_id: ID
    lifecycle_audit_id: Annotated[int, Field(gt=0)]
    generation: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
    workers: Annotated[tuple[Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")], ...], Field(min_length=1, max_length=128)]
    inventory: ClosedInventory
    preparation_digest: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    targets: Annotated[tuple[ThreadCleanupBinding, ...], Field(max_length=64)]

    @model_validator(mode="after")
    def unique_workers(self) -> ThreadProducerClosure:
        if (len(set(self.workers)) != len(self.workers)
                or len({v.attempt_id for v in self.targets}) != len(self.targets)
                or len({v.record_id for v in self.targets}) != len(self.targets)):
            raise ValueError("duplicate original worker")
        return self


def cleanup_target_digest(target: CleanupTarget) -> str:
    return hashlib.sha256(target.model_dump_json().encode()).hexdigest()


class PreviousDaemonProof(Closed):
    proven: Literal[True]
    transition_boot: bool
    reason: Literal["earlier_lock_holders_gone", "previous_pid_confirmed_dead"]
    previous_pid: Annotated[int, Field(gt=0)] | None


class ThreadNoLaunchClosure(Closed):
    version: Annotated[int, Field(ge=1, le=1)] = 1
    org_slug: ID
    thread_id: ID
    invocation_id: Annotated[int, Field(gt=0)]
    agent_id: ID
    session_id: ID
    preparation_id: ID
    lifecycle_audit_id: Annotated[int, Field(gt=0)]
    generation: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
    workers: Annotated[tuple[Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")], ...], Field(max_length=128)]
    repository_worker: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")] | None
    inventory: ClosedInventory
    preparation_digest: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    closure: Literal["refused_before_submit", "joined_before_backend_prepare"]
    retry_initialized: bool
    boundary: Literal["host", "provider"]
    phase: Literal["initial", "fallback", "nudge"]
    ordinal: Annotated[int, Field(ge=0, le=64)]
    schedule: Annotated[tuple[Annotated[float, Field(ge=0, le=86400)], ...], Field(max_length=64)]

    @model_validator(mode="after")
    def worker_inventory(self) -> ThreadNoLaunchClosure:
        if (len(set(self.workers)) != len(self.workers)
                or self.repository_worker is not None and self.repository_worker not in self.workers
                or self.closure == "joined_before_backend_prepare" and self.repository_worker is None):
            raise ValueError("no-launch original worker inventory")
        return self


class ThreadCleanupEvidence(Closed):
    version: Annotated[int, Field(ge=1, le=1)] = 1
    owner: CleanupOwner
    lifecycle_audit_id: Annotated[int, Field(gt=0)]
    cleanup_record_id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
    target: CleanupTarget
    descriptor_digest: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    observation: CleanupObservation
    source: Literal["daemon_exact_unit_recheck"] = "daemon_exact_unit_recheck"
    native_proof: Literal["bound_terminal_empty", "bound_absent", "armed_unbound_absent"]
    producer_proof: Literal["current_original_return", "previous_daemon_excluded"]
    producer_closure_audit_id: Annotated[int, Field(gt=0)]
    daemon_exclusion: PreviousDaemonProof | None = None

    @model_validator(mode="after")
    def proof(self) -> ThreadCleanupEvidence:
        t, o = self.target, self.observation
        if (self.producer_proof == "previous_daemon_excluded") != (self.daemon_exclusion is not None):
            raise ValueError("missing previous-daemon proof")
        if (self.owner.thread_id is None or type(self.owner.invocation_id) is not int
                or self.descriptor_digest != cleanup_target_digest(t)
                or o.unit != t.unit or not o.quiescent or not o.boot_id
                or tuple(p.original for p in o.original_checks) != t.original_processes):
            raise ValueError("incomplete exact-target proof")
        absent = o.unit_result == "not_found" and o.cgroup_result == "absent"
        if t.invocation_id is None:
            if self.native_proof != "armed_unbound_absent" or not absent:
                raise ValueError("unbound target is not positively absent")
        elif absent:
            if self.native_proof != "bound_absent":
                raise ValueError("incorrect absent proof")
        elif (self.native_proof != "bound_terminal_empty" or o.boot_id != t.boot_id
                or o.invocation_id != t.invocation_id or o.control_group != t.expected_cgroup
                or o.cgroup_result == "present" and (o.cgroup_device, o.cgroup_inode)
                    != (t.cgroup_device, t.cgroup_inode)):
            raise ValueError("changed bound target")
        return self

    @property
    def key(self) -> tuple[int, str, str]:
        return self.lifecycle_audit_id, self.owner.attempt_id, self.cleanup_record_id


class ThreadSpawnFailureEvidence(Closed):
    """THR-407 seq88. Never a Founder-abort companion."""
    rule: Literal["thread_spawn_failure_before_launch"]
    ruling: Literal["THR-407 seq88"]
    owner: CleanupOwner
    lifecycle_audit_id: Annotated[int, Field(gt=0)]
    cleanup_record_id: Annotated[str, Field(pattern=r"^[0-9a-f]{32}$")]
    target: CleanupTarget
    preparation_digest: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
    observations: tuple[CleanupObservation, CleanupObservation, CleanupObservation]
    daemon_exclusion: PreviousDaemonProof | None

    @model_validator(mode="after")
    def proof(self) -> ThreadSpawnFailureEvidence:
        if (self.owner.thread_id is None or not self.target.prelaunch_absent
                or self.target.invocation_id is not None):
            raise ValueError("missing unbound thread reservation")
        for index, sample in enumerate(self.observations):
            if (sample.unit != self.target.unit or not sample.quiescent or not sample.boot_id
                    or sample.unit_result != "not_found" or sample.cgroup_result != "absent"
                    or sample.original_checks or sample.survivor_checks
                    or sample.boot_id != self.observations[0].boot_id
                    or index and sample.started_at < self.observations[index - 1].finished_at + 1):
                raise ValueError("incomplete consecutive absence proof")
        return self


class AbortPredecessorAttestation(Closed):
    """Founder attestation for ONE founder-aborted predecessor's veto only.

    It never clears or rewrites lifecycle evidence: `failed_cleanup` stays
    sticky for every other reader. It binds the exact final lifecycle row, so
    any later lifecycle append for that invocation voids it.
    """
    version: Literal[1] = 1
    org_slug: ID
    thread_id: ID
    invocation_id: Annotated[int, Field(gt=0)]
    agent_id: ID
    session_id: ID
    preparation_id: ID
    lifecycle_audit_id: Annotated[int, Field(gt=0)]
    attested_by: Literal["founder"] = "founder"
    host_census: Literal["clear"] = "clear"
    reason: Annotated[str, Field(min_length=1, max_length=1000)]


class ThreadAdmissionStore:
    def __init__(self, db: Any, org_slug: str) -> None:
        self.db, self.org_slug = db, org_slug
        self._lifecycle_epoch: datetime | None = None
        # Append-only prefixes can be validated across coordinator turns. Keep
        # only a cursor and selected final state, never an accumulated history.
        self._cleanup_replays: OrderedDict[tuple, tuple[int, tuple[int, ThreadLifecycle] | None, bool]] = OrderedDict()

    def _facts_uncommitted(self, inv: Any, action: str, model: Any) -> list[tuple[int, Any]]:
        rows = self.db._conn.execute(
            "SELECT id,agent,CASE WHEN typeof(payload)='text' AND length(CAST(payload AS BLOB))<=16384 "
            "THEN payload END AS payload FROM audit_log WHERE task_id=? AND action=? ORDER BY id LIMIT 1025",
            (inv.thread_id, action))
        with closing(rows):
            result, size = [], 0
            for row in rows:
                raw = row["payload"]
                if type(raw) is not str or len(raw.encode()) > 16384 or len(result) >= 1024:
                    raise ValueError("cleanup fact bound")
                size += len(raw.encode())
                if size > 2 * 1024 * 1024:
                    raise ValueError("cleanup fact history bound")
                def unique(pairs: list[tuple[str, Any]]) -> dict:
                    value = {}
                    for key, item in pairs:
                        if key in value:
                            raise ValueError("duplicate cleanup fact key")
                        value[key] = item
                    return value
                json.loads(raw, object_pairs_hook=unique)
                fact = model.model_validate_json(raw, strict=True)
                owner = fact.owner if isinstance(fact, (ThreadCleanupEvidence, ThreadSpawnFailureEvidence)) else fact
                org = owner.org if isinstance(fact, (ThreadCleanupEvidence, ThreadSpawnFailureEvidence)) else owner.org_slug
                if (org, owner.thread_id, owner.agent_id) != (self.org_slug, inv.thread_id, row["agent"]):
                    raise ValueError("cleanup fact scope")
                if owner.invocation_id == inv.id:
                    if (owner.agent_id != inv.agent_name or owner.session_id != inv.session_id
                            and not (isinstance(fact, ThreadNoLaunchClosure) and inv.session_id is None)):
                        raise ValueError("cleanup fact invocation")
                    result.append((row["id"], fact))
                else:
                    # Count siblings toward the same bound, without selecting them.
                    result.append((row["id"], None))
        return [(key, fact) for key, fact in result if fact is not None]

    def no_launch_closures_uncommitted(self, inv: Any) -> list[tuple[int, ThreadNoLaunchClosure]]:
        return self._facts_uncommitted(inv, NO_LAUNCH_ACTION, ThreadNoLaunchClosure)

    def closures_uncommitted(self, inv: Any) -> list[tuple[int, ThreadProducerClosure]]:
        return self._facts_uncommitted(inv, CLOSURE_ACTION, ThreadProducerClosure)

    def cleanup_final_uncommitted(self, inv: Any) -> tuple[int, ThreadLifecycle] | None:
        key = (inv.thread_id, inv.id, inv.agent_name, inv.session_id)
        after, final, _ = self._cleanup_replays.pop(key, (0, None, False))
        if len(self._cleanup_replays) >= 64:
            completed = next((k for k, value in self._cleanup_replays.items() if value[2]), None)
            if completed is None:
                return None  # Pin active scans so a large inventory cannot starve every prefix.
            del self._cleanup_replays[completed]
        frontier = self.db._conn.execute("SELECT id FROM audit_log WHERE task_id=? "
            "AND action='thread_move_lifecycle' ORDER BY id DESC LIMIT 1", (inv.thread_id,)).fetchone()
        frontier = frontier["id"] if frontier is not None else 0
        cursor = self.db._conn.execute("SELECT id,agent,CASE WHEN typeof(payload)='text' AND "
            "length(CAST(payload AS BLOB))<=16384 THEN payload END AS payload FROM audit_log "
            "WHERE task_id=? AND action='thread_move_lifecycle' AND id>? AND id<=? ORDER BY id LIMIT 1024",
            (inv.thread_id, after, frontier))
        try:
            size, started = 0, time.monotonic()
            for row in cursor:
                raw = row["payload"]
                if type(raw) is not str:
                    raise ValueError("cleanup lifecycle row bound")
                cost = len(raw.encode())
                if size + cost > 2 * 1024 * 1024 or time.monotonic() - started >= 0.1:
                    break
                size += cost
                # Decode EVERY sibling in the family, including a malformed
                # tail beyond the selected invocation. Never select in SQL.
                _, state = next(self._decode_states(inv.thread_id, (row,), check=lambda: None))
                if state.invocation_id == inv.id:
                    if state.agent_id != inv.agent_name or inv.session_id and state.session_id != inv.session_id:
                        raise ValueError("invocation owner")
                    if final is None:
                        tuple(self._replay_selected(inv, ((row, state),), check=lambda: None))
                    else:
                        self._validate_append(final[1], state)
                    final = (row["id"], state)
                after = row["id"]
        finally:
            cursor.close()
        self._cleanup_replays[key] = (after, final, after == frontier)
        # An incomplete prefix cannot bind a final row or producer closure.
        # The next turn continues; appends extend the validated prefix.
        return final if after == frontier else None

    def spawn_failure_evidence_uncommitted(self, inv: Any) -> list[tuple[int, ThreadSpawnFailureEvidence]]:
        return self._facts_uncommitted(inv, SPAWN_FAILURE_ACTION, ThreadSpawnFailureEvidence)

    def cleanup_evidence_uncommitted(self, inv: Any) -> list[tuple[int, ThreadCleanupEvidence]]:
        facts = self._facts_uncommitted(inv, QUIESCENT_ACTION, ThreadCleanupEvidence)
        seen = {}
        for _, fact in facts:
            if fact.key in seen and seen[fact.key] != fact:
                raise ValueError("conflicting cleanup companion")
            seen[fact.key] = fact
        return facts

    def append_fact_uncommitted(self, inv: Any, action: str, fact: Any) -> int:
        if action not in (CLOSURE_ACTION, QUIESCENT_ACTION, NO_LAUNCH_ACTION, SPAWN_FAILURE_ACTION):
            raise ValueError("invalid cleanup action")
        payload = json.loads(fact.model_dump_json())
        raw = json.dumps(payload)
        if len(raw.encode()) > 16384 or type(fact).model_validate_json(raw, strict=True) != fact:
            raise ValueError("cleanup audit writer representation bound")
        owner = fact.owner if isinstance(fact, (ThreadCleanupEvidence, ThreadSpawnFailureEvidence)) else fact
        org = owner.org if isinstance(fact, (ThreadCleanupEvidence, ThreadSpawnFailureEvidence)) else owner.org_slug
        if (org, owner.thread_id, owner.invocation_id, owner.agent_id, owner.session_id) != (
                self.org_slug, inv.thread_id, inv.id, inv.agent_name,
                fact.session_id if isinstance(fact, ThreadNoLaunchClosure) and inv.session_id is None else inv.session_id):
            raise ValueError("cleanup fact owner")
        return self.db.insert_audit_log_uncommitted(task_id=inv.thread_id, agent=inv.agent_name,
            action=action, payload=payload)

    def lifecycle_epoch_uncommitted(self) -> datetime | None:
        """Timestamp of this org's first lifecycle row, or None when unknown.

        Audit rows are append-only, so once found the epoch never moves and
        is cached. Absent or unparseable evidence returns None (fail closed).
        """
        if self._lifecycle_epoch is not None:
            return self._lifecycle_epoch
        row = self.db._conn.execute(
            "SELECT timestamp FROM audit_log WHERE action='thread_move_lifecycle' "
            "ORDER BY id LIMIT 1"
        ).fetchone()
        if row is None or row[0] is None:
            return None
        try:
            epoch = datetime.fromisoformat(str(row[0]))
        except ValueError:
            return None
        if epoch.tzinfo is None:
            return None
        self._lifecycle_epoch = epoch
        return epoch

    def read_final_uncommitted(self, inv: Any) -> tuple[int, ThreadLifecycle] | None:
        """Final selected lifecycle state with its audit row id (same replay)."""
        final = None
        rows = self.db._conn.execute(
            "SELECT id,agent,payload FROM audit_log WHERE task_id=? "
            "AND action='thread_move_lifecycle' ORDER BY id", (inv.thread_id,),
        )
        try:
            for row, state in self._replay_states(inv, rows, check=lambda: None):
                final = (int(row["id"]), state)
        except (ValueError, TypeError, ValidationError) as exc:
            from runtime.orchestrator.team_move import DeferredTeamMove
            raise DeferredTeamMove("team_move_thread_audit_unavailable") from exc
        finally:
            rows.close()
        return final

    def read_attestation_uncommitted(self, inv: Any) -> AbortPredecessorAttestation | None:
        """Strict read; any malformed same-thread attestation fails closed."""
        found = None
        rows = self.db._conn.execute(
            "SELECT agent,payload FROM audit_log WHERE task_id=? AND action=? ORDER BY id",
            (inv.thread_id, ATTESTATION_ACTION),
        )
        try:
            for row in rows:
                raw = row["payload"]
                if type(raw) is not str or len(raw.encode("utf8")) > 16384:
                    raise ValueError("attestation bound")
                record = AbortPredecessorAttestation.model_validate_json(raw, strict=True)
                if (record.org_slug != self.org_slug or record.thread_id != inv.thread_id
                        or record.agent_id != row["agent"]):
                    raise ValueError("attestation owner")
                if record.invocation_id != inv.id:
                    continue
                if found is not None or record.agent_id != inv.agent_name:
                    raise ValueError("attestation duplicate or owner mismatch")
                found = record
        except (ValueError, TypeError, ValidationError) as exc:
            from runtime.orchestrator.team_move import DeferredTeamMove
            raise DeferredTeamMove("thread_abort_attestation_unavailable") from exc
        finally:
            rows.close()
        return found

    def append_attestation_uncommitted(self, inv: Any, record: AbortPredecessorAttestation) -> int:
        if (record.org_slug, record.thread_id, record.invocation_id, record.agent_id) != (
                self.org_slug, inv.thread_id, inv.id, inv.agent_name):
            raise ValueError("attestation owner mismatch")
        if self.read_attestation_uncommitted(inv) is not None:
            raise ValueError("attestation already recorded")
        payload = json.loads(record.model_dump_json())
        audit_raw = json.dumps(payload)
        if (len(audit_raw.encode("utf8")) > 16384
                or AbortPredecessorAttestation.model_validate_json(audit_raw, strict=True) != record):
            raise ValueError("attestation audit writer representation bound")
        return self.db.insert_audit_log_uncommitted(task_id=inv.thread_id, agent=inv.agent_name,
            action=ATTESTATION_ACTION, payload=payload)

    def read_uncommitted(self, inv: Any) -> ThreadLifecycle | None:
        # Scope remains the real thread ID, not an overloaded task identity.
        prior = None
        rows = self.db._conn.execute(
            "SELECT agent,payload FROM audit_log WHERE task_id=? "
            "AND action='thread_move_lifecycle' ORDER BY id", (inv.thread_id,),
        )
        try:
            for _, state in self._replay_states(inv, rows, check=lambda: None):
                prior = state
        except (ValueError, TypeError, ValidationError) as exc:
            from runtime.orchestrator.team_move import DeferredTeamMove
            raise DeferredTeamMove("team_move_thread_audit_unavailable") from exc
        finally:
            rows.close()
        return prior

    def _replay_bounded(
        self, inv: Any, rows: Sequence[Mapping[str, Any]], *, check: Callable[[], None],
    ) -> tuple[tuple[int, ThreadLifecycle], ...]:
        """Replay a COMPLETE selected thread scope, already charged by Database.

        The caller supplies every lifecycle row from the true beginning, never
        a last-row or truncated prefix. Missing initial history refuses. This
        private entry has no SQL or daemon dependency; its budget check is pure.
        """
        check()
        if len(rows) > 1024:
            raise ValueError("thread history bound")
        states = tuple((row["id"], state) for row, state in self._replay_states(inv, rows, check=check))
        if not states:
            raise ValueError("thread history missing")
        check()
        return states

    def _replay_states(
        self, inv: Any, rows: Iterable[Mapping[str, Any]], *, check: Callable[[], None],
    ) -> Iterable[tuple[Mapping[str, Any], ThreadLifecycle]]:
        return self._replay_selected(inv,
            self._decode_states(inv.thread_id, rows, check=check), check=check)

    def _decode_states(
        self, thread_id: str, rows: Iterable[Mapping[str, Any]], *, check: Callable[[], None],
    ) -> Iterable[tuple[Mapping[str, Any], ThreadLifecycle]]:
        """Common family validation, including siblings of the selected owner."""
        for row in rows:
            check()
            raw = row["payload"]
            if type(raw) is not str or len(raw.encode("utf8")) > 16384:
                raise ValueError("audit bound")
            def unique(pairs: list[tuple[str, Any]]) -> dict:
                result = {}
                for key, value in pairs:
                    if key in result:
                        raise ValueError("duplicate thread evidence field")
                    result[key] = value
                return result
            json.loads(raw, object_pairs_hook=unique)
            check()
            state = ThreadLifecycle.model_validate_json(raw, strict=True)
            if (state.org_slug != self.org_slug or state.thread_id != thread_id
                    or state.agent_id != row["agent"]):
                raise ValueError("audit owner")
            yield row, state

    def _replay_selected(
        self, inv: Any, decoded: Iterable[tuple[Mapping[str, Any], ThreadLifecycle]], *,
        check: Callable[[], None],
    ) -> Iterable[tuple[Mapping[str, Any], ThreadLifecycle]]:
        prior = None
        for row, state in decoded:
            if state.invocation_id != inv.id:
                continue
            if state.agent_id != inv.agent_name or (inv.session_id and state.session_id != inv.session_id):
                raise ValueError("invocation owner")
            if prior is not None:
                self._validate_append(prior, state)
            elif (state.retry_initialized is True or state.attempts or state.phase != "initial" or state.ordinal or state.schedule
                    or state.deferred or state.producer_settled or state.failed_cleanup):
                raise ValueError("thread initial preparation evidence missing")
            prior = state
            check()
            yield row, state

    def _read_segment(self, thread_id: str) -> _ThreadLifecycleSegment:
        return _ThreadLifecycleSegment(self, thread_id)

    @staticmethod
    def _validate_append(prior: ThreadLifecycle, current: ThreadLifecycle) -> None:
        if (prior.retry_initialized is None) != (current.retry_initialized is None):
            raise ValueError("thread historical retry fact replaced")
        if current.phase != prior.phase:
            if prior.phase != "initial" or current.phase not in {"fallback", "nudge"} or current.ordinal != 0:
                raise ValueError("thread phase changed outside finite fallback/nudge")
            if current.retry_initialized is not None and (current.retry_initialized is not False or current.schedule):
                raise ValueError("thread new phase initialization missing")
        elif prior.retry_initialized is not None or current.retry_initialized is not None:
            if (prior.retry_initialized is None
                    or (prior.retry_initialized is not False and prior.retry_initialized != current.retry_initialized)
                    or current.retry_initialized is None
                    or (current.retry_initialized is False and prior.boundary != current.boundary)
                    or (prior.retry_initialized is False and current.retry_initialized is True
                        and (current.ordinal != 0 or current.attempts != prior.attempts))
                    or (prior.retry_initialized is True and (prior.schedule != current.schedule or prior.boundary != current.boundary))
                    or not prior.ordinal <= current.ordinal <= prior.ordinal + 1):
                raise ValueError("thread retry initialization/budget changed")
        elif prior.schedule and (current.schedule != prior.schedule or current.boundary != prior.boundary
                or current.ordinal < prior.ordinal or current.ordinal > prior.ordinal + 1):
            raise ValueError("thread retry budget/ordinal changed")
        if prior.producer_settled and not current.producer_settled:
            if not (prior.deferred and not prior.unknown and not current.deferred):
                raise ValueError("unsettled thread producer adopted")
        for field in ("version", "org_slug", "invocation_id", "thread_id", "agent_id", "session_id", "preparation_id"):
            if getattr(prior, field) != getattr(current, field):
                raise ValueError("thread lifecycle identity changed")
        if prior.failed_cleanup and not current.failed_cleanup:
            raise ValueError("thread cleanup uncertainty erased")
        if len(current.attempts) < len(prior.attempts):
            raise ValueError("thread attempt removed")
        if len({a.attempt_id for a in current.attempts}) != len(current.attempts):
            raise ValueError("thread attempt identity duplicated")
        for old, new in zip(prior.attempts, current.attempts):
            if old.settled and old != new:
                raise ValueError("thread attempt settlement changed")
            if (old.attempt_id, old.phase, old.boundary, old.ordinal, old.executor, old.model) != (new.attempt_id, new.phase, new.boundary, new.ordinal, new.executor, new.model):
                raise ValueError("thread attempt identity changed")
            if old.launched and not new.launched:
                raise ValueError("thread process launch erased")
            if old.no_launch_deferred and not new.no_launch_deferred:
                raise ValueError("thread no-launch deferral erased")
            if old.possible_launch and not new.possible_launch:
                raise ValueError("thread launch erased")
            if new.quiescent and not new.settled:
                raise ValueError("thread cleanup not settled")

    def save_uncommitted(self, inv: Any, state: ThreadLifecycle) -> None:
        # The strict serializer/reader and owner check run BEFORE audit insertion.
        raw = state.model_dump_json()
        checked = ThreadLifecycle.model_validate_json(raw, strict=True)
        if checked != state or len(raw.encode("utf8")) > 16384:
            raise ValueError("thread lifecycle serialization bound")
        if (state.org_slug, state.thread_id, state.invocation_id, state.agent_id) != (
                self.org_slug, inv.thread_id, inv.id, inv.agent_name):
            raise ValueError("thread lifecycle owner mismatch")
        prior = self.read_uncommitted(inv)
        if prior is not None:
            self._validate_append(prior, state)
            if prior == state:
                return
        elif (state.retry_initialized is not False or state.attempts or state.phase != "initial"
                or state.ordinal or state.schedule or state.deferred or state.producer_settled or state.failed_cleanup):
            raise ValueError("thread initial preparation evidence missing")
        payload = json.loads(raw)
        # AuditMixin writes json.dumps(payload), including ASCII escaping and
        # spaces. Bound and validate those ACTUAL durable bytes before INSERT,
        # not just Pydantic's compact in-memory serialization.
        audit_raw = json.dumps(payload)
        if len(audit_raw.encode("utf8")) > 16384 or ThreadLifecycle.model_validate_json(audit_raw, strict=True) != state:
            raise ValueError("thread audit writer representation bound")
        self.db.insert_audit_log_uncommitted(task_id=inv.thread_id, agent=inv.agent_name,
            action="thread_move_lifecycle", payload=payload)


class _ThreadLifecycleSegment:
    """Private lazy conclusions for one caller-owned mutation-free interval."""

    def __init__(self, store: ThreadAdmissionStore, thread_id: str) -> None:
        self.store, self.thread_id = store, thread_id
        self.decoded: dict[int, list[tuple[Mapping[str, Any], ThreadLifecycle]]] | None = None
        self.selected: dict[tuple[int, str, str | None], tuple[int, ThreadLifecycle] | None] = {}

    def read(self, inv: Any) -> ThreadLifecycle | None:
        final = self.read_final(inv)
        return final[1] if final is not None else None

    def read_final(self, inv: Any) -> tuple[int, ThreadLifecycle] | None:
        """Selected final row and state, sharing this interval's single scan."""
        try:
            if inv.thread_id != self.thread_id:
                raise ValueError("thread segment owner")
            if self.decoded is None:
                rows = self.store.db._conn.execute(
                    "SELECT id,agent,payload FROM audit_log WHERE task_id=? "
                    "AND action='thread_move_lifecycle' ORDER BY id", (self.thread_id,),
                )
                with closing(rows):
                    decoded: dict[int, list[tuple[Mapping[str, Any], ThreadLifecycle]]] = {}
                    # All common siblings validate even when selected history is
                    # absent. Selected append/initial/session errors stay lazy.
                    for row, state in self.store._decode_states(self.thread_id, rows, check=lambda: None):
                        decoded.setdefault(state.invocation_id, []).append((row, state))
                self.decoded = decoded
            key = (inv.id, inv.agent_name, inv.session_id)
            if key not in self.selected:
                prior = None
                for row, state in self.store._replay_selected(
                        inv, self.decoded.get(inv.id, ()), check=lambda: None):
                    prior = (int(row["id"]), state)
                self.selected[key] = prior
            return self.selected[key]
        except (ValueError, TypeError, ValidationError) as exc:
            from runtime.orchestrator.team_move import DeferredTeamMove
            raise DeferredTeamMove("team_move_thread_audit_unavailable") from exc
