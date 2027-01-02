"""Additive Start@2 advisory discovery; native callback admission is authoritative."""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time
from collections.abc import Iterator
from contextlib import ExitStack
from typing import Annotated, Any, Callable, Literal, NamedTuple

from pydantic import WithJsonSchema, field_serializer

from runtime.infrastructure.workflow_task_ownership import selected_owner
from runtime.infrastructure.task_pause_controls import MAX_GENERATION
from runtime.workflows.coding_authority_history import _bounded_rows
from runtime.workflows.sequential_assignments import FOUNDER_ASSIGNMENT_READY, eligible_role_agents, founder_rules
from runtime.workflows.sequential_contracts import (
    Closed, GenericDefinitionPin, GenericLimits, GenericRoleRequirement,
    RequiredInput, SettingsPin, Token,
)
from runtime.workflows.sequential_coding_evidence import _current_authority
from runtime.workflows.sequential_definition import GenericCompiledDefinition
from runtime.workflows.sequential_engine import _engine_rows, _identity
from runtime.workflows.sequential_history import (
    GenericStorageSettings, _ReadBudget, _bytes, _decode, _sql_budget, _generic_limits_value, _GENERIC_LIMITS_SCHEMA,
)
from runtime.workflows.sequential_views import GenericSettingsView, ProjectionRefusal, _pinned_labels


class StartSettingsViewV2(SettingsPin):
    id: str


class StartRoleViewV2(Closed):
    role: str
    required: Literal[True] = True
    eligible_agent_ids: tuple[Token, ...] = ()
    requirement: GenericRoleRequirement
    responsibilities: tuple[str, ...]


class StartDefinitionViewV2(Closed):
    selector: str
    pin: GenericDefinitionPin
    description: str
    roles: tuple[StartRoleViewV2, ...]
    required_inputs: tuple[RequiredInput, ...]
    definition_limits: Annotated[GenericLimits, WithJsonSchema(_GENERIC_LIMITS_SCHEMA)]
    registered: bool
    settings: StartSettingsViewV2 | None
    admission: Literal['Disabled', 'Allowed']
    limits: Annotated[GenericLimits, WithJsonSchema(_GENERIC_LIMITS_SCHEMA)] | None
    unavailable_cause: Literal['sequential_storage_unavailable', 'sequential_definition_not_registered',
        'sequential_settings_absent', 'sequential_settings_version_conflict',
        'sequential_settings_disabled', 'sequential_assignments_unavailable'] | None

    @field_serializer('definition_limits', 'limits')
    def limits_value(self, value: GenericLimits | None) -> dict | None:
        return None if value is None else _generic_limits_value(value)


class CustomRoleView(StartRoleViewV2):
    node_id: str
    title: str
    revisions: int
    founder_assignable: bool
    founder_assignment_reason: Literal['founder_assignment_entry_node', 'founder_assignment_return_into'] | None
    founder_incompatible_with: tuple[str, ...]


class CustomDefinitionView(StartDefinitionViewV2):
    roles: tuple[CustomRoleView, ...]
    founder_assignment_ready: bool = FOUNDER_ASSIGNMENT_READY


class SelectorEntry(Closed):
    selector: str
    name: str
    pin: GenericDefinitionPin


class SelectorIndex(Closed):
    entries: tuple[SelectorEntry, ...]
    next_after: str | None


class StartContextV2(Closed):
    format: Literal['workflow-sequential-start-context@2'] = 'workflow-sequential-start-context@2'
    start_format: Literal['workflow-sequential-start@2'] = 'workflow-sequential-start@2'
    max_runs: Literal[8] = 8
    assignments: Literal['explicit-required'] = 'explicit-required'
    source_semantics: Literal['initiator-continues'] = 'initiator-continues'
    availability: Literal['admission-supported'] = 'admission-supported'
    unavailable_cause: None = None
    # Per-run bounds are pinned at admission; there is no cross-run numeric pool.
    remaining: None = None
    remaining_cause: Literal['native-per-run-bounds'] = 'native-per-run-bounds'
    delivered_notifications: tuple[Token, ...] = ()
    definitions: tuple[CustomDefinitionView | StartDefinitionViewV2, ...]


def read_start_source_v2(conn: sqlite3.Connection, org: Any, *, task_id: str,
                         principal: str, session_id: str, budget: _ReadBudget,
                         result_id: int | None = None) -> dict:
    """Own ordinary source or its own generic wait set; never @1 fallthrough."""
    from runtime.workflows.sequential_start import _ordinary_dependencies

    source, seen, key = None, set(), task_id
    while key is not None:
        budget.step()
        if key in seen or len(seen) >= 20:
            raise ProjectionRefusal('sequential_task_session_required', 403)
        seen.add(key)
        from runtime.workflows.sequential_source_questions import source_rows
        rows = source_rows(conn, key, budget)
        if not rows:
            raise ProjectionRefusal('task_not_found' if key == task_id else 'sequential_task_session_required',
                                    404 if key == task_id else 403)
        row = rows[0]
        owner = selected_owner(conn, key, org.slug)
        own_wait = ('seq_source_wait_set', _identity('wait-set', org.slug, task_id), None)
        if (owner != ('legacy', None, None) and not (key == task_id and owner == own_wait)
                or row['cancelled_at'] is not None
                or row['status'] in ('completed', 'failed', 'cancelled', 'superseded')):
            raise ProjectionRefusal('sequential_task_session_required', 403)
        if source is None:
            source = row
            if (row['task_type'] != 'task' or row['status'] != 'in_progress'
                    or (row['assigned_agent'], row['current_session_id']) != (principal, session_id)
                    or row['blocked_on_job_ids'] is not None or row['block_kind'] not in (None, 'delegated')
                    or row['zombie_flagged_at'] is not None or row['completed_at'] is not None
                    or org.teams.executable_manager_for_team(row['team']) != principal):
                raise ProjectionRefusal('sequential_task_session_required', 403)
            _ordinary_dependencies(row, budget)
        if row['team'] != source['team']:
            raise ProjectionRefusal('sequential_task_session_required', 403)
        key = row['parent_task_id']
    results = list(_bounded_rows(conn, 'task_results', ('id',), (('integer',),), budget,
            where='task_id=? AND agent=? AND session_id=?', args=(task_id, principal, session_id), maximum=1))
    if [row[0] for row in results] != ([] if result_id is None else [result_id]):
        raise ProjectionRefusal('sequential_task_session_required', 403)
    # The ancestry above already identifies the root. Acquire only its bounded
    # control cells, on the SAME snapshot/ledger, rather than re-reading every
    # task and the full native admission journal through the writer's helper.
    pause = list(_bounded_rows(conn, 'task_pause_controls', ('schema_version', 'generation', 'held'),
        (('integer',), ('integer',), ('integer',)), budget,
        where='root_task_id=?', args=(row['id'],), maximum=1))
    if pause:
        version, generation, held = pause[0][:3]
        if version != 1 or not 0 <= generation <= MAX_GENERATION or held not in (0, 1) or held != generation % 2:
            raise ProjectionRefusal('sequential_history_unverified')
        if held:
            raise ProjectionRefusal('sequential_source_paused')
    return source


class _Selection(NamedTuple):
    metadata: dict | None
    presets: list[tuple[GenericCompiledDefinition, StartDefinitionViewV2]]
    custom: list[tuple[str, str, dict]]
    cursor: str | None


def _selection(conn: sqlite3.Connection, org: Any, catalog: tuple,
               budget: _ReadBudget, selectors: tuple[str, ...], after: str | None) -> _Selection:
    from runtime.workflows.sequential_author_views import _heads
    from runtime.workflows.sequential_authoring import _owner
    from runtime.workflows.sequential_setup_history import current_settings
    from runtime.workflows.sequential_builtin import inspect_definition
    from runtime.workflows.sequential_run_validation import _pins, _selected_layout

    present = conn.execute("SELECT 1 FROM sqlite_schema WHERE lower(name) GLOB 'workflow_seq_*' LIMIT 1").fetchone()
    metadata = _selected_layout(conn, budget) if present else None
    presets, custom, cursor = [], [], None
    authoring = metadata and 'workflow_seq_author_versions' in metadata
    if after and not _owner(org.slug, after):
        raise ProjectionRefusal('sequential_start_context_invalid', 422)

    def active(identity: str) -> bool:
        return not authoring or not conn.execute(
            'SELECT 1 FROM workflow_seq_retirements WHERE org_slug=? AND identity=?',
            (org.slug, identity)).fetchone()

    for compiled in catalog:
        if not active(compiled.pin.identity):
            continue
        budget.step()
        cause, saved, registered = 'sequential_storage_unavailable', None, False
        if metadata is not None:
            definition, registered = inspect_definition(conn, compiled, budget)
            cause = 'sequential_definition_not_registered'
            if registered:
                rows = list(_bounded_rows(conn, 'workflow_seq_settings', ('id', 'definition_id'),
                    (('text',), ('text',)), budget,
                    where='org_slug=? AND definition_identity=? AND generation=(SELECT max(generation) '
                          'FROM workflow_seq_settings WHERE org_slug=? AND definition_identity=?)',
                    args=(org.slug, compiled.pin.identity, org.slug, compiled.pin.identity), maximum=1))
                cause = 'sequential_settings_absent'
                if rows:
                    stored, setting, snapshot = _pins(conn, metadata, org_slug=org.slug,
                        definition_id=rows[0][1], settings_id=rows[0][0], budget=budget)
                    cause = 'sequential_settings_version_conflict'
                    if stored == compiled and isinstance(snapshot, GenericStorageSettings):
                        saved = GenericSettingsView(id=setting['id'], generation=setting['generation'],
                            snapshot_digest=setting['snapshot_digest'], snapshot=snapshot)
                        cause = 'sequential_settings_disabled' if snapshot.admission == 'Disabled' else None
        presets.append((compiled, StartDefinitionViewV2(selector=f'{compiled.pin.identity}@{compiled.pin.version}',
            pin=compiled.pin, description=compiled.definition.description,
            roles=tuple(StartRoleViewV2(role=role, requirement=requirement,
                responsibilities=tuple(text for node in compiled.definition.nodes if node.role == role
                                       for text in node.responsibilities))
                for role, requirement in compiled.definition.roles),
            required_inputs=compiled.definition.required_inputs, definition_limits=compiled.definition.limits,
            registered=registered, settings=None if saved is None else StartSettingsViewV2(
                id=saved.id, generation=saved.generation, snapshot_digest=saved.snapshot_digest),
            admission='Disabled' if saved is None else saved.snapshot.admission,
            limits=None if saved is None else saved.snapshot.limits, unavailable_cause=cause)))

    def add_custom(identity: str, expected: str) -> None:
        if not authoring or not _owner(org.slug, identity):
            raise ProjectionRefusal('sequential_definition_unavailable')
        if not active(identity):
            return
        rows = current_settings(conn, org.slug, identity, budget)
        if not rows:
            raise ProjectionRefusal('sequential_definition_unavailable')
        custom.append((identity, expected, rows[0]))

    if selectors:
        for key in selectors:
            if key.startswith('org/'):
                add_custom(key.partition('@')[0], key)
        if {item.selector for _, item in presets} | {key for _, key, _ in custom} != set(selectors):
            raise ProjectionRefusal('sequential_definition_unavailable')
    elif authoring:
        position = after or ''
        while True:
            page = _heads(conn, org.slug, budget, position, columns=('identity', 'version'))
            width = 1 if after is not None else 2
            for row in page[:width]:
                position = row['identity']
                add_custom(position, f"{position}@{row['version']}")
            if len(page) <= width:
                break
            if after is not None:
                cursor = position
                break
    return _Selection(metadata, presets, custom, cursor)


def _definitions(conn: sqlite3.Connection, org: Any, budget: _ReadBudget,
                 selection: _Selection) -> Iterator[tuple[GenericCompiledDefinition, StartDefinitionViewV2]]:
    # Compare the selected rows before materializing custom graphs. Authenticate
    # the full publication, predecessor and current settings in the fenced view.
    from runtime.workflows.sequential_run_validation import _pins

    yield from selection.presets
    for identity, expected, row in selection.custom:
        compiled, setting, snapshot = _pins(conn, selection.metadata, org_slug=org.slug,
            definition_id=row['definition_id'], settings_id=row['id'], budget=budget)
        pin = compiled.pin
        key = f'{pin.identity}@{pin.version}'
        if (identity != pin.identity or not isinstance(snapshot, GenericStorageSettings)
                or key != expected):
            raise ProjectionRefusal('sequential_definition_unavailable')
        definition = compiled.definition
        requirements = dict(definition.roles)
        budget.work(sum(1 + len(node.outcomes) for node in definition.nodes))
        rules = founder_rules(compiled)
        yield compiled, CustomDefinitionView(selector=key, pin=pin, description=definition.description,
            roles=tuple(CustomRoleView(role=node.role, node_id=node.id, revisions=node.limits.revisions,
                founder_assignable=rules[node.role].reason is None,
                founder_assignment_reason=rules[node.role].reason,
                founder_incompatible_with=rules[node.role].neighbors,
                title=json.loads(node.responsibilities[1])['name'], requirement=requirements[node.role],
                responsibilities=node.responsibilities) for node in definition.nodes),
            required_inputs=definition.required_inputs, definition_limits=definition.limits, registered=True,
            settings=StartSettingsViewV2(id=setting['id'], generation=setting['generation'],
                snapshot_digest=setting['snapshot_digest']), admission=snapshot.admission, limits=snapshot.limits,
            unavailable_cause='sequential_settings_disabled' if snapshot.admission == 'Disabled' else None)


def context_bytes(value: StartContextV2 | SelectorIndex) -> bytes:
    raw = _bytes(value.model_dump(mode='json'))
    if len(raw) > 262144:
        raise ProjectionRefusal('sequential_context_too_large')
    return raw


async def read_start_context_v2(org: Any, *, task_id: str, principal: str, session_id: str,
                                selector: str | None, revalidate: Callable[[], None],
                                selections: tuple[str, ...] = (), after: str | None = None) -> StartContextV2 | SelectorIndex:
    """One finite ledger, SELECT-only snapshots; selection I/O outside leases."""
    from runtime.workflows import sequential_release as release

    budget = _ReadBudget()
    revalidate()
    with org.db.coherent_read_view() as conn, _sql_budget(conn, budget):
        read_start_source_v2(conn, org, task_id=task_id, principal=principal,
                             session_id=session_id, budget=budget)
    authority = org.workflow_authority
    capture = authority.capture_admission()
    budget.check()
    if not 0 < len(release.GENERIC_CATALOG) <= 16:
        raise ProjectionRefusal('sequential_definition_unavailable')
    for entry in release.GENERIC_CATALOG.values():
        budget.reserve(96 * entry.size + 4096)
    selectors = (selector,) if selector is not None else selections
    if after:
        packages = ()
    elif selectors:
        packages = tuple(item for key in selectors if not key.startswith('org/')
                         for item in release.generic_start_catalog(key))
    else:
        packages = release.generic_start_catalog()
    with org.db.coherent_read_view() as conn, _sql_budget(conn, budget):
        initial = _selection(conn, org, packages, budget, selectors, after)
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
                    source = read_start_source_v2(conn, org, task_id=task_id, principal=principal,
                                                 session_id=session_id, budget=budget)
                    _current_authority(conn, authority, capture, budget)
                    snapshot = _decode(capture.ready.snapshot_bytes, budget)
                    if not any(a['name'] == principal and a['role'] == 'manager' and a['status'] == 'active'
                            and a['executor'] and a['team'] == source['team'] for a in snapshot['agents']):
                        raise ProjectionRefusal('sequential_authority_denied', 403)
                    selection = _selection(conn, org, packages, budget, selectors, after)
                    if selection != initial:
                        raise ProjectionRefusal('sequential_settings_conflict')
                    checked = []
                    entries = []
                    for compiled, value in _definitions(conn, org, budget, selection):
                        if after is not None:
                            name = value.description if isinstance(value, CustomDefinitionView) else _pinned_labels(compiled)[0]
                            entries.append(SelectorEntry(selector=value.selector, name=name, pin=value.pin))
                            continue
                        budget.reserve(48 * len(capture.ready.snapshot_bytes) + 512)
                        candidates = eligible_role_agents(compiled, capture=capture, org_slug=org.slug,
                                                          team=source['team'], budget=budget)
                        roles = tuple(role.model_copy(update={'eligible_agent_ids': candidates[role.role]}) for role in value.roles)
                        # Shallow role copies share the verified responsibilities. Charge
                        # the new candidate lists here and the full serialized context below.
                        budget.reserve(96 * len(_bytes(candidates)) + 4096 * len(roles))
                        value = value.model_copy(update={'roles': roles})
                        if value.unavailable_cause is None and any(not ids for ids in candidates.values()):
                            value = value.model_copy(update={'unavailable_cause': 'sequential_assignments_unavailable'})
                        checked.append(value)
                    delivered = ()
                    if selected_owner(conn, task_id, org.slug)[0] == 'seq_source_wait_set':
                        from runtime.workflows.sequential_initiator import _audience, _page
                        _audience(conn, task_id, principal, session_id, budget, current=True)
                        page = _page(conn, task_id, session_id, budget)
                        delivered = tuple(item['notification_id'] for item in page['notifications'])
                    if after is not None:
                        value = SelectorIndex(entries=tuple(entries), next_after=selection.cursor)
                    else:
                        value = StartContextV2(definitions=tuple(checked), delivered_notifications=delivered)
                    budget.reserve(96 * len(context_bytes(value)) + 4096)
                    _current_authority(conn, authority, capture, budget)
                    revalidate()
                    return value
            finally:
                conn.rollback()
