"""Saved coding grammars, consumed by K2b setup; never current authorization.

These readers do no store, roster, object, provider or network I/O. A parsed
record is no authentic issuer, active grant, admission or valid native/J graph.
Captures reconstruct historical native snapshots and profiles; selected grant
preimages terminate in the original Founder command. Contained equalities are
checked here, while native row authenticity and current eligibility require
separate relational consumers. There is no resolver or trusted flag.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from pydantic import Field, TypeAdapter, model_validator

from runtime.models import AuthorityPolicySelector
from runtime.workflows.artifacts import Token
from runtime.workflows.authority import WorkflowAuthorityError, validate_authority_snapshot
from runtime.workflows.repository_artifacts import (
    Component, RepositoryAdoption, RepositoryAdoptionProof, RepositoryAuthority,
    RepositoryBinding, RepositoryId, RepositoryIssuer, RepositoryRecipient,
)

COMMAND_LIMIT = 2 * 1048576
VALUE_LIMIT = 1048576
INTEGER_MAX = 9223372036854775807
ROLES = ('implementer', 'code_reviewer', 'qa_engineer', 'agent_manager')
_TOKEN = TypeAdapter(Token)
_COMPONENT = TypeAdapter(Component)
_REPOSITORY = TypeAdapter(RepositoryId)


class CodingSavedRecordError(ValueError):
    """Categorical saved-data refusal, with no raw private input in the error."""


@dataclass(frozen=True)
class SavedCodingRecord:
    """Exact checked preimage; no serialization, current-use or authority API."""

    raw: bytes
    command_bytes: bytes | None = None


def _check(condition: bool) -> None:
    if not condition:
        raise CodingSavedRecordError('coding_saved_record_invalid')


def _pairs(pairs: list[tuple[str, object]]) -> dict:
    value = {}
    for key, item in pairs:
        _check(key not in value)
        value[key] = item
    return value


def _constant(_: str) -> object:
    raise CodingSavedRecordError('coding_saved_record_invalid')


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(',', ':'),
                      ensure_ascii=False, allow_nan=False).encode('utf8')


def _json(raw: bytes, limit: int) -> dict:
    try:
        _check(type(raw) is bytes and 0 < len(raw) <= limit)
        value = json.loads(raw.decode('utf8'), object_pairs_hook=_pairs,
                           parse_constant=_constant)
        _check(type(value) is dict and _canonical(value) == raw)
        return value
    except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
        raise CodingSavedRecordError('coding_saved_record_invalid') from exc


def _closed(value: object, keys: str) -> dict:
    _check(type(value) is dict and set(value) == set(keys.split()))
    return value


def _model(model: type, value: object):
    try:
        record = model.model_validate(value, strict=True)
        _check(_canonical(record.model_dump()) == _canonical(value))
        return record
    except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
        raise CodingSavedRecordError('coding_saved_record_invalid') from exc


def _token(value: object, *, nullable: bool = False) -> None:
    if value is None and nullable:
        return
    try:
        _TOKEN.validate_python(value, strict=True)
        _check(re.fullmatch(r'[A-Za-z0-9._:-]{1,128}', value) is not None)
    except ValueError as exc:
        raise CodingSavedRecordError('coding_saved_record_invalid') from exc


def _component(value: object) -> None:
    try:
        _COMPONENT.validate_python(value, strict=True)
    except ValueError as exc:
        raise CodingSavedRecordError('coding_saved_record_invalid') from exc


def _repository(value: object) -> None:
    try:
        _REPOSITORY.validate_python(value, strict=True)
    except ValueError as exc:
        raise CodingSavedRecordError('coding_saved_record_invalid') from exc


def _org(value: object) -> None:
    _check(type(value) is str and re.fullmatch(r'[a-z][a-z0-9-]{0,62}', value) is not None)


def _integer(value: object, minimum: int = 0, *, nullable: bool = False) -> None:
    if value is None and nullable:
        return
    _check(type(value) is int and minimum <= value <= INTEGER_MAX)


def _digest(value: object) -> None:
    _check(type(value) is str and re.fullmatch(r'[0-9a-f]{64}', value) is not None)


def _hash(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _b64(value: object, limit: int) -> bytes:
    _check(type(value) is str and 0 < len(value) <= 4 * ((limit + 2) // 3))
    try:
        raw = base64.b64decode(value, validate=True)
        _check(0 < len(raw) <= limit and base64.b64encode(raw).decode('ascii') == value)
        return raw
    except (ValueError, binascii.Error) as exc:
        raise CodingSavedRecordError('coding_saved_record_invalid') from exc


def _array(value: object, maximum: int, *, minimum: int = 0) -> list:
    _check(type(value) is list and minimum <= len(value) <= maximum)
    return value


def _distinct(values: list) -> None:
    preimages = [_canonical(value) for value in values]
    _check(len(set(preimages)) == len(preimages))


def _operation(value: object) -> None:
    _token(value)
    _check(not value.startswith('coding-internal:'))


def _agent(value: object) -> dict:
    record = _closed(value, 'principal team')
    _token(record['principal'])
    _component(record['team'])
    _check(record['principal'] != 'founder')
    return record


def _roles(value: object, eligible: object) -> None:
    roles = _closed(value, ' '.join(ROLES))
    candidates = _closed(eligible, ' '.join(ROLES))
    for role in ROLES:
        _agent(roles[role])
        items = _array(candidates[role], 16)
        for item in items:
            _agent(item)
        _check(len({item['principal'] for item in items}) == len(items))
    _check(len({roles[role]['principal'] for role in ROLES}) == 4)


def _path(value: object) -> None:
    _check(type(value) is str)
    if value == '.':
        return
    try:
        raw = value.encode('utf8')
        parts = value.split('/')
        _check(0 < len(raw) <= 4096 and len(parts) <= 64
               and all(part not in ('', '.', '..') and part.casefold() != '.git' for part in parts)
               and not any(ord(c) < 32 or ord(c) == 127 for c in value) and '\\' not in value)
    except UnicodeError as exc:
        raise CodingSavedRecordError('coding_saved_record_invalid') from exc


def _paths(value: object) -> None:
    items = _array(value, 64)
    for item in items:
        _path(item)
    _distinct(items)


def _commands(value: object) -> None:
    # An argv is data, never a shell command or an execution permission. The
    # enclosing canonical 1MiB value also bounds all argument bytes/depth.
    items = _array(value, 16)
    for argv in items:
        _check(type(argv) is list and bool(argv))
        for argument in argv:
            _check(type(argument) is str and '\x00' not in argument)
            try:
                _check(len(argument.encode('utf8')) <= VALUE_LIMIT)
            except UnicodeError as exc:
                raise CodingSavedRecordError('coding_saved_record_invalid') from exc
        _check(bool(argv[0]))
    _distinct(items)


def _oid(value: object, object_format: str, *, nullable: bool = False) -> None:
    if value is None and nullable:
        return
    _check(type(value) is str and re.fullmatch(
        r'[0-9a-f]{' + ('40' if object_format == 'sha1' else '64') + '}', value) is not None)


def _source_text(value: object, *, namespace: bool = False) -> None:
    # Historical source names are verbatim UTF8, not Role/Token aliases.
    _check(type(value) is str and bool(value))
    try:
        _check(len(value.encode('utf8')) <= (256 if namespace else VALUE_LIMIT))
        if namespace:
            _check(bool(value.strip()) and '\x00' not in value)
    except UnicodeError as exc:
        raise CodingSavedRecordError('coding_saved_record_invalid') from exc


def _ordered(values: list) -> None:
    _check(values == sorted(set(values)))


def _snapshot(snapshot: dict, expected_org_slug: str) -> None:
    """Retain the whole native v1/v2 projection, including policy/agent data."""
    version = snapshot.get('schema_version')
    _integer(version, 1)
    _check(version in (1, 2))
    keys = 'active_policy_selectors agents machine_global_profiles org_slug reviewer_agents schema_version teams'
    _closed(snapshot, keys + (' default_team task_default_team' if version == 2 else ''))
    _check(snapshot['org_slug'] == expected_org_slug)
    try:
        validate_authority_snapshot(snapshot)  # pure version-aware native rule
    except WorkflowAuthorityError as exc:
        raise CodingSavedRecordError('coding_saved_record_invalid') from exc
    agents = {}
    agent_names = []
    for item in _array(snapshot['agents'], VALUE_LIMIT):
        _check(type(item) is dict)
        keys = 'allow_rules description_digest executor model name repos role status system_prompt_digest team'
        _closed(item, keys + (' reasoning_effort' if 'reasoning_effort' in item else ''))
        for key in ('executor', 'name', 'role', 'team'):
            _source_text(item[key])
        if item['model'] is not None:
            _source_text(item['model'])
            _check(bool(item['model'].strip()))
        _check(item['role'] in ('worker', 'manager'))
        _check(re.fullmatch(r'[a-z0-9_]{1,64}', item['name']) is not None)
        _check(item['status'] in ('active', 'pending'))
        if 'reasoning_effort' in item:
            _source_text(item['reasoning_effort'])
            _check(bool(item['reasoning_effort'].strip()))
        for key in ('description_digest', 'system_prompt_digest'):
            _digest(item[key])
        for rule in _array(item['allow_rules'], VALUE_LIMIT):
            _source_text(rule)
        _check(type(item['repos']) is dict)
        for name, repository in item['repos'].items():
            _source_text(name)
            _check(re.fullmatch(r'[a-z0-9-]{1,32}', name) is not None)
            _source_text(repository)
        agent_names.append(item['name'])
        agents[item['name']] = item
    _ordered(agent_names)
    team_names = []
    workers_by_team = {}
    for team in _array(snapshot['teams'], VALUE_LIMIT):
        _closed(team, 'manager name workers')
        _source_text(team['name'])
        team_names.append(team['name'])
        workers = _array(team['workers'], VALUE_LIMIT)
        for worker in workers:
            _source_text(worker)
            _check(worker in agents and agents[worker]['role'] != 'manager'
                   and agents[worker]['team'] == team['name'])
        # Native v1 permits retained duplicate workers; v2 forbids them.
        # Both producers preserve sorted strings, not caller normalization.
        _check(workers == sorted(workers))
        if version == 2:
            _ordered(workers)
        workers_by_team[team['name']] = workers
        if version == 1:
            manager = team['manager']
            kind = 'agent'
        else:
            manager = team['manager']['principal']
            kind = team['manager']['kind']
        if kind == 'agent':
            _check(manager in agents and agents[manager]['status'] == 'active'
                   and agents[manager]['role'] == 'manager'
                   and agents[manager]['team'] == team['name'])
    _ordered(team_names)
    for agent in agents.values():
        if agent['status'] == 'active' and agent['role'] != 'manager':
            _check(agent['team'] in workers_by_team
                   and agent['name'] in workers_by_team[agent['team']])
    reviewers = _array(snapshot['reviewer_agents'], VALUE_LIMIT)
    for reviewer in reviewers:
        _source_text(reviewer)
        _check(reviewer in agents and agents[reviewer]['status'] == 'active')
    _distinct(reviewers)  # preserve native configured order, not alphabetical
    selector_teams = []
    for item in _array(snapshot['active_policy_selectors'], VALUE_LIMIT):
        _closed(item, 'selector team')
        _source_text(item['team'])
        selector_teams.append(item['team'])
        if item['selector'] is not None:
            selector = _model(AuthorityPolicySelector, item['selector'])
            _check(selector.team == item['team'])
    _check(selector_teams == team_names)


def _profiles(value: object, snapshot: dict, snapshot_raw: bytes,
              pin: RepositoryAuthority) -> None:
    evidence = _closed(value, 'ready pointer profiles mirror')
    ready = _closed(evidence['ready'], 'namespace generation snapshot_bytes_hex snapshot_digest')
    pointer = _closed(evidence['pointer'], 'current_generation journal_id snapshot_digest state profile_fence')
    _source_text(ready['namespace'], namespace=True)
    _integer(ready['generation'], 1)
    _digest(ready['snapshot_digest'])
    encoded = ready['snapshot_bytes_hex']
    _check(type(encoded) is str and 0 < len(encoded) <= 2 * VALUE_LIMIT
           and len(encoded) % 2 == 0 and re.fullmatch(r'[0-9a-f]+', encoded) is not None)
    _check(bytes.fromhex(encoded) == snapshot_raw
           and ready['namespace'] == pin.namespace and ready['generation'] == pin.generation
           and ready['snapshot_digest'] == pin.snapshot_digest)
    _integer(pointer['current_generation'], 1)
    _integer(pointer['profile_fence'])
    _token(pointer['journal_id'])
    _digest(pointer['snapshot_digest'])
    _check(pointer['state'] == 'ready' and pointer['current_generation'] == pin.generation
           and pointer['snapshot_digest'] == pin.snapshot_digest)
    projections = _array(snapshot['machine_global_profiles'], 1024)
    names = []
    for profile in projections:
        _closed(profile, 'consumers generation profile_digest profile_name')
        _source_text(profile['profile_name'])
        _integer(profile['generation'])
        _digest(profile['profile_digest'])
        consumers = _array(profile['consumers'], 16384)
        for consumer in consumers:
            _source_text(consumer, namespace=True)
        _ordered(consumers)
        names.append(profile['profile_name'])
    _ordered(names)
    profiles = _array(evidence['profiles'], 1024)
    for profile in profiles:
        _closed(profile, 'name digest')
        _source_text(profile['name'])
        _digest(profile['digest'])
    _check(profiles == [dict(name=p['profile_name'], digest=p['profile_digest']) for p in projections])
    keys, dependencies, stores, registry = [], [], {}, {}
    for item in _array(evidence['mirror'], 16384):
        _check(type(item) is dict and type(item.get('kind')) is str)
        kind = item['kind']
        _check(kind in ('dependency', 'store', 'registry'))
        fields = {'dependency': 'kind org_namespace profile_name consumer_identity bound_generation state',
                  'store': 'kind profile_name generation profile_digest state',
                  'registry': 'kind profile_name published_generation'}
        _closed(item, fields[kind])
        _source_text(item['profile_name'])
        if kind == 'dependency':
            _source_text(item['org_namespace'], namespace=True)
            _source_text(item['consumer_identity'], namespace=True)
            _integer(item['bound_generation'])
            _check(item['state'] in ('active', 'unbound', 'removed'))
            keys.append((0, item['org_namespace'], item['profile_name'], item['consumer_identity']))
            dependencies.append(item)
        elif kind == 'store':
            _integer(item['generation'])
            _digest(item['profile_digest'])
            _check(item['state'] in ('active', 'removed'))
            keys.append((1, item['profile_name']))
            stores[item['profile_name']] = item
        else:
            _integer(item['published_generation'])
            keys.append((2, item['profile_name']))
            registry[item['profile_name']] = item
    _ordered(keys)
    required = {}
    for dependency in dependencies:
        if dependency['org_namespace'] != pin.namespace or dependency['state'] == 'removed':
            continue
        name = dependency['profile_name']
        store, published = stores.get(name), registry.get(name)
        _check(dependency['state'] == 'active' and store is not None and published is not None)
        generation = dependency['bound_generation']
        _check(store['state'] == 'active' and store['generation'] == generation
               and published['published_generation'] == generation)
        profile = required.setdefault(name, dict(consumers=[], generation=generation,
                                                profile_digest=store['profile_digest'], profile_name=name))
        _check(profile['generation'] == generation and profile['profile_digest'] == store['profile_digest'])
        profile['consumers'].append(dependency['consumer_identity'])
    _check([required[name] for name in sorted(required)] == projections)


@dataclass
class _Ancestry:
    # Shared across M branches; depth/identities are local to each ancestry.
    decoded_bytes: int = 0

    def consume(self, raw: bytes) -> None:
        self.decoded_bytes += len(raw)
        _check(self.decoded_bytes <= 16 * VALUE_LIMIT)


def _before(parent: dict, child: dict) -> None:
    _check(datetime.fromisoformat(parent['created_at'].replace('Z', '+00:00'))
           <= datetime.fromisoformat(child['created_at'].replace('Z', '+00:00')))


def _agent_in_capture(capture: dict, selector: dict, role: str | None = None) -> None:
    # The captured source projection is contained evidence, not today's roster.
    snapshot = _json(_b64(capture['snapshot_bytes_base64'], VALUE_LIMIT), VALUE_LIMIT)
    agents = [agent for agent in snapshot['agents'] if agent['name'] == selector['principal']]
    _check(len(agents) == 1 and agents[0]['status'] == 'active'
           and (role is None or agents[0]['role'] == role) and agents[0]['team'] == selector['team'])


def _manager_in_capture(capture: dict, selector: dict) -> None:
    _agent_in_capture(capture, selector, 'manager')
    snapshot = _json(_b64(capture['snapshot_bytes_base64'], VALUE_LIMIT), VALUE_LIMIT)
    teams = [team for team in snapshot['teams'] if team['name'] == selector['team']]
    _check(len(teams) == 1)
    manager = teams[0]['manager']
    _check(manager == (selector['principal'] if snapshot['schema_version'] == 1
                       else {'kind': 'agent', 'principal': selector['principal']}))


def _path_subset(paths: list[str], maxima: list[str]) -> None:
    _check(all(any(prefix == '.' or path == prefix or path.startswith(prefix + '/')
                   for prefix in maxima) for path in paths))


def _root_radius(record: dict, root: dict) -> None:
    radius, subject, scope = record['radius'], record['subject'], root['scope']
    _check(radius['repository_id'] == root['repository_id']
           and radius['object_format'] in scope['object_formats']
           and record['action'] in root['actions'])
    _path_subset(radius['paths'], scope['path_prefixes'])
    _check(all(command in scope['commands'] for command in radius['commands']))
    if radius['store_owner'] is not None:
        _check(radius['store_owner'] in scope['store_owners'])
    if radius['provider_repository'] is not None:
        _check(scope['provider_rule'] is not None
               and radius['provider_repository'] == scope['provider_rule']['provider_repository'])
    _check(record['issuer']['principal'] == root['manager_selector']['principal'])
    _check(subject['source_task_id'] == record['issuer']['task_id']
           and subject['source_session_id'] == record['issuer']['session_id'])
    if record['level'] == 'source':
        _check({'principal': subject['principal'], 'team': subject['team']} == root['manager_selector'])
    elif record['action'] in ('implement-code-change', 'review-code-change', 'verify-code-change'):
        _check(subject['principal'] != root['manager_selector']['principal'])
    # Role membership of an arbitrary mapped recipient is external unless its
    # mapping is supplied. The contained SOURCE manager identity is decidable;
    # a downstream manager actor retains its own parent-bound task/principal.
    level_actions = {
        'source': ('import-release-coding', 'publish-coding-mapping', 'adopt-local-store',
                   'read-repository-artifact', 'start-coding'),
        'attempt': ('implement-code-change', 'review-code-change', 'verify-code-change',
                    'read-repository-artifact', 'observe-coding-ci', 'merge-coding-approved-head'),
        'control': ('replace-coding-stage',),
        'effect': ('observe-coding-ci', 'merge-coding-approved-head'),
    }
    _check(record['action'] in level_actions[record['level']])
    if record['level'] != 'source':
        _integer(record['issuer']['result_id'], 1)  # genuine allocating source preimage
        _check(subject['task_id'] != subject['source_task_id']
               and (subject['session_id'] is None or subject['session_id'] != subject['source_session_id']))


def _parent_edge(child: dict, parent: dict) -> None:
    _check(child['parent_id'] == parent['id'] and child['id'] != parent['id']
           and child['source_admission_id'] == parent['source_admission_id']
           and child['issuer'] == parent['issuer'])
    _before(parent, child)
    subject, original = child['subject'], parent['subject']
    for key in ('org_slug', 'source_task_id', 'source_session_id'):
        _check(subject[key] == original[key])
    level, upstream = child['level'], parent['level']
    allowed = {'source': ('source',), 'attempt': ('source', 'attempt'),
               'control': ('source', 'control'), 'effect': ('attempt', 'effect')}
    _check(upstream in allowed[level])
    if level == upstream:
        _check(child['action'] == parent['action'])
        for key in subject:
            if key != 'session_id':
                _check(subject[key] == original[key])
        _check(original['session_id'] is None or subject['session_id'] == original['session_id'])
        if original['session_id'] is None and subject['session_id'] is not None:
            _check(level in ('attempt', 'control'))
    elif level == 'effect':
        _check(child['action'] == parent['action'] and subject == original
               and original['session_id'] is not None)
    else:
        # Source->stage/control is source-backed allocation, never an action
        # refinement of a historical attempt. Source owns the start result.
        _check(parent['action'] == 'start-coding' and subject['session_id'] is None)
    radius, maximum = child['radius'], parent['radius']
    for key in ('repository_id', 'object_format', 'base'):
        _check(radius[key] == maximum[key])
    _path_subset(radius['paths'], maximum['paths'])
    _check(all(command in maximum['commands'] for command in radius['commands']))
    for key in ('store_owner', 'provider_repository', 'pr_number', 'expected_head'):
        if maximum[key] is not None:
            _check(radius[key] == maximum[key])
        elif level == upstream:
            _check(radius[key] is None)
    if maximum['head_rule'] == 'exact-subject@1':
        _check(radius['head_rule'] == 'exact-subject@1')
    if level == upstream:
        _check(radius['head_rule'] == maximum['head_rule'])


def read_saved_source_command(raw: bytes, *, expected_org_slug: str) -> SavedCodingRecord:
    """D1 nonallocating selectors only; no supplied capability/proof/actor."""
    _org(expected_org_slug)
    _check(type(raw) is bytes and len(raw) <= 65536)
    command = _closed(_json(raw, COMMAND_LIMIT), 'format operation_key parent_id mapping action work')
    _check(command['format'] == 'workflow-coding-source-command@1')
    _operation(command['operation_key'])
    _token(command['parent_id'])
    _check(command['action'] in ('import-release-coding', 'publish-coding-mapping', 'adopt-local-store'))
    mapping = _closed(command['mapping'], 'id generation digest')
    _token(mapping['id'])
    _integer(mapping['generation'], 1)
    _digest(mapping['digest'])
    work = _closed(command['work'], 'repository_id store_owner object_format base paths commands')
    _repository(work['repository_id'])
    _component(work['store_owner'])
    _check(work['store_owner'] != 'founder' and work['object_format'] in ('sha1', 'sha256'))
    _oid(work['base'], work['object_format'])
    _paths(work['paths'])
    _commands(work['commands'])
    return SavedCodingRecord(raw)
