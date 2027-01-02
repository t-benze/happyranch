"""Explicit human business close; never repairs native ownership or journals."""
from __future__ import annotations

import asyncio
from contextlib import AsyncExitStack, ExitStack, closing
from dataclasses import dataclass
import hashlib
import json
import re
import sqlite3
import time
from typing import Annotated, Any, Callable, Literal
import uuid

from pydantic import Field, StrictInt, StrictStr

from runtime.infrastructure.task_pause_controls import MAX_JOURNAL_BYTES, decode_journal
from runtime.workflows.sequential_contracts import Closed
from runtime.workflows.sequential_control import validate_control_write
from runtime.workflows.sequential_definition import _json, compile_generic_definition
from runtime.workflows.sequential_engine import _engine_rows, _identity
from runtime.workflows.sequential_history import _ReadBudget, _bytes, _decode, _native_rows, _sql_budget
from runtime.workflows.sequential_initiator import finish_cancel_and_wake_uncommitted

ACTION = 'sequential_never_launched_cancel_close'
KEY = r'[A-Za-z0-9._:-]{1,128}'
RUN = r'seq-run-[0-9a-f]{64}'


class CancelCloseError(ValueError):
    def __init__(self, code: str, status: int = 409) -> None:
        self.code, self.status = code, status
        super().__init__(code)


class _Replay(Exception):
    """Return a validated POST receipt only after rolling back the lease."""


def require(ok: bool, code: str, status: int = 409) -> None:
    if not ok:
        raise CancelCloseError(code, status)


class CancelCloseCommand(Closed):
    operation_key: Annotated[StrictStr, Field(pattern='^' + KEY + '$')]
    run_id: Annotated[StrictStr, Field(pattern='^' + RUN + '$')]
    expected_cas: Annotated[StrictInt, Field(ge=0)]


class CancelCloseReceipt(Closed):
    version: Literal[1]
    code: Literal['cancel_closed']
    committed: Literal[True]
    run_id: StrictStr
    visit_id: StrictStr
    task_id: StrictStr
    operation_key: StrictStr
    before_cas: StrictInt
    after_cas: StrictInt
    event_id: StrictStr
    state: Literal['finished']
    terminal_outcome: Literal['cancelled']
    journal_sha256: Annotated[StrictStr, Field(pattern='^[0-9a-f]{64}$')]
    native_cleanup: Literal['unresolved_unchanged']


@dataclass(frozen=True)
class HumanClose:
    """Canonical receipt fixed before the finish event, valid only in its writer."""

    writer: sqlite3.Connection
    capture: object
    run_id: str
    visit_id: str
    task_id: str
    event_id: str
    payload: bytes
    link: bytes

    def stage(self, conn: sqlite3.Connection, db: Any, capture: object, visit: dict,
              event: str, budget: _ReadBudget) -> None:
        require(conn is self.writer and conn.in_transaction and capture is self.capture
            and (visit['run_id'], visit['id'], visit['task_id'], visit['session_id'], event) ==
                (self.run_id, self.visit_id, self.task_id, None, self.event_id), 'history_conflict')
        require(_exists(conn, "SELECT 1 FROM workflow_seq_runs WHERE id=? AND last_event_id=? "
            "AND state='finished' AND terminal_outcome='cancelled'", (self.run_id, event), budget),
            'shutdown_unconfirmed')
        budget.reserve(48 * len(self.payload) + 512)
        db.insert_audit_log_uncommitted(self.task_id, 'founder', ACTION,
            _json(self.payload, 16384), canonical_payload=True)

    def verify(self, conn: sqlite3.Connection, budget: _ReadBudget) -> None:
        # Compare bytes in SQLite. Never materialize an unbounded replacement.
        require(conn is self.writer and conn.in_transaction, 'history_conflict')
        budget.reserve(512 + 2 * len(self.payload))
        with closing(conn.execute(
            "SELECT CASE WHEN a.task_id=? AND a.agent='founder' AND typeof(a.payload)='text' "
            "AND length(CAST(a.payload AS BLOB))=? THEN CAST(a.payload AS BLOB)=? END "
            "FROM workflow_seq_visits v CROSS JOIN audit_log a INDEXED BY idx_audit_log_task_id "
            "WHERE v.run_id=? AND a.task_id=v.task_id AND a.action=? LIMIT 2",
            (self.task_id, len(self.payload), self.payload, self.run_id, ACTION))) as cursor:
            matches = [row[0] for row in cursor]
        require(matches == [1], 'evidence_unavailable', 503)
        rows = _engine_rows(conn, 'workflow_seq_events', budget, 'id=?', (self.event_id,),
                            columns=('event_bytes',))
        require(len(rows) == 1 and _bytes(_decode(rows[0]['event_bytes'], budget).get('human')) == self.link,
                'evidence_unavailable', 503)


def _object(raw: bytes) -> dict:
    require(type(raw) is bytes and 0 < len(raw) <= 16384, 'invalid_request', 422)
    def unique(pairs: list) -> dict:
        result = {}
        for key, value in pairs:
            require(key not in result, 'invalid_request', 422)
            result[key] = value
        return result
    value = json.loads(raw.decode('utf8'), object_pairs_hook=unique)
    require(type(value) is dict, 'invalid_request', 422)
    return value


def parse_command(raw: bytes) -> CancelCloseCommand:
    try:
        command = CancelCloseCommand.model_validate(_object(raw))
        require(re.fullmatch(KEY, command.operation_key) is not None
            and re.fullmatch(RUN, command.run_id) is not None, 'invalid_request', 422)
        return command
    except (ValueError, TypeError, RecursionError):
        raise CancelCloseError('invalid_request', 422) from None


def _exists(conn: sqlite3.Connection, sql: str, args: tuple, budget: _ReadBudget) -> bool:
    budget.step()
    return conn.execute('SELECT EXISTS(' + sql + ')', args).fetchone()[0] == 1


def _receipt(conn: sqlite3.Connection, run: dict, key: str | None, command: CancelCloseCommand | None,
             budget: _ReadBudget) -> tuple[dict, int] | None:
    # Retained task/visit identities survive clearing the active cursor.
    with closing(conn.execute(
            "SELECT a.id,a.agent='founder',typeof(a.payload),length(CAST(a.payload AS BLOB)) "
            "FROM workflow_seq_visits v CROSS JOIN audit_log a INDEXED BY idx_audit_log_task_id "
            "WHERE v.run_id=? AND a.task_id=v.task_id AND a.action=? ORDER BY a.id LIMIT 129",
            (run['id'], ACTION))) as cursor:
        rows = []
        for row in cursor:
            budget.candidate()
            budget.reserve(512)
            rows.append(tuple(row))
    require(len(rows) <= 128, 'evidence_unavailable', 503)
    found, keys = None, set()
    for audit_id, founder, kind, size in rows:
        require(founder == 1 and kind == 'text' and type(size) is int and size <= 16384, 'evidence_unavailable', 503)
        budget.reserve(48 * size + 512)
        saved = _json(conn.execute('SELECT CAST(payload AS BLOB) FROM audit_log WHERE id=?',
            (audit_id,)).fetchone()[0], 16384)
        require(saved.keys() == {'command', 'response'}, 'evidence_unavailable', 503)
        require(type(saved.get('response')) is dict and type(saved['response'].get('version')) is int
            and saved['response'].get('committed') is True, 'evidence_unavailable', 503)
        try:
            prior = parse_command(_bytes(saved['command']))
            receipt = CancelCloseReceipt.model_validate(saved['response'], strict=True).model_dump()
        except ValueError:
            raise CancelCloseError('evidence_unavailable', 503) from None
        require(prior.run_id == run['id'] and prior.operation_key not in keys
            and receipt['run_id'] == run['id']
            and receipt['operation_key'] == prior.operation_key
            and receipt['before_cas'] == prior.expected_cas and receipt['after_cas'] == prior.expected_cas + 1
            and (run['state'], run['terminal_outcome'], run['cas'], run['last_event_id']) ==
                ('finished', 'cancelled', receipt['after_cas'], receipt['event_id']), 'evidence_unavailable', 503)
        links = conn.execute('SELECT 1 FROM workflow_seq_visits v JOIN workflow_seq_events e ON e.run_id=v.run_id '
            "JOIN audit_log a ON a.task_id=v.task_id "
            "WHERE v.id=? AND v.run_id=? AND v.task_id=? AND v.state='cancelled' AND v.selected=0 "
            "AND e.id=? AND e.kind='cancellation_finished' AND a.id=?", (receipt['visit_id'], run['id'],
                receipt['task_id'], receipt['event_id'], audit_id)).fetchone()
        require(links is not None, 'evidence_unavailable', 503)
        keys.add(prior.operation_key)
        if key is None or prior.operation_key == key:
            require(command is None or prior == command, 'operation_key_conflict')
            found = receipt, audit_id
    require(len(keys) <= 1, 'evidence_unavailable', 503)
    return found


def _root(conn: sqlite3.Connection, task: dict, budget: _ReadBudget) -> str:
    root, seen = task, set()
    while root['parent_task_id'] is not None:
        budget.step()
        require(root['id'] not in seen and len(seen) < 1024, 'history_conflict')
        seen.add(root['id'])
        parents = _native_rows(conn, 'tasks', ('id', 'parent_task_id'),
            (('text',), ('text', 'null')), root['parent_task_id'], budget)
        require(len(parents) == 1, 'history_conflict')
        root = dict(id=parents[0][0], parent_task_id=parents[0][1])
    return root['id']


def _journal(conn: sqlite3.Connection, org_slug: str, task: dict, root: str, budget: _ReadBudget,
             *, retired_owner: str | None = None) -> tuple[str, int]:
    from runtime.infrastructure.task_pause_journal import read_journal, sharing_journal
    shared = sharing_journal(conn, budget)
    if shared:
        acquired = read_journal(conn, root, budget)
        require(acquired is not None, 'evidence_unavailable', 503)
        raw, journal = acquired
        generation, held, version = conn.execute('SELECT generation,held,schema_version '
            'FROM task_pause_controls WHERE root_task_id=?', (root,)).fetchone()
    else:
        size = conn.execute('SELECT typeof(admission_journal_json),length(CAST(admission_journal_json AS BLOB)) '
            'FROM task_pause_controls WHERE root_task_id=?', (root,)).fetchone()
        require(size is not None and size[0] == 'text' and size[1] <= MAX_JOURNAL_BYTES, 'evidence_unavailable', 503)
        budget.reserve(48 * size[1] + 512)
        raw, generation, held, version = conn.execute('SELECT admission_journal_json,generation,held,schema_version FROM task_pause_controls '
            'WHERE root_task_id=?', (root,)).fetchone()
        journal = decode_journal(raw)
    require(version == 1 and type(generation) is int and generation >= 0
        and held == generation % 2, 'evidence_unavailable', 503)
    for entry in journal['entries']:
        budget.step()
        require(entry['org'] == org_slug and entry['root_task_id'] == root
            and entry['generation'] <= generation, 'evidence_unavailable', 503)
        if retired_owner is not None:
            from runtime.workflows.sequential_cancel_clock import _digest
            require(entry['task_id'] != task['id'] and _digest([entry['id'], entry['session_id']]) != retired_owner,
                    'journal_launch_evidence')
        if entry['task_id'] != task['id']:
            continue
        context = entry['context']
        require(entry['phase'] not in ('possible_launch', 'running', 'result_processing', 'action_started')
            and entry['started_at'] is None and entry['captured_generation'] is None
            and not {'recovery_return', 'job_submission'}.intersection(context), 'journal_launch_evidence')
        for audit_id in context.get('audit_ids', []):
            budget.step()
            audit = conn.execute('SELECT task_id,action FROM audit_log WHERE id=?', (audit_id,)).fetchone()
            require(audit is not None and audit[0] == task['id'], 'evidence_unavailable', 503)
            require(not (audit[1] in ('session_start', 'authority_policy_session_binding',
                'authority_policy_selector_session_binding', 'task_native_launch_boundary')
                or audit[1].startswith('repository_preparation')), 'journal_launch_evidence')
    return hashlib.sha256(raw.encode()).hexdigest(), generation


def _proof(conn: sqlite3.Connection, org_slug: str, run: dict, command: CancelCloseCommand,
           budget: _ReadBudget) -> tuple[dict, dict, str, str, int]:
    require(run['engine_version'] == 2, 'unsupported_engine', 422)
    require(run['state'] != 'finished', 'already_closed')
    require((run['state'], run['progress'], run['terminal_outcome']) ==
        ('running', 'cancelling', None), 'run_not_cancelling')
    require(run['cas'] == command.expected_cas, 'stale_state')
    visits = _engine_rows(conn, 'workflow_seq_visits', budget, 'run_id=? AND id=?',
        (run['id'], run['active_visit_id']))
    require(len(visits) == 1 and (visits[0]['selected'], visits[0]['state'], visits[0]['session_id']) ==
        (1, 'queued', None), 'visit_not_never_bound')
    visit = visits[0]
    task = _no_admission(conn, visit, budget)
    root = _root(conn, task, budget)
    digest, generation = _journal(conn, org_slug, task, root, budget)
    return visit, task, root, digest, generation


def _no_admission(conn: sqlite3.Connection, visit: dict, budget: _ReadBudget) -> dict:
    task = _unadmitted_task(conn, visit, budget)
    require(not _exists(conn, "SELECT 1 FROM audit_log WHERE task_id=? AND substr(action,1,22)='repository_preparation'",
                        (task['id'],), budget), 'preparation_audit_present')
    return task


def _unadmitted_task(conn: sqlite3.Connection, visit: dict, budget: _ReadBudget) -> dict:
    columns = ('id', 'parent_task_id', 'status', 'cancelled_at', 'completed_at', 'assigned_agent',
               'current_session_id', 'executor_pid', 'orchestration_step_count')
    text, optional = ('text',), ('text', 'null')
    tasks = _native_rows(conn, 'tasks', columns, (text, optional, text, optional, optional,
        text, optional, ('integer', 'null'), ('integer',)), visit['task_id'], budget)
    require(len(tasks) == 1, 'history_conflict')
    task, tid = dict(zip(columns, tasks[0], strict=True)), visit['task_id']
    require(task['assigned_agent'] == visit['principal'], 'history_conflict')
    require(task['status'] == 'cancelled' and task['cancelled_at'] is not None
        and task['completed_at'] is None, 'visit_task_not_cancelled')
    require(not _exists(conn, "SELECT 1 FROM audit_log WHERE task_id=? AND action='session_start'", (tid,), budget),
        'session_start_present')
    require(task['current_session_id'] is None and task['executor_pid'] is None
        and task['orchestration_step_count'] == 0
        and not _exists(conn, 'SELECT 1 FROM authority_policy_v2_session_bindings WHERE root_task_id=?', (tid,), budget)
        and not _exists(conn, "SELECT 1 FROM audit_log WHERE task_id=? AND action IN "
            "('authority_policy_session_binding','authority_policy_selector_session_binding')", (tid,), budget),
        'executor_admission_present')
    for query, args, code in (
        ('SELECT 1 FROM jobs WHERE task_id=?', (tid,), 'job_present'),
        ("SELECT 1 FROM audit_log WHERE task_id=? AND action='task_native_launch_boundary'", (tid,), 'launch_boundary_present'),
        ('SELECT 1 FROM workflow_seq_evidence WHERE visit_id=? OR task_id=?', (visit['id'], tid), 'workflow_evidence_present'),
        ('SELECT 1 FROM task_results WHERE task_id=?', (tid,), 'callback_result_present'),
    ):
        require(not _exists(conn, query, args, budget), code)
    require(all(visit[k] is None for k in ('result_id', 'result_bytes', 'result_digest',
        'verified_checks_bytes', 'generic_checks_bytes')), 'callback_result_present')
    require(not _exists(conn, 'SELECT 1 FROM workflow_seq_outputs WHERE visit_id=? OR task_id=?',
        (visit['id'], tid), budget), 'workflow_output_present')
    require(not _exists(conn, 'SELECT 1 FROM workflow_seq_events WHERE source_visit_id=? OR source_result_id IN '
        '(SELECT id FROM task_results WHERE task_id=?)', (visit['id'], tid), budget), 'workflow_result_event_present')
    return task


def _human_link(conn: sqlite3.Connection, run: dict, visit: dict, task: dict, root: str,
                command: dict, payload: bytes, generation: int, authority: dict,
                fence: dict, bracket: dict, budget: _ReadBudget) -> bytes:
    from runtime.workflows.sequential_cancel_clock import _digest, _INTERVAL_US
    members = _engine_rows(conn, 'workflow_seq_source_memberships', budget, 'run_id=?', (run['id'],))
    budget.reserve(16384 + 2 * len(payload))
    anchor = bracket['upper'] or bracket['lower']
    require(anchor['utc_us'] is not None and 'confirmed' not in bracket
            and bracket.get('elapsed', {}).get('spent_us', 0) < _INTERVAL_US, 'shutdown_unconfirmed')
    owner = _digest([run['org_slug'], run['id'], run['definition_id'], run['settings_id'],
        run['assignment_snapshot_digest'], run['source_task_id'], run['source_principal'], members,
        visit['id'], visit['assignment_id'], visit['principal'], task, root, generation, authority])
    raw = _bytes(dict(version=1, command=_digest(command), audit=hashlib.sha256(payload).hexdigest(),
        owner=owner, generation=generation, authority=authority, fence=fence['id'], prior=fence['event_digest'],
        clock=_digest(bracket), uncertain=bracket['upper'] is None,
        cutoff_utc_us=anchor['utc_us'] + _INTERVAL_US, rule='strict_precommit'))
    require(len(raw) <= 2048, 'evidence_unavailable', 503)
    return raw


def validate_human_close(conn: sqlite3.Connection, run: dict, visit: dict, event: dict,
                         body: dict, bracket: dict | None, budget: _ReadBudget) -> None:
    """Verify both directions. Never replace historical journal bytes with today's."""
    from runtime.workflows.sequential_history import _require
    from runtime.workflows.sequential_refusals import HistoryRefusal
    conflict = 'human_close_conflict'
    try:
        match = _receipt(conn, run, None, None, budget)
        if bracket is None:
            # Pre-deadline terminal history can have a v1 audit or an engine close.
            _require('human' not in body, conflict)
            return
        _require(match is not None and type(body.get('human')) is dict and visit['session_id'] is None,
                 conflict)
        receipt, audit = match
        link = body['human']
        generation, authority = link.get('generation'), link.get('authority')
        _require(type(generation) is int and generation >= 0 and type(authority) is dict
            and authority.keys() == {'generation', 'digest'} and type(authority['generation']) is int
            and authority['generation'] >= 0 and type(authority['digest']) is str
            and re.fullmatch('[0-9a-f]{64}', authority['digest']) is not None, conflict)
        command = dict(run_id=run['id'], operation_key=receipt['operation_key'], expected_cas=run['cas'] - 1)
        payload = _bytes(dict(command=command, response=receipt))
        _require(receipt['visit_id'] == visit['id'] and receipt['task_id'] == visit['task_id']
            and event['id'] == _identity('event', run['id'], str(run['event_count']))
            and event['source_visit_id'] is None and event['source_result_id'] is None
            and event['operation_key'] == 'cancel-finished-' + str(command['expected_cas'])
            and body['visit_id'] == visit['id'] and body['closure'] == dict(kind='never_launched', result_id=None)
            and body.keys() == {'format', 'kind', 'run_id', 'sequence', 'operation_key', 'prior_digest',
                                'visit_id', 'closure', 'human'}, conflict)
        task = _no_admission(conn, visit, budget)
        root = _root(conn, task, budget)
        _require(_exists(conn, 'SELECT 1 FROM task_pause_controls WHERE root_task_id=? AND generation>=?',
                         (root, generation), budget), conflict)
        from runtime.workflows.sequential_cancel_clock import _fence, _link, _OBSERVED
        key = _identity('event', run['id'], str(run['event_count'] - 1))
        fence, observed = _fence(conn, run, visit, key, budget)
        clock = _link(fence, bracket, budget)
        if bracket['upper'] is not None:
            _require(_exists(conn, 'SELECT 1 FROM audit_log WHERE task_id=(SELECT task_id FROM audit_log WHERE id=?) '
                'AND action=? AND id>? AND id<?', (clock['batch'], _OBSERVED, clock['intent'], audit), budget), conflict)
        _require(observed == bracket and fence['event_digest'] == event['prior_digest']
            and audit > max(clock['intent'], bracket.get('elapsed', {}).get('receipt', 0))
            and _bytes(link) == _human_link(conn, run, visit, task, root, command, payload,
                generation, authority, fence, bracket, budget), conflict)
        from runtime.workflows.sequential_cancel_clock import _drain_row
        from runtime.workflows.sequential_cancel_prepared import drain_record
        saved = _drain_row(conn, visit, budget)
        if saved is not None:
            _require(saved[1] == drain_record(conn, run, visit, clock, budget, audit, before=saved[0]),
                     'cancellation_clock_conflict')
    except CancelCloseError as exc:
        raise HistoryRefusal(conflict) from exc


def close_uncommitted(org: Any, conn: sqlite3.Connection, capture: Any, *, run_id: str,
                      key: str, command: CancelCloseCommand | None, budget: _ReadBudget) -> tuple[dict, bool]:
    """Caller owns the authority writer/read snapshot; no native settlement."""
    runs = _engine_rows(conn, 'workflow_seq_runs', budget, 'id=? AND org_slug=?', (run_id, org.slug))
    require(len(runs) == 1, 'run_not_found', 404)
    run = runs[0]
    replay = _receipt(conn, run, key, command, budget)
    if replay is not None or (run['engine_version'] == 2 and (command is None or run['state'] == 'finished')):
        validate_control_write(conn, org_slug=org.slug, deadline=budget.deadline,
            run_ids=frozenset((run_id,)), source_ids=frozenset((run['source_task_id'],)))
    if replay is not None:
        return replay[0], False
    require(command is not None, 'operation_not_found', 404)
    visit, task, root, digest, generation = _proof(conn, org.slug, run, command, budget)
    validate_control_write(conn, org_slug=org.slug, deadline=budget.deadline,
        run_ids=frozenset((run_id,)), source_ids=frozenset((run['source_task_id'],)))
    pins = _engine_rows(conn, 'workflow_seq_definitions', budget, 'id=?', (run['definition_id'],))
    require(len(pins) == 1, 'history_conflict')
    compiled = compile_generic_definition(pins[0]['definition_bytes'], source_digest=pins[0]['source_digest'])
    from runtime.workflows.sequential_cancel_clock import _fence
    from runtime.workflows.sequential_run_read_set import cancellation_clock
    fence, bracket = _fence(conn, run, visit, run['last_event_id'], budget, recover=True)
    clock = cancellation_clock(conn)
    require(bool(bracket) and 'confirmed' not in bracket and clock.human_deadline is None,
        'evidence_unavailable', 503)
    clock.human_deadline = bracket
    event_id = _identity('event', run_id, str(run['event_count'] + 1))
    receipt = CancelCloseReceipt(version=1, code='cancel_closed', committed=True, run_id=run_id,
        visit_id=visit['id'], task_id=visit['task_id'], operation_key=key, before_cas=run['cas'],
        after_cas=run['cas'] + 1, event_id=event_id, state='finished', terminal_outcome='cancelled',
        journal_sha256=digest, native_cleanup='unresolved_unchanged').model_dump()
    payload = _bytes(dict(command=command.model_dump(), response=receipt))
    authority = dict(generation=capture.ready.generation, digest=capture.ready.snapshot_digest)
    link = _human_link(conn, run, visit, task, root, command.model_dump(), payload, generation,
                       authority, fence, bracket, budget)
    human = HumanClose(conn, capture, run_id, visit['id'], visit['task_id'], event_id, payload, link)
    actual = finish_cancel_and_wake_uncommitted(conn, org.db, org_slug=org.slug, run=run,
        compiled=compiled, authority=org.workflow_authority, capture=capture, human=human)
    # A fresh command must never turn an expired finish into a human
    # success receipt. Refusal rolls the whole tentative transaction back.
    outcome = _engine_rows(conn, 'workflow_seq_runs', budget, 'id=?', (run_id,), columns=('terminal_outcome',))
    require(outcome == [dict(terminal_outcome='cancelled')], 'shutdown_unconfirmed')
    require(actual == event_id, 'history_conflict')
    validate_control_write(conn, org_slug=org.slug, deadline=budget.deadline,
        run_ids=frozenset((run_id,)), source_ids=frozenset((run['source_task_id'],)))
    human.verify(conn, budget)
    require(_bytes(dict(command=command.model_dump(), response=receipt)) == human.payload, 'history_conflict')
    budget.check()
    return receipt, True


async def operation(org: Any, *, run_id: str, key: str, command: CancelCloseCommand | None,
                    revalidate: Callable[[], None]) -> dict:
    """Same authority components/order; immediate synchronous lock refusal."""
    require(re.fullmatch(RUN, run_id) is not None and re.fullmatch(KEY, key) is not None, 'invalid_request', 422)
    deadline = time.monotonic() + 5.0
    authority = org.workflow_authority
    capture = authority.capture_admission()
    budget = _ReadBudget(deadline=deadline)
    async with AsyncExitStack() as async_stack:
        for lock in (authority._async_writer_lock, org.teams_lock, org.db_lock):
            try:
                await asyncio.wait_for(lock.acquire(), timeout=max(0.001, deadline - time.monotonic()))
            except TimeoutError:
                raise CancelCloseError('control_unavailable', 503) from None
            async_stack.callback(lock.release)
        with ExitStack() as fences:
            for name in capture.profile_names:
                fences.enter_context(authority._profile_coordinator.profile_read(name))
                authority._profile_coordinator._assert_no_active_operation(name)
            for lock in (authority._publisher_lock, org.db._lock):
                require(time.monotonic() < deadline and lock.acquire(blocking=False), 'control_unavailable', 503)
                fences.callback(lock.release)
            require(not org.db._conn.in_transaction, 'control_unavailable', 503)
            revalidate()
            if command is None:
                with org.db.coherent_read_view() as conn, _sql_budget(conn, budget):
                    receipt, _ = close_uncommitted(org, conn, capture, run_id=run_id, key=key, command=None, budget=budget)
                    return receipt
            owner = 'workflow-admission:' + uuid.uuid4().hex
            try:
                with authority._admission_transaction() as conn:
                    with _sql_budget(conn, budget):
                        authority._acquire_lease(owner, writer=conn)
                        authority._validate_admission_uncommitted(conn, capture)
                        revalidate()
                        receipt, fresh = close_uncommitted(org, conn, capture, run_id=run_id,
                            key=key, command=command, budget=budget)
                        authority._release_lease(owner, writer=conn)
                    if not fresh:
                        raise _Replay(receipt)
            except _Replay as replay:
                return replay.args[0]
            return receipt
