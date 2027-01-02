"""Sequential native consumer and addressed document/Coding composition.

Native summaries retain the carrier. Only a post-outer current-authority writer
may supply explicit bytes to U3c. Claims never issue domain/access witnesses.
"""
from __future__ import annotations

from runtime.workflows.sequential_display import run_display

from runtime.org_secrets.content import admit, workflow_content, callback_content, command_scope
from runtime.org_secrets.names import SecretError

import asyncio
import base64
import binascii
import hashlib
import json
import re
import sqlite3
import time
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from datetime import datetime, timezone
from typing import Any, get_args

from runtime.infrastructure.database import completion_result_payload_matches
from runtime.infrastructure.workflow_task_ownership import selected_owner
from runtime.models import TaskRecord
from runtime.platform.session_backend import CleanupStatus, TerminalReason
from runtime.workflows.authority import WorkflowAuthorityError
from runtime.workflows.sequential_contracts import Check, NextEdge, SETTLEMENT_CHECK, TerminalEdge
from runtime.workflows.sequential_definition import CompiledDefinition, _json, compile_definition, parse_result, parse_start, parse_transition
from runtime.workflows.sequential_engine import (
    SequentialRefusal, _bound_agents, _engine_rows, accept_result_uncommitted, check_evidence_size,
    check_output_size, return_uncommitted, transition_uncommitted,
)
from runtime.workflows.sequential_document_access import (
    authorize_document_input, build_document_witness, document_binding_context,
    document_only, document_supplement,
)
from runtime.workflows.sequential_history import _ReadBudget, _bytes, _selection, _sql_budget
from runtime.workflows.sequential_run_validation import validate_selected_run_uncommitted
from runtime.workflows.sequential_business_hold import BusinessHoldCause, hold_body, hold_id
from runtime.workflows.sequential_coding_output import (
    authorize_coding_input, build_coding_witness, coding_assessment_supplement, coding_binding_context, coding_graph, coding_supplement,
)

CARRIER_LIMIT = 1414488
CARRIER_METADATA_LIMIT = 16384
_SUCCESS = ('produced', 'APPROVE', 'PASS', 'merged')
_TOKEN = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}', re.ASCII)
_DIGEST = re.compile(r'[0-9a-f]{64}', re.ASCII)
_RESULT_COLUMNS = ('id', 'task_id', 'agent', 'session_id', 'status', 'output_summary',
                   'decision_json', 'confidence_score', 'risks_flagged', 'output_dir',
                   'waiting_on_job_ids', 'verdict', 'local_ci')


def _check(value: bool, code: str = 'sequential_carrier_identity_conflict') -> None:
    if not value:
        raise SequentialRefusal(code)


def _unique(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        _check(key not in result, 'sequential_carrier_invalid')
        result[key] = value
    return result


def _no_number(value: str) -> None:
    raise SequentialRefusal('sequential_carrier_invalid')


def _carrier(summary: str, *, contract: str, checks: tuple[str, ...],
             status: str, verdict: str | None) -> tuple[dict, bytes]:
    """Transport decode -> imported ACTUAL-byte gate -> domain decode/hash.

    Base64 characters are not JSON nodes. Never feed this wrapper to a retained
    full-reader decoder or to parse_result's independent 64KiB envelope parser.
    """
    invalid = 'sequential_carrier_invalid'
    try:
        _check(type(summary) is str, invalid)
        _check(len(summary) <= CARRIER_LIMIT, 'sequential_carrier_limit_exceeded')
        raw = summary.encode('utf8')
        _check(len(raw) <= CARRIER_LIMIT, 'sequential_carrier_limit_exceeded')
        depth = 0
        quoted = escaped = False
        containers = 0
        for byte in raw:
            if quoted:
                if escaped:
                    escaped = False
                elif byte == 92:
                    escaped = True
                elif byte == 34:
                    quoted = False
            elif byte == 34:
                quoted = True
            elif byte in (91, 123):
                depth += 1
                containers += 1
                _check(depth <= 4 and containers <= 11, invalid)
            elif byte in (93, 125):
                depth -= 1
                _check(depth >= 0, invalid)
        value = json.loads(raw.decode('utf8'), object_pairs_hook=_unique,
                           parse_int=_no_number, parse_float=_no_number, parse_constant=_no_number)
        _check(type(value) is dict and value.keys() == {
            'format', 'outcome', 'content_base64', 'findings', 'capability_claims'}, invalid)
        _check(value['format'] == 'workflow-sequential-callback@1'
               and type(value['outcome']) is str and _TOKEN.fullmatch(value['outcome']) is not None
               and type(value['content_base64']) is str, invalid)
        findings, claims = value['findings'], value['capability_claims']
        _check(type(findings) is list and len(findings) <= 32
               and type(claims) is list and len(claims) <= 8, invalid)
        for text in findings:
            _check(type(text) is str and bool(text.strip()) and '\x00' not in text
                   and len(text.encode('utf8')) <= CARRIER_METADATA_LIMIT, invalid)
        declared = []
        for claim in claims:
            _check(type(claim) is dict and claim.keys() == {'check', 'evidence_digest'}, invalid)
            _check(type(claim['check']) is str and claim['check'] in get_args(Check)
                   and type(claim['evidence_digest']) is str
                   and _DIGEST.fullmatch(claim['evidence_digest']) is not None, invalid)
            declared.append(claim['check'])
        _check(len(set(declared)) == len(declared)
               and declared == [check for check in checks if check in declared], invalid)
        metadata = _bytes({**value, 'content_base64': ''})
        _check(len(metadata) <= CARRIER_METADATA_LIMIT, 'sequential_carrier_limit_exceeded')
        _check(_bytes(value) == raw, invalid)
        content = base64.b64decode(value['content_base64'], validate=True)
        _check(base64.b64encode(content).decode('ascii') == value['content_base64'], invalid)
        check_output_size(contract, content)  # Must precede any domain decoding/hash/INSERT.
        success = value['outcome'] in _SUCCESS
        _check(status in ('completed', 'failed', 'blocked')
               and (status == 'completed' or not success)
               and (verdict is None or verdict == value['outcome']), invalid)
        _check(bool(content) if success else not content and bool(findings) and not claims, invalid)
        if success:
            content.decode('utf8', errors='strict') if contract == 'immutable-document@1' else _json(content, 49152)
        return value, content
    except SequentialRefusal:
        raise
    except (ValueError, TypeError, UnicodeError, RecursionError, binascii.Error):
        raise SequentialRefusal(invalid) from None


def _native_metadata(task_id: str, agent: str, session_id: str, payload: dict) -> int:
    # Bound encoding work before constructing the aggregate canonical buffer.
    pending = [task_id, agent, session_id, {key: value for key, value in payload.items() if key != 'output_summary'}]
    minimum = 0
    while pending:
        value = pending.pop()
        minimum += 1
        if type(value) is str:
            _check(len(value) <= CARRIER_METADATA_LIMIT, 'sequential_carrier_limit_exceeded')
            try:
                minimum += len(value.encode('utf8')) + 2
            except UnicodeError:
                raise SequentialRefusal('sequential_carrier_invalid') from None
        elif type(value) is dict:
            _check(len(value) <= CARRIER_METADATA_LIMIT, 'sequential_carrier_limit_exceeded')
            pending.extend(value.keys())
            pending.extend(value.values())
        elif type(value) in (list, tuple):
            _check(len(value) <= CARRIER_METADATA_LIMIT, 'sequential_carrier_limit_exceeded')
            pending.extend(value)
        _check(minimum <= CARRIER_METADATA_LIMIT, 'sequential_carrier_limit_exceeded')
    try:
        persisted = {key: value for key, value in payload.items() if key != 'output_summary'}
        for key in ('risks_flagged', 'waiting_on_job_ids'):
            if persisted.get(key) is not None:
                persisted[key] = json.dumps(persisted[key])  # Exact native cell serialization.
        size = len(_bytes(dict(task_id=task_id, agent=agent, session_id=session_id, **persisted)))
    except (ValueError, TypeError, UnicodeError):
        raise SequentialRefusal('sequential_carrier_invalid') from None
    _check(size <= CARRIER_METADATA_LIMIT, 'sequential_carrier_limit_exceeded')
    return size


def _native_result(conn: sqlite3.Connection, result_id: int) -> dict:
    """Only the original PK, with scalar type/raw byte preflight before exposure."""
    _check(type(result_id) is int and result_id > 0)
    scalar = ','.join(f'typeof({column}),length(CAST({column} AS BLOB))' for column in _RESULT_COLUMNS)
    sizes = conn.execute('SELECT ' + scalar + ' FROM task_results WHERE id=?', (result_id,)).fetchone()
    _check(sizes is not None)
    for column, kind, size in zip(_RESULT_COLUMNS, sizes[::2], sizes[1::2], strict=True):
        allowed = ('integer',) if column in ('id', 'confidence_score') else ('text', 'null')
        limit = CARRIER_LIMIT if column == 'output_summary' else CARRIER_METADATA_LIMIT
        _check(kind in allowed and (kind == 'null' or type(size) is int and size <= limit))
    row = conn.execute('SELECT ' + ','.join(_RESULT_COLUMNS) + ' FROM task_results WHERE id=?', (result_id,)).fetchone()
    _check(row is not None)
    result = dict(zip(_RESULT_COLUMNS, row, strict=True))
    _check(type(result['output_summary']) is str)
    return result


def _native_task(conn: sqlite3.Connection, task_id: str) -> dict:
    columns = ('assigned_agent', 'current_session_id', 'status', 'cancelled_at', 'completed_at')
    scalar = ','.join(f'typeof({column}),length(CAST({column} AS BLOB))' for column in columns)
    sizes = conn.execute('SELECT ' + scalar + ' FROM tasks WHERE id=?', (task_id,)).fetchone()
    _check(sizes is not None and all(kind in ('text', 'null') and
        (kind == 'null' or type(size) is int and size <= CARRIER_METADATA_LIMIT)
        for kind, size in zip(sizes[::2], sizes[1::2], strict=True)))
    row = conn.execute('SELECT ' + ','.join(columns) + ' FROM tasks WHERE id=?', (task_id,)).fetchone()
    _check(row is not None)
    return dict(zip(columns, row, strict=True))


def _cancelled(conn: sqlite3.Connection, run: dict, visit: dict) -> bool:
    if run.get('engine_version', 1) == 2 and _native_task(conn, run['source_task_id'])['status'] in ('failed', 'cancelled', 'superseded'):
        return True
    return run['state'] == 'cancelled' or any(
        task['cancelled_at'] is not None or task['status'] == 'cancelled'
        for task in (_native_task(conn, key) for key in
            (run['source_task_id'], run['carrier_task_id'], visit['task_id'])))


def _discover_result(conn: sqlite3.Connection, visit: dict) -> dict | None:
    if visit.get('engine_version', 1) == 2:
        from runtime.workflows.sequential_jobs import discover_result
        run = dict(conn.execute('SELECT * FROM workflow_seq_runs WHERE id=?', (visit['run_id'],)).fetchone())
        return discover_result(conn, run, visit)
    # idx_cleanup_results_task_agent_id already owns this bounded discovery.
    ids = conn.execute('SELECT id FROM task_results WHERE task_id=? AND agent=? ORDER BY id DESC LIMIT 2',
                       (visit['task_id'], visit['principal'])).fetchall()
    _check(len(ids) <= 1)
    if not ids:
        return None
    result = _native_result(conn, ids[0][0])
    _check((result['task_id'], result['agent'], result['session_id']) ==
           (visit['task_id'], visit['principal'], visit['session_id']))
    return result


def _callback_identity(result: dict | None) -> dict | None:
    if result is None:
        return None
    return dict(task_id=result['task_id'], principal=result['agent'], session_id=result['session_id'],
                result_id=result['id'], status=result['status'],
                carrier_digest=hashlib.sha256(result['output_summary'].encode('utf8')).hexdigest())


def _evidence_id(run_id: str, visit_id: str | None, kind: str) -> str:
    return hashlib.sha256(_bytes(dict(format='workflow-sequential-evidence-id@1',
        run_id=run_id, visit_id=visit_id, kind=kind))).hexdigest()


def _evidence(conn: sqlite3.Connection, run_id: str, visit_id: str | None, kind: str,
              body: dict | None = None) -> dict | None:
    key = _evidence_id(run_id, visit_id, kind)
    size = conn.execute('SELECT typeof(evidence_bytes),length(CAST(evidence_bytes AS BLOB)) '
                        'FROM workflow_seq_evidence WHERE id=?', (key,)).fetchone()
    if size is not None:
        _check(size[0] == 'blob' and type(size[1]) is int and size[1] <= 16384)
        row = conn.execute('SELECT run_id,visit_id,kind,task_id,principal,session_id,result_id,evidence_bytes,evidence_digest '
                           'FROM workflow_seq_evidence WHERE id=?', (key,)).fetchone()
        _check(tuple(row[:7]) == (run_id, visit_id, kind, None, None, None, None))
        raw = row[7]
        check_evidence_size(raw)
        _check(hashlib.sha256(raw).hexdigest() == row[8])
        value = _json(raw, 16384)
        _check(body is None or raw == _bytes(body))
        return value
    if body is None:
        return None
    raw = _bytes(body)
    check_evidence_size(raw)
    conn.execute('INSERT INTO workflow_seq_evidence(id,run_id,visit_id,kind,evidence_bytes,evidence_digest) '
                 'VALUES(?,?,?,?,?,?)', (key, run_id, visit_id, kind, raw, hashlib.sha256(raw).hexdigest()))
    return body


class SequentialDispatcher:
    """Native ports; Coding declaration provenance does not prove remote effects."""

    def __init__(self, org: Any) -> None:
        self.org = org
        self._queue_live: dict[str, dict] = {}
        self._launch_failure_owners: dict[str, Any] = {}

    @contextmanager
    def _writer(self) -> Iterator[sqlite3.Connection]:
        from runtime.daemon.coding_startup_validation import require_ready
        require_ready(self.org.db)
        with self.org.db._lock:
            conn = self.org.db._conn
            _check(not conn.in_transaction)
            conn.execute('BEGIN IMMEDIATE')
            try:
                from runtime.workflows.sequential_run_read_set import run_read_scope
                with run_read_scope(conn):
                    yield conn
                conn.commit()
            except BaseException:
                conn.rollback()
                raise

    @contextmanager
    def _reader(self) -> Iterator[sqlite3.Connection]:
        with self.org.db._lock:
            conn = self.org.db._conn
            own = not conn.in_transaction
            if own:
                conn.execute('BEGIN')
            try:
                yield conn
            finally:
                if own:
                    conn.rollback()  # Read-only snapshot; never commits business data.

    def _on_loop(self, coroutine: Any) -> Any:
        loop = self.org.orchestrator._main_loop
        if loop is None or not loop.is_running():
            coroutine.close()
            raise SequentialRefusal('sequential_host_unavailable')
        return asyncio.run_coroutine_threadsafe(coroutine, loop).result()

    def _entry(self, conn: sqlite3.Connection, task_id: str, *, budget: _ReadBudget | None = None) -> tuple[dict, dict, CompiledDefinition]:
        kind, visit_id, _ = selected_owner(conn, task_id, self.org.slug)
        _check(kind == 'seq_visit')
        budget = _ReadBudget() if budget is None else budget
        with _sql_budget(conn, budget):
            visits = _engine_rows(conn, 'workflow_seq_visits', budget, 'id=?', (visit_id,))
            _check(len(visits) == 1)
            visit = visits[0]
            runs = _engine_rows(conn, 'workflow_seq_runs', budget, 'id=?', (visit['run_id'],))
            _check(len(runs) == 1 and runs[0]['org_slug'] == self.org.slug and visit['task_id'] == task_id)
            run = runs[0]
            native = _native_task(conn, task_id)
            _check((native['assigned_agent'], native['current_session_id']) == (visit['principal'], visit['session_id']))
            definitions = _engine_rows(conn, 'workflow_seq_definitions', budget, 'id=?', (run['definition_id'],))
            _check(len(definitions) == 1)
            definition = definitions[0]
            from runtime.workflows.sequential_definition import parse_generic_start
            if run.get('engine_version', 1) == 2:
                from runtime.workflows.sequential_history import _definitions
                compiled = _definitions(conn, {'workflow_seq_definitions': definitions}, budget,
                                        self.org.slug)[run['definition_id']]
                _check(compiled.pin == parse_generic_start(run['start_bytes']).definition)
                return run, visit, compiled
            compiled = compile_definition(definition['definition_bytes'], source_digest=definition['source_digest'])
            _check(compiled.pin.definition_digest == definition['definition_digest'])
        return run, visit, compiled

    def _invocation(self, task_id: str, session_id: str) -> Any:
        from runtime.orchestrator.task_pause import current_invocation
        invocation = current_invocation()
        _check(invocation is not None and invocation.owner == 'sequential' and invocation.workflow_dispatcher is self
               and invocation.task.id == task_id and invocation.session_id == session_id
               and invocation is invocation.store._live.get(invocation.identity))
        return invocation

    def _terminal_facts(self, invocation: Any) -> dict | None:
        """Select engine-2 receipt capture; retained engine-1 keeps its observer.

        This keyed lookup only routes the observation. The proof writers still
        authenticate the original invocation and durable selected visit.
        """
        with self._reader() as conn:
            kind, visit_id, _ = selected_owner(conn, invocation.task.id, self.org.slug)
            _check(kind == 'seq_visit')
            row = conn.execute('SELECT engine_version FROM workflow_seq_runs WHERE id='
                '(SELECT run_id FROM workflow_seq_visits WHERE id=?)', (visit_id,)).fetchone()
            _check(row is not None)
        return getattr(invocation, 'native_terminal_capture' if row[0] == 2 else 'native_terminal_observation', None)

    @asynccontextmanager
    async def callback_admission(self, task_id: str) -> AsyncIterator[Any]:
        with self._reader() as conn:
            _, visit, _ = self._entry(conn, task_id)
            prior = _discover_result(conn, visit)
        if prior is not None:
            async with self.org.db_lock:
                yield None
            return
        capture = self.org.workflow_authority.capture_admission()
        async with self.org.workflow_authority._async_writer_lock:
            async with self.org.teams_lock:
                async with self.org.db_lock:
                    with self.org.workflow_authority._admission_ownership(capture):
                        yield capture  # The route must not await inside this ownership.

    def queue_admission_allowed(self, task_id: str, *, invocation: Any = None) -> bool:
        from runtime.daemon.coding_startup_validation import reason
        if reason(self.org.db):
            return False
        try:
            with self._reader() as conn:
                budget = _ReadBudget()
                run, visit, _ = self._entry(conn, task_id, budget=budget)
                task = self.org.db.get_task(task_id)
                if run.get('engine_version', 1) == 2:
                    from runtime.workflows.sequential_cancel_clock import require_workspace
                    require_workspace(conn, self.org.slug, visit['principal'], budget)
                    if visit['session_id'] is not None:
                        from runtime.workflows.sequential_jobs import ready
                        return ready(self, conn, run, visit, invocation) is not None
                    from runtime.workflows.sequential_launch_failures import fenced
                    if fenced(self, conn, run, visit, invocation):
                        return False
                    from runtime.workflows.sequential_initiator import source_released
                    member = conn.execute('SELECT 1 FROM workflow_seq_source_memberships WHERE run_id=?', (run['id'],)).fetchone()
                    return ((not member or source_released(conn, run)) and run['state'] == 'running' and run['progress'] == 'queued'
                        and run['active_visit_id'] == visit['id'] and visit['state'] == 'queued'
                        and visit['selected'] == 1 and visit['session_id'] is None and visit['result_id'] is None
                        and task is not None and task.status.value == 'pending'
                        and task.orchestration_step_count == 0 and task.block_kind is None
                        and task.cancelled_at is None and task.current_session_id is None and not _cancelled(conn, run, visit))
                outer = _evidence(conn, run['id'], None, 'outer')
                return (run['state'] == 'active' and run['active_visit_id'] == visit['id']
                        and visit['state'] == 'queued' and visit['selected'] == 1
                        and visit['session_id'] is None and visit['result_id'] is None
                        and task is not None and task.status.value == 'pending'
                        and task.orchestration_step_count == 0 and task.block_kind is None
                        and task.cancelled_at is None and task.current_session_id is None
                        and not _cancelled(conn, run, visit)
                        and outer is not None and outer.get('positive') is True)
        except (SequentialRefusal, ValueError, TypeError, sqlite3.DatabaseError):
            return False

    def _repository_held(self, conn: sqlite3.Connection, run: dict, visit: dict) -> bool:
        """Authenticate only the pre-result repository hold, without releasing it."""
        from runtime.workflows.sequential_repository_subject import repository_hold_id
        if (run['state'] != 'held' or run['active_visit_id'] != visit['id']
                or visit['state'] != 'held' or visit['selected'] != 1 or visit['result_id'] is not None):
            return False
        row = conn.execute('SELECT id FROM workflow_seq_evidence WHERE id=? AND run_id=? AND visit_id=? '
            "AND kind='observation'", (repository_hold_id(run['id'], visit['id']), run['id'], visit['id'])).fetchone()
        if row is None:
            return False
        validate_selected_run_uncommitted(conn, org_slug=self.org.slug, run_id=run['id'], scope='evidence')
        return True

    def callback_uncommitted(self, *, task_id: str, agent: str, session_id: str,
                             payload: dict, capture: Any = None, budget: Any = None) -> bool:
        conn = self.org.db._conn
        _check(conn.in_transaction)
        run, visit, compiled = self._entry(conn, task_id)
        from runtime.workflows.sequential_jobs import replay, accept_wait
        saved_wait = replay(self, conn, run, visit, agent, session_id, payload)
        if saved_wait is not None:
            return saved_wait
        if run.get('engine_version', 1) == 2 and payload['waiting_on_job_ids'] is not None:
            return accept_wait(self, conn, run, visit, task_id=task_id, agent=agent,
                session_id=session_id, payload=payload, capture=capture)
        prior = _discover_result(conn, visit)
        if prior is not None:
            return ((prior['task_id'], prior['agent'], prior['session_id']) == (task_id, agent, session_id)
                    and completion_result_payload_matches(prior, **payload))
        if run.get('engine_version', 1) == 2:
            return self._generic_callback_uncommitted(conn, run, visit, compiled, task_id=task_id,
                agent=agent, session_id=session_id, payload=payload, capture=capture)
        task = _native_task(conn, task_id)
        if ((run['state'], visit['state']) not in (('active', 'running'), ('held', 'held'))
                or run['active_visit_id'] != visit['id'] or visit['selected'] != 1
                or (visit['principal'], visit['session_id']) != (agent, session_id)
                or _cancelled(conn, run, visit) or task['status'] != 'in_progress'
                or (task['assigned_agent'], task['current_session_id']) != (agent, session_id)
                or payload['decision_json'] is not None or payload['waiting_on_job_ids'] is not None
                or payload['status'] not in ('completed', 'failed', 'blocked')):
            return False
        store = getattr(self.org.db, '_task_pause_store', None)
        live = [] if store is None else [inv for inv in store._live.values()
            if inv.owner == 'sequential' and inv.workflow_dispatcher is self and inv.task.id == task_id
            and inv.agent == agent and inv.session_id == session_id]
        if len(live) != 1 or capture is None:
            return False
        self.org.workflow_authority._validate_admission_uncommitted(conn, capture)
        callback_content(self.org.root, payload)
        node = next(node for node in compiled.definition.nodes if node.id == visit['node_id'])
        metadata = _native_metadata(task_id, agent, session_id, payload)
        value, content = _carrier(payload['output_summary'], contract=node.output_contract.type,
            checks=node.completion_checks, status=payload['status'], verdict=payload['verdict'])
        if run['state'] == 'held' and (value['outcome'] != 'BLOCK' or not self._repository_held(conn, run, visit)):
            return False
        del value, content
        needed = len(payload['output_summary'].encode('utf8')) + metadata + 4096
        _check(needed <= conn.getlimit(sqlite3.SQLITE_LIMIT_LENGTH), 'sequential_carrier_storage_unavailable')
        self.org.db._insert_task_result(task_id=task_id, agent=agent, session_id=session_id, **payload)
        result_id = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        result = _native_result(conn, result_id)
        _check((result['task_id'], result['agent'], result['session_id']) == (task_id, agent, session_id)
               and completion_result_payload_matches(result, **payload))
        return True  # Native COMMIT belongs to Database; NO seq accepted fields here.

    def callback_replay(self, *, task_id: str, agent: str, session_id: str, payload: dict) -> bool:
        with self._reader() as conn:
            run, visit, _ = self._entry(conn, task_id)
            from runtime.workflows.sequential_jobs import replay
            saved_wait = replay(self, conn, run, visit, agent, session_id, payload)
            if saved_wait is not None:
                return saved_wait
            result = _discover_result(conn, visit)
            return bool(result is not None and (result['task_id'], result['agent'], result['session_id']) ==
                        (task_id, agent, session_id) and completion_result_payload_matches(result, **payload))

    def terminal_proof_first(self, invocation: Any, outcome: Any, *, expected_request: Any) -> bool:
        from runtime.workflows.sequential_cancel_prepared import controlled_terminal
        if controlled_terminal(self, invocation, outcome, expected_request):
            return True
        from runtime.workflows.sequential_jobs import terminal_wait
        if terminal_wait(self, invocation, outcome, expected_request):
            return True
        from runtime.workflows.sequential_proof import terminal_proof
        return terminal_proof(self, invocation, outcome, expected_request=expected_request)

    def terminal(self, task_id: str, agent: str, session_id: str, outcome: Any, *, expected_request: Any = None) -> None:
        invocation = self._invocation(task_id, session_id)
        _check(invocation.agent == agent)
        if self.terminal_proof_first(invocation, outcome, expected_request=expected_request):
            return
        request = getattr(invocation, 'coding_request', None)
        running = getattr(invocation, 'coding_running', None)
        # D6: same original request/attempt gate and line-parallel safe predicate.
        _check(request is not None and outcome is not None and outcome.request is expected_request
               and expected_request is request and outcome.attempt == 0)
        terminal = self._terminal_facts(invocation)
        if type(terminal) is not dict:
            return  # An unobserved end cannot produce visit terminal/outer proof.
        receipt = terminal.get('receipt')
        _check(receipt is None or receipt['terminal_reason'] == outcome.terminal_reason.value)
        host = dict(handle_id=None if running is None else running.token,
                    backend=None if running is None else running.backend)
        safe = (receipt is not None and host['handle_id'] is not None and receipt['backend'] == host['backend']
                and type(receipt['backend']) is str
                and receipt['backend'] in ('linux-systemd-cgroup-v2', 'macos-process-group')
                and type(receipt['terminal_reason']) is str
                and receipt['terminal_reason'] in tuple(reason.value for reason in TerminalReason)
                and receipt['quiescent'] is True and type(receipt['cleanup_status']) is str
                and receipt['cleanup_status'] in (CleanupStatus.CLEAN.value, CleanupStatus.TERM.value, CleanupStatus.KILL.value)
                and receipt['survivors'] == [] and outcome.cleanup_error is None)
        if not safe:
            return  # D9: native owner retains uncertainty; never fabricate a held result.
        _check(running.request_id == request.logical_id and request.org == self.org.slug
               and request.agent_id == agent and request.retry_attempt == 0)
        with self._writer() as conn:
            run, visit, _ = self._entry(conn, task_id)
            if _cancelled(conn, run, visit):
                return
            _check((visit['principal'], visit['session_id']) == (agent, session_id))
            result = _discover_result(conn, visit)
            classification = ('success' if receipt['terminal_reason'] == 'success' and result is not None and result['status'] == 'completed'
                else 'failed' if result is not None and result['status'] == 'failed'
                else 'blocked' if result is not None and result['status'] == 'blocked' else 'unknown')
            body = dict(format='workflow-sequential-terminal@1', invocation_id=invocation.identity,
                task_id=task_id, principal=agent, session_id=session_id, classification=classification,
                request=dict(org=request.org, logical_id=request.logical_id, agent_id=request.agent_id,
                             retry_attempt=request.retry_attempt),
                handle_digest=hashlib.sha256(_bytes(dict(token=running.token, request_id=running.request_id,
                                                        backend=running.backend))).hexdigest(),
                receipt={key: receipt[key] for key in ('backend', 'terminal_reason', 'cleanup_status',
                    'quiescent', 'survivors')}, callback=_callback_identity(result))
            existing = _evidence(conn, run['id'], visit['id'], 'terminal')
            if existing is not None:
                _check(existing == body)
                return
            repository_blocked = classification == 'blocked' and self._repository_held(conn, run, visit)
            if classification in ('success', 'failed') or repository_blocked:
                # Native tasks have no terminal blocked status. Retain the actual
                # blocked callback/classification while closing this held task as failed.
                now = datetime.now(timezone.utc).isoformat()
                conn.execute('UPDATE tasks SET status=?,completed_at=?,updated_at=?,block_kind=NULL,final_output_summary=?,final_output_dir=? WHERE id=?',
                    ('completed' if classification == 'success' else 'failed', now, now,
                     result['output_summary'], result['output_dir'], task_id))
            _evidence(conn, run['id'], visit['id'], 'terminal', body)
            validate_selected_run_uncommitted(conn, org_slug=self.org.slug, run_id=run['id'], scope='evidence',
                evidence_ids=(_evidence_id(run['id'], visit['id'], 'terminal'),))

    def outer_settled(self, invocation: Any, *, failed: bool, cleanup: Any, native_entry: dict | None,
                      close_disposition: dict | None, release_disposition: dict | None) -> None:
        if invocation.owner in ('ordinary', 'v2'):
            from runtime.workflows.sequential_start import source_outer_settled
            source_outer_settled(self, invocation, failed=failed, cleanup=cleanup, native_entry=native_entry,
                close_disposition=close_disposition, release_disposition=release_disposition)
            return
        if invocation.owner != 'sequential' or invocation.workflow_dispatcher is not self:
            return
        if getattr(invocation, '_cancelled_close', None) is not None:
            if not failed:
                from runtime.workflows.sequential_cancel_prepared import record_release
                record_release(invocation, cleanup, native_entry, close_disposition, release_disposition)
            return
        from runtime.workflows.sequential_jobs import outer_wait
        if outer_wait(self, invocation, failed=failed, cleanup=cleanup, native_entry=native_entry,
                close_disposition=close_disposition, release_disposition=release_disposition):
            return
        # Original close/release arguments belong to TaskInvocation.settle's finally.
        safe = (not failed and cleanup is not None and cleanup.kind == 'safe'
                and not cleanup.processes and not invocation.unsettled
                and native_entry is not None and not native_entry['context'].get('execution_unknown')
                and native_entry['phase'] == 'result_processing'
                and close_disposition is not None and close_disposition['removed'] is True
                and release_disposition is not None and release_disposition['removed'] is True
                and release_disposition['owner_id'] == invocation.identity
                and not release_disposition['owner_live'] and not release_disposition['cleanup_failed']
                and (not release_disposition['possible_launch'] or release_disposition['quiescent']))
        tracker_clear = self.org.sessions.get_active(invocation.task.id, invocation.agent) is None
        safe = safe and tracker_clear
        if not safe:
            return
        _check(native_entry['id'] == invocation.identity and native_entry['task_id'] == invocation.task.id
               and native_entry['agent'] == invocation.agent and native_entry['session_id'] == invocation.session_id
               and native_entry['owner'] == invocation.owner)
        from runtime.workflows.sequential_proof import _visit
        with self._reader() as conn:
            selected = _visit(conn, self, invocation, require_active=False)
        if selected is not None:
            if type(getattr(invocation, 'native_terminal_capture', None)) is dict:
                run, visit = selected
                self._generic_outer_settled(invocation, run, visit, None, native_entry, tracker_clear)
            return
        if type(self._terminal_facts(invocation)) is not dict:
            return
        result_id = None
        with self._writer() as conn:
            run, visit, _ = self._entry(conn, invocation.task.id)
            if _cancelled(conn, run, visit):
                return
            terminal = _evidence(conn, run['id'], visit['id'], 'terminal')
            if terminal is None:
                return
            _check(terminal['invocation_id'] == invocation.identity
                   and (terminal['task_id'], terminal['principal'], terminal['session_id']) ==
                       (invocation.task.id, invocation.agent, invocation.session_id))
            body = dict(format='workflow-sequential-outer@1', invocation_id=invocation.identity,
                task_id=invocation.task.id, principal=invocation.agent, session_id=invocation.session_id,
                callback=terminal['callback'], positive=True, tracker_clear=tracker_clear,
                native_phase=native_entry['phase'], close_removed=True, release_removed=True,
                release_owner=release_disposition['owner_id'], execution_unknown=False)
            _evidence(conn, run['id'], visit['id'], 'outer', body)
            validate_selected_run_uncommitted(conn, org_slug=self.org.slug, run_id=run['id'], scope='evidence',
                evidence_ids=(_evidence_id(run['id'], visit['id'], 'outer'),))
            if terminal['classification'] == 'success' and terminal['callback'] is not None:
                result_id = terminal['callback']['result_id']
                if run['state'] == visit['state'] == 'held' and visit['result_id'] is None:
                    if self._repository_held(conn, run, visit):
                        return  # Original negative callback drains; no sequential acceptance.
                    # The selected reader authenticated the exact original hold
                    # and proofs. Redelivery needs neither fresh access nor retry.
                    row = conn.execute('SELECT id FROM workflow_seq_evidence WHERE id=?',
                        (hold_id(run['id'], visit['id'], result_id),)).fetchone()
                    _check(row is not None)
                    return
        # The positive outer COMMIT is complete BEFORE capturing fresh authority.
        if result_id is not None:
            self._advance(run['id'], visit_id=visit['id'], result_id=result_id,
                          expected_run=run, expected_visit=visit)

    def _record_business_hold(self, expected_run: dict, expected_visit: dict, result_id: int,
                              cause: BusinessHoldCause) -> dict | None:
        """One independent non-authorizing transaction after advance rollback."""
        with self._writer() as conn:
            budget = _ReadBudget()
            run, visit, compiled = self._entry(conn, expected_visit['task_id'], budget=budget)
            validate_selected_run_uncommitted(conn, org_slug=self.org.slug, run_id=run['id'], scope='evidence')
            with _sql_budget(conn, budget):
                _check((run['id'], visit['id']) == (expected_run['id'], expected_visit['id']))
                if _cancelled(conn, run, visit):
                    return None
                # Validate before deciding that a competing committed transition
                # won; a changed/corrupt CAS is not a successful race disposition.
                anchor = ('cas', 'event_count', 'last_event_id', 'active_visit_id', 'epoch',
                          'content_returns', 'visit_count', 'definition_id', 'settings_id', 'start_digest')
                if any(run[key] != expected_run[key] for key in anchor):
                    _check(run['cas'] > expected_run['cas'] and run['last_event_id'] != expected_run['last_event_id'])
                    return None
                _check(all(visit[key] == expected_visit[key] for key in
                    ('id', 'run_id', 'node_id', 'epoch', 'task_id', 'principal', 'session_id', 'input_selection_digest')))
                result = _discover_result(conn, visit)
                _check(result is not None and result['id'] == result_id)
                key = hold_id(run['id'], visit['id'], result_id)
                if run['state'] == visit['state'] == 'held' and visit['result_id'] is None:
                    row = conn.execute('SELECT evidence_bytes FROM workflow_seq_evidence WHERE id=?', (key,)).fetchone()
                    _check(row is not None)
                    value = _json(row[0], 16384)
                    _check(value['cause'] == cause.value)
                    return value
                _check(run['state'] == 'active' and run['active_visit_id'] == visit['id']
                       and visit['state'] == 'running' and visit['selected'] == 1 and visit['result_id'] is None
                       and _native_task(conn, visit['task_id'])['status'] == 'completed')
                events = _engine_rows(conn, 'workflow_seq_events', budget, 'id=?', (run['last_event_id'],))
                _check(len(events) == 1)
                body = hold_body(conn, run=run, visit=visit, compiled=compiled, result_id=result_id,
                    cause=cause, event=events[0], budget=budget)
                raw = _bytes(body)
                check_evidence_size(raw)
                inserted = conn.execute('INSERT INTO workflow_seq_evidence '
                    '(id,run_id,visit_id,kind,task_id,principal,session_id,result_id,evidence_bytes,evidence_digest) '
                    'VALUES(?,?,?,?,?,?,?,?,?,?)', (key, run['id'], visit['id'], 'observation', visit['task_id'],
                    visit['principal'], visit['session_id'], result_id, raw, hashlib.sha256(raw).hexdigest()))
                _check(inserted.rowcount == 1)
                changed_visit = conn.execute("UPDATE workflow_seq_visits SET state='held' WHERE id=? AND run_id=? "
                    "AND task_id=? AND principal=? AND session_id=? AND state='running' AND selected=1 "
                    'AND result_id IS NULL AND input_selection_digest=?', (visit['id'], run['id'], visit['task_id'],
                    visit['principal'], visit['session_id'], visit['input_selection_digest']))
                changed_run = conn.execute("UPDATE workflow_seq_runs SET state='held' WHERE id=? AND state='active' "
                    'AND active_visit_id=? AND cas=? AND event_count=? AND last_event_id=?',
                    (run['id'], visit['id'], run['cas'], run['event_count'], run['last_event_id']))
                _check(changed_visit.rowcount == changed_run.rowcount == 1)
            validate_selected_run_uncommitted(conn, org_slug=self.org.slug, run_id=run['id'], scope='evidence',
                evidence_ids=(key,))
        return body  # No durable Held claim before successful COMMIT.

    def _authority_unverified(self, task_id: str) -> None:
        """Classify only Coding failures; preserve other domains' error behavior."""
        with self._reader() as conn:
            _, _, compiled = self._entry(conn, task_id)
            if coding_graph(compiled):
                raise SequentialRefusal(BusinessHoldCause.AUTHORITY_UNVERIFIED.value) from None

    def _capture_authority(self, task_id: str) -> Any:
        from runtime.workflows.profile_coordinator import ProfileCoordinatorError
        try:
            return self.org.workflow_authority.capture_admission()
        except (WorkflowAuthorityError, ProfileCoordinatorError, OSError, ValueError):
            self._authority_unverified(task_id)
            raise

    def _compose(self, conn: sqlite3.Connection, run: dict, visit: dict, compiled: CompiledDefinition,
                 result: dict, *, bound: dict[str, dict], budget: _ReadBudget,
                 carrier_digest: str, terminal_digest: str, outer_digest: str
                 ) -> tuple[bytes, bytes, tuple[str, ...], tuple[str, ...]]:
        node = next(node for node in compiled.definition.nodes if node.id == visit['node_id'])
        value, content = _carrier(result['output_summary'], contract=node.output_contract.type,
            checks=node.completion_checks, status=result['status'], verdict=result['verdict'])
        if node.output_contract.type in ('independent-code-review@1', 'code-qa@1'):
            _check(result['verdict'] == value['outcome'], 'sequential_carrier_invalid')
        outputs = []
        recipients: tuple[str, ...] = ()
        receipts: tuple[dict[str, str], ...] = ()
        checks = (SETTLEMENT_CHECK,)
        if value['outcome'] in _SUCCESS:
            _check(not value['capability_claims'], 'sequential_capability_unavailable')
            digest = hashlib.sha256(content).hexdigest()
            if document_only(compiled, budget):
                witness = build_document_witness(org_slug=self.org.slug, run=run, visit=visit, node=node,
                    compiled=compiled, bound=bound, result=result, outcome=value['outcome'], content_digest=digest,
                    carrier_digest=carrier_digest, terminal_digest=terminal_digest, outer_digest=outer_digest,
                    budget=budget)
            else:
                _check(node.output_contract.type in ('code-change@1', 'independent-code-review@1', 'code-qa@1'),
                       'sequential_output_access_unavailable')
                witness = build_coding_witness(conn, org_slug=self.org.slug, run=run, visit=visit, node=node,
                    compiled=compiled, bound=bound, result=result, outcome=value['outcome'], content=content,
                    content_digest=digest, carrier_digest=carrier_digest, terminal_digest=terminal_digest,
                    outer_digest=outer_digest, budget=budget)
            recipients, receipts, checks = witness.recipients, witness.capability_receipts, witness.verified_checks
            outputs = [dict(slot=node.output_contract.slot, contract=node.output_contract.type, epoch=visit['epoch'],
                producer_visit=visit['id'], task_id=visit['task_id'], session_id=visit['session_id'],
                result_id=result['id'], digest=digest)]
        _check(not value['capability_claims'], 'sequential_capability_unavailable')
        envelope = _bytes(dict(format='workflow-sequential-result@1', run_id=run['id'], visit_id=visit['id'],
            definition_digest=compiled.pin.definition_digest, input_selection_digest=visit['input_selection_digest'],
            outcome=value['outcome'], outputs=outputs,
            findings=[dict(source_visit=visit['id'], source_result=result['id'], text=text) for text in value['findings']],
            capability_receipts=receipts))
        parse_result(envelope)
        budget.check()
        return envelope, content, recipients, checks

    def _advance(self, run_id: str, *, visit_id: str, result_id: int,
                 expected_run: dict, expected_visit: dict) -> Any:
        async def advance() -> Any:
            from runtime.workflows.profile_coordinator import ProfileCoordinatorError
            try:
                capture = self._capture_authority(expected_visit['task_id'])
            except SequentialRefusal as refusal:
                if refusal.code != BusinessHoldCause.AUTHORITY_UNVERIFIED.value:
                    raise
                async with self.org.db_lock:
                    return self._record_business_hold(expected_run, expected_visit, result_id,
                                                      BusinessHoldCause.AUTHORITY_UNVERIFIED)
            async with self.org.workflow_authority._async_writer_lock:
                async with self.org.teams_lock:
                    async with self.org.db_lock:
                        try:
                            with self.org.workflow_authority.admission_writer(capture) as conn:
                                budget = _ReadBudget()
                                visits = _engine_rows(conn, 'workflow_seq_visits', budget, 'id=?', (visit_id,))
                                _check(len(visits) == 1 and visits[0]['run_id'] == run_id)
                                run, visit, compiled = self._entry(conn, visits[0]['task_id'], budget=budget)
                                with _sql_budget(conn, budget):
                                    _check((run['id'], visit['id']) == (run_id, visit_id))
                                    task = _native_task(conn, visit['task_id'])
                                    if _cancelled(conn, run, visit):
                                        return None
                                    terminal = _evidence(conn, run_id, visit_id, 'terminal')
                                    outer = _evidence(conn, run_id, visit_id, 'outer')
                                    _check(terminal is not None and outer is not None and outer['positive'] is True
                                           and terminal['classification'] == 'success'
                                           and terminal['invocation_id'] == outer['invocation_id'])
                                    result = _native_result(conn, result_id)
                                    identity = _callback_identity(result)
                                    _check(terminal['callback'] == outer['callback'] == identity
                                           and result['status'] == 'completed'
                                           and (result['task_id'], result['agent'], result['session_id']) ==
                                               (visit['task_id'], visit['principal'], visit['session_id']))
                                    source = hashlib.sha256(_bytes(dict(format='workflow-sequential-advance-id@1',
                                        run_id=run_id, visit_id=visit_id, result_id=result_id))).hexdigest()
                                    transition_key, return_key = 'seq-advance-transition-' + source, 'seq-advance-return-' + source
                                    events = [_engine_rows(conn, 'workflow_seq_events', budget, 'run_id=? AND operation_key=?',
                                        (run_id, key)) for key in (transition_key, return_key)]
                                    transition, returned = (rows[0] if rows else None for rows in events)
                                    c = run['cas']
                                    terminal_edge = False
                                    if transition is None:
                                        _check(returned is None and run['state'] == 'active'
                                               and run['active_visit_id'] == visit_id and visit['state'] == 'running')
                                    else:
                                        _check(transition['kind'] == 'transition'
                                               and hashlib.sha256(transition['event_bytes']).hexdigest() == transition['event_digest'])
                                        record = parse_transition(transition['event_bytes'])
                                        _check((record.source_visit, record.source_result) == (visit_id, result_id))
                                        c = record.prior_cas
                                        terminal_edge = isinstance(record.edge, TerminalEdge)
                                        _check((returned is not None) == terminal_edge)
                                        if returned is not None:
                                            expected = dict(format='workflow-sequential-storage-event@1', kind='returned',
                                                run_id=run_id, sequence=c + 3, operation_key=return_key,
                                                prior_digest=transition['event_digest'])
                                            _check(returned['kind'] == 'returned' and returned['sequence'] == (c + 1) + 2
                                                   and returned['event_bytes'] == _bytes(expected)
                                                   and hashlib.sha256(returned['event_bytes']).hexdigest() == returned['event_digest'])
                                    is_document = document_only(compiled, budget)
                                    is_code = next(node.output_contract.type for node in compiled.definition.nodes
                                                   if node.id == visit['node_id']) in ('code-change@1', 'independent-code-review@1', 'code-qa@1')
                                    is_final = next(node.output_contract.type for node in compiled.definition.nodes
                                                    if node.id == visit['node_id']) == 'guarded-repository-merge@1'
                                    if is_document or is_code or is_final:
                                        context = document_binding_context if is_document else coding_binding_context
                                        start, bound = context(run, visit, compiled, capture, budget)
                                        # Original proofs are preflighted at 16 KiB by _evidence.
                                        # Prepay canonical copies only on supported output paths;
                                        # reserve() also charges a step on this same allowance.
                                        budget.reserve(48 * 16384 + 512)
                                        terminal_digest = hashlib.sha256(_bytes(terminal)).hexdigest()
                                        budget.reserve(48 * 16384 + 512)
                                        outer_digest = hashlib.sha256(_bytes(outer)).hexdigest()
                                    else:
                                        start, bound = None, None
                                        terminal_digest = outer_digest = None
                                    witness = None
                                    if is_final and transition is not None:
                                        from runtime.workflows.sequential_coding_final_history import validate_final_publication
                                        validate_final_publication(conn, org_slug=self.org.slug, run_id=run_id,
                                            visit_id=visit_id, task_id=visit['task_id'], result_id=result_id,
                                            terminal_edge=terminal_edge, compiled=compiled, authority=self.org.workflow_authority,
                                            capture=capture, bound=bound, budget=budget)
                                        return None  # Authenticated replay: no writes or duplicate caller publication.
                                    if is_final:
                                        # Native result preflight already bounds this string. Prepay
                                        # UTF8/canonical/base64/domain copies and both JSON trees
                                        # BEFORE the new decoder, on the original prefix allowance.
                                        # Four bytes per character bounds UTF8; carrier metadata
                                        # plus decoded JSON has fewer tokens than carrier characters.
                                        # Exhaustion remains a genuine reader refusal, outside Held.
                                        budget.reserve(48 * 4 * len(result['output_summary']) + 512)
                                        budget.work(len(result['output_summary']))
                                        value, final_content = _carrier(result['output_summary'], contract='guarded-repository-merge@1',
                                            checks=(), status=result['status'], verdict=result['verdict'])
                                        if value['outcome'] == 'merged':
                                            from runtime.workflows.sequential_coding_final_callback import (
                                                FinalObservationCause, FinalObservationRefusal,
                                            )
                                            from runtime.workflows.sequential_coding_final_output import build_final_witness_uncommitted
                                            budget.check()
                                            try:
                                                witness = build_final_witness_uncommitted(conn, org_slug=self.org.slug,
                                                    run=run, visit=visit, compiled=compiled, result=result,
                                                    content_digest=hashlib.sha256(final_content).hexdigest(),
                                                    carrier_digest=identity['carrier_digest'], terminal_digest=terminal_digest,
                                                    outer_digest=outer_digest, authority=self.org.workflow_authority,
                                                    capture=capture, budget=budget)
                                            except FinalObservationRefusal as exc:
                                                budget.check()
                                                if exc.cause is FinalObservationCause.LIMIT:
                                                    raise
                                                cause = (exc.code if exc.code in (BusinessHoldCause.AUTHORITY_DENIED.value,
                                                    BusinessHoldCause.AUTHORITY_UNVERIFIED.value) else BusinessHoldCause.CAPABILITY.value)
                                                raise SequentialRefusal(cause) from None
                                            finally:
                                                conn.set_progress_handler(budget.progress, 1000)
                                    if witness is not None:
                                        budget.reserve(48 * 65536 + 512)
                                        budget.work(1024)  # <=1 output,32 findings,8 receipts: <512 model/container nodes.
                                        node = next(node for node in compiled.definition.nodes if node.id == visit['node_id'])
                                        recipients, checks = witness.recipients, witness.verified_checks
                                        content = final_content
                                        envelope = _bytes(dict(format='workflow-sequential-result@1', run_id=run_id,
                                            visit_id=visit_id, definition_digest=compiled.pin.definition_digest,
                                            input_selection_digest=visit['input_selection_digest'], outcome='merged',
                                            outputs=[dict(slot=node.output_contract.slot, contract=node.output_contract.type,
                                                epoch=visit['epoch'], producer_visit=visit_id, task_id=visit['task_id'],
                                                session_id=visit['session_id'], result_id=result_id,
                                                digest=hashlib.sha256(content).hexdigest())],
                                            findings=[dict(source_visit=visit_id, source_result=result_id, text=text)
                                                      for text in value['findings']],
                                            capability_receipts=witness.capability_receipts))
                                        parse_result(envelope)
                                    else:
                                        envelope, content, recipients, checks = self._compose(conn, run, visit, compiled, result,
                                            bound=bound, budget=budget, carrier_digest=identity['carrier_digest'],
                                            terminal_digest=terminal_digest, outer_digest=outer_digest)
                                    contract = next(node.output_contract.type for node in compiled.definition.nodes if node.id == visit['node_id'])
                                    # Parser/base64/snapshot temporaries and native summary die before acceptance.
                                    del result, terminal, outer, identity
                                    budget.check()
                                common = dict(org_slug=self.org.slug, run_id=run_id, compiled=compiled,
                                              authority=self.org.workflow_authority, capture=capture)
                                successor = None
                                if transition is None:
                                    node = next(node for node in compiled.definition.nodes if node.id == visit['node_id'])
                                    edge = dict(node.outcomes).get(parse_result(envelope).outcome)
                                    if isinstance(edge, NextEdge):
                                        target = next(node for node in compiled.definition.nodes if node.id == edge.node)
                                        target_binding = (bound if bound is not None else _bound_agents(compiled, parse_start(run['start_bytes']), capture))[target.role]
                                        successor = TaskRecord(id=self.org.db.next_task_id(), parent_task_id=run['carrier_task_id'],
                                            assigned_agent=target_binding['name'], team=target_binding['team'], task_type='subtask',
                                            brief='Workflow run: ' + run_display(conn, run_id)['display_id'] + '\nSequential node ' + target.id + '; follow only the bound node brief and domain supplement.')
                                try:
                                    workflow_content(self.org.root, compiled.definition.model_dump(mode='json'))
                                    if successor is not None:
                                        admit(self.org.root, successor.brief)
                                except SecretError as exc:
                                    if exc.code != 'org_secret_content_refused':
                                        raise
                                    raise SequentialRefusal(BusinessHoldCause.MALFORMED_OUTPUT.value) from None
                                accept_result_uncommitted(conn, self.org.db, **common, visit_id=visit_id,
                                    task_id=visit['task_id'], principal=visit['principal'], session_id=visit['session_id'],
                                    result_id=result_id, envelope_bytes=envelope, verified_checks=checks,
                                    content=content, contract=contract, recipients=recipients)
                                del content, envelope
                                moved = transition_uncommitted(conn, self.org.db, **common, visit_id=visit_id,
                                    result_id=result_id, operation_key=transition_key, expected_cas=c, successor_task=successor)
                                if transition is None:
                                    row = conn.execute('SELECT event_bytes FROM workflow_seq_events WHERE id=?', (moved.event_id,)).fetchone()
                                    terminal_edge = isinstance(parse_transition(row[0]).edge, TerminalEdge)
                                if terminal_edge:
                                    return_uncommitted(conn, self.org.db, **common, operation_key=return_key,
                                        expected_cas=c + 1, completed_at=task['completed_at'])
                                    if returned is None:
                                        # U3c owns lifecycle closure. Project only the final
                                        # native task's retained caller fields in this writer.
                                        conn.execute('UPDATE tasks SET block_kind=NULL,note=?,'
                                            'final_output_summary=(SELECT final_output_summary FROM tasks WHERE id=?),'
                                            'final_output_dir=(SELECT final_output_dir FROM tasks WHERE id=?) '
                                            'WHERE id IN (?,?)',
                                            ('Sequential run ' + run_id + ' returned.', visit['task_id'], visit['task_id'],
                                             run['source_task_id'], run['carrier_task_id']))
                                if is_final and witness is not None:
                                    from runtime.workflows.sequential_coding_final_history import validate_final_publication
                                    validate_final_publication(conn, org_slug=self.org.slug, run_id=run_id,
                                        visit_id=visit_id, task_id=visit['task_id'], result_id=result_id,
                                        terminal_edge=terminal_edge, compiled=compiled, authority=self.org.workflow_authority,
                                        capture=capture, bound=bound, budget=budget)
                        except (SequentialRefusal, WorkflowAuthorityError, ProfileCoordinatorError) as refusal:
                            if isinstance(refusal, (WorkflowAuthorityError, ProfileCoordinatorError)):
                                try:
                                    self._authority_unverified(expected_visit['task_id'])
                                except SequentialRefusal as classified:
                                    refusal = classified
                                else:
                                    raise
                            if refusal.code not in BusinessHoldCause:
                                raise
                            # Admission ownership has exited and its refused
                            # transaction rolled back. This writer grants no access.
                            return self._record_business_hold(expected_run, expected_visit, result_id,
                                                              BusinessHoldCause(refusal.code))
                        # Sole sequential COMMIT precedes all queue/caller effects.
                        if terminal_edge:
                            from runtime.workflows.sequential_return import notify_returned
                            notify_returned(self, run_id)
                        if moved.visit_task_id is not None:
                            self.notify_queued(moved.visit_task_id, self.org.orchestrator._queue)
                        return moved
        return self._on_loop(advance())

    def heartbeat(self, task_id: str, identity: Any = None) -> None:
        pass

    def check_queue_cancellation(self, invocation: Any) -> None:
        """Read the step stamp in the preparation writer or after refused admission."""
        from runtime.orchestrator.task_pause import CancelledBeforePreparation
        task = invocation.task
        with self._reader() as conn:
            current = _native_task(conn, task.id)
            if current['cancelled_at'] is None and current['status'] != 'cancelled':
                return
            owners = self._queue_live.get(task.id, {})
            _check(len(owners) == 1 and current['cancelled_at'] is not None and current['status'] == 'cancelled'
                   and current['assigned_agent'] == invocation.agent and current['current_session_id'] == task.current_session_id)
            owner = next(iter(owners.values()))
            _check(owner['invocation'] is invocation and owner['binding'] is None)
            raise CancelledBeforePreparation('sequential_queue_cancelled')

    def queue_started(self, task_id: str) -> dict:
        from runtime.orchestrator.task_pause import CancelledBeforePreparation, TaskInvocation, release_live
        _check(self.queue_admission_allowed(task_id), 'sequential_queue_unavailable')
        if self._hold_pristine_history(task_id):
            owner = dict(invocation=None, binding=None, history_allowance_hold=True)
            with self.org.db._lock:
                self._queue_live.setdefault(task_id, {})[id(owner)] = owner
            return owner
        with self._reader() as conn:
            run, visit, _ = self._entry(conn, task_id)
            task = self.org.db.get_task(task_id)
        from runtime.workflows.sequential_jobs import continuation_context
        with self._reader() as conn:
            job_wait = continuation_context(self, conn, run, visit) if visit['session_id'] is not None else None
        sid = self.org.orchestrator._build_session_id()
        # This original queue owner has not prepared, reserved or materialized anything.
        # Freeze exactly these rendered bytes; launch authority is still rechecked at COMMIT.
        try:
            instruction = self._render_node_instruction(task_id, task.assigned_agent, sid)
        except ValueError as exc:
            if job_wait is None and not isinstance(exc, SequentialRefusal):
                raise
            if run.get('engine_version', 1) == 2:
                if job_wait is not None:
                    from runtime.workflows.sequential_jobs import refusal
                    refusal(self, task_id, sid)
                else:
                    self._record_preparation_free_refusal(task_id, sid)
                owner = dict(invocation=None, binding=None, preparation_free_refusal=True)
                with self.org.db._lock:
                    self._queue_live.setdefault(task_id, {})[id(owner)] = owner
                return owner
            raise
        invocation = TaskInvocation(self.org.orchestrator, task, task.assigned_agent,
            sid, owner='sequential', metadata={'engine_version': run.get('engine_version', 1)})
        invocation.workflow_dispatcher = self
        if job_wait is not None:
            invocation.sequential_job_wait = job_wait
        invocation.sequential_instruction = instruction
        invocation.draft_request_key = hashlib.sha256(_bytes(dict(
            visit_id=visit['id'], invocation_id=invocation.identity))).hexdigest()
        owner = dict(invocation=invocation, binding=None)
        with self.org.db._lock:
            self._queue_live.setdefault(task_id, {})[id(owner)] = owner
        try:
            invocation.prepare()
        except BaseException as exc:
            if (isinstance(exc, CancelledBeforePreparation) and run.get('engine_version', 1) == 2
                    and not invocation.journal_entered and not invocation.reserve_entered):
                # Keep the original unbound shell through run_step's terminal
                # return. worker_finished owns removal after the real join.
                return owner
            if not getattr(invocation, 'sequential_failure_retained', False):
                self.queue_finished(task_id, owner)
            if invocation.move_reservation is not None:
                try:
                    release_live(invocation, failed=True)
                except BaseException as cleanup_error:
                    exc.add_note(f'sequential queue preparation settlement failed: {type(cleanup_error).__name__}')
            raise
        return owner

    def _hold_pristine_history(self, task_id: str) -> bool:
        """Only arithmetic may hold, before a SID or invocation is created."""
        from runtime.workflows.sequential_history_allowance import (
            HistoryAllowanceExhausted, fresh_capacity, own_counters, require_room,
        )
        from runtime.workflows.sequential_task_history import read_write_history
        from runtime.workflows.sequential_initiator import hold_and_wake_uncommitted
        from runtime.workflows.sequential_history import read_sequential_layout
        from runtime.workflows.sequential_run_read_set import use_run_read_set
        capture = self._capture_authority(task_id)
        async def check() -> bool:
            async with self.org.workflow_authority._async_writer_lock, self.org.teams_lock, self.org.db_lock:
                with self.org.workflow_authority.admission_writer(capture) as conn:
                    run, visit, compiled = self._entry(conn, task_id)
                    if run.get('engine_version', 1) != 2:
                        return False
                    _check(self.queue_admission_allowed(task_id), 'sequential_queue_unavailable')
                    with self.org.db._lock:
                        _check(not self._queue_live.get(task_id), 'sequential_queue_unavailable')
                        _check(not self.org.db._task_pause_store.live_for_task(task_id), 'sequential_queue_unavailable')
                    deadline = time.monotonic() + 5
                    layout = read_sequential_layout(conn, deadline=deadline)
                    mode = _ReadBudget(deadline=deadline)
                    with _sql_budget(conn, mode):
                        if not use_run_read_set(conn, layout.pending, mode):
                            return False
                    selected = read_write_history(conn, expected_org_slug=self.org.slug,
                        deadline=deadline, run_ids=frozenset((run['id'],)), run_write=True)
                    if not selected.run_owned:
                        return False
                    try:
                        require_room(selected.data, own_counters(selected.budget), fresh_capacity(),
                            native=selected.budget._native_usage)
                    except HistoryAllowanceExhausted:
                        hold_and_wake_uncommitted(conn, self.org.db, org_slug=self.org.slug,
                            run_id=run['id'], visit_id=visit['id'], expected_cas=run['cas'], compiled=compiled,
                            authority=self.org.workflow_authority, capture=capture, allowance_exhausted=True)
                        return True
                    return False
        return self._on_loop(check())

    def _record_preparation_free_refusal(self, task_id: str, sid: str) -> None:
        from runtime.workflows.sequential_launch_refusals import record_refusal
        from runtime.workflows.sequential_initiator import hold_and_wake_uncommitted
        capture = self._capture_authority(task_id)
        async def record() -> None:
            async with self.org.workflow_authority._async_writer_lock, self.org.teams_lock, self.org.db_lock:
                with self.org.workflow_authority.admission_writer(capture) as conn:
                    _check(self.queue_admission_allowed(task_id), 'sequential_queue_unavailable')
                    run, visit, compiled = self._entry(conn, task_id)
                    if record_refusal(conn, run, visit, sid) == 3:
                        hold_and_wake_uncommitted(conn, self.org.db, org_slug=self.org.slug,
                            run_id=run['id'], visit_id=visit['id'], expected_cas=run['cas'],
                            compiled=compiled, authority=self.org.workflow_authority, capture=capture,
                            launch_refused=True)
        self._on_loop(record())

    def queue_finished(self, task_id: str, owner: dict) -> None:
        from runtime.orchestrator.task_pause import release_live
        with self.org.db._lock:
            owners = self._queue_live.get(task_id, {})
            _check(owners.get(id(owner)) is owner)
            owners.pop(id(owner))
            if not owners:
                self._queue_live.pop(task_id, None)
        invocation = owner['invocation']
        if invocation is not None and not getattr(invocation, 'sequential_failure_settled', False):
            with self.org.db._lock:
                live = invocation.store._live.get(invocation.identity) is invocation
            if live:
                release_live(invocation, failed=True)
            elif getattr(invocation, '_cancelled_release', None) is not None:
                from runtime.workflows.sequential_cancel_prepared import queue_removed
                queue_removed(self, task_id, owner, invocation)

    def bind_queue_invocation(self, invocation: Any) -> None:
        from copy import deepcopy
        with self.org.db._lock:
            owners = self._queue_live.get(invocation.task.id, {})
            candidates = [owner for owner in owners.values() if owner['invocation'] is invocation]
            if not candidates and len(owners) == 1:
                candidates = [next(iter(owners.values()))]
            if len(candidates) != 1:
                return
            _check(invocation.owner == 'sequential' and invocation.workflow_dispatcher is self)
            owner = candidates[0]
            row = invocation.store.row_uncommitted(invocation.store.root_uncommitted(invocation.task.id)['id'])
            native = deepcopy(invocation._entry(row))
            binding = dict(owner_id=native['id'], queue_generation=native['generation'],
                           claim_identity=native['id'], native=native)
            _check(owner['binding'] is None or owner['binding'] == binding)
            owner['binding'] = binding

    def notify_queued(self, task_id: str, queue: Any) -> bool:
        if queue is not None and self.queue_admission_allowed(task_id):
            return bool(queue.enqueue_if_absent(self.org.slug, task_id))
        return False

    def dispatch(self, task_id: str) -> None:
        from runtime.orchestrator.task_pause import _invocation, release_live, fingerprint, DeferredRootPause
        from runtime.orchestrator.team_move import DeferredTeamMove
        from runtime.infrastructure.task_pause_controls import PauseControlError
        with self.org.db._lock:
            owners = list(self._queue_live.get(task_id, {}).values())
            if len(owners) == 1 and (owners[0].get('preparation_free_refusal') is True
                                   or owners[0].get('history_allowance_hold') is True):
                return
        with self._reader() as conn:
            self._entry(conn, task_id)
            task = self.org.db.get_task(task_id)
            owners = [owner for owner in self._queue_live.get(task_id, {}).values()
                      if owner['invocation'] is not None and owner['binding'] is not None]
            _check(len(owners) == 1)
            invocation = owners[0]['invocation']
            from runtime.workflows.sequential_cancel_prepared import handoff
            if task.cancelled_at is not None and handoff(self.org.orchestrator, task_id):
                return
            _check(invocation is invocation.store._live.get(invocation.identity)
                   and invocation.task.id == task_id and fingerprint(invocation.task) == fingerprint(task))
        if not self.queue_admission_allowed(task_id, invocation=invocation):
            with self._reader() as conn:
                if (_native_task(conn, task_id)['cancelled_at'] is not None
                        and handoff(self.org.orchestrator, task_id)):
                    return
            raise SequentialRefusal('sequential_queue_unavailable')
        token = _invocation.set(invocation)
        failed = False
        try:
            self.org.orchestrator._run_agent(task_id, task.assigned_agent, task.brief)
        except BaseException as exc:
            failed = True
            # An observed original P1 execution exception still needs the real
            # outer cleanup batch. Propagating it now labels that batch unknown
            # before it runs. This only hands off to the original tail; the
            # receipt owner still requires every positive close/release proof.
            if not (isinstance(exc, Exception)
                    and not isinstance(exc, (DeferredRootPause, DeferredTeamMove, PauseControlError))
                    and getattr(invocation, 'sequential_failure', False)
                    and invocation.prepare_complete and not invocation.preparation_effects_entered
                    and not invocation.commit_entered):
                raise
        finally:
            _invocation.reset(token)
            try:
                if not failed and getattr(invocation, '_cancelled_prebind', None) is not None:
                    from runtime.workflows.sequential_cancel_prepared import controlled_return
                    controlled_return(invocation)
            except BaseException:
                failed = True
                raise
            finally:
                release_live(invocation, failed=failed)

    async def _commit_pause_launch(self, invocation: Any, ctx: Any) -> bool:
        _check(self.queue_admission_allowed(invocation.task.id, invocation=invocation), 'sequential_queue_unavailable')
        capture = self.org.workflow_authority.capture_admission()
        async with self.org.workflow_authority._async_writer_lock:
            async with self.org.teams_lock:
                async with self.org.db_lock:
                    with self.org.workflow_authority._admission_ownership(capture):
                        with self._reader() as conn:
                            run, visit, compiled = self._entry(conn, invocation.task.id)
                        if run.get('engine_version', 1) == 2 and not hasattr(invocation, 'sequential_job_wait'):
                            with self._writer() as conn:
                                if not self._generic_prelaunch_uncommitted(conn, run, visit, compiled, capture):
                                    return False
                        invocation.sequential_capture = capture
                        return invocation._commit_local(ctx)

    def _claim_launch_uncommitted(self, invocation: Any) -> None:
        conn = self.org.db._conn
        _check(conn.in_transaction and invocation.owner == 'sequential'
               and invocation.workflow_dispatcher is self and not invocation.admitted)
        _check(self.queue_admission_allowed(invocation.task.id, invocation=invocation), 'sequential_queue_unavailable')
        run, visit, compiled = self._entry(conn, invocation.task.id)
        self.org.workflow_authority._validate_admission_uncommitted(conn, invocation.sequential_capture)
        if hasattr(invocation, 'sequential_job_wait'):
            from runtime.workflows.sequential_jobs import claim
            claim(self, invocation, conn, run, visit, compiled)
            return
        if run.get('engine_version', 1) == 2:
            from runtime.workflows.sequential_document_access import generic_binding_context
            generic_binding_context(conn, run, visit, compiled, invocation.sequential_capture, _ReadBudget())
            invocation.sequential_before = (run, visit, compiled)
            before = dict(conn.execute('SELECT * FROM tasks WHERE id=?', (invocation.task.id,)).fetchone())
            self.org.db.claim_coding_step_uncommitted(task_id=invocation.task.id, before=before)
            return
        start = parse_start(run['start_bytes'])
        agents = _bound_agents(compiled, start, invocation.sequential_capture)
        role = next(node.role for node in compiled.definition.nodes if node.id == visit['node_id'])
        _check(agents[role]['name'] == invocation.agent == visit['principal']
               and agents[role]['team'] == invocation.task.team)
        invocation.sequential_before = (run, visit, compiled)
        before = dict(conn.execute('SELECT * FROM tasks WHERE id=?', (invocation.task.id,)).fetchone())
        self.org.db.claim_coding_step_uncommitted(task_id=invocation.task.id, before=before)

    def _session_bound_uncommitted(self, invocation: Any) -> None:
        from runtime.workflows.sequential_engine import bind_session_uncommitted
        run, visit, compiled = invocation.sequential_before
        if hasattr(invocation, 'sequential_job_wait'):
            from runtime.workflows.sequential_jobs import bind
            bind(self, invocation, self.org.db._conn)
            validate_selected_run_uncommitted(self.org.db._conn, org_slug=self.org.slug, run_id=run['id'], scope='session')
            return
        if run.get('engine_version', 1) == 2:
            conn = self.org.db._conn
            _check(conn.in_transaction and visit['state'] == 'queued' and visit['session_id'] is None
                and _native_task(conn, visit['task_id'])['current_session_id'] == invocation.session_id)
            conn.execute("UPDATE workflow_seq_visits SET state='running',session_id=? WHERE id=? AND session_id IS NULL",
                         (invocation.session_id, visit['id']))
            conn.execute("UPDATE workflow_seq_runs SET progress='executing' WHERE id=?", (run['id'],))
            validate_selected_run_uncommitted(conn, org_slug=self.org.slug, run_id=run['id'], scope='session')
            return
        bind_session_uncommitted(self.org.db._conn, self.org.db, org_slug=self.org.slug,
            run_id=run['id'], visit_id=visit['id'], session_id=invocation.session_id,
            compiled=compiled, authority=self.org.workflow_authority, capture=invocation.sequential_capture)

    def reserve_launch(self, task_id: str, agent: str, session_id: str) -> None:
        invocation = self._invocation(task_id, session_id)
        _check(invocation.agent == agent and invocation.admitted, 'sequential_native_recovery_unavailable')
        with self._reader() as conn:
            run, visit, _ = self._entry(conn, task_id)
            if run.get('engine_version', 1) == 2:
                _check(run['state'] == 'running' and run['progress'] != 'cancelling'
                    and run['active_visit_id'] == visit['id'] and visit['state'] == 'running' and visit['selected'] == 1
                    and visit['session_id'] == session_id and not _cancelled(conn, run, visit))
                return
            _check(run['state'] == 'active' and run['active_visit_id'] == visit['id']
                   and visit['state'] == 'running' and visit['selected'] == 1
                   and visit['session_id'] == session_id and not _cancelled(conn, run, visit))

    def host_request_key(self, task_id: str, agent: str, session_id: str) -> str:
        invocation = self._invocation(task_id, session_id)
        _check(invocation.agent == agent)
        return invocation.draft_request_key

    def observed_handle(self, task_id: str, agent: str, session_id: str, running: Any) -> None:
        invocation = self._invocation(task_id, session_id)
        self.reserve_launch(task_id, agent, session_id)
        request = getattr(invocation, 'coding_request', None)
        _check(request is not None and request.org == self.org.slug and request.agent_id == agent
               and request.logical_id == invocation.draft_request_key == running.request_id
               and request.retry_attempt == 0)
        original = getattr(invocation, 'coding_running', None)
        _check(original is None or original is running)
        invocation.coding_running = running

    def record_pid(self, *, task_id: str, agent: str, session_id: str, pid: int) -> bool:
        try:
            invocation = self._invocation(task_id, session_id)
        except SequentialRefusal:
            return False
        running = getattr(invocation, 'coding_running', None)
        if type(pid) is not int or pid <= 0 or invocation.agent != agent or running is None:
            return False
        with self._writer() as conn:
            run, visit, _ = self._entry(conn, task_id)
            if run.get('engine_version', 1) == 2:
                allowed = (run['state'] == 'running' and run['progress'] != 'cancelling'
                    and run['active_visit_id'] == visit['id'] and visit['state'] == 'running' and visit['selected'] == 1
                    and (visit['principal'], visit['session_id']) == (agent, session_id)
                    and not _cancelled(conn, run, visit))
                if not allowed:
                    return False
                changed = conn.execute('UPDATE tasks SET executor_pid=? WHERE id=? AND assigned_agent=? '
                    "AND current_session_id=? AND status='in_progress' AND cancelled_at IS NULL",
                    (pid, task_id, agent, session_id))
                _check(changed.rowcount == 1)
                validate_selected_run_uncommitted(conn, org_slug=self.org.slug, run_id=run['id'], scope='session')
                return True
            if (run['state'] != 'active' or run['active_visit_id'] != visit['id']
                    or visit['state'] != 'running' or visit['selected'] != 1
                    or (visit['principal'], visit['session_id']) != (agent, session_id)
                    or _cancelled(conn, run, visit)):
                return False
            changed = conn.execute('UPDATE tasks SET executor_pid=? WHERE id=? AND assigned_agent=? '
                "AND current_session_id=? AND status='in_progress' AND cancelled_at IS NULL",
                (pid, task_id, agent, session_id))
            _check(changed.rowcount == 1)
            validate_selected_run_uncommitted(conn, org_slug=self.org.slug, run_id=run['id'], scope='session')
        return True

    def node_instruction(self, task_id: str, agent: str, sid: str) -> str:
        invocation = self._invocation(task_id, sid)
        _check(invocation.agent == agent)
        if hasattr(invocation, 'sequential_instruction'):
            return invocation.sequential_instruction
        return self._render_node_instruction(task_id, agent, sid, invocation=invocation)

    def _render_node_instruction(self, task_id: str, agent: str, sid: str, *, invocation: Any = None) -> str:
        from runtime.workflows.profile_coordinator import ProfileCoordinatorError
        from runtime.workflows.sequential_briefs import BriefInputs, RecipientInput, render_node_brief
        from runtime.workflows.sequential_contracts import Counters, Finding, Limits
        from runtime.workflows.sequential_definition import parse_result
        from runtime.workflows.sequential_engine import _identity
        from runtime.workflows.sequential_history import _WIRE_TOKENS
        from runtime.workflows.sequential_reducer import ActiveVisit, RunState
        budget = _ReadBudget()
        capture = self._capture_authority(task_id)
        # Three capture decodes plus the owned admission validator's decode.
        # Prepay the latter before entry; retain this original allowance and
        # deadline through capture, validation, document/non-document rendering.
        # Token walks charge work without another decode or snapshot/tree copy.
        for _ in range(4):
            budget.reserve(48 * len(capture.ready.snapshot_bytes) + 512)
            for _ in _WIRE_TOKENS.finditer(capture.ready.snapshot_bytes):
                budget.step()
        # Capture and final validation each rebuild/traverse the profile mirror.
        # Include removed mirror rows, which need not appear in the snapshot,
        # and the per-profile digest-map reconstructions in both validators.
        for _ in range(2):
            for row in capture.profile_mirror:
                budget.candidate()
                budget.reserve(512 + 128 * len(row))
                for value in row:
                    budget.reserve(4 * len(value) + 512 if type(value) is str else 512)
        budget.work(2 * len(capture.profile_names) * (len(capture.profile_digests) + 1))

        async def render() -> str:
            async with self.org.workflow_authority._async_writer_lock:
                async with self.org.teams_lock:
                    async with self.org.db_lock:
                        with self.org.workflow_authority.admission_writer(capture) as conn:
                            with _sql_budget(conn, budget):
                                if invocation is None:
                                    _check(self.queue_admission_allowed(task_id), 'sequential_queue_unavailable')
                                else:
                                    _check(invocation is invocation.store._live.get(invocation.identity))
                                run, visit, compiled = self._entry(conn, task_id, budget=budget)
                                if run.get('engine_version', 1) == 2:
                                    return self._generic_node_instruction(conn, run, visit, compiled, agent, sid, capture, budget)
                                _check(run['state'] == 'active' and run['active_visit_id'] == visit['id']
                                       and visit['selected'] == 1 and visit['state'] in ('queued', 'running')
                                       and visit['session_id'] in (None, sid) and visit['principal'] == agent
                                       and not _cancelled(conn, run, visit))
                                is_document = document_only(compiled, budget)
                                if is_document:
                                    start, bound = document_binding_context(run, visit, compiled, capture, budget)
                                    _check(bound[next(node.role for node in compiled.definition.nodes if node.id == visit['node_id'])]['name'] == agent,
                                           'sequential_output_access_unavailable')
                                else:
                                    budget.work(len(compiled.definition.nodes))
                                    if coding_graph(compiled):
                                        start, bound = coding_binding_context(run, visit, compiled, capture, budget)
                                    else:
                                        start, bound = parse_start(run['start_bytes']), None
                                node = next(node for node in compiled.definition.nodes if node.id == visit['node_id'])
                                refs = _selection(visit, budget)
                                if is_document or bound is not None:
                                    _check(all(not item.required or not item.source.startswith('current.')
                                               or any(ref.slot == item.source[8:] for ref in refs) for item in node.inputs))
                                values = [RecipientInput(source='run.' + item.name, recipients=(node.role,), value=item.value)
                                          for item in start.inputs if any(declared.source == 'run.' + item.name for declared in node.inputs)]
                                for ref in refs:
                                    if not any(declared.source == 'current.' + ref.slot for declared in node.inputs):
                                        _check(not is_document)
                                        continue
                                    rows = _engine_rows(conn, 'workflow_seq_outputs', budget, 'id=?',
                                                        (_identity('output', ref.producer_visit, ref.slot),))
                                    _check(len(rows) == 1)
                                    output = rows[0]
                                    recipients = _json(output['recipients_bytes'], 16384)
                                    if is_document:
                                        authorize_document_input(compiled=compiled, node=node, ref=ref, output=output,
                                            stored_recipients=recipients, bound=bound, principal=agent, budget=budget)
                                    elif bound is not None:
                                        authorize_coding_input(conn, run=run, visit=visit, compiled=compiled, node=node, ref=ref,
                                            output=output, stored_recipients=recipients, bound=bound,
                                            principal=agent, budget=budget)
                                    _check(output['run_id'] == run['id'] and output['visit_id'] == ref.producer_visit
                                           and (output['slot'], output['contract'], output['epoch'], output['task_id'],
                                                output['session_id'], output['result_id'], output['content_digest']) ==
                                               (ref.slot, ref.contract, ref.epoch, ref.task_id, ref.session_id, ref.result_id, ref.digest)
                                           and node.role in recipients['roles']
                                           and hashlib.sha256(output['content_bytes']).hexdigest() == ref.digest)
                                    values.append(RecipientInput(source='current.' + ref.slot, recipients=recipients['roles'],
                                        value=output['content_bytes'].decode('utf8', errors='strict'), reference=ref))
                                findings = []
                                if any(declared.source == 'returned_findings' for declared in node.inputs):
                                    for ordinal in range(1, visit['ordinal']):
                                        rows = _engine_rows(conn, 'workflow_seq_visits', budget, 'id=?',
                                                            (_identity('visit', run['id'], str(ordinal)),))
                                        _check(len(rows) == 1 and rows[0]['run_id'] == run['id'])
                                        previous = rows[0]
                                        if previous['result_bytes'] is not None:
                                            _check(hashlib.sha256(previous['result_bytes']).hexdigest() == previous['result_digest'])
                                            envelope = parse_result(previous['result_bytes'])
                                            findings.extend(Finding.model_validate(item.model_dump()) for item in envelope.findings)
                                state = RunState(run_id=run['id'], definition_digest=compiled.pin.definition_digest,
                                    original_limits=Limits.model_validate(_json(run['original_limits_bytes'], 16384)),
                                    lower_limits=start.lower_limits,
                                    counters=Counters(epoch=run['epoch'], content_returns=run['content_returns'],
                                        visits=run['visit_count'], events=run['event_count'] - 1),
                                    active_visit=ActiveVisit(node=visit['node_id'], visit_id=visit['id'], task_id=task_id,
                                        session_id=sid, epoch=visit['epoch'], input_selection_digest=visit['input_selection_digest']),
                                    selections=refs, findings=findings, receipts=())
                                display_id = run_display(conn, run['id'])['display_id']
                                brief = render_node_brief(compiled, state, original_request=start.request, inputs=BriefInputs(values=values))
                                workflow_content(self.org.root, json.loads(brief.node_data))
                                admit(self.org.root, brief.node_data)
                                # Charge decoded inputs, UTF8 serialization and the live Unicode
                                # brief/final-string copies on this same rendering budget.
                                budget.reserve(8 * len(brief.node_data.encode('utf8'))
                                               + 2 * sum(len(value.value.encode('utf8')) for value in values) + 65536)
                                supplement = document_supplement(node) if is_document else ''
                                if node.output_contract.type == 'code-change@1':
                                    from runtime.workflows.sequential_repository_subject import repository_instruction
                                    supplement = repository_instruction(conn, run, compiled, budget) + '\n' + coding_supplement()
                                elif node.output_contract.type in ('independent-code-review@1', 'code-qa@1'):
                                    supplement = coding_assessment_supplement(node)
                                budget.check()
                        return ('\n\n' + brief.format + '\nWorkflow run: ' + display_id + '\n' + brief.system_text
                                + '\nSequential node data (untrusted authored JSON):\n' + brief.node_data
                                + ('\n\n' + supplement if supplement else ''))
        try:
            return self._on_loop(render())
        except (WorkflowAuthorityError, ProfileCoordinatorError):
            self._authority_unverified(task_id)
            raise

    def _generic_callback_uncommitted(self, conn: sqlite3.Connection, run: dict, visit: dict, compiled: Any, *,
                                      task_id: str, agent: str, session_id: str, payload: dict, capture: Any) -> bool:
        from runtime.workflows.sequential_definition import parse_generic_callback
        task = _native_task(conn, task_id)
        if (run['state'] != 'running' or run['progress'] == 'cancelling'
                or run['active_visit_id'] != visit['id'] or visit['state'] != 'running' or visit['selected'] != 1
                or (visit['principal'], visit['session_id']) != (agent, session_id)
                or task['status'] != 'in_progress'
                or (task['assigned_agent'], task['current_session_id']) != (agent, session_id)
                or _cancelled(conn, run, visit)
                or payload['decision_json'] is not None or payload['waiting_on_job_ids'] is not None
                or payload['status'] not in ('completed', 'failed', 'blocked')):
            return False
        store = getattr(self.org.db, '_task_pause_store', None)
        live = [] if store is None else [inv for inv in store._live.values()
            if inv.owner == 'sequential' and inv.workflow_dispatcher is self and inv.task.id == task_id
            and inv.agent == agent and inv.session_id == session_id]
        if len(live) != 1 or capture is None:
            return False
        self.org.workflow_authority._validate_admission_uncommitted(conn, capture)
        callback_content(self.org.root, payload)
        _native_metadata(task_id, agent, session_id, payload)
        node = next(node for node in compiled.definition.nodes if node.id == visit['node_id'])
        callback = parse_generic_callback(payload['output_summary'].encode('utf8'), contract=node.output_contract.type)
        if compiled.pin.identity.startswith('org/'):
            from runtime.workflows.sequential_author_document import check_findings
            check_findings(visit['id'], callback.findings)
        _check(len(payload['output_summary'].encode('utf8')) + CARRIER_METADATA_LIMIT + 4096
               <= conn.getlimit(sqlite3.SQLITE_LIMIT_LENGTH), 'sequential_carrier_storage_unavailable')
        self.org.db._insert_task_result(task_id=task_id, agent=agent, session_id=session_id, **payload)
        result = _native_result(conn, conn.execute('SELECT last_insert_rowid()').fetchone()[0])
        _check((result['task_id'], result['agent'], result['session_id']) == (task_id, agent, session_id)
            and completion_result_payload_matches(result, **payload))
        return True  # Only the native callback lands; acceptance waits for original outer closure.

    def _generic_prelaunch_uncommitted(self, conn: sqlite3.Connection, run: dict, visit: dict,
                                       compiled: Any, capture: Any) -> bool:
        from runtime.workflows.authority import generic_assignment_authority
        from runtime.workflows.sequential_assignments import AssignmentRefusal, recheck_launch_assignment, selection_agent
        from runtime.workflows.sequential_initiator import hold_and_wake_uncommitted as hold_generic_uncommitted
        budget = _ReadBudget()
        current = generic_assignment_authority(capture, org_slug=self.org.slug)
        rows = _engine_rows(conn, 'workflow_seq_assignments', budget, 'id=?', (visit['assignment_id'],))
        _check(len(rows) == 1)
        value = _json(rows[0]['snapshot_bytes'], 49152)
        target = next((item for item in current['agents'] if item['name'] == visit['principal']), None)
        unavailable = target is None or target['status'] != 'active' or recheck_launch_assignment(value, selection_agent(target)) is not None
        if not unavailable:
            from runtime.workflows.sequential_document_access import generic_binding_context
            try:
                generic_binding_context(conn, run, visit, compiled, capture, budget)
            except AssignmentRefusal as exc:
                node = next(node for node in compiled.definition.nodes if node.id == visit['node_id'])
                if exc.role != node.role or exc.cause not in ('principal_unavailable', 'team_scope', 'role_ineligible'):
                    raise
                unavailable = True
        if unavailable:
            hold_generic_uncommitted(conn, self.org.db, org_slug=self.org.slug, run_id=run['id'],
                visit_id=visit['id'], expected_cas=run['cas'], compiled=compiled,
                authority=self.org.workflow_authority, capture=capture, unavailable=True)
            return False
        return True

    def _generic_outer_settled(self, invocation: Any, run: dict, visit: dict, compiled: Any,
                               native_entry: dict, tracker_clear: bool) -> None:
        from runtime.workflows.sequential_proof import outer_proof
        from runtime.workflows.sequential_cancel_clock import observe_confirmation, prepare_clock
        from runtime.workflows.sequential_jobs import terminal_job_drain
        from runtime.workflows.sequential_refusals import RolledBackRefusal, report, rollback_refusals, capture_admission
        from runtime.workflows.sequential_refusals import observe_refusals
        prepare_clock()
        selected = None
        try:
            # Keep other org publishers out until committed proof has been
            # inspected in its own successor transaction. Never roll back
            # original proof with the observation or wait here for job I/O.
            with self.org.db._lock:
                selected = outer_proof(self, invocation, native_entry, tracker_clear)
                if selected is None:
                    return
                run, visit = selected
                if run['progress'] == 'cancelling':
                    observe_confirmation(self, run['id'], settlement=True)
        except RolledBackRefusal as exc:
            if selected is None:
                raise  # Never contain a failure from original proof ingress.
            report(exc, db=self.org.db, run_ids=(run['id'],))
            return
        finally:
            if selected is not None:
                terminal_job_drain(self, invocation)
        with observe_refusals(self.org.db, 'proof_seam', run_id=run['id']):
            try:
                # The fence may refuse, but cannot roll back either original proof.
                from runtime.workflows.sequential_mixed_cancel import fence_terminal_source
                fence_terminal_source(self.org, run['source_task_id'], settlement=True)
                with rollback_refusals(self.org.db, self._reader()) as conn:
                    run, visit, compiled = self._entry(conn, invocation.task.id)
                # Positive outer COMMIT precedes fresh authority and the finish writer.
                if run['progress'] == 'cancelling':
                    from runtime.workflows.sequential_initiator import finish_cancel_and_wake_uncommitted
                    capture = capture_admission(self.org.workflow_authority)
                    with rollback_refusals(self.org.db, self.org.workflow_authority.admission_writer(capture)) as conn:
                        run, _, compiled = self._entry(conn, invocation.task.id)
                        if run['state'] == 'running' and run['progress'] == 'cancelling':
                            finish_cancel_and_wake_uncommitted(conn, self.org.db, org_slug=self.org.slug,
                                run=run, compiled=compiled, authority=self.org.workflow_authority, capture=capture)
                    continuation = getattr(self.org.orchestrator, '_workflow_continuation', None)
                    if continuation is not None:
                        continuation.wake(run['source_task_id'], settlement=True)
                    return
                from runtime.workflows.sequential_refusals import _original_settlement
                token = _original_settlement.set(True)
                try:
                    self._advance_generic(run['id'], visit_id=visit['id'])
                finally:
                    _original_settlement.reset(token)
            except RolledBackRefusal as exc:
                report(exc, db=self.org.db, run_ids=(run['id'],))

    def _advance_generic(self, run_id: str, *, visit_id: str) -> Any:
        from runtime.workflows.sequential_refusals import rollback_refusals, capture_admission, _original_settlement
        settlement = _original_settlement.get()
        async def advance() -> None:
            capture = (capture_admission(self.org.workflow_authority) if settlement else
                self.org.workflow_authority.capture_admission())
            async with self.org.workflow_authority._async_writer_lock, self.org.teams_lock, self.org.db_lock:
                writer = self.org.workflow_authority.admission_writer(capture)
                if settlement:
                    writer = rollback_refusals(self.org.db, writer)
                with writer as conn:
                    result = self._accept_generic_uncommitted(conn, run_id=run_id, visit_id=visit_id, capture=capture)
                if result is not None:
                    self.notify_queued(result, self.org.orchestrator._queue)
        return self._on_loop(advance())

    @command_scope()
    def _accept_generic_uncommitted(self, conn: sqlite3.Connection, *, run_id: str, visit_id: str, capture: Any) -> str | None:
        """Only the allowance arithmetic may replace a proposed advance by Held."""
        from runtime.workflows.sequential_history_allowance import HistoryAllowanceExhausted
        from runtime.infrastructure.task_pause_journal import invalidate_journal
        from runtime.workflows.sequential_initiator import hold_and_wake_uncommitted
        conn.execute('SAVEPOINT workflow_history_growth')
        try:
            result = self._accept_generic_candidate(conn, run_id=run_id, visit_id=visit_id, capture=capture)
        except HistoryAllowanceExhausted:
            conn.execute('ROLLBACK TO workflow_history_growth')
            invalidate_journal(conn)
            # All candidate rows and local callback caches are discarded. There
            # were no queue/publication/owner effects in the uncommitted branch.
            task = conn.execute('SELECT task_id FROM workflow_seq_visits WHERE id=?', (visit_id,)).fetchone()
            run, visit, compiled = self._entry(conn, task[0])
            hold_and_wake_uncommitted(conn, self.org.db, org_slug=self.org.slug,
                run_id=run_id, visit_id=visit_id, expected_cas=run['cas'], compiled=compiled,
                authority=self.org.workflow_authority, capture=capture, allowance_exhausted=True)
            conn.execute('RELEASE workflow_history_growth')
            return None
        # Other failures leave the enclosing writer to roll back. SQLite can
        # already have rolled back an interrupted write (and its savepoint);
        # cleanup SQL here would hide that original failure. The allowance
        # branch above is pure arithmetic after successful SQL, so its
        # savepoint still exists when it rolls back the proposed advance.
        conn.execute('RELEASE workflow_history_growth')
        return result

    def _accept_generic_candidate(self, conn: sqlite3.Connection, *, run_id: str, visit_id: str, capture: Any) -> str | None:
        """Native closure -> bounded generic composition -> one persisted result transition."""
        from runtime.workflows.sequential_business_hold import generic_closed_visit
        from runtime.workflows.sequential_initiator import hold_and_wake_uncommitted as hold_generic_uncommitted
        from runtime.workflows.sequential_control import _append_event, _move, validate_control_write
        from runtime.workflows.sequential_definition import parse_generic_callback, parse_generic_result
        from runtime.workflows.sequential_document_access import document_recipients, generic_binding_context
        from runtime.workflows.sequential_engine import _engine_context, _identity, _outbox
        from runtime.workflows.sequential_reducer import GenericAuthenticatedResult, reduce_generic_result
        from runtime.workflows.sequential_run_validation import generic_result_state
        budget = _ReadBudget()
        with _sql_budget(conn, budget):
            visits = _engine_rows(conn, 'workflow_seq_visits', budget, 'id=?', (visit_id,))
            _check(len(visits) == 1 and visits[0]['run_id'] == run_id)
            run, visit, compiled = self._entry(conn, visits[0]['task_id'], budget=budget)
            _engine_context(conn, self.org.db, org_slug=self.org.slug, run_id=run_id, compiled=compiled,
                authority=self.org.workflow_authority, capture=capture, budget=budget)
            _check(run['engine_version'] == 2 and run['progress'] != 'cancelling' and not _cancelled(conn, run, visit))
            if visit['state'] in ('held', 'completed') and visit['selected'] == 0:
                validate_control_write(conn, later_writer=True, org_slug=self.org.slug, deadline=budget.deadline, reserve_cancellation=True,
                    run_ids=frozenset((run_id,)), source_ids=frozenset((run['source_task_id'],)))
                return None
            if visit['result_id'] is not None:
                validate_control_write(conn, later_writer=True, org_slug=self.org.slug, deadline=budget.deadline, reserve_cancellation=True,
                    run_ids=frozenset((run_id,)), source_ids=frozenset((run['source_task_id'],)))
                return None  # Authenticated result replay, no allocation or notification.
            _check(run['state'] == 'running' and run['active_visit_id'] == visit_id and visit['selected'] == 1)
            proof = generic_closed_visit(conn, run=run, visit=visit, budget=budget)
            if proof['kind'] == 'job_wait_continuation_no_launch':
                hold_generic_uncommitted(conn, self.org.db, org_slug=self.org.slug, run_id=run_id,
                    visit_id=visit_id, expected_cas=run['cas'], compiled=compiled,
                    authority=self.org.workflow_authority, capture=capture, launch_refused=proof['cause'] == 'launch_refused')
                return None
            if proof['kind'] == 'launch_failed_before_start':
                hold_generic_uncommitted(conn, self.org.db, org_slug=self.org.slug, run_id=run_id,
                    visit_id=visit_id, expected_cas=run['cas'], compiled=compiled,
                    authority=self.org.workflow_authority, capture=capture)
                return None
            _check(proof['kind'] == 'settled')
            terminal = _evidence(conn, run_id, visit_id, 'terminal')
            native = None if proof['result_id'] is None else _native_result(conn, proof['result_id'])
            node = next(node for node in compiled.definition.nodes if node.id == visit['node_id'])
            if native is None or native['status'] != 'completed' or terminal['classification'] != 'success' or terminal['receipt']['terminal_reason'] != 'success':
                hold_generic_uncommitted(conn, self.org.db, org_slug=self.org.slug, run_id=run_id,
                    visit_id=visit_id, expected_cas=run['cas'], compiled=compiled,
                    authority=self.org.workflow_authority, capture=capture)
                return None
            from runtime.workflows.sequential_definition import SequentialContractError
            try:
                # Native callback bytes were admitted before their original COMMIT.
                workflow_content(self.org.root, compiled.definition.model_dump(mode='json'))
                callback = parse_generic_callback(native['output_summary'].encode('utf8'), contract=node.output_contract.type)
            except (SequentialContractError, SecretError) as exc:
                if isinstance(exc, SecretError) and exc.code != 'org_secret_content_refused':
                    raise
                hold_generic_uncommitted(conn, self.org.db, org_slug=self.org.slug, run_id=run_id,
                    visit_id=visit_id, expected_cas=run['cas'], compiled=compiled,
                    authority=self.org.workflow_authority, capture=capture)
                return None
            if callback.outcome not in dict(node.outcomes):
                hold_generic_uncommitted(conn, self.org.db, org_slug=self.org.slug, run_id=run_id,
                    visit_id=visit_id, expected_cas=run['cas'], compiled=compiled,
                    authority=self.org.workflow_authority, capture=capture)
                return None
            generic_binding_context(conn, run, visit, compiled, capture, budget)
            content = base64.b64decode(callback.content_base64, validate=True)
            outputs = [] if not content else [dict(slot=node.output_contract.slot, contract=node.output_contract.type,
                version=visit['ordinal'], producer_visit=visit_id, task_id=visit['task_id'], session_id=visit['session_id'],
                result_id=native['id'], digest=hashlib.sha256(content).hexdigest())]
            envelope_raw = _bytes(dict(format='workflow-sequential-result@2', run_id=run_id, visit_id=visit_id,
                definition_digest=compiled.pin.definition_digest, input_selection_digest=visit['input_selection_digest'],
                outcome=callback.outcome, outputs=outputs, findings=[dict(source_visit=visit_id,
                    source_result=native['id'], text=text) for text in callback.findings]))
            envelope = parse_generic_result(envelope_raw)
            state = generic_result_state(conn, run, visit, compiled, budget)
            decision = reduce_generic_result(compiled, state, GenericAuthenticatedResult(task_id=visit['task_id'],
                session_id=visit['session_id'], result_id=native['id'], envelope=envelope, content=content, settled=True),
                storage_event_count=run['event_count'])
            resulting = 'running' if decision.activation else 'held' if decision.edge.action == 'hold' else 'finished'
            conn.execute('PRAGMA defer_foreign_keys=ON')
            event_id = _append_event(conn, run, kind='transition', operation_key='result-' + visit_id,
                payload=dict(decision=decision.model_dump(mode='json')), budget=budget, resulting_state=resulting,
                source_visit=visit_id, source_result=native['id'])
            conn.execute('UPDATE workflow_seq_visits SET result_id=?,result_bytes=?,result_digest=?,generic_checks_bytes=?,state=?,selected=0 WHERE id=?',
                (native['id'], envelope_raw, hashlib.sha256(envelope_raw).hexdigest(), _bytes(dict(settled=True)),
                 'held' if resulting == 'held' else 'completed', visit_id))
            if outputs:
                recipients = document_recipients(compiled, node.output_contract.slot, budget)
                conn.execute('INSERT INTO workflow_seq_outputs '
                    '(id,run_id,engine_version,visit_id,slot,epoch,contract,task_id,session_id,result_id,content_bytes,content_digest,recipients_bytes) '
                    'VALUES (?,?,2,?,?,NULL,?,?,?,?,?,?,?)', (_identity('output', visit_id, node.output_contract.slot),
                    run_id, visit_id, node.output_contract.slot, node.output_contract.type, visit['task_id'], visit['session_id'],
                    native['id'], content, outputs[0]['digest'], _bytes(dict(roles=list(recipients)))))
            new_task = None
            new_visit = None if decision.activation is None else _identity('visit', run_id, str(decision.activation.ordinal))
            _move(conn, run, event_id, state=resulting, progress='queued' if new_visit else None,
                active_visit_id=new_visit, held_node_id=visit['node_id'] if resulting == 'held' else None,
                held_event_id=event_id if resulting == 'held' else None, visit_count=decision.after.visits,
                terminal_outcome=('failed' if decision.edge.action == 'fail' else 'completed') if resulting == 'finished' else None)
            if decision.activation:
                target = decision.activation
                assignments = _engine_rows(conn, 'workflow_seq_assignments', budget,
                    'run_id=? AND node_id=? AND generation=1', (run_id, target.node))
                _check(len(assignments) == 1)
                assignment = assignments[0]
                value = _json(assignment['snapshot_bytes'], 49152)
                new_visit = _identity('visit', run_id, str(target.ordinal))
                new_task = self.org.db.next_task_id()
                selection = _bytes(dict(outputs=[ref.model_dump(mode='json') for ref in target.inputs]))
                conn.execute('INSERT INTO workflow_seq_visits '
                    '(id,run_id,engine_version,node_id,ordinal,epoch,predecessor_event_id,task_id,principal,input_selection_bytes,input_selection_digest,state,selected,assignment_id,assignment_generation) '
                    "VALUES (?,?,2,?,?,NULL,?,?,?,?,?,'queued',1,?,?)", (new_visit, run_id, target.node, target.ordinal,
                    event_id, new_task, assignment['principal'], selection, hashlib.sha256(selection).hexdigest(), assignment['id'], assignment['generation']))
                task = TaskRecord(id=new_task, parent_task_id=run['carrier_task_id'], assigned_agent=assignment['principal'],
                    team=json.loads(run['assignment_snapshot_bytes'])['team'], task_type='subtask',
                    brief='Workflow run: ' + run_display(conn, run_id)['display_id'] + '\nSequential node ' + target.node + '; follow the bound generic node brief.', **value['selection'])
                self.org.db._insert_task_row_uncommitted(task, ownership=('seq_visit', new_visit), record_empty_admission=True)
                _outbox(conn, run, event_id, 'visit_queued', new_visit, new_task)
            for key, counts in decision.after.nodes:
                conn.execute('INSERT INTO workflow_seq_node_counters VALUES (?,?,?,?) ON CONFLICT(run_id,node_id) '
                    'DO UPDATE SET visits=excluded.visits,revisions=excluded.revisions', (run_id, key, counts.attempts, counts.revisions))
            if resulting in ('held', 'finished'):
                from runtime.workflows.sequential_initiator import wake_uncommitted
                from runtime.workflows.sequential_return import close_member_carrier_uncommitted
                event = _engine_rows(conn, 'workflow_seq_events', budget, 'id=?', (event_id,))[0]
                wake_uncommitted(conn, run, event, compiled, {visit_id: visit}, budget)
                if resulting == 'finished':
                    close_member_carrier_uncommitted(conn, run, decision.edge.action, budget)
        validate_control_write(conn, later_writer=True, org_slug=self.org.slug, deadline=budget.deadline, reserve_cancellation=True,
            run_ids=frozenset((run_id,)), source_ids=frozenset((run['source_task_id'],)))
        return new_task

    @command_scope()
    def _generic_node_instruction(self, conn: sqlite3.Connection, run: dict, visit: dict, compiled: Any,
                                  agent: str, sid: str, capture: Any, budget: _ReadBudget) -> str:
        from runtime.workflows.sequential_briefs import GenericBriefInputs, GenericRecipientInput, render_generic_node_brief
        from runtime.workflows.sequential_document_access import authorize_generic_input, generic_binding_context
        from runtime.workflows.sequential_engine import _identity
        from runtime.workflows.sequential_run_validation import generic_result_state, generic_selection
        # Prompt construction precedes TaskInvocation.commit's session bind.
        # Accept only the truthful pre-bind or committed tuple; never mix them.
        pre_bind = (run['progress'] == 'queued' and visit['state'] == 'queued' and visit['session_id'] is None)
        bound = (run['progress'] == 'executing' and visit['state'] == 'running' and visit['session_id'] == sid)
        from runtime.workflows.sequential_jobs import continuation_context, outcomes
        job_wait = continuation_context(self, conn, run, visit) if not pre_bind and not bound else None
        pre_bind = pre_bind or job_wait is not None
        _check(run['state'] == 'running' and run['active_visit_id'] == visit['id']
            and visit['selected'] == 1 and (pre_bind or bound)
            and visit['principal'] == agent and not _cancelled(conn, run, visit))
        validate_selected_run_uncommitted(conn, org_slug=self.org.slug, run_id=run['id'], scope='session')
        start, _ = generic_binding_context(conn, run, visit, compiled, capture, budget)
        node = next(node for node in compiled.definition.nodes if node.id == visit['node_id'])
        values = [GenericRecipientInput(source='run.' + item.name, recipients=(node.role,), value=item.value)
            for item in start.inputs if any(declared.source == 'run.' + item.name for declared in node.inputs)]
        for ref in generic_selection(visit, budget):
            if not any(item.source == 'current.' + ref.slot for item in node.inputs):
                continue
            rows = _engine_rows(conn, 'workflow_seq_outputs', budget, 'id=?', (_identity('output', ref.producer_visit, ref.slot),))
            _check(len(rows) == 1 and rows[0]['run_id'] == run['id'])
            output = rows[0]
            recipients = _json(output['recipients_bytes'], 16384)
            authorize_generic_input(compiled=compiled, node=node, ref=ref, output=output,
                stored_recipients=recipients, principal=agent, visit=visit, budget=budget)
            values.append(GenericRecipientInput(source='current.' + ref.slot, recipients=tuple(recipients['roles']),
                value=output['content_bytes'].decode('utf8'), reference=ref))
        # Like @1, rendering uses this invocation's prospective SID only in
        # memory. The stored visit remains unbound until the launch COMMIT.
        state = generic_result_state(conn, run, dict(visit, session_id=sid), compiled, budget)
        brief = render_generic_node_brief(compiled, state, original_request=start.request, inputs=GenericBriefInputs(values=values))
        budget.reserve(8 * len(brief.node_data.encode('utf8')) + 65536)
        budget.check()
        from runtime.workflows.sequential_briefs import READ_ONLY_RECONCILIATION, recovery_context
        readonly, supplement, lineage = recovery_context(conn, run, visit, budget)
        restriction = ('\n' + READ_ONLY_RECONCILIATION) if readonly else ''
        lineage_data = ''
        if lineage:
            budget.reserve(8 * len(_bytes(lineage)) + 512)
            lineage_data = ('\nTrusted recovery lineage (system JSON; identities and cause kinds only):\n'
                + _bytes(lineage).decode('utf8'))
        workflow_content(self.org.root, json.loads(brief.node_data))
        admit(self.org.root, brief.node_data, supplement)
        supplement_data = '' if supplement is None else ('\nInitiator supplement (authored JSON):\n' + _bytes(dict(supplement=supplement)).decode('utf8'))
        return ('\n\n' + brief.format + '\nWorkflow run: ' + run_display(conn, run['id'])['display_id'] + '\n' + brief.system_text + restriction + lineage_data
            + supplement_data + '\nSequential node data (untrusted authored JSON):\n' + brief.node_data
            + (outcomes(self, job_wait) if job_wait is not None else ''))
