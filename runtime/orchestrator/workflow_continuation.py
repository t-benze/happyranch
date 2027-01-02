"""Workflow dependency observations and ordinary initiator continuations.

The native callback writer owns result admission. This bridge never commits a
callback, invents a result identity, or treats an inbox wake as task completion.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from collections import deque
from collections.abc import AsyncIterator
from contextlib import ExitStack, asynccontextmanager, closing, contextmanager
from contextvars import ContextVar
from typing import Any, Callable, Iterator

from runtime.infrastructure.async_work import joined_thread
from runtime.infrastructure.task_pause_controls import PauseControlError
from runtime.orchestrator.fanout_dispatch import fanout_join_ready

from runtime.workflows.sequential_history import _ReadBudget, _bytes, _require


_control_capture: ContextVar[Any] = ContextVar('workflow_continuation_capture', default=None)
_start_capture: ContextVar[Any] = ContextVar('workflow_start_capture', default=None)


# Shared across callback/orchestrator bridges and reattachments for this daemon.
_terminal_warnings: set[tuple[str, str]] = set()
_warning_lock = threading.Lock()


def _warn_initiator(org: Any, task_id: str, value: dict | None) -> bool:
    # Unconsumed notifications and final decision receipts can outlive every run.
    pending_work = bool(value and value['pending'] and value['has_unfinished'])
    disposition = value['disposition'] if value else None
    key = (str(org.root), task_id)
    with _warning_lock:
        if disposition != 'initiator_terminal':
            _terminal_warnings.discard(key)
            return pending_work and disposition == 'unavailable'
        if not pending_work or key in _terminal_warnings:
            return False
        _terminal_warnings.add(key)
        return True


def decision_schemas() -> list[dict]:
    """Closed served alternatives for the same internal NextStep grammar."""
    from runtime.workflows.sequential_contracts import GenericControl, GenericStartCommand

    def inline_model(model: Any) -> dict:
        schema = model.model_json_schema()
        definitions = schema.pop('$defs', {})
        def inline(value: Any) -> Any:
            if isinstance(value, dict):
                if '$ref' in value:
                    return inline(definitions[value['$ref'].rsplit('/', 1)[-1]])
                return {key: inline(item) for key, item in value.items()}
            if isinstance(value, list):
                return [inline(item) for item in value]
            return value
        return inline(schema)

    control = inline_model(GenericControl)
    control['allOf'] = [
        {'if': {'properties': {'action': {'const': 'cancel'}}},
         'then': {'not': {'anyOf': [{'required': [key]} for key in ('supplement', 'target_agent_id', 'model', 'reasoning_effort')]}}},
        {'if': {'properties': {'action': {'const': 'retry'}}}, 'then': {'not': {'required': ['supplement']}}},
        {'if': {'properties': {'action': {'const': 'rebrief'}}},
         'then': {'required': ['supplement'], 'properties': {'supplement': {'type': 'string', 'minLength': 1, 'maxLength': 16384}}}},
        {'if': {'properties': {'action': {'const': 'reassign'}}},
         'then': {'required': ['target_agent_id'], 'properties': {'target_agent_id': {'type': 'string', 'minLength': 1}}},
         'else': {'not': {'required': ['target_agent_id']}}},
    ]
    ids = dict(type='array', maxItems=32, uniqueItems=True,
        items=dict(type='string', minLength=1, pattern='^[^\u0000]+$'))
    return [dict(type='object', additionalProperties=False, required=['action', key],
        properties=dict(action=dict(const=action), consume_notifications=ids, **{key: payload}))
        for action, key, payload in (
            ('workflow_control', 'workflow', control),
            ('workflow_wait', 'run_ids', dict(ids, maxItems=4096)),
            ('workflow_start', 'workflows', dict(type='array', minItems=1, maxItems=8,
                items=inline_model(GenericStartCommand))))]


@contextmanager
def _source_roster(db: Any, task_id: str | None = None) -> Iterator[bool]:
    """Only the outer synchronous owner can take the roster before DB.

    Prompts and child reads also serve unrelated tasks. The cheap ownership
    probe only selects the lock. The full read still proves current ownership.
    Nested writer reads use the manager captured by TaskInvocation instead.
    """
    bridge = getattr(db, '_workflow_continuation', None)
    if bridge is None or db._lock._is_owned():
        yield False
        return
    if task_id is not None:
        from runtime.workflows.recovery import classify_task
        if classify_task(db, task_id, org_slug=bridge.org.slug).kind != 'seq_source_wait_set':
            yield False
            return
    from runtime.infrastructure.team_move_store import TeamMoveError
    from runtime.orchestrator.canonical_roster import canonical_roster
    with ExitStack() as stack:
        try:
            stack.enter_context(canonical_roster(bridge.org.orchestrator._paths.root))
        except TeamMoveError:
            yield False
            return
        yield True


def observation(db: Any, task_id: str, *,
                expected_result: tuple[str, str, int] | None = None,
                ordinary_wake: bool = False, manager: Any = None) -> dict | None:
    """One coherent, read-only observation; absence alone retains legacy rules."""
    ordinary_wake = ordinary_wake and not db._lock._is_owned()
    with db.coherent_read_view() as conn:
        value, task = _observe_in_view(conn, db, task_id, expected_result=expected_result,
                                      ordinary_wake=ordinary_wake)
    return _observed_disposition(db, value, task, manager=manager)


def _observe_in_view(conn: Any, db: Any, task_id: str, *,
                     expected_result: tuple[str, str, int] | None = None,
                     ordinary_wake: bool = False, preview: bool = False,
                     ordinary_return: bool = False, admission: bool = False, repair: bool = False,
                     invocation: Any = None, child_id: str | None = None, refusal_check: bool = False,
                     recovered_receipt: bool = False
                     ) -> tuple[dict | None, dict | None]:
    """An ordinary purpose must be selected before entering an owned read."""
    from runtime.workflows.sequential_initiator import observe_dependencies
    from runtime.workflows.sequential_source_questions import source_rows
    from runtime.workflows.sequential_history import _ReadBudget, _sql_budget
    value = observe_dependencies(conn, db, task_id, reuse_validated_page=True,
                                 expected_result=expected_result, ordinary_wake=ordinary_wake,
                                 preview=preview, ordinary_return=ordinary_return,
                                 capture_event=admission and invocation is not None
                                 and 'ordinary_return' not in invocation.metadata
                                 and (not invocation.commit_entered or invocation.event_owner is not None))
    if value is None:
        return None, None
    budget = _ReadBudget()
    with _sql_budget(conn, budget):
        rows = source_rows(conn, task_id, budget)
        _require(len(rows) == 1, 'initiator_identity_conflict')
        task = rows[0]
        # The original producer has checked the exact landed report. Its
        # status transition may still be in flight. Recovery requires closure.
        active = value['ordinary_outstanding']
        if (admission and not value['pending'] and not value['has_unfinished']
                and (not active or not repair and child_id and active == [child_id])
                and not value['ordinary_join_outstanding']
                and task['task_type'] == 'task' and task['status'] == 'in_progress'
                and task['block_kind'] == 'delegated' and task['cancelled_at'] is None
                and task['active_chain'] is None):
            from runtime.orchestrator.ordinary_return import Join, check_omission
            # A matched clear still owns its original mismatch or rollback
            # wake. A later receipt selected without that chain must prove
            # the current obligation. A retained fanout also needs this
            # check once a refusal has consumed the original handoff.
            untagged = invocation and invocation.owner == 'ordinary' and not invocation.metadata
            join = not active and (recovered_receipt or child_id is None and (
                repair and invocation is None or untagged))
            if task['active_fanout'] is None or join:
                identity = check_omission(db, task, budget, conn=conn, repair=repair,
                    invocation=invocation, refusal_check=refusal_check, dependencies=value if join else None)
                if isinstance(identity, Join):
                    task['join'] = identity
                else:
                    task['dispatch'] = identity
    return value, task


def _observed_disposition(db: Any, value: dict | None, task: dict | None, *,
                          roster_owned: bool = False, manager: Any = None) -> dict | None:
    if value is not None and task is not None:
        value['disposition'] = 'initiator_terminal' if task['status'] in ('completed', 'failed', 'cancelled', 'superseded') else 'pending'
        value['unavailable_reason'] = None
        if value['disposition'] == 'pending':
            continuation = getattr(db, '_workflow_continuation', None)
            if continuation is not None:
                from runtime.orchestrator.prompt_loader import load_agent_with_revision
                try:
                    # No first file read under a borrowed DB lock. Only enter
                    # the reentrant loader here under uninterrupted ownership.
                    current = manager
                    if current is None and (roster_owned or not db._lock._is_owned()):
                        current = load_agent_with_revision(continuation.org.orchestrator._paths, task['assigned_agent'])
                    agent = current[0] if current is not None else None
                    available = (agent is not None and agent.name == task['assigned_agent']
                        and agent.role == 'manager' and agent.team == task['team']
                        and continuation.org.teams.executable_manager_for_team(task['team']) == task['assigned_agent'])
                    if available and (task.get('dispatch') or task.get('join') or 'event_owner' in value):
                        task['roster'] = bytes.fromhex(current[1])
                except (OSError, ValueError, TypeError, KeyError):
                    available = False
                if not available:
                    value.update(disposition='unavailable', unavailable_reason='initiator_agent_unavailable')
    return value


def ready(orch: Any, task: Any, *, ordinary_wake: bool = True, manager: Any = None) -> bool:
    """Inbox readiness admits its own initiator, never an enclosing parent."""
    try:
        value = observation(orch._db, task.id, ordinary_wake=ordinary_wake, manager=manager)
        return bool(value and value['pending'] and value['disposition'] == 'pending' and task.task_type == 'task'
            and task.status == 'in_progress' and task.block_kind == 'delegated'
            and task.cancelled_at is None)
    except (ValueError, TypeError, sqlite3.Error):
        return False


def delegated_entry(orch: Any, task: Any, *, ordinary_return: bool, admission: bool = False,
                    manager: Any = None, invocation: Any = None, refusal_check: bool = False,
                    compare_event: bool = False) -> tuple[bool, list | None]:
    """Read both joins once. Only an eligible event may cross a live join."""
    from runtime.orchestrator.ordinary_return import Delivery
    expected = invocation.metadata.get('ordinary_return') if invocation else None
    joining = invocation and invocation.join_owner is not None
    if (refusal_check and not joining or invocation and 'ordinary_return' in invocation.metadata) and not isinstance(expected, Delivery):
        return False, None
    db = orch._db
    ordinary_wake = (compare_event and not invocation.commit_entered) or not db._lock._is_owned()
    try:
        with _source_roster(db, task.id) as owned, db.coherent_read_view() as conn:
            value, source = _observe_in_view(conn, db, task.id, ordinary_wake=ordinary_wake,
                ordinary_return=ordinary_return, admission=admission,
                repair=bool(expected and expected.repair), invocation=invocation,
                child_id=expected.identity[11][0] if expected else None,
                refusal_check=refusal_check)
            _observed_disposition(db, value, source, roster_owned=owned, manager=manager)
            if value is not None and value['disposition'] == 'unavailable':
                if expected is not None:
                    invocation.return_reason = 'roster'
                return False, None
            if joining or compare_event or value and ('event_owner' in value or source.get('join')):
                if (not value or not source.get('roster')
                        or source['assigned_agent'] != task.assigned_agent or source['team'] != task.team
                        or source['revision_count'] != task.revision_count
                        or source['current_session_id'] != task.current_session_id
                        or source['orchestration_step_count'] != task.orchestration_step_count
                        or source['active_chain'] != task.active_chain or source['active_fanout'] != task.active_fanout
                        or source['status'] != 'in_progress' or source['block_kind'] != 'delegated'
                        or source['cancelled_at'] is not None or source['completed_at'] is not None):
                    return False, None
                join = source.get('join')
                if joining or join is not None:
                    if join is None or compare_event or invocation.event_owner is not None:
                        return False, None
                    evidence = (source['roster'], join.identity, join.payments)
                    if joining:
                        roster, identity, paid = invocation.join_owner
                        if (roster, identity) != evidence[:2]:
                            return False, None
                        if paid != join.payments:
                            # Only this take's own new debit may separate
                            # selection from duplicate settlement or failure.
                            if (not refusal_check or join.payments[:-1] != paid or not join.payments
                                    or join.payments[-1][1:4] != (invocation.session_id,
                                        invocation.refusal_attempt_id, invocation.identity)):
                                return False, None
                    elif invocation.commit_entered or refusal_check:
                        return False, None
                    elif not invocation.join_pending:
                        invocation.join_owner = evidence
                else:
                    if 'event_owner' not in value:
                        return False, None
                    evidence = (orch._workflow_continuation, source['roster'], value['event_owner'])
                    if compare_event:
                        if invocation.event_owner != evidence:
                            return False, None
                    else:
                        invocation.event_owner = evidence
            ids = value['ordinary_task_ids'] if value is not None else db.get_children(task.id)
            children = [db.get_task(task_id) for task_id in ids]
        if value is None:
            return False, children if expected is None else None
        if admission and invocation and (source.get('dispatch') or expected is not None):
            if (not expected or expected.attachment is not orch._workflow_continuation
                    or expected.identity != source.get('dispatch') or expected.roster != source.get('roster')):
                invocation.return_reason = 'owner'
                return False, None
        if admission and invocation:
            custody = source.get('custody')
            if custody is not None and not custody.current(orch._queue):
                invocation.return_reason = 'producer'
                return False, None
            invocation.return_custody = custody
            if invocation.join_pending:
                # An overlapping original take may identify an older
                # lifetime to await. Never return eligible on that proof.
                if (not joining and invocation.join_overlap and source.get('join')
                        and invocation.selecting_original and not invocation.event_owner):
                    invocation.join_owner = evidence
                return False, None
        event = (value['pending'] and value['disposition'] == 'pending' and task.task_type == 'task'
                 and task.status == 'in_progress' and task.block_kind == 'delegated'
                 and task.cancelled_at is None)
        return bool(event), children
    except (OSError, ValueError, TypeError, KeyError, OverflowError, RecursionError, PauseControlError, sqlite3.Error) as exc:
        if expected is not None:
            from runtime.orchestrator.ordinary_return import refusal
            invocation.return_reason = refusal(exc)
        return False, None


def ordinary_children(orch: Any, task: Any, *, manager: Any = None) -> list | None:
    """Workflow carriers never enter the ordinary chain/fanout barrier."""
    return delegated_entry(orch, task, ordinary_return=False, manager=manager)[1]


def _source_page(conn: sqlite3.Connection, after: str, high: str | None, budget: _ReadBudget) -> list:
    budget.reserve(33 * 512)
    query = ("SELECT CASE WHEN typeof(source_task_id)='text' AND "
             "length(CAST(source_task_id AS BLOB))<=256 THEN source_task_id END "
             "FROM workflow_seq_source_wait_sets WHERE source_task_id>?")
    params = (after,)
    if high is not None:
        query += " AND source_task_id<=?"
        params += (high,)
    with closing(conn.execute(query + " ORDER BY source_task_id LIMIT 33", params)) as cursor:
        rows = cursor.fetchall()
    for row in rows:
        budget.candidate()
        _require(type(row[0]) is str and row[0] > after, 'publication_discovery_invalid')
    return rows


class WorkflowContinuation:
    def __init__(self, org: Any) -> None:
        self.org = org
        self.db = org.db
        stamp = self.db.db_path.stat()
        self._file_identity = stamp.st_dev, stamp.st_ino
        # Private process-local evidence. Never record identities, exceptions,
        # SQL or payloads. A contention storm cannot grow this buffer.
        self._return_trace = deque(maxlen=128)
        # OrgState attaches separate callback and orchestrator bridge objects.
        # Their ephemeral original-owner handoff belongs to the shared DB.
        with self.db._lock:
            if not hasattr(self.db, '_workflow_cancel_publications'):
                self.db._workflow_cancel_publications = {}
            self._cancel_publications = self.db._workflow_cancel_publications

    @asynccontextmanager
    async def callback_admission(self, task_id: str, decision: dict | None,
                                 *, status: str = 'completed') -> AsyncIterator[None]:
        """File-backed control discovery happens before the native write fence."""
        if decision is not None and decision.get('action') in ('workflow_start', 'workflow_control', 'workflow_wait'):
            from runtime.daemon.coding_startup_validation import require_ready
            require_ready(self.db)
        from contextlib import nullcontext
        from runtime.workflows.sequential_refusals import observe_refusals
        control = decision is not None and decision.get('action') == 'workflow_control'
        observer = (observe_refusals(self.db, 'control', run_id=decision['workflow']['run_id'])
            if control else nullcontext())
        with observer:
            capture, starts = None, None
            from runtime.workflows.sequential_history import _ReadBudget, _sql_budget
            from runtime.workflows.sequential_source_questions import source_rows
            with self.db.coherent_read_view() as conn:
                budget = _ReadBudget()
                with _sql_budget(conn, budget):
                    identity = source_rows(conn, task_id, budget)
                    _require(len(identity) == 1, 'initiator_identity_conflict')
                with _sql_budget(conn, budget):
                    from runtime.workflows.sequential_engine import _engine_rows
                    priors = _engine_rows(conn, 'task_results', budget, 'id IN (SELECT id FROM task_results '
                        'WHERE task_id=? AND agent=? AND session_id=? LIMIT 1)',
                        (task_id, identity[0]['assigned_agent'], identity[0]['current_session_id']), columns=('id',))
                    prior = priors[0] if priors else None
            if decision and decision.get('action') == 'workflow_start' and 'workflows' in decision and prior is None:
                from runtime.infrastructure.db.tasks import RetryClaim
                from runtime.workflows.sequential_start import prepare_generic_batch, _policy, _require_runtime
                from runtime.workflows.sequential_release import generic_start_catalog
                task = self.db.get_task(task_id)
                _require(status == 'completed', 'workflow_start_completed_required')
                from runtime.workflows.sequential_start_discovery import read_start_source_v2
                from runtime.workflows.sequential_history import _ReadBudget, _sql_budget
                budget = _ReadBudget()
                with self.db.coherent_read_view() as conn, _sql_budget(conn, budget):
                    read_start_source_v2(conn, self.org, task_id=task_id, principal=task.assigned_agent,
                        session_id=task.current_session_id, budget=budget)
                _require_runtime(self.org)
                for command in decision['workflows']:
                    pin = command['definition']
                    if pin['identity'].startswith('org/'):
                        # prepare_generic_batch authenticates the author link and pin in SQL.
                        continue
                    compiled, = generic_start_catalog(pin['identity'] + '@' + str(pin['version']))
                    _require(compiled.pin.model_dump(mode='json') == pin, 'workflow_start_pin_conflict')
                source = RetryClaim.from_task(task)
                starts = (prepare_generic_batch(self.org, decision=_bytes(decision), source=source),
                    _policy(self.org, source))
            if status == 'completed' and decision and decision.get('action') == 'workflow_control':
                from runtime.workflows.sequential_control import prepare_control
                from runtime.workflows.sequential_definition import compile_generic_definition
                command = decision['workflow']
                with self.db.coherent_read_view() as conn:
                    row = conn.execute('SELECT d.definition_bytes,d.source_digest FROM workflow_seq_runs r '
                        'JOIN workflow_seq_definitions d ON d.id=r.definition_id '
                        'WHERE r.id=? AND r.source_task_id=? AND r.engine_version=2',
                        (command['run_id'], task_id)).fetchone()
                    _require(row is not None, 'workflow_run_not_owned')
                    compiled = compile_generic_definition(row[0], source_digest=row[1])
                from runtime.workflows.authority import WorkflowAuthorityError
                try:
                    capture = (compiled, prepare_control(self.org, command_bytes=_bytes(command), compiled=compiled))
                except WorkflowAuthorityError as exc:
                    from runtime.workflows.sequential_refusals import ControlAuthorityRefusal
                    raise ControlAuthorityRefusal(exc) from None
            # Originals are attached inside the callback transaction and rolled
            # back on refusal. Only its successful COMMIT publishes this handoff.
            with ExitStack() as captures:
                cancellations = {}
                token = _control_capture.set((capture, captures, cancellations))
                start_token = _start_capture.set(starts)
                try:
                    yield
                    def publish() -> None:
                        with self.db._lock:
                            for result_id, handoff in cancellations.items():
                                committed = self.db._conn.execute('SELECT 1 FROM workflow_seq_consumption_receipts WHERE result_id=?', (result_id,)).fetchone()
                                if committed is not None:
                                    handoff['owners'].committed = True
                                    self._cancel_publications[result_id] = handoff
                        # A result consumer can run after native COMMIT but before
                        # this context resumes. Complete its pending Stop here too;
                        # the shared locked pop lets only one publisher take it.
                        for result_id in cancellations:
                            self._publish_cancellation(result_id)
                    await joined_thread(publish)
                finally:
                    _control_capture.reset(token)
                    _start_capture.reset(start_token)

    @contextmanager
    def writer_ownership(self, task_id: str):
        """Profile/publisher leases surround only the synchronous native writer."""
        starts, control = _start_capture.get(), _control_capture.get()
        authority = starts[0][0].authority if starts is not None else (
            control[0][1].authority if control is not None and control[0] is not None else None)
        with ExitStack() as stack:
            if starts is not None:
                from runtime.infrastructure.db.tasks import RetryClaim
                from runtime.workflows.sequential_start import _policy
                # The route has finished its async lock waits. Refresh file
                # policy before publication leases or the native transaction.
                source = RetryClaim.from_task(self.db.get_task(task_id))
                revise_limit = _policy(self.org, source)
                _require(revise_limit == 0 or source.revision < revise_limit,
                    'workflow_start_revisions_exhausted')
                token = _start_capture.set((starts[0], revise_limit))
                stack.callback(_start_capture.reset, token)
            if authority is not None:
                stack.enter_context(self.org.workflow_authority._admission_ownership(authority))
            yield

    def admitted_uncommitted(self, invocation: Any) -> None:
        """The single snapshot call site, after a genuinely new SID is bound."""
        from runtime.workflows.sequential_initiator import snapshot_delivery
        snapshot_delivery(self.db._conn, invocation.task.id, invocation.agent, invocation.session_id)

    def preflight_start_uncommitted(self, task_id: str) -> None:
        """Reject impossible reservations before the native result/attempt write.

        The actual batch writer still validates the full affected resulting history.
        Both checks run under the same native writer and current authority lease.
        """
        from runtime.workflows.sequential_history import (
            _ReadBudget, _sql_budget, _reserve_generic_cancellation,
        )
        from runtime.workflows.sequential_engine import _identity
        from runtime.workflows.sequential_task_history import read_write_history, read_cancellation_headroom
        from runtime.workflows.sequential_start_discovery import read_start_source_v2
        from runtime.workflows.sequential_start import _generic_selection, _selected_layout
        from runtime.workflows.sequential_assignments import parse_assignment_start
        starts = _start_capture.get()
        _require(starts is not None, 'workflow_start_capture_missing')
        captures, revise_limit = starts
        conn, budget = self.db._conn, _ReadBudget()
        from runtime.workflows.sequential_source_questions import source_rows
        from types import SimpleNamespace
        with _sql_budget(conn, budget):
            rows = source_rows(conn, task_id, budget)
            _require(len(rows) == 1, 'initiator_identity_conflict')
            task = SimpleNamespace(**rows[0])
        _require(conn.in_transaction and not self.org._runner_admission_closed, 'workflow_start_admission_closed')
        _require(revise_limit == 0 or task.revision_count < revise_limit, 'workflow_start_revisions_exhausted')
        with _sql_budget(conn, budget):
            read_start_source_v2(conn, self.org, task_id=task_id, principal=task.assigned_agent,
                session_id=task.current_session_id, budget=budget)
            metadata = _selected_layout(conn, budget)
            members, definitions, settings = [], set(), set()
            for capture in captures:
                self.org.workflow_authority._validate_admission_uncommitted(conn, capture.authority)
                command = parse_assignment_start(capture.start_bytes)
                compiled, setting, _ = _generic_selection(conn, org_slug=self.org.slug, command=command, budget=budget, metadata=metadata)
                members.append((capture, command, compiled))
                definitions.add(setting['definition_id'])
                settings.add(setting['id'])
            selected = read_write_history(conn, expected_org_slug=self.org.slug, deadline=budget.deadline,
                source_ids=frozenset((task_id,)), definition_ids=frozenset(definitions), settings_ids=frozenset(settings),
                run_write=True)
            if selected.run_owned:
                runs, visits = [], []
            else:
                headroom = read_cancellation_headroom(conn, expected_org_slug=self.org.slug,
                    metadata=selected.metadata, budget=budget)
                runs, visits = headroom['workflow_seq_runs'], headroom['workflow_seq_visits']
            # Existing members above already use their stored task IDs, including
            # legacy forms. Project only fresh members with the same counters
            # admit_batch_uncommitted will allocate under this native writer.
            first_task_number = int(self.db.next_task_id()[5:])
            for index, (capture, command, compiled) in enumerate(members):
                if selected.run_owned:
                    # All original batch pins, one prospective OWN read/meter.
                    selected = read_write_history(conn, expected_org_slug=self.org.slug, deadline=budget.deadline,
                        source_ids=frozenset((task_id,)), definition_ids=frozenset(definitions),
                        settings_ids=frozenset(settings), run_write=True)
                    runs, visits = [], []
                run_id = _identity('run', self.org.slug, task.assigned_agent, task_id, command.operation_key)
                # Every fresh member starts with the definition's entry assignment.
                resolved = json.loads(capture.snapshot_bytes)
                principal = next(node['principal'] for node in resolved['nodes'] if node['node'] == compiled.definition.entry_node)
                visit_id = _identity('visit', run_id, '1')
                runs.append(dict(engine_version=2, state='running', id=run_id, source_task_id=task_id,
                    source_principal=task.assigned_agent, source_session_id=task.current_session_id,
                    carrier_task_id=f'TASK-{first_task_number + 2 * index:03d}', active_visit_id=visit_id))
                visits.append(dict(id=visit_id, task_id=f'TASK-{first_task_number + 2 * index + 1:03d}',
                    principal=principal, session_id=None))
                if selected.run_owned:
                    _reserve_generic_cancellation(dict(workflow_seq_runs=runs, workflow_seq_visits=visits), selected.budget)
            if not selected.run_owned:
                _reserve_generic_cancellation(dict(workflow_seq_runs=runs, workflow_seq_visits=visits),
                    budget, layout=selected.history.layout)

    def callback_uncommitted(self, *, task_id: str, agent: str, session_id: str,
                             result_id: int) -> bool:
        """Result + effects + consumption share Database's BEGIN/COMMIT."""
        from runtime.infrastructure.db.tasks import RetryClaim
        from runtime.models import TaskRecord
        from runtime.orchestrator.orchestrator import completion_report_from_result_row
        from runtime.workflows.sequential_initiator import consume_decision_uncommitted, observe_dependencies, delivered_page
        conn = self.db._conn
        _require(conn.in_transaction and type(result_id) is int, 'workflow_result_identity_invalid')
        row = conn.execute('SELECT * FROM task_results WHERE id=? AND task_id=? '
            'AND agent=? AND session_id=?', (result_id, task_id, agent, session_id)).fetchone()
        _require(row is not None, 'workflow_result_identity_invalid')
        if row['status'] != 'completed':
            return True  # Native blocked/jobs/failed causes and branches survive.
        report = completion_report_from_result_row(task_id, dict(row), fallback_agent=agent)
        parsed = self.org.orchestrator._parse_next_step(report)
        if parsed.action not in ('workflow_start', 'workflow_control', 'workflow_wait'):
            # Ordinary decisions never acknowledge the stored delivery page.
            # Done and new dispatch still recheck dependencies under this fence.
            if parsed.action in ('done', 'delegate', 'fanout', 'parallel'):
                state = observe_dependencies(conn, self.db, task_id)
                _require(state is not None, 'workflow_dependencies_unavailable')
                if parsed.action == 'done':
                    _require(not state['has_unfinished'] and not state['ordinary_outstanding'],
                             'workflow_done_outstanding')
                else:
                    _require(not state['ordinary_join_outstanding'],
                        'workflow_dispatch_join_outstanding')
            return True
        _require(type(row['decision_json']) is str, 'workflow_decision_required')
        value = json.loads(row['decision_json'])
        start_effects = None
        from runtime.workflows.sequential_start import _claim_action
        action = _claim_action(self.org, RetryClaim.from_task(self.db.get_task(task_id), result_row_id=result_id))
        if parsed.action == 'workflow_start':
            from runtime.workflows.sequential_start import admit_batch_uncommitted
            from runtime.workflows.sequential_start_discovery import read_start_source_v2
            from runtime.workflows.sequential_contracts import GenericLimits
            from runtime.workflows.sequential_history import _ReadBudget, _sql_budget
            from runtime.workflows.sequential_initiator import snapshot_delivery
            starts = _start_capture.get()
            _require(starts is not None, 'workflow_start_capture_missing')
            captures, revise_limit = starts
            task = self.db.get_task(task_id)
            _require(revise_limit == 0 or task.revision_count < revise_limit, 'workflow_start_revisions_exhausted')
            _require(not self.org._runner_admission_closed, 'workflow_start_admission_closed')
            budget = _ReadBudget()
            with _sql_budget(conn, budget):
                read_start_source_v2(conn, self.org, task_id=task_id, principal=agent,
                    session_id=session_id, budget=budget, result_id=result_id)
            # Engine model ceilings, per member; never a cross-run pool or step cap.
            remaining = tuple(GenericLimits(max_visits=64, max_events=4096, max_recoveries=64)
                for _ in captures)
            first = conn.execute('SELECT 1 FROM workflow_seq_source_wait_sets WHERE source_task_id=?',
                (task_id,)).fetchone() is None
            admissions = admit_batch_uncommitted(conn, self.db, org_slug=self.org.slug,
                source=RetryClaim.from_task(task, result_row_id=result_id), decision=_bytes(parsed.model_dump(mode='json')),
                captures=captures, authority=self.org.workflow_authority, remaining=remaining)
            if first:
                # Adoption and its actual empty delivered page belong to this first callback.
                page = snapshot_delivery(conn, task_id, agent, session_id, later_writer=False)
                _require(not page['notifications'], 'workflow_first_delivery_conflict')
            start_effects = dict(action='workflow_start', run_ids=[item.run_id for item in admissions])

        # The Start branch also owns both post-insert validations. Neither
        # admission nor a new replacement may use historical scan relief.
        later_writer = start_effects is None and (
            parsed.action == 'workflow_wait' or parsed.workflow['action'] == 'cancel')

        def apply() -> dict:
            result = apply_effects()
            if action is not None:
                ack = self.db._acknowledge_v2_decision_dispatch_uncommitted(root_task_id=task_id,
                    manager_agent=action.manager_agent, result_id=action.causal_result_id)
                _require(ack.status == 'applied', 'workflow_action_ack_conflict')
            return result

        def apply_effects() -> dict:
            addressed = (tuple(parsed.run_ids) if parsed.action == 'workflow_wait' else
                (parsed.workflow['run_id'],) if parsed.action == 'workflow_control' else ())
            state = observe_dependencies(conn, self.db, task_id, addressed_run_ids=addressed,
                                         later_writer=later_writer)
            _require(state is not None, 'workflow_dependencies_unavailable')
            if parsed.action == 'workflow_wait':
                _require(set(parsed.run_ids) <= set(state['run_ids']), 'workflow_run_not_owned')
                page = delivered_page(conn, task_id, agent, session_id)
                consumed = value.get('consume_notifications', [item['notification_id'] for item in page['notifications']])
                _require(consumed or state['has_unfinished'] or state['ordinary_outstanding'],
                         'workflow_wait_without_dependency')
            elif parsed.action == 'workflow_control':
                from runtime.workflows.sequential_control import apply_control_uncommitted
                _require(parsed.workflow['run_id'] in state['run_ids'], 'workflow_run_not_owned')
                context = _control_capture.get()
                _require(context is not None and context[0] is not None, 'workflow_control_capture_missing')
                prepared, captures, cancellations = context
                compiled, capture = prepared
                task = self.db.get_task(task_id)
                replacement = None
                if capture.assignment is not None:
                    run = conn.execute('SELECT carrier_task_id FROM workflow_seq_runs WHERE id=?',
                        (parsed.workflow['run_id'],)).fetchone()
                    replacement = TaskRecord(id=self.db.next_task_id(), parent_task_id=run[0],
                        assigned_agent=capture.assignment['principal'], team=task.team, brief='', task_type='subtask')
                receipt = apply_control_uncommitted(conn, self.db, org_slug=self.org.slug, compiled=compiled,
                    actor=RetryClaim.from_task(task, result_row_id=result_id), capture=capture,
                    authority=self.org.workflow_authority, replacement_task=replacement)
                effects = json.loads(receipt)
                if parsed.workflow['action'] == 'cancel':
                    from runtime.workflows.sequential_cancel_owners import capture_member_cancel
                    cancellations[result_id] = capture_member_cancel(self.org, conn, parsed.workflow['run_id'], captures)
                conn.execute("UPDATE tasks SET block_kind='delegated' WHERE id=?", (task_id,))
                return effects
            elif parsed.action == 'workflow_start':
                return start_effects
            if parsed.action == 'workflow_wait':
                conn.execute("UPDATE tasks SET block_kind='delegated' WHERE id=?", (task_id,))
            return {'action': parsed.action}

        consume_decision_uncommitted(conn, initiator_task_id=task_id, principal=agent,
            session_id=session_id, result_id=result_id, decision=_bytes(value), apply=apply,
            later_writer=later_writer)
        return True

    def prompt_context(self, task: Any, *, pending_preview: bool = False) -> str:
        from types import SimpleNamespace
        from runtime.workflows.sequential_initiator import delivered_page, _rows
        from runtime.workflows.sequential_history import _ReadBudget, _sql_budget, _parse, _generic_limits_value
        from runtime.workflows.sequential_definition import compile_generic_definition, parse_generic_start, generic_limits
        from runtime.workflows.sequential_contracts import GenericLimits
        from runtime.workflows.sequential_control import result_counters, return_limit_target
        from runtime.workflows.sequential_reducer import reduce_generic_control
        from runtime.workflows.sequential_source_questions import source_rows
        ordinary_wake = not self.db._lock._is_owned()
        with _source_roster(self.db, task.id) as owned, self.db.coherent_read_view() as conn:
            budget = _ReadBudget()
            with _sql_budget(conn, budget):
                rows = source_rows(conn, task.id, budget)
                _require(len(rows) == 1, 'initiator_identity_conflict')
                source = SimpleNamespace(**rows[0])
            state = _observed_disposition(self.db, *_observe_in_view(
                conn, self.db, task.id, ordinary_wake=ordinary_wake, preview=True), roster_owned=owned)
            if pending_preview:
                # The final render uses the same original task object. Only
                # the caller before admission can omit the delivery request.
                _require(owned and state is not None and state['disposition'] == 'pending'
                         and source.status == 'pending' and source.block_kind is None
                         and source.assigned_agent == task.assigned_agent and source.team == task.team
                         and source.current_session_id == task.current_session_id
                         and source.orchestration_step_count == task.orchestration_step_count
                         and source.cancelled_at is None and source.completed_at is None,
                         'initiator_session_conflict')
                return ''
            if state is None:
                return ''
            task = source
            page = state.get('preview_page')
            if page is None:
                page = delivered_page(conn, task.id, task.assigned_agent, task.current_session_id)
            else:
                _require(owned and state['disposition'] == 'pending', 'initiator_agent_unavailable')
            shared = _ReadBudget()
            guidance = {}
            delivered = {item['run_id'] for item in page['notifications']}
            with ExitStack() as legacy_scope:
                if not state['source_paged']:
                    legacy_scope.enter_context(_sql_budget(conn, shared))
                for view in state['runs']:
                    if state['source_paged'] and view['run_id'] not in delivered:
                        continue  # Background members are bounded headers only.
                    budget = _ReadBudget(deadline=shared.deadline) if state['source_paged'] else shared
                    with ExitStack() as selected:
                        if state['source_paged']:
                            selected.enter_context(_sql_budget(conn, budget))
                        run = _rows(conn, 'workflow_seq_runs', budget, 'id=?', (view['run_id'],))[0]
                        definition = _rows(conn, 'workflow_seq_definitions', budget, 'id=?', (run['definition_id'],))[0]
                        compiled = _parse(definition['definition_bytes'], compile_generic_definition, budget,
                            source_digest=definition['source_digest'])
                        if compiled.pin.identity.startswith('org/'):
                            from runtime.workflows.sequential_history import _definitions
                            compiled = _definitions(conn, {'workflow_seq_definitions': [definition]},
                                                    budget, self.org.slug)[run['definition_id']]
                        history = {table: _rows(conn, 'workflow_seq_' + table, budget, 'run_id=?', (run['id'],))
                            for table in ('visits', 'events', 'controls', 'node_counters')}
                        counters = result_counters(run, compiled, history['visits'], history['events'],
                            history['controls'], history['node_counters'])
                        start = _parse(run['start_bytes'], parse_generic_start, budget)
                        original = GenericLimits.model_validate_json(run['original_limits_bytes'])
                        limits = generic_limits(compiled, original, start.lower_limits)
                        held = next((event for event in history['events'] if event['id'] == run['held_event_id']), None)
                        cause = None if held is None else json.loads(held['event_bytes']).get('cause')
                        run = dict(run, hold_cause=cause)
                        controls = {}
                        target = return_limit_target(conn, run, compiled, history['visits'], history['events'],
                                                     dict(limits.node_revisions), budget)
                        if target:
                            node = next(n for n in compiled.definition.nodes if n.id == target)
                            title = json.loads(node.responsibilities[1])['name']
                            from runtime.org_secrets.content import workflow_content
                            workflow_content(self.org.root, title)
                            guidance[held['id']] = (f'Return limit reached for {title} ({target}). '
                                                   'The initiating manager may only cancel.')
                            view.update(guidance=guidance[held['id']], cancel_only_destination=target)
                        for action in ('retry', 'rebrief', 'reassign', 'cancel'):
                            if target and action != 'cancel':
                                continue
                            command = dict(format='workflow-sequential-control@2', run_id=run['id'],
                                operation_key='<stable-key>', expected_cas=run['cas'],
                                expected_held_event_id=run['held_event_id'], action=action, reason='<reason>')
                            if action == 'rebrief':
                                command['supplement'] = '<same-goal supplement>'
                            if action == 'reassign':
                                command['target_agent_id'] = '<eligible permanent agent ID>'
                            try:
                                reduce_generic_control(compiled, SimpleNamespace(**command), run=run,
                                    counters=counters, limits=limits)
                                controls[action] = dict(command=command, revalidate='current authority, assignment and positive closure required')
                            except ValueError as exc:
                                controls[action] = dict(refusal=str(exc))
                        view.update(cause=cause, stopped_node_id=run['held_node_id'],
                            counters=counters.model_dump(mode='json'), limits=_generic_limits_value(limits), controls=controls)
            continuation = None
            if state['next_unfinished_after'] is not None:
                from runtime.workflows.sequential_source_pages import source_cursor
                cursor = source_cursor(self.org.slug, task.id, state['next_unfinished_after'])
                continuation = dict(marker='more unfinished runs exist', cursor=cursor,
                    command=f'happyranch workflows sequential source-runs --org {self.org.slug} '
                        f'--session-id {task.current_session_id} --cursor {cursor} --json')
            from runtime.workflows.sequential_display import run_display
            # Enrich copies only; stored notification and consumption bytes stay pinned.
            page = dict(page, notifications=[dict(item, **run_display(conn, item['run_id'])) for item in page['notifications']])
            for item in page['notifications']:
                if item['event_id'] in guidance:
                    item['guidance'] = guidance[item['event_id']]
            state['runs'] = [dict(item, **run_display(conn, item['run_id'])) for item in state['runs']]
            value = dict(page=page, unfinished_runs=state['unfinished_runs'],
                runs=state['runs'], ordinary_outstanding=state['ordinary_outstanding'])
            if state['source_paged']:
                value.update(has_unfinished=state['has_unfinished'], continuation=continuation)
            return '\nWorkflow events (stored delivery for this session):\n' + json.dumps(
                value, ensure_ascii=False, sort_keys=True)

    def admitted_result(self, task: Any, result_id: int, report: Any) -> bool:
        """Authenticate completed workflow decisions against their receipt."""
        with _source_roster(self.db) as owned, self.db.coherent_read_view() as conn:
            if not owned:
                return False
            with closing(conn.execute('SELECT result_id FROM workflow_seq_consumption_receipts '
                    'WHERE result_id=? AND initiator_task_id=? AND principal=? AND session_id=?',
                    (result_id, task.id, task.assigned_agent, task.current_session_id))) as rows:
                receipt = rows.fetchone()
            if receipt is None or not self.db.authority_policy_v2_decision_result_report_binds(
                    root_task_id=task.id, spending_result_id=result_id, report=report):
                return False
            value = _observed_disposition(self.db, *_observe_in_view(
                conn, self.db, task.id, expected_result=(task.assigned_agent, task.current_session_id, result_id)),
                roster_owned=owned)
            return value is not None and value['disposition'] == 'pending'

    def rediscover(self, *, queue: Any = None, diagnostics: bool = True) -> None:
        """Retry committed publication in bounded, independently fair pages."""
        from runtime.daemon.coding_startup_validation import reason
        if reason(self.db):
            return
        import logging
        from runtime.workflows.sequential_history import _ReadBudget, _sql_budget
        selected = queue or getattr(self.org.orchestrator, '_queue', None)
        budget = _ReadBudget()
        with self.db.coherent_read_view() as conn:
            if conn.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name='workflow_seq_source_wait_sets'").fetchone() is None:
                return
            with _sql_budget(conn, budget):
                if diagnostics:
                    high = None
                    after = getattr(self, '_source_cursor', '')
                else:
                    # A boot must finish its own source sweep even when the
                    # independent Pause pass does not reach this source.
                    budget.reserve(512)
                    with closing(conn.execute("SELECT CASE WHEN typeof(source_task_id)='text' AND "
                            "length(CAST(source_task_id AS BLOB))<=256 THEN source_task_id END "
                            "FROM workflow_seq_source_wait_sets ORDER BY source_task_id DESC LIMIT 1")) as rows:
                        last = rows.fetchone()
                    if last:
                        budget.candidate()
                    high = last[0] if last else ''
                    _require(type(high) is str, 'publication_discovery_invalid')
                    after = ''
                ids = _source_page(conn, after, high, budget)
                from runtime.workflows.sequential_source_history import session_mode
                from runtime.workflows.sequential_publication import publication_page
                _, narrow = session_mode(conn, budget)
                if narrow:
                    candidates, continuation = publication_page(conn, self.org.slug,
                        getattr(self, '_publication_cursor', 0), budget)
                    visits = [(key,) for key in candidates]
                else:
                    visits = conn.execute("SELECT CASE WHEN typeof(task_id)='text' AND "
                        'length(CAST(task_id AS BLOB))<=256 THEN task_id END FROM workflow_seq_outbox '
                        "WHERE kind='visit_queued' AND task_id>? AND task_id IN "
                        "(SELECT id FROM tasks WHERE status='pending') ORDER BY task_id LIMIT 33",
                        (getattr(self, '_visit_cursor', ''),)).fetchall()
                _require(all(type(row[0]) is str and bool(row[0]) for row in ids)
                    and all((type(row[0]) is int and row[0] > 0) if narrow else
                        (type(row[0]) is str and bool(row[0])) for row in visits),
                    'publication_discovery_invalid')
                budget.reserve(66 * 512)
        if diagnostics:
            self._source_cursor = ids[31][0] if len(ids) > 32 else ''
        if narrow:
            self._publication_cursor = continuation
        else:
            self._visit_cursor = visits[31][0] if len(visits) > 32 else ''
        log = logging.getLogger('happyranch.workflows.sequential_settlement')
        if len(ids) > 32 or (bool(continuation) if narrow else len(visits) > 32):
            log.warning('observation_incomplete org=%s reason=publication_partial_page', self.org.slug)
        if selected is not None:
            for (task_id,) in visits[:32]:
                try:
                    if narrow:
                        from runtime.workflows.sequential_publication import publish_candidate
                        publish_candidate(self.org, task_id, selected)
                    else:
                        self.org.workflow_sequential_dispatch.notify_queued(task_id, selected)
                except Exception as exc:
                    log.warning('publication_failed org=%s task=%s reason=%s', self.org.slug, task_id, type(exc).__name__)
        while True:
            for (task_id,) in ids[:32]:
                try:
                    if diagnostics:
                        value = observation(self.db, task_id)
                        if _warn_initiator(self.org, task_id, value):
                            log.warning('initiator_unavailable org=%s task=%s reason=%s', self.org.slug, task_id, value['disposition'])
                    self.wake(task_id, queue=queue, recover=True)
                except Exception as exc:
                    log.warning('publication_failed org=%s task=%s reason=%s', self.org.slug, task_id, type(exc).__name__)
            if diagnostics or len(ids) <= 32 or reason(self.db):
                return
            after = ids[31][0]
            time.sleep(0)  # native attachment worker, outside all locks
            budget = _ReadBudget()
            with self.db.coherent_read_view() as conn, _sql_budget(conn, budget):
                ids = _source_page(conn, after, high, budget)

    def _publish_cancellation(self, result_id: int, *,
                              publication: tuple[dict, dict | None, _ReadBudget] | None = None) -> bool:
        """Take one committed member handoff, then Stop outside the DB lock."""
        with self.db._lock:
            if publication is not None:
                task, offered, budget = publication
                if self._cancel_publications.get(result_id) is not offered:
                    return False
                budget.step()
                current = self.db.execute(
                    "SELECT 1 FROM tasks WHERE id=? AND assigned_agent=? AND current_session_id=? "
                    "AND orchestration_step_count=? AND team=? AND block_kind IS ? "
                    "AND status='in_progress' AND cancelled_at IS NULL AND completed_at IS NULL",
                    (task['id'], task['assigned_agent'], task['current_session_id'],
                     task['orchestration_step_count'], task['team'], task['block_kind'])).fetchone()
                budget.check()
                if current is None:
                    return False
            cancellation = self._cancel_publications.pop(result_id, None)
        if cancellation is not None:
            failed = False
            try:
                for _, _, control in cancellation['controls']:
                    control()
            except BaseException:
                failed = True
                raise
            finally:
                cancellation['owners'].seal(failed=failed)
        return True

    def publish_result(self, result_id: int, task_id: str) -> None:
        """Postcommit publication uses only the exact recorded effect receipt."""
        from runtime.workflows.sequential_history import _sql_budget
        from runtime.workflows.sequential_initiator import publication_effects
        budget = _ReadBudget()
        with self.db.coherent_read_view() as conn, _sql_budget(conn, budget):
            verified = publication_effects(conn, self.org.slug, task_id, result_id, budget)
            if verified is None:
                return
            task, effects = verified
            offered = self._cancel_publications.get(result_id)
        if not self._publish_cancellation(result_id, publication=(task, offered, budget)):
            return
        selected = getattr(self.org.orchestrator, '_queue', None)
        # Start entries are released exclusively by their ORIGINAL source settlement.
        if selected is not None and effects.get('new_task_id') is not None:
            self.org.workflow_sequential_dispatch.notify_queued(effects['new_task_id'], selected)
        self.wake(task_id)

    def settled(self, task_id: str) -> None:
        """Retry publication after the actual native close/release boundary."""
        from runtime.workflows.sequential_refusals import RolledBackRefusal, report
        try:
            if not self.member_event(task_id, settlement=True):
                self.wake(task_id, settlement=True)
        except RolledBackRefusal as exc:
            report(exc)

    def member_event(self, task_id: str, *, queue: Any = None, settlement: bool = False) -> bool:
        """Postcommit native visit/carrier tail, without ordinary chain effects."""
        from runtime.infrastructure.workflow_task_ownership import selected_owner
        from runtime.workflows.sequential_refusals import rollback_refusals
        reader = self.db.coherent_read_view()
        if settlement:
            reader = rollback_refusals(self.db, reader)
        with reader as conn:
            owner = selected_owner(conn, task_id, self.org.slug)
            if owner[0] not in ('seq_visit', 'seq_carrier'):
                return False
            if owner[0] == 'seq_visit':
                row = conn.execute('SELECT r.source_task_id FROM workflow_seq_runs r '
                    'JOIN workflow_seq_source_memberships m ON m.run_id=r.id '
                    'JOIN workflow_seq_visits v ON v.run_id=r.id WHERE v.id=? AND v.task_id=?',
                    (owner[1], task_id)).fetchone()
            else:
                row = conn.execute('SELECT r.source_task_id FROM workflow_seq_runs r '
                    'JOIN workflow_seq_source_memberships m ON m.run_id=r.id WHERE r.carrier_task_id=?',
                    (task_id,)).fetchone()
            if row is None:
                return False
            source_id = row[0]
        return bool(self.wake(source_id, queue=queue, settlement=settlement))

    def ordinary_delivery(self, task_id: str, *, child_id: str | None = None,
                          manager: Any = None, recovered_receipt: bool = False) -> tuple[bool, Any]:
        """Bind a delivery after the fence and drain, outside the queue mutex."""
        from runtime.orchestrator.ordinary_return import Delivery, refusal
        started = time.monotonic_ns()
        try:
            ordinary_wake = not self.db._lock._is_owned()
            with _source_roster(self.db) as owned, self.db.coherent_read_view() as conn:
                # Only the synchronous consumed-child handoff entered this
                # parent's roster before taking the native receipt lock.
                _require(owned or (not ordinary_wake and child_id is not None and manager is not None),
                         'ordinary_manager_busy')
                state, task = _observe_in_view(conn, self.db, task_id, ordinary_wake=ordinary_wake,
                    ordinary_return=True, admission=True, repair=child_id is None, child_id=child_id,
                    recovered_receipt=recovered_receipt)
                _require(state is not None, 'ordinary_owner_missing')
                _observed_disposition(self.db, state, task, roster_owned=owned, manager=manager)
            _require(state['disposition'] == 'pending', 'ordinary_manager_busy')
            _require(task['status'] == 'in_progress' and task['block_kind'] == 'delegated'
                     and task['task_type'] == 'task' and task['cancelled_at'] is None
                     and task['completed_at'] is None, 'ordinary_stale_source')
            if state['pending']:
                return True, None
            if recovered_receipt and not task.get('dispatch'):
                if task['active_fanout'] is None:
                    # Neither an earlier leg nor a NULL chain can supply
                    # the first generic wake. A retained fanout member can.
                    join = task.get('join')
                    _require(join and join.payments and join.last_child == child_id,
                             'ordinary_stale_child')
                return False, None
            if task.get('join') is not None:
                return False, (task['roster'], task['join'])
            identity = task.get('dispatch')
            if not identity:
                self._return_trace.append((started, 'select', 'outstanding', time.monotonic_ns() - started, False))
                return False, None
            _require(child_id is None or child_id == identity[11][0], 'ordinary_stale_child')
        except (KeyError, TypeError, ValueError, OverflowError, RecursionError, sqlite3.Error, PauseControlError) as exc:
            self._return_trace.append((started, 'select', refusal(exc), time.monotonic_ns() - started, False))
            raise
        delivery = Delivery(self, identity, task['roster'], child_id is None, started, task.get('custody'))
        delivery.observe('select', 'repair' if delivery.repair else 'original')
        return False, delivery

    def _paid_proof(self, task_id: str, expected: tuple) -> tuple:
        """Use only under the worker's uninterrupted roster and DB view."""
        from runtime.orchestrator.authority import _classify_generation_enqueue

        with self.db.coherent_read_view() as conn:
            state, task = _observe_in_view(conn, self.db, task_id, ordinary_wake=True,
                ordinary_return=True, admission=True, repair=True)
            _observed_disposition(self.db, state, task, roster_owned=True)
            if (not task or state['disposition'] != 'pending' or not task.get('join')
                    or not task['join'].payments or (task.get('roster'), task['join']) != expected):
                return None, None
            return task['join'], _classify_generation_enqueue(self.org.orchestrator, task_id)

    def paid_release_current(self, queue: Any, paid: dict) -> bool:
        """Compare again in the matching root writer. No loop handoff here."""
        from runtime.orchestrator.authority import ENQUEUE_DISPATCH_ORDINARY

        if self is not self.org.orchestrator._workflow_continuation or self.org.orchestrator._queue is not queue:
            return False
        for task_id, (expected, _) in paid.items():
            proof, route = self._paid_proof(task_id, expected)
            if proof is None or route != ENQUEUE_DISPATCH_ORDINARY:
                return False
            authority, namespace, stamp = proof.authority
            if authority is not self.org.workflow_authority or authority._cache.get(namespace) != stamp:
                return False
        return True

    def _paid_join(self, selected: Any, task_id: str, expected: tuple, *, resume: bool, observed: tuple) -> bool:
        """Reserve first. Keep both proof and routing on this joined worker."""
        from runtime.orchestrator.authority import ENQUEUE_DISPATCH_ORDINARY, publish_authority_policy_v2_notifications

        org, db = self.org, self.db
        queue = selected.join_queue()
        if (queue is not org.orchestrator._queue or db._lock._is_owned()
                or self is not org.orchestrator._workflow_continuation):
            return False
        pending = attempted = delivered = False

        def verify() -> Any:
            nonlocal pending
            with _source_roster(db) as held:
                if not held:
                    return None
                proof, route = self._paid_proof(task_id, expected)
                pending = route == 'pending'
                return proof if route == ENQUEUE_DISPATCH_ORDINARY else None

        def publish() -> None:
            nonlocal attempted, delivered
            attempted = True
            delivered = queue.publish_join(self, task_id, observed, expected[1], reserved=True, verify=verify)
            if pending:
                # Outside the paid interval. Only the authenticated owner can
                # publish a pending generation. It earns no ordinary credit.
                publish_authority_policy_v2_notifications(org.orchestrator, selected, root_task_id=task_id)

        put = selected.enqueue_if_absent(org.slug, task_id, publisher=publish)
        if attempted:
            return delivered and (resume or put)
        return resume and queue.publish_join(self, task_id, observed, expected[1], reserved=False, verify=verify)

    def prepare_wake(self, task_id: str, *, settlement: bool = False) -> bool:
        """Drain cancellation effects outside any recovered-child receipt lock."""
        from runtime.workflows.sequential_mixed_cancel import fence_terminal_source
        from runtime.workflows.sequential_cancellation_tail import drain_source_cancellations
        from runtime.workflows.sequential_refusals import RolledBackRefusal, report
        try:
            terminal = fence_terminal_source(self.org, task_id, settlement=True)
        except RolledBackRefusal as exc:
            report(exc)
            # A refused new fence owns no Stop. Existing committed fences can
            # still consume their original proofs in this same wake.
            drain_source_cancellations(self.org, task_id, settlement=settlement)
            if not settlement:
                raise
            return False
        drain_source_cancellations(self.org, task_id, settlement=settlement)
        return not terminal

    def wake(self, task_id: str, *, queue: Any = None, settlement: bool = False,
             recover: bool = False, resume: bool = False, recovery: Any = None,
             paid: Callable | None = None) -> bool | None:
        """Return delivery, or None when no publication can be attempted.

        A contained fence refusal returns None only for original settlement.
        Other callers retain the refusal, so Pause cannot acknowledge release.
        False means a queue refused delivery (possibly an already pending item).
        """
        from runtime.daemon.coding_startup_validation import reason
        if reason(self.db):
            return False if resume else None
        # Recovery already fenced and drained cancellations before taking
        # the roster and entering the consumed owner's critical section.
        if recovery is None and not self.prepare_wake(task_id, settlement=settlement):
            return None
        from runtime.workflows.sequential_engine import _engine_rows
        from runtime.workflows.sequential_history import _ReadBudget, _sql_budget
        from types import SimpleNamespace
        budget = _ReadBudget()
        with self.db.coherent_read_view() as conn, _sql_budget(conn, budget):
            rows = _engine_rows(conn, 'tasks', budget, 'id=?', (task_id,),
                columns=('id', 'status', 'task_type', 'block_kind', 'cancelled_at'))
        task = SimpleNamespace(**rows[0]) if rows else None
        if (task is None or task.status != 'in_progress' or task.block_kind != 'delegated'
                or task.task_type != 'task' or task.cancelled_at is not None):
            return None
        selected = queue or getattr(self.org.orchestrator, '_queue', None)
        if not recover:
            manager = recovery.manager if recovery is not None else None
            if not ready(self.org.orchestrator, task, ordinary_wake=True, manager=manager):
                return None
        else:
            from runtime.orchestrator.run_step import _enqueue_task_generation_aware
            try:
                actual = selected.join_queue() if hasattr(selected, 'join_queue') else None
                with ExitStack() as scope:
                    observed = scope.enter_context(actual.observe_join(self.org.slug, task_id)) if actual else None
                    event, delivery = self.ordinary_delivery(task_id)
                    if isinstance(delivery, tuple):
                        delivered = observed is not None and self._paid_join(
                            selected, task_id, delivery, resume=resume, observed=observed)
                        if delivered and paid is not None:
                            paid(task_id, delivery, observed, scope)
                        return delivered
            except (OSError, KeyError, TypeError, ValueError, OverflowError, RecursionError, sqlite3.Error, PauseControlError):
                return False
            if not event:
                if delivery is None:
                    return None
                if selected is None:
                    return False
                metadata = dict(ordinary_return=delivery)
                put = selected.enqueue_if_absent(self.org.slug, task_id,
                    publisher=lambda: _enqueue_task_generation_aware(
                        self.org.orchestrator, task_id, metadata=metadata, legacy='enqueue', queue=selected))
                pending = getattr(selected, 'ordinary_pending', None)
                matching = pending is not None and pending(self.org.slug, task_id, delivery)
                delivery.observe('put', 'published' if put else 'pending' if matching else 'refused')
                return matching if resume else put
        if selected is not None:
            if recovery is not None:
                # The actual put follows roster release and receipt recheck.
                recovery.publications.append(lambda: selected.enqueue_if_absent(self.org.slug, task_id))
                return None
            put = selected.enqueue_if_absent(self.org.slug, task_id)
            if resume:
                # A delayed ordinary return cannot deliver a later workflow
                # page. Only the original untagged enqueue can cover this wake.
                return selected.untagged_pending(self.org.slug, task_id)
            return put
        return False
