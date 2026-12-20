"""Read-only plural GenericStartCommand composition for native callback admission."""
from __future__ import annotations

import json
from typing import Annotated, Literal

import httpx
from pydantic import Field, field_serializer, model_validator

from runtime.workflows.sequential_assignments import (
    FounderRule, founder_conflict, parse_assignment_start, require_explicit_roles,
)
from runtime.workflows.sequential_contracts import (
    AgentOverride, Closed, GenericLimits, GenericStepOverride, InputValue, RoleOverride, SettingsPin, Text, Token,
)
from runtime.workflows.sequential_definition import generic_limits, validate_generic_start
from runtime.workflows.sequential_engine import SequentialRefusal
from runtime.workflows.sequential_history import _ReadBudget, _bytes, _generic_limits_value
from runtime.workflows.sequential_release import generic_start_catalog
from runtime.workflows.sequential_start import _batch_decision
from runtime.workflows.sequential_start_discovery import CustomDefinitionView, StartContextV2


class ComposeMemberV2(Closed):
    definition: Annotated[str, Field(min_length=1, max_length=160)]
    settings: SettingsPin
    operation_key: Token
    request: Text
    inputs: Annotated[list[InputValue], Field(max_length=32)]
    role_overrides: Annotated[list[RoleOverride], Field(max_length=16)]
    step_overrides: Annotated[list[GenericStepOverride], Field(max_length=32)]
    lower_limits: GenericLimits

    @field_serializer('lower_limits')
    def limits_value(self, value: GenericLimits) -> dict:
        return _generic_limits_value(value)


class ComposeInputV2(Closed):
    format: Literal['workflow-sequential-start-compose@2']
    workflows: Annotated[list[ComposeMemberV2], Field(min_length=1, max_length=8)]
    consume_notifications: Annotated[list[Token], Field(max_length=32)] = Field(default_factory=list)

    @model_validator(mode='after')
    def distinct_keys(self) -> ComposeInputV2:
        if (len({item.operation_key for item in self.workflows}) != len(self.workflows)
                or len(set(self.consume_notifications)) != len(self.consume_notifications)):
            raise ValueError('duplicate batch key')
        return self


def compose_v2(client: httpx.Client, org: str, sid: str, command: ComposeInputV2) -> bytes:
    from runtime.workflows.sequential_authoring import _owner
    selectors = tuple(dict.fromkeys(member.definition for member in command.workflows))
    with client.stream('GET', f'/api/v1/orgs/{org}/workflows/sequential/start-context/v2',
            params=[('session_id', sid), *(('definitions', key) for key in selectors)]) as response:
        raw = bytearray()
        for chunk in response.iter_bytes():
            if len(raw) + len(chunk) > 262144:
                raise ValueError('sequential_start_context_too_large')
            raw.extend(chunk)
        if response.status_code != 200:
            try:
                code = json.loads(raw)['detail']['code']
            except (ValueError, KeyError, TypeError):
                code = 'unavailable'
            if type(code) is not str or len(code) > 128 or not code.replace('_', '').isascii() or not code.replace('_', '').isalpha():
                code = 'unavailable'
            raise ValueError(f'sequential_start_context_refused:{response.status_code}:{code}')
        context = StartContextV2.model_validate_json(bytes(raw), strict=True)
    selected = {item.selector: item for item in context.definitions}
    if len(selected) != len(context.definitions) or set(selected) != set(selectors):
        raise ValueError('sequential_definition_conflict')
    if not set(command.consume_notifications) <= set(context.delivered_notifications):
        raise ValueError('sequential_notification_not_delivered')
    workflows = []
    for member in command.workflows:
        value = selected.get(member.definition)
        if value is None:
            raise ValueError('sequential_definition_unavailable')
        if value.settings is None or (value.settings.generation, value.settings.snapshot_digest) != (
                member.settings.generation, member.settings.snapshot_digest):
            raise ValueError('sequential_settings_conflict:409')
        if value.unavailable_cause is not None or value.admission != 'Allowed' or value.limits is None:
            raise ValueError(value.unavailable_cause or 'sequential_start_unavailable')
        if member.definition != f'{value.pin.identity}@{value.pin.version}':
            raise ValueError('sequential_definition_conflict')
        # Preserve omission/value/null for target executor options, including
        # within each step. Never materialize omitted options as explicit null.
        start = parse_assignment_start(_bytes(dict(format=context.start_format,
            **member.model_dump(mode='json', exclude={'definition'}, exclude_unset=True),
            definition=value.pin.model_dump(mode='json'))))
        claimed = {item.role for item in start.role_overrides}
        principals = {item.role: item.principal for item in start.role_overrides if isinstance(item, AgentOverride)}
        if isinstance(value, CustomDefinitionView):
            if (not _owner(org, value.pin.identity) or not value.registered or start.inputs
                    or [item.model_dump() for item in value.required_inputs] != [
                        dict(name='request', contract='bounded-text@1', required=True)]):
                raise ValueError('sequential_definition_conflict')
            requirements = tuple((item.role, item.requirement) for item in value.roles)
            ceilings = {item.node_id: item.revisions for item in value.roles}
            if (not 1 <= len(ceilings) == len(value.roles) <= 16
                    or any(item.node_id != 'n_' + item.role[2:] or not item.role.startswith('r_')
                           or not set(item.requirement.independent_of) <= claimed for item in value.roles)
                    or claimed != {item.role for item in value.roles}
                    or any(step.node not in ceilings for step in start.step_overrides)):
                raise ValueError('sequential_assignment_role_required')
            rules = {item.role: FounderRule(item.node_id, item.founder_assignment_reason,
                                           item.founder_incompatible_with) for item in value.roles}
            conflict = founder_conflict(start, rules)
            if conflict:
                raise ValueError(conflict)
            requested = dict(start.lower_limits.node_revisions)
            if not requested.keys() <= ceilings.keys():
                raise ValueError('sequential_lower_limits_exceed_settings')
            # Omission inherits the definition ceiling, never a lower Setup cap.
            for bound in (value.definition_limits, value.limits):
                revisions = dict(bound.node_revisions)
                if any(getattr(start.lower_limits, key) > getattr(bound, key)
                       for key in ('max_visits', 'max_events', 'max_recoveries')):
                    raise ValueError('sequential_lower_limits_exceed_settings')
                if any(requested.get(node, ceiling) > min(ceiling, revisions.get(node, ceiling))
                       for node, ceiling in ceilings.items()):
                    if claimed != principals.keys():
                        raise ValueError('founder_assignment_not_ready')
                    raise ValueError('sequential_lower_limits_exceed_settings')
        else:
            compiled, = generic_start_catalog(member.definition)
            if compiled.pin != value.pin:
                raise ValueError('sequential_definition_conflict')
            requirements = compiled.definition.roles
            try:
                require_explicit_roles(compiled, start)
            except SequentialRefusal as exc:
                raise ValueError(exc.code) from None
            validate_generic_start(start, compiled, original_limits=value.limits)
            if (any(getattr(start.lower_limits, key) > getattr(value.limits, key) for key in ('max_visits', 'max_events', 'max_recoveries'))
                    or generic_limits(compiled, start.lower_limits) != generic_limits(compiled, value.limits, start.lower_limits)):
                raise ValueError('sequential_lower_limits_exceed_settings')
        candidates = {item.role: item.eligible_agent_ids for item in value.roles}
        for role, principal in principals.items():
            if principal not in candidates[role]:
                raise ValueError('sequential_assignment_role_ineligible:' + role)
        if any(principals[role] == principals.get(other)
               for role, requirement in requirements if role in principals
               for other in requirement.independent_of):
            raise ValueError('sequential_assignment_independence')
        workflows.append(dict(start.model_dump(mode='json', exclude_unset=True),
                              lower_limits=_generic_limits_value(start.lower_limits)))
    decision = dict(action='workflow_start', workflows=workflows)
    if 'consume_notifications' in command.model_fields_set:
        decision['consume_notifications'] = command.consume_notifications
    raw = _bytes(decision)
    _batch_decision(raw, _ReadBudget())
    return raw
