"""Inert Start@2 assignments. Launch recheck is deliberately unmounted (S4b)."""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from typing import Any, NamedTuple

from runtime.orchestrator.agent_def import AgentDef
from runtime.orchestrator.executor_registry import get_registry
from runtime.orchestrator.task_selection import (
    TaskSelectionError, resolve_handoff_selection, resolve_task_selection,
)
from runtime.workflows.authority import AuthorityAdmissionCapture, generic_assignment_authority
from runtime.workflows.sequential_contracts import BindingClaim, FounderOverride, GenericStartCommand, GenericStepOverride
from runtime.workflows.sequential_definition import GenericCompiledDefinition


@dataclass(frozen=True)
class AssignmentCapture:
    """@2 discovery, including adapter option reads, before admission leases."""

    authority: AuthorityAdmissionCapture
    start_bytes: bytes
    snapshot_bytes: bytes


class AssignmentRefusal(ValueError):
    """Finite cause with the offending definition key, never a fallback."""

    def __init__(self, cause: str, *, role: str | None = None, node: str | None = None,
                 detail: dict | None = None) -> None:
        self.cause, self.role, self.node, self.detail = cause, role, node, detail
        super().__init__('sequential_assignment_' + cause + ':' + (node or role or 'run'))


def assignment_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
                      allow_nan=False).encode('utf8')


def assignment_digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def selection_agent(value: dict) -> AgentDef:
    """Project an authenticated authority principal into the existing selector."""
    return AgentDef(name=value['name'], team=value['team'], role=value['role'], executor=value['executor'],
        model_provider=value.get('model_provider'), model=value['model'], reasoning_effort=value.get('reasoning_effort'), allow_rules=(), repos={},
        enrolled_by=None, enrolled_at_task=None, enrolled_at=None, system_prompt='')


def _executor(agent: AgentDef) -> dict:
    profile = get_registry().get_profile(agent.executor)
    if profile is None:
        raise AssignmentRefusal('executor_unavailable')
    return dict(name=profile.name, kind=profile.kind, workspace_adapter_id=profile.workspace_adapter_id,
                command_adapter_id=profile.command_adapter_id)


# Release boundary. No request, settings or environment override.
FOUNDER_ASSIGNMENT_READY = False


class FounderRule(NamedTuple):
    node: str
    reason: str | None
    neighbors: tuple[str, ...]


def founder_rules(compiled: GenericCompiledDefinition) -> dict[str, FounderRule]:
    """Only authenticated org graphs have one launch role per node."""
    if not compiled.pin.identity.startswith('org/'):
        return {}
    definition = compiled.definition
    roles = {node.id: node.role for node in definition.nodes}
    adjacent = {role: set() for role in roles.values()}
    returns = set()
    for node in definition.nodes:
        for _, edge in node.outcomes:
            if edge.action == 'next':
                target = roles[edge.node]
                adjacent[node.role].add(target)
                adjacent[target].add(node.role)
                if edge.consume_counter == 'node_revisions':
                    returns.add(edge.node)
    return {role: FounderRule(key,
            'founder_assignment_entry_node' if key == definition.entry_node else
            'founder_assignment_return_into' if key in returns else None,
            tuple(sorted(adjacent[role]))) for key, role in roles.items()}


def founder_conflict(command: GenericStartCommand, rules: dict[str, FounderRule]) -> str | None:
    """Same precedence for compiled pins and read-only discovery projections."""
    founders = {item.role for item in command.role_overrides if isinstance(item, FounderOverride)}
    if not founders:
        return None
    if not founders <= rules.keys():
        return 'founder_assignment_unsupported_definition'
    if any(rules[role].reason == 'founder_assignment_entry_node' for role in founders):
        return 'founder_assignment_entry_node'
    if any(founders.intersection(rules[role].neighbors) for role in founders):
        return 'founder_assignment_adjacent'
    if any(rules[role].reason for role in founders):
        return 'founder_assignment_return_into'
    founder_nodes = {rules[role].node for role in founders}
    if any(edit.node in founder_nodes for edit in command.step_overrides):
        return 'founder_assignment_step_override'
    return None


def require_explicit_roles(compiled: GenericCompiledDefinition, command: GenericStartCommand) -> None:
    """Fresh-only semantic check; historical syntax may contain empty arrays."""
    validate_assignment_keys(compiled, command)
    supplied = {item.role for item in command.role_overrides}
    for role, _ in compiled.definition.roles:
        if role not in supplied:
            raise AssignmentRefusal('role_required', role=role)
    # Both fresh selection and the preselected batch writer call this after
    # replay. Refuse before projecting agent fields or applying agent ceilings.
    if any(isinstance(item, FounderOverride) for item in command.role_overrides):
        from runtime.workflows.sequential_engine import SequentialRefusal
        conflict = founder_conflict(command, founder_rules(compiled))
        if conflict:
            raise SequentialRefusal(conflict)
        if not FOUNDER_ASSIGNMENT_READY:
            raise SequentialRefusal('founder_assignment_not_ready')


def _eligible(requirement: Any, principal: str, agents: dict, teams: dict, team: str) -> str | None:
    agent = agents.get(principal)
    if principal == 'founder' or agent is None or agent['status'] != 'active' or not agent['executor']:
        return 'principal_unavailable'
    member = teams.get(agent['team'])
    if agent['team'] != team or member is None:
        return 'team_scope'
    valid = (agent['role'] == 'manager' and member['manager'] == dict(kind='agent', principal=principal)
        if requirement.eligibility == 'registered-team-manager' else
        agent['role'] == 'worker' and principal in member['workers'])
    return None if valid else 'role_ineligible'


def eligible_role_agents(compiled: GenericCompiledDefinition, *, capture: AuthorityAdmissionCapture,
                         org_slug: str, team: str, budget: Any) -> dict[str, tuple[str, ...]]:
    """Enumerate candidates with the same predicates as fresh/pinned roles."""
    authority = generic_assignment_authority(capture, org_slug=org_slug)
    agents = {agent['name']: agent for agent in authority['agents']}
    budget.work(sum(1 + len(item['workers']) for item in authority['teams'])
                + len(compiled.definition.roles) * len(agents) * max(1, len(agents).bit_length()))
    teams = {item['name']: dict(item, workers=frozenset(item['workers'])) for item in authority['teams']}
    return {role: tuple(sorted(principal for principal in agents
                if _eligible(requirement, principal, agents, teams, team) is None))
            for role, requirement in compiled.definition.roles}


def _check_role_principals(compiled: GenericCompiledDefinition, roles: list[dict],
                           authority: dict, team: str) -> None:
    agents = {agent['name']: agent for agent in authority['agents']}
    teams = {item['name']: item for item in authority['teams']}
    selected = {item['role']: item['principal'] for item in roles}
    for role, requirement in compiled.definition.roles:
        cause = _eligible(requirement, selected[role], agents, teams, team)
        if cause is not None:
            raise AssignmentRefusal(cause, role=role)
    for role, requirement in compiled.definition.roles:
        if any(selected[role] == selected[other] for other in requirement.independent_of):
            raise AssignmentRefusal('independence', role=role)


def captured_entry_principal(resolved: dict, compiled: GenericCompiledDefinition) -> str:
    """Preflight and batch projection precede full snapshot authentication."""
    nodes = resolved.get('nodes') if isinstance(resolved, dict) else None
    if isinstance(nodes, list):
        for item in nodes:
            if isinstance(item, dict) and item.get('node') == compiled.definition.entry_node:
                principal = item.get('principal')
                if isinstance(principal, str) and principal != 'founder' and 'assignee' not in item:
                    return principal
                break
    raise AssignmentRefusal('principal_unavailable')


def stored_agent_roles(start: GenericStartCommand, resolved: dict) -> dict[str, str]:
    """Never replace mixed historical claims with an agent-only reconstruction."""
    from runtime.workflows.sequential_history import _require
    roles = resolved.get('roles') if isinstance(resolved, dict) else None
    _require(all(isinstance(item, BindingClaim) for item in start.role_overrides)
             and isinstance(roles, list) and all(isinstance(item, dict) and 'assignee' not in item
                 and isinstance(item.get('role'), str) and isinstance(item.get('principal'), str)
                 and item['principal'] != 'founder' for item in roles), 'assignment_roles_conflict')
    return {item['role']: item['principal'] for item in roles}


def _roles(compiled: GenericCompiledDefinition, command: GenericStartCommand, defaults: tuple,
           authority: dict, team: str) -> list[dict]:
    # Keep the positional tuple slot used by control/access callers; it conveys
    # no defaults. Only the explicit principal list can select a fresh target.
    require_explicit_roles(compiled, command)
    explicit = {item.role: item.principal for item in command.role_overrides if isinstance(item, BindingClaim)}
    if len(explicit) != len(command.role_overrides):
        raise AssignmentRefusal('role_ineligible')
    roles = [dict(role=role, principal=explicit[role], origin='run') for role, _ in compiled.definition.roles]
    _check_role_principals(compiled, roles, authority, team)
    return roles


def resolve_node_assignment(agent: AgentDef, *, node: str, role: str,
                            edit: GenericStepOverride | None = None,
                            previous: dict | None = None) -> dict:
    """THR-356 field presence, including retry carry and explicit null clears."""
    changes = {} if edit is None else edit.model_dump(include={'model', 'reasoning_effort'}, exclude_unset=True)
    predecessor = None
    if previous is not None:
        if (previous['node'], previous['role'], previous['principal']) != (node, role, agent.name):
            raise AssignmentRefusal('retry_target', role=role, node=node)
        # The shared handoff owner reads only this native tuple/provenance.
        from runtime.models import TaskRecord
        predecessor = TaskRecord(id='assignment-predecessor', brief='', **previous['selection'])
    try:
        selection = resolve_handoff_selection(agent, changes, predecessor)
        effective = resolve_task_selection(agent, selection['model_override'], selection['reasoning_effort_override'])
        executor = _executor(agent)
    except TaskSelectionError as exc:
        raise AssignmentRefusal('invalid_selection', role=role, node=node, detail=exc.detail) from None
    except AssignmentRefusal as exc:
        raise AssignmentRefusal(exc.cause, role=role, node=node) from None
    requested = dict(previous['requested']) if previous is not None else {}
    requested.update(changes)
    origins = dict(previous['origins']) if previous is not None else dict(model='agent_default', reasoning_effort='agent_default')
    origins.update({key: 'clear' if value is None else 'run' for key, value in changes.items()})
    return dict(node=node, role=role, principal=agent.name, executor=executor, requested=requested,
                origins=origins, selection=selection, effective=dict(model=effective[0], reasoning_effort=effective[1]))


def parse_assignment_start(raw: bytes) -> GenericStartCommand:
    """Keep the @2 ABI parser, adding offending-key diagnostics for duplicates."""
    from runtime.workflows.sequential_contracts import DEFINITION_LIMIT
    from runtime.workflows.sequential_definition import _json, parse_generic_start
    value = _json(raw, DEFINITION_LIMIT)
    for field, key, cause in (('role_overrides', 'role', 'role_key'), ('step_overrides', 'node', 'node_key')):
        seen = set()
        for item in value.get(field, []) if type(value.get(field)) is list else []:
            if type(item) is dict and type(item.get(key)) is str:
                if item[key] in seen:
                    raise AssignmentRefusal(cause, **{key: item[key]})
                seen.add(item[key])
    return parse_generic_start(raw)


def validate_assignment_keys(compiled: GenericCompiledDefinition, command: GenericStartCommand) -> None:
    for items, key, known in ((command.role_overrides, 'role', dict(compiled.definition.roles)),
                               (command.step_overrides, 'node', {node.id for node in compiled.definition.nodes})):
        seen = set()
        for item in items:
            value = getattr(item, key)
            if value not in known or value in seen:
                raise AssignmentRefusal(key + '_key', **{key: value})
            seen.add(value)


def resolve_assignments(compiled: GenericCompiledDefinition, command: GenericStartCommand, *,
                        capture: AuthorityAdmissionCapture, org_slug: str,
                        team: str) -> dict:
    """Resolve all nodes before allocation, using permanent IDs from authority."""
    validate_assignment_keys(compiled, command)
    authority = generic_assignment_authority(capture, org_slug=org_slug)
    roles = _roles(compiled, command, (), authority, team)
    targets = {item['role']: item['principal'] for item in roles}
    agents = {item['name']: item for item in authority['agents']}
    nodes = {node.id: node for node in compiled.definition.nodes}
    edits = {}
    for edit in command.step_overrides:
        if edit.node not in nodes or edit.node in edits:
            raise AssignmentRefusal('node_key', node=edit.node)
        edits[edit.node] = edit
    assignments = [resolve_node_assignment(selection_agent(agents[targets[node.role]]), node=node.id,
        role=node.role, edit=edits.get(node.id)) for node in compiled.definition.nodes]
    return dict(format='workflow-sequential-resolved-assignments@2', org_slug=org_slug, team=team,
                authority=authority, roles=roles, nodes=assignments)


def recheck_launch_assignment(assignment: dict, target: AgentDef) -> AssignmentRefusal | None:
    """Pure current-executor/options refusal; S4b mounts this, S4a owns Held.

    This function never writes a task/row, launches, holds or substitutes a pair.
    A success is selection syntax only, never provider availability or authority.
    """
    role, node = assignment['role'], assignment['node']
    if ('assignee' in assignment or target.name == 'founder' or target.name != assignment.get('principal')
            or not isinstance(assignment.get('executor'), dict) or not isinstance(assignment.get('selection'), dict)):
        return AssignmentRefusal('principal_changed', role=role, node=node)
    try:
        resolve_task_selection(target, assignment['selection']['model_override'],
                               assignment['selection']['reasoning_effort_override'])
        if _executor(target) != assignment['executor']:
            return AssignmentRefusal('executor_drift', role=role, node=node)
    except TaskSelectionError as exc:
        return AssignmentRefusal('invalid_selection', role=role, node=node, detail=exc.detail)
    except AssignmentRefusal as exc:
        return AssignmentRefusal(exc.cause, role=role, node=node)
    return None


def validate_assignment_snapshot(value: dict, compiled: GenericCompiledDefinition,
                                 command: GenericStartCommand, *, org_slug: str) -> None:
    """Authenticate admitted assignments from pinned authority, never role defaults."""
    from runtime.workflows.sequential_history import _require
    _require(value.keys() == {'format', 'org_slug', 'team', 'authority', 'roles', 'nodes'}
             and value['format'] == 'workflow-sequential-resolved-assignments@2'
             and value['org_slug'] == org_slug and value['authority']['org_slug'] == org_slug,
             'assignment_snapshot_invalid')
    from runtime.workflows.authority import validate_generic_assignment_authority
    validate_generic_assignment_authority(value['authority'], org_slug=org_slug)
    validate_assignment_keys(compiled, command)
    roles = value['roles']
    # This storage revision authenticates agent-only histories. A mixed
    # command cannot borrow an ordinary assignment, even with fresh digests.
    explicit = {item.role: item.principal for item in command.role_overrides if isinstance(item, BindingClaim)}
    _require(len(explicit) == len(command.role_overrides), 'assignment_roles_conflict')
    _require(type(roles) is list and len(roles) == len(compiled.definition.roles)
        and all(type(item) is dict and item.keys() == {'role', 'principal', 'origin'}
            and item['role'] == role and type(item['principal']) is str
            and item['origin'] in ('org', 'bundled', 'run')
            and (item['origin'] == 'run' and item['principal'] == explicit[role]
                 if role in explicit else item['origin'] in ('org', 'bundled'))
            for (role, _), item in zip(compiled.definition.roles, roles, strict=True)), 'assignment_roles_conflict')
    _check_role_principals(compiled, roles, value['authority'], value['team'])
    agents = {item['name']: item for item in value['authority']['agents']}
    targets = {item['role']: item['principal'] for item in roles}
    edits = {item.node: item.model_dump(include={'model', 'reasoning_effort'}, exclude_unset=True)
             for item in command.step_overrides}
    _require(type(value['nodes']) is list and len(value['nodes']) == len(compiled.definition.nodes), 'assignment_nodes_conflict')
    for node, stored in zip(compiled.definition.nodes, value['nodes'], strict=True):
        requested = edits.get(node.id, {})
        principal = targets[node.role]
        agent = agents[principal]
        selection = dict(model_override=requested.get('model'), reasoning_effort_override=requested.get('reasoning_effort'),
                         override_source='manager' if any(v is not None for v in requested.values()) else None)
        _require(type(stored) is dict and stored.keys() == {'node', 'role', 'principal', 'executor', 'requested', 'origins', 'selection', 'effective'}
                 and (stored['node'], stored['role'], stored['principal']) == (node.id, node.role, principal)
                 and stored['requested'] == requested and stored['selection'] == selection
                 and stored['origins'] == {key: ('clear' if requested[key] is None else 'run')
                     if key in requested else 'agent_default' for key in ('model', 'reasoning_effort')}
                 and stored['effective'] == {key: requested.get(key) if requested.get(key) is not None
                     else agent.get(key) for key in ('model', 'reasoning_effort')}
                 and type(stored['executor']) is dict and stored['executor'].keys() == {'name', 'kind', 'workspace_adapter_id', 'command_adapter_id'}
                 and stored['executor']['name'] == agent['executor'], 'assignment_node_conflict')
