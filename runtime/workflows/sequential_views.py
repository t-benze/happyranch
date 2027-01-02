"""U7a bounded Founder projections; SELECT-only, never admission or execution."""
from __future__ import annotations

import hashlib
import base64
import json
import re
import asyncio
import sqlite3
import time
from contextlib import ExitStack, closing
from typing import Any, Callable, Literal

from runtime.workflows.sequential_contracts import (
    BindingClaim, Closed, Counters, DefinitionPin, InputValue, Limits, RoleRequirement,
    RequiredInput, SettingsPin, GenericDefinitionPin, GenericLimits, GenericNextEdge, effective_limits,
)
from runtime.workflows.sequential_definition import compile_definition, parse_result, parse_start
from runtime.workflows.sequential_engine import SequentialRefusal, _bound_agents, _engine_rows
from runtime.workflows.sequential_history import (
    StorageSettings, GenericStorageSettings, _storage_settings, _ReadBudget, _bytes, _decode, _parse,
    _sql_budget, read_sequential_history,
)
from runtime.workflows.sequential_repository_subject import read_repository_subject
from runtime.workflows.sequential_coding_evidence import _current_authority
from runtime.infrastructure.workflow_sequential_ownership import read_sequential_owner
from runtime.workflows.sequential_run_validation import _prior_state
from runtime.workflows.sequential_refusals import RefusalCause
from runtime.workflows.sequential_display import run_display


class ProjectionRefusal(ValueError):
    def __init__(self, code: str, status: int = 409) -> None:
        self.code, self.status = code, status
        super().__init__(code)


class DefinitionView(Closed):
    id: str
    pin: DefinitionPin
    definition_json: str


class DefinitionList(Closed):
    format: Literal['workflow-sequential-definitions-view@1'] = 'workflow-sequential-definitions-view@1'
    storage: Literal['new-engine unavailable', 'storage readable']
    definitions: tuple[DefinitionView, ...]


class SettingsView(Closed):
    format: Literal['workflow-sequential-settings-view@1'] = 'workflow-sequential-settings-view@1'
    id: str
    generation: int
    snapshot_digest: str
    snapshot: StorageSettings


class GenericDefinitionView(Closed):
    id: str
    pin: GenericDefinitionPin
    definition_json: str


class SetupDefinitionList(Closed):
    format: Literal['workflow-sequential-definitions-view@2'] = 'workflow-sequential-definitions-view@2'
    storage: Literal['new-engine unavailable', 'storage readable']
    definitions: tuple[DefinitionView | GenericDefinitionView, ...]


class GenericSettingsView(Closed):
    format: Literal['workflow-sequential-settings-view@2'] = 'workflow-sequential-settings-view@2'
    id: str
    generation: int
    snapshot_digest: str
    snapshot: GenericStorageSettings


class TaskLink(Closed):
    # Stored native identity: ordinary counters and legacy TASK-SEQ forms.
    task_id: str
    relationship: Literal['source', 'carrier', 'visit']
    visit_id: str | None = None


class RunView(Closed):
    id: str
    run_number: int
    display_id: str
    definition_id: str
    definition: DefinitionPin
    settings_id: str
    settings: SettingsPin
    state: Literal['active', 'held', 'completed', 'failed', 'cancelled']
    active_visit_id: str | None
    counters: Counters
    tasks: tuple[TaskLink, ...]


class RunList(Closed):
    format: Literal['workflow-sequential-runs-view@1'] = 'workflow-sequential-runs-view@1'
    storage: Literal['new-engine unavailable', 'storage readable']
    runs: tuple[RunView, ...]


class VisitView(Closed):
    id: str
    node_id: str
    ordinal: int
    epoch: int
    task_id: str
    principal: str
    state: str
    selected: bool
    outcome: str | None
    findings: tuple[str, ...]


class OutputView(Closed):
    id: str
    visit_id: str
    slot: str
    contract: str
    epoch: int
    content_digest: str
    content_utf8: str


class HoldView(Closed):
    visit_id: str | None
    cause: str
    next_owner: str
    action: str


class RunDetail(Closed):
    format: Literal['workflow-sequential-run-view@1'] = 'workflow-sequential-run-view@1'
    run: RunView
    request: str
    bindings: tuple[BindingClaim, ...]
    inputs: tuple[InputValue, ...]
    holds: tuple[HoldView, ...]
    limits: Limits
    effective_limits: Limits
    reducer_counters: Counters
    visits: tuple[VisitView, ...]
    outputs: tuple[OutputView, ...]


class TaskWorkflowView(Closed):
    format: Literal['workflow-sequential-task-link@1'] = 'workflow-sequential-task-link@1'
    task_id: str
    run: RunView | None


class StartRoleView(Closed):
    role: str
    requirement: RoleRequirement
    responsibilities: tuple[str, ...]


class StartDefinitionView(Closed):
    selector: str
    pin: DefinitionPin
    description: str
    roles: tuple[StartRoleView, ...]
    required_inputs: tuple[RequiredInput, ...]
    definition_limits: Limits
    registered: bool
    settings: SettingsView | None
    admission: Literal['Disabled', 'Allowed']
    defaults: tuple[BindingClaim, ...]
    limits: Limits | None
    unavailable_cause: Literal['sequential_storage_unavailable', 'sequential_definition_not_registered',
        'sequential_settings_absent', 'sequential_settings_disabled', 'sequential_host_unavailable'] | None


class StartContext(Closed):
    format: Literal['workflow-sequential-start-context@1'] = 'workflow-sequential-start-context@1'
    start_format: Literal['workflow-sequential-start@1'] = 'workflow-sequential-start@1'
    max_runs: Literal[1] = 1
    assignments: Literal['fixed'] = 'fixed'
    source_semantics: Literal['source-terminal'] = 'source-terminal'
    definitions: tuple[StartDefinitionView, ...]


def _start_definitions(conn: sqlite3.Connection, org: Any, catalog: tuple,
                       source: dict, capture: Any, budget: _ReadBudget, *, exact: bool = False) -> StartContext:
    from runtime.workflows.coding_authority_history import _bounded_rows
    from runtime.workflows.sequential_builtin import inspect_definition
    from runtime.workflows.sequential_run_validation import _pins, _selected_layout
    from runtime.workflows.sequential_start import _require_runtime

    present = conn.execute("SELECT 1 FROM sqlite_schema WHERE lower(name) GLOB 'workflow_seq_*' LIMIT 1").fetchone()
    metadata = _selected_layout(conn, budget) if present else None
    values = []
    for compiled in catalog:
        budget.step()
        if metadata and 'workflow_seq_retirements' in metadata and conn.execute(
                'SELECT 1 FROM workflow_seq_retirements WHERE org_slug=? AND identity=?',
                (org.slug, compiled.pin.identity)).fetchone():
            if exact:
                raise ProjectionRefusal('sequential_definition_retired')
            continue
        cause = 'sequential_storage_unavailable'
        registered, saved = False, None
        if metadata is not None:
            definition, registered = inspect_definition(conn, compiled, budget)
            cause = 'sequential_definition_not_registered'
            if registered:
                # Indexed latest generation only; no whole-history/run scan or
                # caller-selected generation. _pins authenticates original bytes,
                # receipt and exact latest pin using the existing start reader.
                rows = list(_bounded_rows(conn, 'workflow_seq_settings', ('id',), (('text',),), budget,
                    where='org_slug=? AND definition_identity=? AND generation=(SELECT max(generation) '
                          'FROM workflow_seq_settings WHERE org_slug=? AND definition_identity=?)',
                    args=(org.slug, compiled.pin.identity, org.slug, compiled.pin.identity), maximum=1))
                cause = 'sequential_settings_absent'
                if rows:
                    stored, setting, snapshot = _pins(conn, metadata, org_slug=org.slug,
                        definition_id=definition['id'], settings_id=rows[0][0], budget=budget)
                    if stored != compiled:
                        raise ProjectionRefusal('sequential_definition_conflict')
                    budget.reserve(48 * len(capture.ready.snapshot_bytes) + 512)
                    agents = _bound_agents(compiled, snapshot, capture)
                    if any(agent['team'] != source['team'] for agent in agents.values()):
                        raise ProjectionRefusal('sequential_authority_denied', 403)
                    saved = SettingsView(id=setting['id'], generation=setting['generation'],
                        snapshot_digest=setting['snapshot_digest'], snapshot=snapshot)
                    cause = 'sequential_settings_disabled' if snapshot.admission == 'Disabled' else None
                    if cause is None:
                        try:
                            _require_runtime(org)
                        except SequentialRefusal:
                            cause = 'sequential_host_unavailable'
        roles = tuple(StartRoleView(role=role, requirement=requirement,
            responsibilities=tuple(text for node in compiled.definition.nodes if node.role == role
                                   for text in node.responsibilities))
            for role, requirement in compiled.definition.roles)
        values.append(StartDefinitionView(selector=f'{compiled.pin.identity}@{compiled.pin.version}',
            pin=compiled.pin, description=compiled.definition.description, roles=roles,
            required_inputs=compiled.definition.required_inputs, definition_limits=compiled.definition.limits,
            registered=registered, settings=saved, admission='Disabled' if saved is None else saved.snapshot.admission,
            defaults=() if saved is None else saved.snapshot.bindings,
            limits=None if saved is None else saved.snapshot.limits, unavailable_cause=cause))
    return StartContext(definitions=tuple(values))


async def read_start_context(org: Any, *, task_id: str, principal: str, session_id: str,
                             selector: str | None, revalidate: Callable[[], None]) -> StartContext:
    """Own-manager context only; one read allowance, rollback-only snapshots.

    Current authority capture retains its existing cooperative file/lock I/O
    behavior. The original deadline is checked after capture and before return;
    it is not a hard OS-I/O or RSS guarantee. No durable lease is acquired.
    """
    from runtime.workflows import sequential_release as release
    from runtime.workflows.sequential_start import read_start_source

    budget = _ReadBudget()
    revalidate()
    # Classify the native audience before any settings or authority disclosure.
    with org.db.coherent_read_view() as conn, _sql_budget(conn, budget):
        read_start_source(conn, org, task_id=task_id, principal=principal, session_id=session_id, budget=budget)
    authority = org.workflow_authority
    capture = authority.capture_admission()
    budget.check()
    if not 0 < len(release.MANIFEST) <= 16:
        raise ProjectionRefusal('sequential_definition_unavailable')
    entries = tuple(entry for entry in release.MANIFEST.values()
                    if selector is None or selector == f'{entry.pin.identity}@{entry.pin.version}')
    if not entries:
        raise ProjectionRefusal('coding_fresh_start_retired' if selector == 'release/happyranch/coding@1'
                                else 'sequential_definition_unavailable')
    catalog = []
    for entry in entries:
        release.manifest_entry(entry.pin)
        budget.reserve(96 * entry.size + 4096)
        catalog.append(release.select_bundled_release(entry.pin))
        budget.check()
    async with asyncio.timeout(max(0, budget.deadline - time.monotonic())), \
            authority._async_writer_lock, org.teams_lock, org.db_lock:
        with ExitStack() as fences:
            for name in capture.profile_names:
                budget.step()
                fences.enter_context(authority._profile_coordinator.profile_read(name))
            fences.enter_context(authority._publisher_lock)
            fences.enter_context(org.db._lock)
            fences.enter_context(org.sessions.binding_lease(task_id, principal))
            conn = org.db._conn
            if conn.in_transaction:
                raise ProjectionRefusal('sequential_reader_transaction')
            conn.execute('BEGIN')
            try:
                with _sql_budget(conn, budget):
                    revalidate()
                    source = read_start_source(conn, org, task_id=task_id, principal=principal,
                                               session_id=session_id, budget=budget)
                    _current_authority(conn, authority, capture, budget)
                    snapshot = _decode(capture.ready.snapshot_bytes, budget)
                    managers = [a for a in snapshot['agents'] if a['name'] == principal]
                    if (len(managers) != 1 or managers[0]['role'] != 'manager'
                            or managers[0]['status'] != 'active' or not managers[0]['executor']
                            or managers[0]['team'] != source['team']):
                        raise ProjectionRefusal('sequential_authority_denied', 403)
                    value = _start_definitions(conn, org, tuple(catalog), source, capture, budget, exact=selector is not None)
                    raw = _bytes(value.model_dump(mode='json'))
                    budget.reserve(96 * len(raw) + 4096)
                    if len(raw) > 262144:
                        raise ProjectionRefusal('sequential_context_too_large')
                    _current_authority(conn, authority, capture, budget)
                    revalidate()
                    return value
            finally:
                conn.rollback()


def _definition(row: dict, budget: _ReadBudget) -> DefinitionView:
    compiled = _parse(row['definition_bytes'], compile_definition, budget,
                      source_digest=row['source_digest'])
    return DefinitionView(id=row['id'], pin=compiled.pin,
                          definition_json=row['definition_bytes'].decode('utf8'))


def _run(conn: sqlite3.Connection, row: dict, capture: Any, budget: _ReadBudget
         ) -> tuple[RunView, list[dict], Any, Any]:
    definitions = _engine_rows(conn, 'workflow_seq_definitions', budget, 'id=?', (row['definition_id'],))
    compiled = _parse(definitions[0]['definition_bytes'], compile_definition, budget,
                      source_digest=definitions[0]['source_digest'])
    start = _parse(row['start_bytes'], parse_start, budget)
    # The original pins are authenticated by the complete oracle. Current role
    # eligibility and origin are rechecked separately; saved records grant none.
    budget.reserve(48 * len(capture.ready.snapshot_bytes) + 512)
    try:
        bound = _bound_agents(compiled, start, capture)
    except ValueError as exc:
        if str(exc) in ('workflow_seq_role_unavailable', 'workflow_seq_role_ineligible'):
            raise ProjectionRefusal('sequential_authority_denied', 403) from None
        raise
    subject = read_repository_subject(conn, row, compiled, budget)
    if subject is not None:
        for agent in bound.values():
            budget.step()
            origin = agent['repos'].get(subject.subject.repo_key)
            if not isinstance(origin, str) or hashlib.sha256(origin.encode('utf8')).hexdigest() != subject.subject.origin_digest:
                raise ProjectionRefusal('sequential_authority_denied', 403)
    visits = _engine_rows(conn, 'workflow_seq_visits', budget, 'run_id=?', (row['id'],))
    budget.work(len(visits) * max(1, len(visits).bit_length()))
    visits.sort(key=lambda item: item['ordinal'])
    links = [TaskLink(task_id=row['source_task_id'], relationship='source'),
             TaskLink(task_id=row['carrier_task_id'], relationship='carrier')]
    links.extend(TaskLink(task_id=item['task_id'], relationship='visit', visit_id=item['id']) for item in visits)
    return RunView(**run_display(conn, row['id']), id=row['id'], definition_id=row['definition_id'], definition=compiled.pin,
        settings_id=row['settings_id'], settings=start.settings, state=row['state'], active_visit_id=row['active_visit_id'],
        counters=Counters(epoch=row['epoch'], content_returns=row['content_returns'],
            visits=row['visit_count'], events=row['event_count']), tasks=tuple(links)), visits, start, compiled


def _project(conn: sqlite3.Connection, org: Any, kind: str, selected: str | None,
             capture: Any, budget: _ReadBudget, history: Any, setup_data: dict | None = None) -> Closed:
    setup = kind.startswith('setup-')
    if setup:
        kind = kind.removeprefix('setup-')
    definition_list = SetupDefinitionList if setup else DefinitionList
    # Absent-task classification must precede any ownership/schema inspection.
    if kind == 'task' and conn.execute('SELECT 1 FROM tasks WHERE id=?', (selected,)).fetchone() is None:
        raise ProjectionRefusal('task_not_found', 404)
    if not history.layout.sequential:
        if kind == 'task':
            # The caller already proved native existence, current authority and
            # complete compatible history. Only this positive absence is empty.
            return TaskWorkflowView(task_id=selected, run=None)
        if kind == 'definitions':
            return definition_list(storage=history.status, definitions=())
        if kind == 'runs':
            return RunList(storage=history.status, runs=())
        raise ProjectionRefusal('sequential_storage_unavailable')
    if kind in ('definitions', 'definition'):
        if setup and kind == 'definitions':
            from runtime.workflows.sequential_release import MANIFEST, STAGED_GENERIC
            catalog = {**MANIFEST, **STAGED_GENERIC}
            rows = (setup_data['workflow_seq_definitions'] if setup_data is not None else
                [row for identity, version in catalog for row in _engine_rows(conn,
                    'workflow_seq_definitions', budget, 'identity=? AND version=?', (identity, version))])
        elif setup_data is not None:
            rows = [row for row in setup_data['workflow_seq_definitions'] if row['id'] == selected]
        else:
            rows = _engine_rows(conn, 'workflow_seq_definitions', budget,
                'identity=?' if kind == 'definitions' else 'id=?',
                ('release/happyranch/coding' if kind == 'definitions' else selected,))
        views = []
        for row in rows:
            if row['compiler_pin'] == 'workflow-sequential-compiler@1':
                views.append(_definition(row, budget))
            elif setup:
                from runtime.workflows.sequential_definition import compile_generic_definition
                compiled = _parse(row['definition_bytes'], compile_generic_definition, budget,
                                  source_digest=row['source_digest'])
                views.append(GenericDefinitionView(id=row['id'], pin=compiled.pin,
                    definition_json=row['definition_bytes'].decode('utf8')))
        if setup and kind == 'definitions':
            if any(view.pin != catalog[(view.pin.identity, view.pin.version)].pin for view in views):
                raise ProjectionRefusal('sequential_definition_conflict')
        if kind == 'definition':
            if not views:
                raise ProjectionRefusal('sequential_definition_not_found', 404)
            return views[0]
        return definition_list(storage=history.status, definitions=tuple(views))
    if kind == 'settings':
        rows = (setup_data['workflow_seq_settings'] if setup_data is not None else
            _engine_rows(conn, 'workflow_seq_settings', budget, 'org_slug=? AND definition_identity=?',
                         (org.slug, selected)))
        if not setup:
            rows = [row for row in rows if _decode(row['snapshot_bytes'], budget)['format'] == 'workflow-sequential-settings-storage@1']
        if not rows:
            raise ProjectionRefusal('sequential_settings_not_found', 404)
        row = max(rows, key=lambda item: item['generation'])
        snapshot = _storage_settings(row['snapshot_bytes'], budget)
        owner = GenericSettingsView if isinstance(snapshot, GenericStorageSettings) else SettingsView
        return owner(id=row['id'], generation=row['generation'],
                            snapshot_digest=row['snapshot_digest'], snapshot=snapshot)
    if kind == 'task':
        read_sequential_owner(conn, task_id=selected, org_slug=org.slug)
        rows = _engine_rows(conn, 'workflow_seq_runs', budget,
            'source_task_id=? OR carrier_task_id=? OR id IN (SELECT run_id FROM workflow_seq_visits WHERE task_id=?)',
            (selected, selected, selected))
        if not rows:
            return TaskWorkflowView(task_id=selected, run=None)
    else:
        rows = _engine_rows(conn, 'workflow_seq_runs', budget,
                            'org_slug=?' if kind == 'runs' else 'org_slug=? AND id=?',
                            (org.slug,) if kind == 'runs' else (org.slug, selected))
    rows = [row for row in rows if row.get('engine_version', 1) == 1]
    if kind == 'task' and not rows:
        return TaskWorkflowView(task_id=selected, run=None)
    if kind != 'runs' and len(rows) != 1:
        raise ProjectionRefusal('sequential_run_not_found', 404)
    values = [_run(conn, row, capture, budget) for row in rows]
    if kind == 'runs':
        return RunList(storage=history.status, runs=tuple(value[0] for value in values))
    run, visits, start, compiled = values[0]
    if kind == 'task':
        return TaskWorkflowView(task_id=selected, run=run)
    visit_views = []
    for visit in visits:
        budget.step()
        result = None if visit['result_bytes'] is None else _parse(visit['result_bytes'], parse_result, budget)
        # Successful Final findings are arbitrary native-bearing text. Keep the
        # browser projection closed without changing the stored envelope.
        visit_views.append(VisitView(**{key: visit[key] for key in
            ('id', 'node_id', 'ordinal', 'epoch', 'task_id', 'principal', 'state')},
            selected=bool(visit['selected']), outcome=None if result is None else result.outcome,
            findings=() if result is None or any(output.contract == 'guarded-repository-merge@1'
                for output in result.outputs) else tuple(finding.text for finding in result.findings)))
    outputs = _engine_rows(conn, 'workflow_seq_outputs', budget, 'run_id=?', (run.id,))
    # Only the existing Founder bearer reader reaches this projection. Task
    # sessions cannot use it to bypass the addressed-input disclosure owner.
    # R-M3-6: complete replay authenticates Final's original observation, but
    # only this closed summary crosses the browser boundary. Keep its stored
    # digest and all other output contracts unchanged; never copy native proof.
    output_views = tuple(OutputView(**{key: item[key] for key in
        ('id', 'visit_id', 'slot', 'contract', 'epoch', 'content_digest')},
        content_utf8='{"format":"workflow-sequential-coding-final-summary@1","outcome":"merged"}'
        if item['contract'] == 'guarded-repository-merge@1'
        else item['content_bytes'].decode('utf8')) for item in outputs)
    holds = []
    for row in _engine_rows(conn, 'workflow_seq_evidence', budget, 'run_id=? AND kind=?', (run.id, 'observation')):
        value = _decode(row['evidence_bytes'], budget)
        holds.append(HoldView(visit_id=row['visit_id'], cause=value['cause'],
                              next_owner=value['next_owner'], action=value['action']))
    original = _parse(rows[0]['original_limits_bytes'], lambda raw: Limits.model_validate(_decode(raw, budget)), budget)
    events = _engine_rows(conn, 'workflow_seq_events', budget, 'run_id=? AND kind=?', (run.id, 'transition'))
    budget.work(len(events) * max(1, len(events).bit_length()))
    events.sort(key=lambda item: item['sequence'])
    # Complete replay above authenticates these immutable before/after records.
    # The engine's counter owner ignores admission/cancel/return events; the
    # existing RunView.counters.events remains the database event_count.
    counters, _ = _prior_state(rows[0], compiled, start, original, visits, events, {}, budget)
    budget.reserve(512)
    return RunDetail(run=run, request=start.request, bindings=start.bindings, inputs=start.inputs, holds=tuple(holds),
        limits=original, effective_limits=effective_limits(compiled.definition.limits, original, start.lower_limits),
        reducer_counters=counters,
        visits=tuple(visit_views), outputs=output_views)


async def read_projection(org: Any, *, kind: str, selected: str | None = None) -> Closed:
    """Fresh captured authority, original read deadline, no durable lease/DML."""
    deadline = time.monotonic() + 5.0
    budget = _ReadBudget(deadline=deadline)
    authority = org.workflow_authority
    capture = authority.capture_admission()
    async with authority._async_writer_lock, org.teams_lock, org.db_lock:
        with ExitStack() as fences:
            for name in capture.profile_names:
                fences.enter_context(authority._profile_coordinator.profile_read(name))
            fences.enter_context(authority._publisher_lock)
            fences.enter_context(org.db._lock)
            conn = org.db._conn
            if conn.in_transaction:
                raise ProjectionRefusal('sequential_reader_transaction')
            conn.execute('BEGIN')
            try:
                # Match native task API ordering even if the ownership is bad.
                if kind == 'task' and conn.execute('SELECT 1 FROM tasks WHERE id=?', (selected,)).fetchone() is None:
                    raise ProjectionRefusal('task_not_found', 404)
                with _sql_budget(conn, budget):
                    _current_authority(conn, authority, capture, budget)
                setup_history = None
                if kind.startswith('setup-'):
                    from runtime.workflows.sequential_setup_history import read_setup_history
                    setup_history = read_setup_history(conn, expected_org_slug=org.slug, deadline=deadline,
                        catalog=kind == 'setup-definitions', include_current=kind == 'setup-settings',
                        definition_identity=selected if kind == 'setup-settings' else None,
                        definition_id=selected if kind == 'setup-definition' else None)
                history = (setup_history.history if setup_history is not None else
                    read_sequential_history(conn, expected_org_slug=org.slug, deadline=deadline))
                # The selected/complete reader clears its hook; restore ours.
                with _sql_budget(conn, budget):
                    value = _project(conn, org, kind, selected, capture, budget, history,
                        setup_history.data if setup_history is not None else None)
                    budget.reserve(96 * len(_bytes(value.model_dump(mode='json'))) + 4096)
                    _current_authority(conn, authority, capture, budget)
                    return value
            except SequentialRefusal as exc:
                raise ProjectionRefusal(exc.code, 403 if exc.code in
                    ('role_unavailable', 'role_ineligible', 'sequential_authority_denied') else 409) from None
            finally:
                conn.rollback()


# S7a: additive generic reads. @1 classes and entrypoints above stay unchanged.
ProjectionCause = Literal['history_unverified', 'read_budget_exhausted', 'authority_unverified', 'authority_denied']
GenericHoldCause = Literal[
    'missing_callback', 'task_blocked_after_clean_exit', 'task_failed_after_clean_exit',
    'task_failed_without_result', 'task_timed_out_without_result', 'task_failed_after_result',
    'task_timed_out_after_result', 'result_bad_shape', 'result_too_large', 'unknown_outcome',
    'assignee_unavailable', 'launch_refused', 'history_allowance_exhausted', 'revision_limit_exhausted', 'declared_edge', 'undeclared_outcome',
    'limit_exhausted', 'settlement_unverified', 'output_evidence_mismatch', 'exhausted',
    'required_input_unavailable', 'terminal_evidence_unavailable',
]


class ProjectionUnavailable(Closed):
    format: Literal['workflow-sequential-unavailable@2'] = 'workflow-sequential-unavailable@2'
    state: Literal['unavailable'] = 'unavailable'
    code: ProjectionCause
    org_slug: str


class ProjectionFailure(Closed):
    detail: ProjectionUnavailable


class GenericHoldView(Closed):
    event_id: str
    node_id: str
    visit_id: str
    cause: GenericHoldCause


class CancellationView(Closed):
    origin: Literal['founder_cancel', 'source_terminal', 'manager_cancel']
    step_task_id: str
    timing_uncertain: bool
    reason: Literal['Shutdown unconfirmed'] | None
    cleanup: Literal['pending', 'exhausted', 'verified']


class GenericRunView(Closed):
    abi: Literal['@2'] = '@2'
    history_label: Literal['current_v2'] = 'current_v2'
    id: str
    run_number: int
    display_id: str
    definition_id: str
    definition: GenericDefinitionPin
    settings_id: str
    settings: SettingsPin
    initiator_task_id: str
    initiator_agent_id: str
    state: Literal['running', 'held', 'finished']
    terminal_outcome: Literal['completed', 'failed', 'cancelled'] | None
    progress: Literal['queued', 'executing', 'result_pending_settlement', 'cancelling'] | None
    active_visit_id: str | None
    hold: GenericHoldView | None
    cancellation: CancellationView | None
    visits: int
    result_events: int
    stored_events: int
    recoveries: int
    tasks: tuple[TaskLink, ...]


class HistoricalRunView(Closed):
    abi: Literal['@1'] = '@1'
    history_label: Literal['historical_v1'] = 'historical_v1'
    run: RunView


def _page_cursor(kind: str, org: str, task: str | None, after: str) -> str:
    value = dict(v=1, kind=kind, org=org, after=after)
    if kind == 'task':
        value['task'] = task
    return base64.urlsafe_b64encode(_bytes(value)).decode('ascii').rstrip('=')


def _cursor_after(cursor: str | None, kind: str, org: str, task: str | None) -> str:
    if cursor is None:
        return ''
    try:
        if kind not in ('runs', 'task') or not re.fullmatch(r'[A-Za-z0-9_-]{1,2048}', cursor):
            raise ValueError('cursor')
        raw = base64.b64decode(cursor + '=' * (-len(cursor) % 4), altchars=b'-_', validate=True)
        value = json.loads(raw)
        expected = {'v', 'kind', 'org', 'after'} | ({'task'} if kind == 'task' else set())
        if (type(value) is not dict or set(value) != expected or type(value['v']) is not int
                or value['v'] != 1 or value['kind'] != kind or value['org'] != org
                or (kind == 'task' and value['task'] != task) or type(value['after']) is not str
                or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}', value['after'])
                or cursor != _page_cursor(kind, org, task, value['after'])):
            raise ValueError('cursor')
        return value['after']
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError):
        # Canonical re-encoding also rejects duplicate keys and extra JSON text.
        raise ProjectionRefusal('sequential_cursor_invalid', 422) from None


class ProjectionRuns(Closed):
    format: Literal['workflow-sequential-runs-view@2'] = 'workflow-sequential-runs-view@2'
    org_slug: str
    storage: Literal['absent', 'readable']
    runs: tuple[GenericRunView | HistoricalRunView, ...]
    next_cursor: str | None = None


class TaskRunsView(Closed):
    format: Literal['workflow-sequential-task-runs@2'] = 'workflow-sequential-task-runs@2'
    org_slug: str
    task_id: str
    storage: Literal['absent', 'readable']
    runs: tuple[GenericRunView | HistoricalRunView, ...]
    next_cursor: str | None = None


class SelectionValues(Closed):
    model: str | None
    reasoning_effort: str | None


class SelectionOrigins(Closed):
    model: Literal['agent_default', 'run', 'clear']
    reasoning_effort: Literal['agent_default', 'run', 'clear']


class NativeSelection(Closed):
    model_override: str | None
    reasoning_effort_override: str | None
    override_source: Literal['founder', 'manager'] | None


class AssignmentExecutor(Closed):
    name: str
    kind: str
    workspace_adapter_id: str | None
    command_adapter_id: str | None


class AssignmentView(Closed):
    principal_source: Literal['bundled', 'org', 'run', 'control']
    id: str
    node_id: str
    role: str
    generation: int
    principal: str
    predecessor_id: str | None
    snapshot_digest: str
    requested: dict[str, str | None]
    origins: SelectionOrigins
    selection: NativeSelection
    effective: SelectionValues
    executor: AssignmentExecutor


class NativeProvenance(Closed):
    kind: Literal['engine_authenticated'] = 'engine_authenticated'
    task_id: str
    principal: str
    session_id: str | None
    result_id: int | None
    terminal_digest: str | None
    outer_digest: str | None


class NodeDestination(Closed):
    kind: Literal['node'] = 'node'
    node_id: str
    is_return: bool


class EndDestination(Closed):
    kind: Literal['terminal', 'hold', 'fail']


class ReturnCounter(Closed):
    node_id: str
    used: int
    limit: int


class GenericVisitView(Closed):
    id: str
    node_id: str
    ordinal: int
    state: str
    selected: bool
    assignment_id: str
    assignment_generation: int
    native: NativeProvenance
    accepted_result_id: int | None
    outcome: str | None
    destination: NodeDestination | EndDestination | None
    revision: int
    findings: tuple[str, ...]
    content_provenance: Literal['agent_reported'] = 'agent_reported'


class GenericOutputView(Closed):
    id: str
    visit_id: str
    slot: str
    contract: Literal['canonical-json-object@1', 'immutable-document@1']
    content_digest: str
    content_utf8: str
    task_id: str
    session_id: str
    result_id: int
    content_provenance: Literal['agent_reported'] = 'agent_reported'


class ControlView(Closed):
    id: str
    event_id: str
    event_sequence: int
    operation_key: str
    action: Literal['retry', 'rebrief', 'reassign', 'cancel']
    actor_task_id: str
    actor_principal: str
    actor_session_id: str
    actor_result_id: int
    expected_cas: int
    expected_held_event_id: str | None
    new_visit_id: str | None
    request_digest: str
    receipt_digest: str


class NativeCancellationView(Closed):
    event_id: str
    event_sequence: int
    kind: Literal['cancelled', 'cancellation_finished']
    origin: Literal['founder_cancel', 'source_terminal']
    source_task_id: str
    source_status: Literal['pending', 'in_progress', 'escalated', 'completed', 'failed', 'cancelled', 'superseded']
    visit_id: str
    held_event_id: str | None


class RefusalView(Closed):
    cause: RefusalCause | Literal['unclassified']
    journal_bytes: int


class PinnedChoice(Closed):
    token: str
    label: str
    destination: str
    name: str | None = None


class PinnedNode(Closed):
    node_id: str
    title: str
    choices: tuple[PinnedChoice, ...]


def _pinned_labels(compiled: Any) -> tuple[str, tuple[PinnedNode, ...]]:
    from runtime.workflows.sequential_release import pinned_preset_name
    pin = compiled.pin
    if pin.identity.startswith('org/'):
        labels = []
        for node in compiled.definition.nodes:
            legend = json.loads(node.responsibilities[1])
            labels.append(PinnedNode(node_id=node.id, title=legend['name'],
                                     choices=tuple(PinnedChoice(**item) for item in legend['choices'])))
        return compiled.definition.description, tuple(labels)
    preset = pinned_preset_name(pin)
    name = preset or compiled.definition.description
    titles = {}
    if preset:
        titles = dict(develop='Develop', review='Review', qa='QA', finalize='Finalize', draft='Draft')
    labels = []
    for node in compiled.definition.nodes:
        choices = []
        for token, edge in node.outcomes:
            target = getattr(edge, 'node', getattr(edge, 'condition', edge.action))
            choices.append(PinnedChoice(token=token, label=token, destination=target,
                name=titles.get(target, 'Complete' if edge.action == 'terminal' else target)))
        labels.append(PinnedNode(node_id=node.id, title=titles.get(node.id, node.id), choices=tuple(choices)))
    return name, tuple(labels)


class GenericRunDetail(Closed):
    workflow_name: str
    nodes: tuple[PinnedNode, ...]
    cancel_only_destination: str | None
    format: Literal['workflow-sequential-run-view@2'] = 'workflow-sequential-run-view@2'
    org_slug: str
    run: GenericRunView
    definition_json: str
    request: str
    inputs: tuple[InputValue, ...]
    assignments: tuple[AssignmentView, ...]
    visits: tuple[GenericVisitView, ...]
    return_counters: tuple[ReturnCounter, ...]
    controls: tuple[ControlView, ...]
    native_cancellations: tuple[NativeCancellationView, ...]
    latest_refusal: RefusalView | None = None
    outputs: tuple[GenericOutputView, ...]


class HistoricalRunDetail(Closed):
    format: Literal['workflow-sequential-history-view@2'] = 'workflow-sequential-history-view@2'
    org_slug: str
    abi: Literal['@1'] = '@1'
    history_label: Literal['historical_v1'] = 'historical_v1'
    detail: RunDetail


def _projection_authority(conn: sqlite3.Connection, authority: Any, capture: Any,
                          budget: _ReadBudget) -> None:
    # Same capture validator as admission, without its durable writer/lease.
    # Prepay decode/mirror work on the projection's original finite allowance.
    from runtime.workflows.sequential_history import _WIRE_TOKENS

    budget.reserve(48 * len(capture.ready.snapshot_bytes) + 512)
    for _ in _WIRE_TOKENS.finditer(capture.ready.snapshot_bytes):
        budget.step()
    for row in capture.profile_mirror:
        budget.candidate()
        budget.reserve(512 + 128 * len(row))
        for value in row:
            budget.reserve(4 * len(value) + 512 if type(value) is str else 512)
    budget.work(len(capture.profile_names) * (len(capture.profile_digests) + 1))
    authority._validate_admission_uncommitted(conn, capture)
    budget.check()


def _cancellation_view(conn: sqlite3.Connection, run: dict, visits: list[dict], events: list[dict],
                       budget: _ReadBudget) -> CancellationView | None:
    """Only after full or selected replay in this same read snapshot."""
    from runtime.workflows import sequential_cancel_clock as clock
    from runtime.workflows.sequential_cancel_cleanup import failure_cleanup

    if run['progress'] != 'cancelling' and run['terminal_outcome'] not in ('failed', 'cancelled'):
        return None
    budget.work(len(events))
    last = next(item for item in events if item['id'] == run['last_event_id'])
    pending = run['progress'] == 'cancelling'
    if not pending and last['kind'] != 'cancellation_finished':
        return None
    body = _decode(last['event_bytes'], budget)
    # Immediate cancellation has its own origin or manager actor. A later
    # finish inherits that identity from the preceding immutable fence.
    deferred = not pending and 'actor' not in body and 'origin' not in body
    fence = body
    if deferred:
        budget.work(len(events))
        prior = next(item for item in events if item['sequence'] == last['sequence'] - 1)
        fence = _decode(prior['event_bytes'], budget)
    visit = visits[-1]  # ordinal order, including a previously held step
    uncertain = False
    cleanup = 'pending' if pending else 'verified'
    reason = None
    if 'shutdown' in body:
        uncertain = body['shutdown']['uncertain']
        reason = clock.SHUTDOWN_REASON
        cleanup = failure_cleanup(conn, visit, budget)
    elif pending or deferred:
        link = fence.get('cancel_clock', {})
        # The upper observation belongs to the batch anchor, not each step.
        budget.reserve(1024)
        with closing(conn.execute(
                "SELECT EXISTS(SELECT 1 FROM main.audit_log INDEXED BY idx_audit_log_task_id "
                "WHERE task_id=(SELECT task_id FROM main.audit_log WHERE id=?) AND action=?), "
                "EXISTS(SELECT 1 FROM main.audit_log INDEXED BY idx_audit_log_task_id WHERE task_id=? AND action=?)",
                (link.get('batch'), clock._OBSERVED, visit['task_id'], clock._RETURNED))) as rows:
            budget.candidate()
            observed, returned = rows.fetchone()
        uncertain = not observed
        if 'stop' in link and not returned:
            cleanup = 'pending'
        if deferred and visit['session_id'] is None and 'confirmation' not in body:
            # A human business close, including a historical one, proves
            # no retirement. Only the linked form can authenticate a drain.
            cleanup = 'verified' if 'human' in body and clock._drain_row(conn, visit, budget) else 'pending'
    return CancellationView(origin=fence['origin']['kind'] if 'origin' in fence else 'manager_cancel',
        step_task_id=visit['task_id'], timing_uncertain=uncertain, reason=reason, cleanup=cleanup)


def _generic_run_view(conn: sqlite3.Connection, row: dict, start: Any, visits: list[dict], events: list[dict],
                      budget: _ReadBudget) -> GenericRunView:
    budget.work(len(events))
    hold = None
    if row['state'] == 'held':
        event = next(item for item in events if item['id'] == row['held_event_id'])
        body = _decode(event['event_bytes'], budget)
        # Complete replay authenticates the causal event, including this reason.
        cause = body['cause'] if event['kind'] == 'held' else body['decision']['reason']
        hold = GenericHoldView(event_id=event['id'], node_id=row['held_node_id'],
            visit_id=event['source_visit_id'], cause=cause)
    links = (TaskLink(task_id=row['source_task_id'], relationship='source'),
             TaskLink(task_id=row['carrier_task_id'], relationship='carrier'))
    return GenericRunView(**run_display(conn, row['id']), **{key: row[key] for key in
        ('id', 'definition_id', 'settings_id', 'state', 'terminal_outcome', 'progress', 'active_visit_id')},
        definition=start.definition, settings=start.settings, initiator_task_id=row['source_task_id'],
        initiator_agent_id=row['source_principal'], hold=hold, visits=row['visit_count'],
        cancellation=_cancellation_view(conn, row, visits, events, budget),
        result_events=sum(event['kind'] == 'transition' for event in events),
        stored_events=row['event_count'], recoveries=row['recovery_count'],
        tasks=links + tuple(TaskLink(task_id=v['task_id'], relationship='visit', visit_id=v['id']) for v in visits))


def _generic_detail(conn: sqlite3.Connection, org: Any, row: dict, start: Any,
                    run: GenericRunView, visits: list[dict], events: list[dict],
                    budget: _ReadBudget) -> GenericRunDetail:
    assignments = []
    resolved = _decode(row['assignment_snapshot_bytes'], budget)
    role_sources = {item['role']: item['origin'] for item in resolved['roles']}
    for item in _engine_rows(conn, 'workflow_seq_assignments', budget, 'run_id=?', (run.id,)):
        value = _decode(item['snapshot_bytes'], budget)
        assignments.append(AssignmentView(principal_source=role_sources[value['role']] if item['generation'] == 1 else 'control',
            **{key: item[key] for key in
            ('id', 'node_id', 'generation', 'principal', 'predecessor_id', 'snapshot_digest')},
            **{key: value[key] for key in ('role', 'requested', 'origins', 'selection', 'effective', 'executor')}))
    evidence = _engine_rows(conn, 'workflow_seq_evidence', budget, 'run_id=?', (run.id,))
    native, native_results = {}, {}
    for item in evidence:
        budget.step()
        if item['kind'] in ('terminal', 'outer'):
            native[(item['visit_id'], item['kind'])] = item['evidence_digest']
            if item['visit_id'] is not None and item['kind'] == 'terminal':
                body = _decode(item['evidence_bytes'], budget)
                callback = body['callback']
                native_results[item['visit_id']] = None if callback is None else callback['result_id']
    from runtime.workflows.sequential_business_hold import generic_callback_bytes
    from runtime.workflows.sequential_definition import (
        compile_generic_definition, generic_limits, parse_generic_callback, parse_generic_result,
    )
    definition = _engine_rows(conn, 'workflow_seq_definitions', budget, 'id=?', (row['definition_id'],))[0]
    if start.definition.identity.startswith('org/'):
        from runtime.workflows.sequential_history import _definitions
        compiled = _definitions(conn, {'workflow_seq_definitions': [definition]}, budget, org.slug)[row['definition_id']]
        if compiled.pin != start.definition:
            raise ProjectionRefusal('history_unverified')
    else:
        compiled = _parse(definition['definition_bytes'], compile_generic_definition, budget,
                          source_digest=definition['source_digest'])
    original = GenericLimits.model_validate(_decode(row['original_limits_bytes'], budget))
    limits = dict(generic_limits(compiled, original, start.lower_limits).node_revisions)
    nodes = {node.id: node for node in compiled.definition.nodes}
    revisions = {edge.node: 0 for node in nodes.values() for _, edge in node.outcomes
                 if isinstance(edge, GenericNextEdge) and edge.consume_counter == 'node_revisions'}

    # Only a transition that actually created a successor spends a return.
    # A control can revisit the same node without consuming a revision.
    predecessors = {visit['predecessor_event_id'] for visit in visits}
    advanced = set()
    refused = {}
    for event in events:
        budget.step()
        if event['kind'] == 'transition' and event['id'] in predecessors:
            advanced.add(event['source_visit_id'])
        elif event['kind'] == 'held' and event['source_result_id'] is not None:
            if _decode(event['event_bytes'], budget)['cause'] == 'revision_limit_exhausted':
                refused[event['source_visit_id']] = event['source_result_id']

    visit_views = []
    for visit in visits:
        budget.step()
        result = None if visit['result_bytes'] is None else _parse(visit['result_bytes'], parse_generic_result, budget)
        node = nodes[visit['node_id']]
        revision = revisions.get(node.id, 0)
        outcome = None if result is None else result.outcome
        if visit['id'] in refused:
            # Replay authenticated this callback, but the hold stored no accepted result.
            payload = generic_callback_bytes(conn, refused[visit['id']], budget)
            if payload is None:
                raise ProjectionRefusal('history_unverified')
            outcome = parse_generic_callback(payload[0], contract=node.output_contract.type).outcome
        edge = dict(node.outcomes).get(outcome) if outcome is not None else None
        destination = None
        if isinstance(edge, GenericNextEdge):
            destination = NodeDestination(node_id=edge.node, is_return=edge.consume_counter == 'node_revisions')
            if destination.is_return and visit['id'] in advanced:
                revisions[edge.node] += 1
        elif edge is not None:
            destination = EndDestination(kind=edge.action)
        visit_views.append(GenericVisitView(**{key: visit[key] for key in
            ('id', 'node_id', 'ordinal', 'state', 'assignment_id', 'assignment_generation')},
            destination=destination, revision=revision,
            selected=bool(visit['selected']), accepted_result_id=visit['result_id'],
            native=NativeProvenance(**{key: visit[key] for key in
                ('task_id', 'principal', 'session_id')}, result_id=native_results.get(visit['id'], visit['result_id']),
                terminal_digest=native.get((visit['id'], 'terminal')), outer_digest=native.get((visit['id'], 'outer'))),
            outcome=None if result is None else result.outcome,
            findings=() if result is None else tuple(item.text for item in result.findings)))
    sequences = {event['id']: event['sequence'] for event in events}
    controls = tuple(ControlView(**{key: item[key] for key in ControlView.model_fields if key != 'event_sequence'},
        event_sequence=sequences[item['event_id']])
        for item in _engine_rows(conn, 'workflow_seq_controls', budget, 'run_id=?', (run.id,)))
    cancellations = []
    for event in events:
        budget.step()
        if event['kind'] in ('cancelled', 'cancellation_finished'):
            body = _decode(event['event_bytes'], budget)
            if 'origin' in body:
                cancellations.append(NativeCancellationView(event_id=event['id'], event_sequence=event['sequence'],
                    kind=event['kind'], origin=body['origin']['kind'],
                    source_task_id=body['origin']['source_task_id'], source_status=body['origin']['source_status'],
                    visit_id=body['visit_id'], held_event_id=body['held_event_id']))
    outputs = tuple(GenericOutputView(**{key: item[key] for key in
        ('id', 'visit_id', 'slot', 'contract', 'content_digest', 'task_id', 'session_id', 'result_id')},
        content_utf8=item['content_bytes'].decode('utf8'))
        for item in _engine_rows(conn, 'workflow_seq_outputs', budget, 'run_id=?', (run.id,)))
    budget.work(len(assignments) * max(1, len(assignments).bit_length())
                + len(controls) * max(1, len(controls).bit_length()))
    from runtime.workflows.sequential_refusals import latest
    refusal = latest(org.db, row)
    if refusal is not None and refusal['cause'] != 'unclassified':
        refusal['cause'] = RefusalCause(refusal['cause'])
    from runtime.workflows.sequential_control import return_limit_target
    workflow_name, labels = _pinned_labels(compiled)
    target = return_limit_target(conn, row, compiled, visits, events, limits, budget)
    return GenericRunDetail(workflow_name=workflow_name, nodes=labels, cancel_only_destination=target,
        latest_refusal=None if refusal is None else RefusalView(**refusal),
        org_slug=org.slug, run=run, definition_json=definition['definition_bytes'].decode('utf8'),
        return_counters=tuple(ReturnCounter(node_id=key, used=revisions[key], limit=limits[key])
                              for key in nodes if key in revisions),
        request=start.request, inputs=start.inputs, native_cancellations=tuple(cancellations),
        assignments=tuple(sorted(assignments, key=lambda item: (item.node_id, item.generation))),
        visits=tuple(visit_views), controls=tuple(sorted(controls, key=lambda item: item.event_sequence)), outputs=outputs)


def _project_v2(conn: sqlite3.Connection, org: Any, kind: str, selected: str | None,
                capture: Any, budget: _ReadBudget, history: Any, *,
                page_ids: tuple[str, ...] | None = None, after: str = '',
                next_after: str | None = None) -> Closed:
    if not history.layout.sequential:
        if kind == 'run':
            raise ProjectionRefusal('sequential_run_not_found', 404)
        return (TaskRunsView(org_slug=org.slug, task_id=selected, storage='absent', runs=()) if kind == 'task'
                else ProjectionRuns(org_slug=org.slug, storage='absent', runs=()))
    where, args = ('org_slug=?', (org.slug,))
    if kind == 'task' and page_ids is None:
        read_sequential_owner(conn, task_id=selected, org_slug=org.slug)
        where += ' AND (source_task_id=? OR carrier_task_id=? OR id IN (SELECT run_id FROM workflow_seq_visits WHERE task_id=?))'
        args += (selected, selected, selected)
    elif kind == 'run':
        where += ' AND id=?'
        args += (selected,)
    if page_ids is not None:
        from runtime.workflows.sequential_task_history import _in
        where, args = _in('id', set(page_ids))
    rows = _engine_rows(conn, 'workflow_seq_runs', budget, where, args)
    budget.work(len(rows) * max(1, len(rows).bit_length()))
    rows.sort(key=lambda item: item['id'])
    if kind == 'run' and not rows:
        raise ProjectionRefusal('sequential_run_not_found', 404)
    if kind != 'run' and page_ids is None:
        rows = [row for row in rows if row['id'] > after]
        next_after = rows[31]['id'] if len(rows) > 32 else None
        rows = rows[:32]
    values = []
    from runtime.workflows.sequential_definition import parse_generic_start
    for row in rows:
        budget.step()
        if row.get('engine_version', 1) == 1:
            if kind == 'run':
                return HistoricalRunDetail(org_slug=org.slug,
                    detail=_project(conn, org, 'run', selected, capture, budget, history))
            values.append(HistoricalRunView(run=_run(conn, row, capture, budget)[0]))
            continue
        start = _parse(row['start_bytes'], parse_generic_start, budget)
        visits = _engine_rows(conn, 'workflow_seq_visits', budget, 'run_id=?', (row['id'],))
        events = _engine_rows(conn, 'workflow_seq_events', budget, 'run_id=?', (row['id'],))
        budget.work(len(visits) * max(1, len(visits).bit_length()))
        visits.sort(key=lambda item: item['ordinal'])
        run = _generic_run_view(conn, row, start, visits, events, budget)
        if kind == 'run':
            return _generic_detail(conn, org, row, start, run, visits, events, budget)
        values.append(run)
    cursor = None if next_after is None else _page_cursor(kind, org.slug, selected, next_after)
    return (TaskRunsView(org_slug=org.slug, task_id=selected, storage='readable', runs=tuple(values), next_cursor=cursor) if kind == 'task'
            else ProjectionRuns(org_slug=org.slug, storage='readable', runs=tuple(values), next_cursor=cursor))


async def read_projection_v2(org: Any, *, kind: str, selected: str | None = None,
                             cursor: str | None = None) -> Closed:
    """Fresh page snapshot + current authority, rollback-only."""
    after = _cursor_after(cursor, kind, org.slug, selected)
    budget = _ReadBudget()
    authority = org.workflow_authority
    capture = authority.capture_admission()
    budget.check()
    async with asyncio.timeout(max(0, budget.deadline - time.monotonic())), \
            authority._async_writer_lock, org.teams_lock, org.db_lock:
        with ExitStack() as fences:
            for name in capture.profile_names:
                budget.step()
                fences.enter_context(authority._profile_coordinator.profile_read(name))
            fences.enter_context(authority._publisher_lock)
            fences.enter_context(org.db._lock)
            conn = org.db._conn
            if conn.in_transaction:
                raise ProjectionRefusal('sequential_reader_transaction')
            conn.execute('BEGIN')
            try:
                with _sql_budget(conn, budget):
                    if kind == 'task' and conn.execute('SELECT 1 FROM tasks WHERE id=?', (selected,)).fetchone() is None:
                        raise ProjectionRefusal('task_not_found', 404)
                    _projection_authority(conn, authority, capture, budget)
                from runtime.workflows.sequential_view_history import view_history
                page = view_history(conn, org_slug=org.slug, kind=kind, selected=selected,
                    after=after, budget=budget)
                if page is not None:
                    history, page_ids, next_after = page
                elif kind == 'task':
                    from runtime.workflows.sequential_task_history import read_task_history
                    history = read_task_history(conn, expected_org_slug=org.slug,
                        task_id=selected, deadline=budget.deadline)
                else:
                    history = read_sequential_history(conn, expected_org_slug=org.slug, deadline=budget.deadline)
                with _sql_budget(conn, budget):
                    if kind == 'task' and history.layout.sequential and not history.run_ids:
                        value = TaskRunsView(org_slug=org.slug, task_id=selected, storage='readable', runs=())
                    else:
                        value = _project_v2(conn, org, kind, selected, capture, budget, history,
                            page_ids=page_ids if page is not None else None, after=after,
                            next_after=next_after if page is not None else None)
                    budget.reserve(96 * len(_bytes(value.model_dump(mode='json'))) + 4096)
                    _projection_authority(conn, authority, capture, budget)
                    return value
            finally:
                conn.rollback()
