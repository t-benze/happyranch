"""Closed refusal diagnostics and post-rollback engine-2 settlement containment.

Proof ingress and post-commit publication never use the rollback adapter.
"""
from __future__ import annotations

from collections import OrderedDict
from contextlib import closing, contextmanager, nullcontext
from contextvars import ContextVar
from dataclasses import dataclass
from enum import StrEnum
from typing import Any, Iterator

from runtime.workflows._read_exhaustion import ReadExhaustion


# The original outer frame opts in without changing the existing advance port.
_original_settlement: ContextVar[bool] = ContextVar('sequential_original_settlement', default=False)


class RefusalCause(StrEnum):
    ROOT_JOURNAL_EXHAUSTED = 'root_journal_exhausted'
    CALL_BUDGET_EXHAUSTED = 'call_budget_exhausted'
    CALL_DEADLINE_EXCEEDED = 'call_deadline_exceeded'
    NATIVE_OBLIGATION_UNSETTLED = 'native_obligation_unsettled'
    HISTORY_ALLOWANCE_EXHAUSTED = 'history_allowance_exhausted'
    HISTORY_INVALID = 'history_invalid'
    AUTHORITY_UNAVAILABLE = 'authority_unavailable'


class HistoryRefusal(ValueError):
    """Original history validation code, distinct from unexpected ValueError."""

    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__('workflow_seq_' + code)


@dataclass(frozen=True)
class RefusalDiagnostic:
    cause: RefusalCause
    journal_bytes: int = 0


class RolledBackRefusal(RuntimeError):
    """Only a business transaction owner can certify this disposition."""

    def __init__(self, diagnostic: RefusalDiagnostic) -> None:
        self.diagnostic = diagnostic
        super().__init__(diagnostic.cause.value)


_NATIVE = frozenset(('hold_unsettled', 'generic_result_unsettled',
    'settlement_native_unsettled', 'launch_failure_unsettled',
    'launch_failure_close_unsettled', 'launch_failure_release_unsettled'))
_AUTHORITY = frozenset(('sequential_authority_denied', 'sequential_host_unavailable',
    'sequential_output_access_unavailable', 'sequential_repository_authority_changed',
    'sequential_repository_hold_unavailable', 'sequential_repository_session_unavailable',
    'sequential_start_unavailable', 'sequential_task_session_required'))
_AUTHORITY_HISTORY = frozenset(('assignment_authority_invalid', 'authority_active_journal_invalid',
    'authority_agent_identity_conflict', 'authority_canonical_snapshot_mismatch', 'authority_manager_incoherent',
    'authority_pointer_journal_invalid', 'authority_pointer_journal_missing', 'authority_reviewer_incoherent',
    'authority_routing_incoherent', 'authority_snapshot_invalid', 'authority_snapshot_not_canonical',
    'authority_snapshot_version_unsupported', 'authority_staging_snapshot_mismatch', 'authority_team_cache_incoherent',
    'authority_worker_incoherent'))
_ASSIGNMENT_HISTORY = frozenset(('independence', 'node_key', 'retry_target', 'role_required'))
_SEQUENTIAL_HISTORY = frozenset(('sequential_carrier_identity_conflict', 'sequential_carrier_invalid',
    'sequential_evidence_limit_exceeded',
    'sequential_output_limit_exceeded', 'sequential_carrier_limit_exceeded'))


def diagnostic(error: BaseException) -> RefusalDiagnostic | None:
    """Classify typed causes, never exception messages, including causal meters."""
    from runtime.workflows.authority import WorkflowAuthorityError
    from runtime.workflows.coding_authority_history import CodingAuthorityHistoryError
    from runtime.workflows.sequential_assignments import AssignmentRefusal
    from runtime.workflows.sequential_definition import SequentialContractError
    from runtime.workflows.sequential_engine import SequentialRefusal
    from runtime.workflows.sequential_reducer import GenericStorageCapacityError

    if isinstance(error, RolledBackRefusal):
        return error.diagnostic
    import sqlite3
    if not isinstance(error, (HistoryRefusal, GenericStorageCapacityError, WorkflowAuthorityError,
            AssignmentRefusal, SequentialRefusal, SequentialContractError, CodingAuthorityHistoryError, sqlite3.Error)):
        return None
    pending, seen = [error], set()
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, ReadExhaustion):
            cause = (RefusalCause.CALL_DEADLINE_EXCEEDED if current.dimension == 'deadline' else
                RefusalCause.ROOT_JOURNAL_EXHAUSTED if current.journal_charge else RefusalCause.CALL_BUDGET_EXHAUSTED)
            return RefusalDiagnostic(cause, current.journal_bytes)
        if current.__cause__ is not None:
            pending.append(current.__cause__)
    from runtime.workflows.sequential_history_allowance import HistoryAllowanceExhausted
    if isinstance(error, HistoryAllowanceExhausted):
        return RefusalDiagnostic(RefusalCause.HISTORY_ALLOWANCE_EXHAUSTED)
    if isinstance(error, HistoryRefusal):
        if error.code in ('read_deadline_exhausted',):
            return RefusalDiagnostic(RefusalCause.CALL_DEADLINE_EXCEEDED)
        if error.code in ('mixed_task_limit_exceeded', 'read_bytes_exhausted', 'read_rows_exhausted',
                'read_sql_exhausted', 'read_work_exhausted'):
            return RefusalDiagnostic(RefusalCause.CALL_BUDGET_EXHAUSTED)
        return RefusalDiagnostic(RefusalCause.NATIVE_OBLIGATION_UNSETTLED if error.code in _NATIVE else RefusalCause.HISTORY_INVALID)
    if isinstance(error, GenericStorageCapacityError):
        return RefusalDiagnostic(RefusalCause.HISTORY_ALLOWANCE_EXHAUSTED)
    if isinstance(error, WorkflowAuthorityError):
        return RefusalDiagnostic(RefusalCause.HISTORY_INVALID if error.code in _AUTHORITY_HISTORY else RefusalCause.AUTHORITY_UNAVAILABLE)
    if isinstance(error, AssignmentRefusal):
        return RefusalDiagnostic(RefusalCause.HISTORY_INVALID if error.cause in _ASSIGNMENT_HISTORY else RefusalCause.AUTHORITY_UNAVAILABLE)
    if isinstance(error, SequentialRefusal):
        if error.code in _AUTHORITY:
            return RefusalDiagnostic(RefusalCause.AUTHORITY_UNAVAILABLE)
        if error.code in _SEQUENTIAL_HISTORY:
            return RefusalDiagnostic(RefusalCause.HISTORY_INVALID)
        # Observation/selection changes can be legitimate races. Unknown codes
        # grant neither a damaged-history diagnosis nor containment authority.
        return None
    if isinstance(error, (SequentialContractError, CodingAuthorityHistoryError)):
        return RefusalDiagnostic(RefusalCause.HISTORY_INVALID)
    return None


@contextmanager
def rollback_refusals(db: Any, writer: Any) -> Iterator[Any]:
    """Translate only the original typed error after its owner rolled back.

    A successful body can fail at COMMIT or ownership release: never contain it.
    A rollback/release error replacing the body error is likewise unclassified.
    No control delivery or post-commit work belongs inside this adapter.
    """
    body_error, complete = None, False
    try:
        with writer as conn:
            try:
                yield conn
            except BaseException as exc:
                body_error = exc
                raise
            complete = True
    except Exception as exc:
        if complete or body_error is not None and exc is not body_error or db.in_transaction:
            raise
        cause = diagnostic(exc)
        if cause is None:
            raise
        raise RolledBackRefusal(cause) from exc


def report(error: RolledBackRefusal, *, db: Any = None, run_ids: Any = ()) -> None:
    import logging
    if db is not None:
        remember(db, error, run_ids)
    logging.getLogger('happyranch.workflows.sequential_settlement').warning(
        'proof_seam_refused cause=%s journal_bytes=%d', error.diagnostic.cause.value, error.diagnostic.journal_bytes)


def capture_admission(authority: Any) -> Any:
    # This existing preflight only reads. Its own coherent snapshots have exited
    # before translation, and an ambient transaction refuses containment.
    with rollback_refusals(authority._db, nullcontext()):
        return authority.capture_admission()


class ControlAuthorityRefusal(ValueError):
    """Preserve the callback's original public code without enabling containment."""

    def __init__(self, error: BaseException) -> None:
        self.observed = diagnostic(error)
        super().__init__('workflow_seq_workflow_authority_unavailable')


def fields(error: BaseException) -> dict:
    """The diagnostic wire/log vocabulary is independent of exception text."""
    observed = error.observed if isinstance(error, ControlAuthorityRefusal) else diagnostic(error)
    return dict(cause='unclassified' if observed is None else observed.cause.value,
                journal_bytes=0 if observed is None else observed.journal_bytes)


def _version(row: Any) -> tuple:
    return tuple(row[key] for key in ('cas', 'state', 'progress', 'active_visit_id'))


def remember(db: Any, error: BaseException, run_ids: Any) -> None:
    """Best-effort process memory only; never participate in a business decision."""
    import sqlite3
    value = fields(error)
    with db._lock:
        try:
            if not hasattr(db, '_workflow_refusal_diagnostics'):
                db._workflow_refusal_diagnostics = OrderedDict()
            cache = db._workflow_refusal_diagnostics
            for run_id in run_ids:
                row = db._conn.execute('SELECT cas,state,progress,active_visit_id FROM workflow_seq_runs '
                    'WHERE id=? AND engine_version=2', (run_id,)).fetchone()
                if row is not None:
                    cache[run_id] = (_version(row), value)
                    cache.move_to_end(run_id)
                    while len(cache) > 256:
                        cache.popitem(last=False)
        except sqlite3.Error:
            # Observability cannot replace the original storage refusal.
            pass


def remember_task(db: Any, error: BaseException, task_id: str) -> None:
    import sqlite3
    with db._lock:
        try:
            with closing(db._conn.execute(
                'SELECT id FROM workflow_seq_runs WHERE source_task_id=? '
                'UNION ALL SELECT run_id FROM workflow_seq_visits WHERE task_id=? '
                'UNION ALL SELECT id FROM workflow_seq_runs WHERE carrier_task_id=? LIMIT 256',
                (task_id, task_id, task_id))) as cursor:
                ids = tuple(row[0] for row in cursor)
        except sqlite3.Error:
            return
    remember(db, error, ids)


def latest(db: Any, row: dict) -> dict | None:
    """Projection only; moving the run supersedes its previous diagnostic."""
    with db._lock:
        cache = getattr(db, '_workflow_refusal_diagnostics', {})
        observed = cache.get(row['id'])
        if observed is None:
            return None
        if observed[0] != _version(row):
            cache.pop(row['id'], None)
            return None
        return dict(observed[1])


@contextmanager
def observe_refusals(db: Any, surface: str, *, run_id: str | None = None,
                     source_task_id: str | None = None) -> Iterator[None]:
    """Report, then re-raise the identical exception; this grants no containment."""
    try:
        yield
    except Exception as error:
        import logging
        import sqlite3
        value = fields(error)
        logging.getLogger('happyranch.workflows.sequential_settlement').warning(
            '%s_refused cause=%s journal_bytes=%d', surface, value['cause'], value['journal_bytes'])
        ids = (run_id,) if run_id is not None else ()
        if source_task_id is not None:
            with db._lock:
                try:
                    with closing(db._conn.execute(
                        'SELECT id FROM workflow_seq_runs WHERE source_task_id=? AND engine_version=2 LIMIT 256',
                        (source_task_id,))) as cursor:
                        ids = tuple(row[0] for row in cursor)
                except sqlite3.Error:
                    pass
        remember(db, error, ids)
        raise
