"""Join a sequential Linux attempt to its original native finish.

The bound observation precedes supervisor finish. A later probe cannot
supply the original result. Neither audit action releases native custody.
"""
from __future__ import annotations

from contextlib import closing
from pathlib import Path
import re
import sqlite3
from typing import Any

from runtime.infrastructure.host_cleanup_store import MAX_RECORD_BYTES, HostCleanupRecord, TaskTeardownFailure
from runtime.workflows.sequential_cancel_clock import _digest, _insert
from runtime.workflows.sequential_history import _ReadBudget, _bytes, _decode, _require, _sql_budget

_BOUND = 'sequential_host_bound'
_RESULT = 'sequential_host_finish'
_EXPECTED = 'sequential_host_expected'
_FAILURES = ('task_teardown_exception', 'task_teardown_survivors')
_CONFLICT = 'cancellation_teardown_conflict'


def _identity(run: dict, visit: dict) -> str:
    return _digest([run['org_slug'], run['id'], visit['id'], visit['assignment_id'],
                    visit['task_id'], visit['principal'], visit['session_id']])


def _request(visit: dict, invocation: str) -> str:
    return _digest(dict(visit_id=visit['id'], invocation_id=invocation))


def expected_attempt(record_id: str, attempt: str, terminal: dict) -> str:
    return _digest([record_id, attempt, terminal['invocation_id'],
                    terminal['request']['logical_id'], terminal['handle_digest']])


def expect_finish(conn: sqlite3.Connection, run: dict, visit: dict, record_id: str,
                  attempt: str, terminal: dict) -> None:
    """Append with the first original terminal proof, without reading business history."""
    digest = expected_attempt(record_id, attempt, terminal)
    _append(conn, visit, _EXPECTED, dict(version=1, owner=_identity(run, visit), digest=digest))


def _read(conn: sqlite3.Connection, run: dict, visit: dict, budget: _ReadBudget, *,
          positive: bool = False, candidate: dict | None = None) -> tuple[int, dict, dict]:
    """A resumed wait has its own SID. Never use an earlier session's finish."""
    identity = _identity(run, visit)
    records = {}
    with closing(conn.execute(
            "SELECT id, action, agent=?, CASE WHEN typeof(payload)='text' "
            "AND length(CAST(payload AS BLOB)) BETWEEN 1 AND 1024 THEN payload END "
            "FROM main.audit_log INDEXED BY idx_audit_log_task_id WHERE task_id=? AND action IN (?,?,?)",
            (visit['principal'], visit['task_id'], _BOUND, _RESULT, _EXPECTED))) as rows:
        while True:
            budget.reserve(4096)
            row = rows.fetchone()
            if row is None:
                break
            budget.candidate()
            ordinal, action, matches, raw = row
            _require(matches == 1 and raw is not None and ordinal > 0, _CONFLICT)
            value = _decode(raw.encode(), budget)
            _require(type(value) is dict and raw.encode() == _bytes(value), _CONFLICT)
            if value.get('owner') == identity:
                _require(action not in records, _CONFLICT)
                records[action] = (ordinal, value)
    expectation = records.pop(_EXPECTED, None)
    if expectation:
        _, value = expectation
        digest = value.get('digest')
        _require(type(digest) is str and re.fullmatch('[0-9a-f]{64}', digest)
            and _bytes(value) == _bytes(dict(version=1, owner=identity, digest=digest)), _CONFLICT)
        if candidate is not None:
            _require(digest == _attempt_digest(candidate), _CONFLICT)
    if not records:
        _require(not positive or not expectation, 'hold_unsettled')
        return 0, {}, {}
    _require(_BOUND in records, _CONFLICT)
    key, bound = records[_BOUND]
    _require(bound.keys() == {'version', 'owner', 'record', 'attempt', 'invocation', 'request',
        'handle', 'target', 'generation'} and type(bound['version']) is int and bound['version'] == 1
        and type(bound['generation']) is int and 1 < bound['generation'] < 2**63
        and all(type(bound[k]) is str and re.fullmatch('[0-9a-f]{32}', bound[k])
                for k in ('record', 'attempt', 'invocation'))
        and all(type(bound[k]) is str and re.fullmatch('[0-9a-f]{64}', bound[k]) for k in ('handle', 'target'))
        and bound['request'] == _request(visit, bound['invocation']), _CONFLICT)
    if expectation:
        _require(expectation[1]['digest'] == _attempt_digest(bound), _CONFLICT)
    if _RESULT not in records:
        return key, bound, {}
    ordinal, result = records[_RESULT]
    _require(key < ordinal and result.get('code') in (*_FAILURES, 'clean')
        and _bytes(result) == _bytes(dict(bound, generation=bound['generation'] + 1,
                                          binding=key, code=result['code'])), _CONFLICT)
    witness = dict(receipt=ordinal, code=result['code'], digest=_digest(result))
    if positive and expectation:
        witness['expected'] = expectation[0]
    return key, bound, witness


def _attempt_digest(bound: dict) -> str:
    return _digest([bound[k] for k in ('record', 'attempt', 'invocation', 'request', 'handle')])


def _binding(record: HostCleanupRecord, visit: dict, run: dict, request: str, generation: int) -> dict:
    owner = record.owner
    _require(owner.thread_id is None and record.target is not None and record.target.invocation_id
        and (owner.org, owner.agent_id, owner.session_id) ==
            (run['org_slug'], visit['principal'], visit['session_id'])
        and request == _request(visit, owner.preparation_id), _CONFLICT)
    return dict(version=1, owner=_identity(run, visit), record=record.record_id,
        attempt=owner.attempt_id, invocation=owner.preparation_id, request=request,
        handle=TaskTeardownFailure.digest(record.target, request),
        target=_digest(record.target.model_dump(mode='json')), generation=generation)


def _append(conn: sqlite3.Connection, visit: dict, action: str, value: dict) -> int:
    raw = _bytes(value)
    _require(len(raw) <= 1024, _CONFLICT)
    return _insert(conn, visit, action, raw.decode())


def bind_attempt(invocation: Any, record: HostCleanupRecord, running: Any) -> None:
    dispatcher = invocation.workflow_dispatcher
    _require(invocation.owner == 'sequential' and invocation.store.db is dispatcher.org.db
        and str(Path(dispatcher.org.db.db_path).resolve(strict=True)) == record.owner.database
        and record.phase == 'bound' and record.target is not None and running.invocation_kind == 'task'
        and (running.backend, running.token) == (record.target.backend, record.target.unit)
        and (invocation.identity, invocation.refusal_attempt_id, invocation.draft_request_key) ==
            (record.owner.preparation_id, record.owner.attempt_id, running.request_id), _CONFLICT)
    with dispatcher._writer() as conn:
        budget = _ReadBudget()
        with _sql_budget(conn, budget):
            run, visit, _ = dispatcher._entry(conn, invocation.task.id, budget=budget)
            if run.get('engine_version', 1) != 2:
                return
            budget.reserve(32 * MAX_RECORD_BYTES)
            value = _binding(record, visit, run, running.request_id, record.generation)
            _, bound, _ = _read(conn, run, visit, budget)
            if bound:
                _require(bound == value, _CONFLICT)
            else:
                _append(conn, visit, _BOUND, value)


def publish_result(org: Any, task_id: str, record: HostCleanupRecord, *,
                   failure: TaskTeardownFailure | None = None) -> tuple[dict, Any] | None:
    """Commit original evidence before the independently fallible business CAS."""
    _require(str(Path(org.db.db_path).resolve(strict=True)) == record.owner.database, _CONFLICT)
    from runtime.workflows.sequential_cancel_clock import observe_confirmation, prepare_clock
    dispatcher = org.workflow_sequential_dispatch
    prepare_clock()
    with org.db._lock:
        run, visit, compiled = _publish_original(dispatcher, task_id, record, failure)
        if (run.get('engine_version', 1) != 2 or run['progress'] != 'cancelling' or run['state'] != 'running'
                or run['active_visit_id'] != visit['id'] or visit['selected'] != 1):
            return None
        if failure is not None:
            return run, compiled
        # Recovery may now be the last publisher. Observe committed facts
        # before another org writer can adjudicate or the record can retire.
        observe_confirmation(dispatcher, run['id'])
    return None


def _publish_original(dispatcher: Any, task_id: str, record: HostCleanupRecord,
                      failure: TaskTeardownFailure | None) -> tuple[dict, dict, Any]:
    with dispatcher._writer() as conn:
        budget = _ReadBudget()
        with _sql_budget(conn, budget):
            run, visit, compiled = dispatcher._entry(conn, task_id, budget=budget)
            if run.get('engine_version', 1) != 2:
                return run, visit, compiled
            if failure is None:
                clean = record.task_clean
                _require(clean is not None and clean.task_id == task_id and record.remembered_complete
                    and record.original_observation is not None and record.original_observation.quiescent, _CONFLICT)
                generation, code, request = clean.generation, 'clean', clean.request_id
            else:
                _require(failure in record.causes and failure.task_id == task_id, _CONFLICT)
                generation, code, request = failure.generation, failure.code, failure.request_id
            budget.reserve(32 * MAX_RECORD_BYTES)
            expected = _binding(record, visit, run, request, generation - 1)
            binding, bound, result = _read(conn, run, visit, budget, candidate=expected)
            # Recovery advances this generation only after acknowledgment.
            # Never replace evidence removed after a successful recovery.
            _require(bool(result) or generation == record.generation, _CONFLICT)
            if not bound and record.binding_pending:
                # Only an interrupted original bind permits a late link.
                # Preserve the original fence, including absence at that cut.
                binding = _append(conn, visit, _BOUND, expected)
                bound = expected
            _require(bound == expected, _CONFLICT)
            if result:
                _require(result['code'] == code, _CONFLICT)
            else:
                _append(conn, visit, _RESULT, dict(bound, binding=binding, generation=generation, code=code))
    return run, visit, compiled


def finish_failure(org: Any, run: dict, compiled: Any) -> None:
    from runtime.workflows.sequential_initiator import finish_cancel_and_wake_uncommitted
    capture = org.workflow_authority.capture_admission()
    with org.workflow_authority.admission_writer(capture) as conn:
        finish_cancel_and_wake_uncommitted(conn, org.db, org_slug=org.slug,
            run=run, compiled=compiled, authority=org.workflow_authority, capture=capture)


def binding_at_fence(conn: sqlite3.Connection, run: dict, visit: dict, budget: _ReadBudget,
                     *, before: int | None = None) -> dict | None:
    key, bound, _ = _read(conn, run, visit, budget)
    if key and (before is None or key < before):
        return dict(receipt=key, digest=_digest(bound))
    return None


def failure_witness(conn: sqlite3.Connection, run: dict, visit: dict, budget: _ReadBudget) -> dict | None:
    _, _, result = _read(conn, run, visit, budget)
    return result if result.get('code') in _FAILURES else None


def positive_witness(conn: sqlite3.Connection, run: dict, visit: dict, budget: _ReadBudget) -> dict | None:
    from runtime.workflows.sequential_business_hold import _proof
    from runtime.workflows.sequential_jobs import closed_wait
    _, bound, result = _read(conn, run, visit, budget, positive=True)
    wait = closed_wait(conn, run, visit, budget)
    if wait and 'host_attempt' in wait[2]:
        # CLOSED commits independently of both host publications. A lost
        # expectation cannot convert this original into a host-free wait.
        _require(bound and result.get('expected', 0) > wait[1]
                 and wait[2]['host_attempt'] == _attempt_digest(bound), 'hold_unsettled')
    if not bound:
        return None
    _require(result.get('code') == 'clean', 'hold_unsettled')
    terminal = wait[2] if wait else _proof(conn, run['id'], visit['id'], 'terminal', budget)[0]
    _require((terminal['invocation_id'], terminal['request']['logical_id'], terminal.get('handle_digest')) ==
             (bound['invocation'], bound['request'], bound['handle']), _CONFLICT)
    return result
