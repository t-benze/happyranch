"""Explicit bounded diagnostics on a private, quiescent SQLite copy."""

from __future__ import annotations

import hashlib
import os
import sqlite3
import stat
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from runtime.infrastructure.workflow_task_ownership import selected_owner
from runtime.workflows._read_exhaustion import ReadExhaustion
from runtime.workflows.coding_authority_history import _bounded_rows
from runtime.workflows.sequential_history import _ReadBudget, _require, _sql_budget
from runtime.workflows.sequential_initiator import _audience, _receipt_value, _validate_receipt_effects, native_decision
from runtime.workflows.sequential_refusals import HistoryRefusal, RefusalCause, diagnostic
from runtime.workflows.sequential_run_validation import _read_selected
from runtime.workflows.sequential_source_history import session_mode, validate_session
from runtime.workflows.sequential_source_questions import _member_runs
from runtime.workflows.sequential_start_metadata import _Unrecognized, _json


_MAX_WITNESS = 1048576
_RECEIPTED = frozenset(('workflow_start', 'workflow_control', 'workflow_wait'))
_REQUIRED = {'actor', 'sid', 'count', 'result', 'status', 'action', 'receipt_required', 'page'}


class IncompleteWitness(ValueError):
    """Independent evidence or reader support is insufficient."""


class AuditUnavailable(ValueError):
    """The selected scope cannot be read in the supported offline venue."""


@dataclass(frozen=True)
class ExpectedSession:
    actor: str
    result: int | None
    status: str | None
    action: str | None
    receipt_required: bool
    page: tuple[str, ...]
    command_digest: str | None


def _text(value: object, budget: _ReadBudget) -> bool:
    if type(value) is not str or not 0 < len(value) <= _MAX_WITNESS:
        return False
    budget.reserve(128 + 4 * len(value))
    return '\x00' not in value


def lifetime_witness(raw: bytes, org: str, source: str, capture: str,
                     budget: _ReadBudget, *, coverage: str = 'complete') -> dict[str, ExpectedSession]:
    """Bind externally verified complete admission and delivery evidence."""
    if not 0 < len(raw) <= _MAX_WITNESS:
        raise IncompleteWitness('manifest_size')
    try:
        manifest = _json(raw, budget)
    except _Unrecognized as exc:
        raise IncompleteWitness('manifest_invalid') from exc
    budget.work(9)
    if (set(manifest) != {'org', 'task', 'capture', 'coverage', 'sessions'}
            or (manifest['org'], manifest['task'], manifest['capture'], manifest['coverage'])
               != (org, source, capture, coverage)):
        raise IncompleteWitness('manifest_scope')
    sessions = manifest['sessions']
    if type(sessions) is not list or not 0 < len(sessions) <= 256:
        raise IncompleteWitness('manifest_sessions')
    by_sid = {}
    results = set()
    previous_count = -1
    for row in sessions:
        budget.work(10)
        if type(row) is not dict or set(row) not in (_REQUIRED, _REQUIRED | {'command_digest'}):
            raise IncompleteWitness('manifest_session_shape')
        actor, sid, count, result, status, action, required, page = (
            row['actor'], row['sid'], row['count'], row['result'], row['status'], row['action'],
            row['receipt_required'], row['page'])
        digest = row.get('command_digest')
        if (not _text(actor, budget) or not _text(sid, budget) or sid in by_sid
                or type(count) is not int or count <= previous_count
                or type(required) is not bool or (action is not None and not _text(action, budget))):
            raise IncompleteWitness('manifest_session_identity')
        if digest is not None:
            budget.work(64)
            if type(digest) is not str or len(digest) != 64 or any(c not in '0123456789abcdef' for c in digest):
                raise IncompleteWitness('manifest_command_digest')
        if result is None:
            if status is not None or action is not None or required or digest is not None:
                raise IncompleteWitness('manifest_result_absence')
        else:
            if type(result) is not int or result <= 0 or result in results or not _text(status, budget):
                raise IncompleteWitness('manifest_result_identity')
            if required != (status == 'completed' and action in _RECEIPTED):
                raise IncompleteWitness('manifest_receipt_obligation')
            results.add(result)
        if type(page) is not list or len(page) > 32 or any(not _text(key, budget) for key in page):
            raise IncompleteWitness('manifest_page')
        budget.work(len(page))
        budget.reserve(768 + 64 * len(page))
        if len(set(page)) != len(page):
            raise IncompleteWitness('manifest_page')
        by_sid[sid] = ExpectedSession(actor, result, status, action, required, tuple(page), digest)
        previous_count = count
    return by_sid


def _native_results(conn: sqlite3.Connection, source: str, budget: _ReadBudget,
                    *, session: str | None = None, pending: bool = True):
    columns = ('id', 'agent', 'session_id', 'status', 'decision_json')
    types = (('integer',), ('text',), ('text',), ('text',), ('text', 'null'))
    where, args = ('task_id=?', (source,)) if session is None else (
        'task_id=? AND session_id=?', (source, session))
    index = 'workflow_seq_source_session_results'
    if not pending:
        # Classic has no pending-layout index. Prove the existing native
        # task-leading index before using it for the same bounded census.
        index = 'idx_cleanup_results_task_agent_id'
        ddl = 'CREATE INDEX idx_cleanup_results_task_agent_id ON task_results(task_id,agent,id DESC)'
        with closing(_bounded_rows(conn, 'sqlite_schema', ('sql',), (('text',),), budget,
                                   where="type='index' AND tbl_name='task_results' AND name=?",
                                   args=(index,), maximum=1)) as indexes:
            found = next(indexes, None)
            if found is None or found[0] != ddl:
                raise AuditUnavailable('task_result_index_unavailable')
            _require(next(indexes, None) is None, 'initiator_audit_index_conflict')
    return _bounded_rows(conn, 'task_results', columns, types, budget,
                         where=where, args=args, selected_index=index)


def _compare_result(row: tuple, expected: ExpectedSession, budget: _ReadBudget) -> None:
    result, actor, _, status, raw = row[:5]
    budget.work(5)
    _require((result, actor, status) == (expected.result, expected.actor, expected.status),
             'initiator_audit_result_conflict')
    if raw is None:
        # A native result with no structured decision cannot authorize a
        # sequential command. Its prose summary is never command evidence.
        action = None
    else:
        budget.reserve(128 + 4 * len(raw))
        try:
            action = native_decision(raw.encode('utf-8'), budget).get('action')
        except _Unrecognized as exc:
            if expected.receipt_required or expected.command_digest is not None:
                raise HistoryRefusal('initiator_audit_command_conflict') from exc
            raise IncompleteWitness('legacy_decision_unclassified') from exc
    _require(action == expected.action, 'initiator_audit_command_conflict')
    if expected.command_digest is not None:
        _require(raw is not None, 'initiator_audit_command_missing')
        budget.reserve(256 + 4 * len(raw))
        _require(hashlib.sha256(raw.encode('utf-8')).hexdigest() == expected.command_digest,
                 'initiator_audit_command_conflict')


def compare_lifetime(conn: sqlite3.Connection, org: str, source: str,
                     graph: dict[str, list[dict]], witness: dict[str, ExpectedSession],
                     budget: _ReadBudget, *, pending: bool) -> None:
    """Compare the paid graph under C's SQL scope with the spent audit ledger."""
    waits = graph.get('workflow_seq_source_wait_sets', [])
    budget.work(len(waits))
    budget.reserve(128 + 8 * len(waits))
    addressed = [row for row in waits if row['source_task_id'] == source]
    if not addressed:
        raise IncompleteWitness('named_source_not_selected')
    _require(len(addressed) == 1 and addressed[0]['org_slug'] == org, 'initiator_audit_wait_conflict')
    wait_id = addressed[0]['id']
    budget.step()
    _require(selected_owner(conn, source, org) == ('seq_source_wait_set', wait_id, None),
             'initiator_audit_wait_conflict')

    pages: dict[str, list[str]] = {}
    for delivery in graph['workflow_seq_inbox_deliveries']:
        budget.step()
        if delivery['initiator_task_id'] != source:
            continue
        sid = delivery['session_id']
        expected = witness.get(sid)
        _require(expected is not None, 'initiator_audit_unexpected_delivery')
        # A delivered session can disappear before producing any result.
        _require(expected.actor == addressed[0]['source_principal'], 'initiator_identity_conflict')
        page = pages.get(sid)
        _require(len(page or ()) < len(expected.page), 'initiator_audit_delivery_conflict')
        # Pay for collecting and releasing the page entries and sort workspace.
        budget.reserve(128)
        budget.step()
        if page is None:
            page = pages[sid] = []
        page.append(delivery['notification_id'])
    for sid, expected in witness.items():
        budget.step()
        page = pages.pop(sid, None)
        if page is None:
            _require(not expected.page, 'initiator_audit_delivery_missing')
            continue
        # The graph preserves storage order. The delivered page uses key order.
        count = len(page)
        budget.work(count * count.bit_length())
        page.sort()
        for actual, key in zip(page, expected.page):
            budget.step()
            _require(actual == key, 'initiator_audit_delivery_conflict')
        _require(count == len(expected.page), 'initiator_audit_delivery_missing')

    receipts = {}
    for receipt in graph['workflow_seq_consumption_receipts']:
        budget.step()
        if receipt['initiator_task_id'] != source:
            continue
        expected = witness.get(receipt['session_id'])
        _require(expected is not None and expected.receipt_required
                 and (expected.result, expected.actor) == (receipt['result_id'], receipt['principal'])
                 and expected.result not in receipts, 'initiator_audit_unexpected_receipt')
        budget.reserve(128)
        receipts[expected.result] = receipt

    seen = set()
    with closing(_native_results(conn, source, budget, pending=pending)) as rows:
        for row in rows:
            result, _, sid = row[:3]
            expected = witness.get(sid)
            budget.step()
            _require(expected is not None and sid not in seen, 'initiator_audit_result_conflict')
            _compare_result(row, expected, budget)
            budget.reserve(128)
            seen.add(sid)
            receipt = receipts.pop(result, None)
            _require((receipt is not None) == expected.receipt_required, 'initiator_audit_receipt_conflict')
            if receipt is not None:
                budget.reserve(128 + 8 * len(expected.page))
                decision, saved = _receipt_value(conn, receipt, list(expected.page), budget)
                _validate_receipt_effects(conn, org, wait_id, receipt, decision, saved['effects'], budget,
                                          membership=_member_runs)
    for sid, expected in witness.items():
        budget.step()
        _require((sid in seen) == (expected.result is not None), 'initiator_audit_result_missing')
    _require(not receipts, 'initiator_audit_result_missing')
    budget.check()


def _selected(conn: sqlite3.Connection, org: str, source: str, sid: str,
              expected: ExpectedSession, budget: _ReadBudget) -> None:
    metadata, narrow = session_mode(conn, budget)
    if not narrow:
        raise AuditUnavailable('strict_selected_layout_unavailable')
    wait = _audience(conn, source, expected.actor, sid, budget, current=False, targeted=True)
    _require(wait['org_slug'] == org, 'initiator_audit_wait_conflict')
    with closing(_native_results(conn, source, budget, session=sid)) as rows:
        row = next(rows, None)
        _require((row is None) == (expected.result is None), 'initiator_audit_result_missing')
        if row is not None:
            _compare_result(row, expected, budget)
            _require(next(rows, None) is None, 'initiator_audit_result_conflict')
    receipts = _read_selected(conn, metadata, 'workflow_seq_consumption_receipts', budget,
                              'initiator_task_id=? AND session_id=?', (source, sid))
    _require(len(receipts) == int(expected.receipt_required), 'initiator_audit_receipt_conflict')
    if receipts:
        receipt = receipts[0]
        _require((receipt['result_id'], receipt['principal']) == (expected.result, expected.actor),
                 'initiator_audit_receipt_conflict')
    page = validate_session(conn, metadata, org, source, sid, budget,
                            result_id=expected.result if receipts else None, capture_page=True)
    budget.work(1 + len(expected.page))
    _require(page is not None and page.ordered_keys == expected.page, 'initiator_audit_delivery_conflict')
    if receipts:
        budget.reserve(128 + 8 * len(expected.page))
        decision, saved = _receipt_value(conn, receipts[0], list(expected.page), budget)
        _validate_receipt_effects(conn, org, wait['id'], receipts[0], decision, saved['effects'], budget)


def _read_witness(path: Path, budget: _ReadBudget) -> bytes:
    budget.reserve(_MAX_WITNESS + 257)
    with open(path, 'rb', opener=lambda name, flags: os.open(name, flags | os.O_NONBLOCK)) as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise IncompleteWitness('manifest_regular_file_required')
        return stream.read(_MAX_WITNESS + 1)


def _outcome(error: Exception) -> tuple[str, str]:
    if isinstance(error, AuditUnavailable):
        return 'unavailable', str(error)
    current = error
    while current is not None:
        if isinstance(current, ReadExhaustion):
            return 'incomplete', current.dimension
        current = current.__cause__
    if isinstance(error, IncompleteWitness):
        return 'incomplete', str(error)
    if isinstance(error, OSError):
        return 'unavailable', 'offline_file_unavailable'
    if isinstance(error, sqlite3.Error):
        code = getattr(error, 'sqlite_errorcode', 0) & 255
        unavailable = (sqlite3.SQLITE_CANTOPEN, sqlite3.SQLITE_PERM, sqlite3.SQLITE_READONLY)
        return ('unavailable' if code in unavailable else 'incomplete'), 'sqlite_read_refused'
    if type(error) is ValueError and error.args == ('workflow_seq_complete_layout_mismatch',):
        return 'unavailable', 'sequential_layout_unavailable'
    refusal = diagnostic(error)
    if refusal is not None:
        if refusal.cause == RefusalCause.HISTORY_INVALID:
            return 'integrity_failure', error.code if isinstance(error, HistoryRefusal) else refusal.cause.value
        return 'incomplete', refusal.cause.value
    return 'incomplete', 'unclassified_reader_failure'


def audit_task_copy(path: Path, *, org: str, source: str, capture: str, witness_path: Path,
                    session: str | None = None, deadline: float | None = None) -> dict:
    """Audit one supplied complete copy and one independently witnessed source."""
    from runtime.workflows.sequential_task_history import read_task_history

    cutoff = time.monotonic() + 5
    budget = _ReadBudget(deadline=cutoff if deadline is None else min(cutoff, deadline))
    report = {'task': source, 'scope': 'task' if session is None else 'selected'}
    conn = None
    cleanup = None
    try:
        budget.check()
        for value in (org, source, capture, *(() if session is None else (session,))):
            if not _text(value, budget):
                raise IncompleteWitness('audit_identity_invalid')
        raw = _read_witness(witness_path, budget)
        budget.check()
        witness = lifetime_witness(raw, org, source, capture, budget,
                                   coverage='complete' if session is None else 'selected')
        if session is not None and tuple(witness) != (session,):
            raise IncompleteWitness('selected_session_not_witnessed')
        budget.step()
        database = path.resolve(strict=True)
        if not database.is_file():
            raise AuditUnavailable('offline_copy_required')
        budget.step()
        conn = sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        with _sql_budget(conn, budget):
            budget.work(2)  # The owner owes both rollback and close even on refusal.
            for sql in ('PRAGMA query_only=ON', 'PRAGMA foreign_keys=ON'):
                budget.step()
                with closing(conn.execute(sql)):
                    pass
            for sql in ('PRAGMA query_only', 'PRAGMA foreign_keys'):
                budget.step()
                with closing(conn.execute(sql)) as cursor:
                    if cursor.fetchone()[0] != 1:
                        raise AuditUnavailable('offline_connection_contract')
            budget.step()
            with closing(conn.execute('BEGIN')):
                pass
            if session is None:
                history = read_task_history(conn, expected_org_slug=org, task_id=source,
                                            deadline=budget.deadline, audit=(witness, budget))
                if not history.layout.sequential:
                    raise AuditUnavailable('sequential_layout_unavailable')
                if not history.run_ids:
                    raise IncompleteWitness('named_source_not_selected')
                report['sessions'] = len(witness)
            else:
                _selected(conn, org, source, session, witness[session], budget)
                report['sessions'] = 1
        budget.check()
        outcome, reason = 'clean', 'complete'
    except (ValueError, OSError, sqlite3.Error) as exc:
        outcome, reason = _outcome(exc)
    finally:
        if conn is not None:
            try:
                conn.rollback()
            except sqlite3.Error:
                cleanup = 'rollback_failed'
            finally:
                try:
                    conn.close()
                except sqlite3.Error:
                    cleanup = cleanup or 'close_failed'
        if time.monotonic() >= budget.deadline:
            cleanup = cleanup or 'deadline_elapsed'
    if cleanup is not None:
        report['cleanup'] = cleanup
        if outcome == 'clean':
            outcome, reason = 'incomplete', cleanup
    report.update(outcome=outcome, reason=reason)
    return report
