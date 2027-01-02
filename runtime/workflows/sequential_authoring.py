"""Org-local immutable publication. Founder commands and manager creates.

The trusted compiler receives the server-selected identity and version. A
submitted document can never supply its own executable definition or pins.
"""
from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
from contextlib import ExitStack, contextmanager, nullcontext
from datetime import datetime, timezone
from typing import Any, Callable, Iterator

from runtime.workflows.sequential_author_document import InvalidDocument, translate, validate
from runtime.workflows.sequential_contracts import GenericLimits
from runtime.workflows.sequential_definition import (
    GenericCompiledDefinition, _json, compile_generic_definition, generic_limits,
)
from runtime.workflows.sequential_engine import _engine_rows, _identity
from runtime.workflows.sequential_history import (
    GenericStorageSettings, _ReadBudget, _bytes, _decode, _generic_limits_value, _hashed,
    _parse, _require, _sql_budget, _storage_settings, read_sequential_history, read_sequential_layout,
)
from runtime.workflows.sequential_release import STAGED_GENERIC, reserved_pin
from runtime.workflows.sequential_run_validation import _selected_settings
from runtime.workflows.sequential_settings import append_settings
from runtime.workflows.sequential_setup_history import current_settings, read_setup_history

Compiler = Callable[[bytes, str, int], GenericCompiledDefinition]
_CODING = 'release/happyranch/coding'
_SAVE = 'org-workflow-save@1'
_RETIRE = 'org-workflow-retire@1'
_HEX = re.compile('[0-9a-f]{32}')
_MAX = 9223372036854775807


def _digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _internal_key(org: str, key: str, principal: str = 'founder') -> str:
    parts = [org, key] if principal == 'founder' else [org, principal, key]
    return 'author-save/' + _digest(_bytes(parts))


def _principal(provenance: dict | None) -> str:
    if provenance is None:
        return 'founder'
    _require(isinstance(provenance, dict) and provenance.keys() == {'agent_id', 'task_id', 'session_id'}
             and all(isinstance(v, str) and v and '\x00' not in v for v in provenance.values())
             and re.fullmatch('[a-z0-9_-]{1,64}', provenance['agent_id']), 'author_owner_invalid')
    return 'agent:' + provenance['agent_id']


def _owner(org: str, identity: str) -> bool:
    return bool(re.fullmatch('[a-z0-9-]{1,40}', org) and isinstance(identity, str)
                and identity.startswith(f'org/{org}/') and _HEX.fullmatch(identity.split('/', 2)[2]))


def _keys(document: dict) -> list[str]:
    # Only the storage boundary and stable key lifecycle live here. Semantic
    # validation, path resolution and output generation belong to the compiler.
    _require(isinstance(document, dict) and document.keys() == {'format', 'name', 'nodes'} and document['format'] == 'org-workflow@1'
             and isinstance(document['name'], str) and isinstance(document['nodes'], list)
             and 1 <= len(document['nodes']) <= 16, 'invalid_document')
    keys = []
    for node in document['nodes']:
        _require(isinstance(node, dict) and node.keys() == {'key', 'name', 'responsibilities', 'paths'}
                 and isinstance(node['key'], str) and re.fullmatch('[0-9a-f]{16}', node['key'])
                 and isinstance(node['name'], str) and isinstance(node['responsibilities'], str)
                 and isinstance(node['paths'], list), 'invalid_document')
        for path in node['paths']:
            _require(isinstance(path, dict) and path.keys() == {'label', 'to'}
                     and isinstance(path['label'], str) and isinstance(path['to'], dict)
                     and path['to'].keys() in ({'kind'}, {'kind', 'key'})
                     and all(isinstance(value, str) for value in path['to'].values()), 'invalid_document')
        keys.append(node['key'])
    _require(len(keys) == len(set(keys)), 'duplicate_node_key')
    return keys


def _command(raw: bytes, *, create_only: bool = False) -> dict:
    command = _json(raw, 131072)
    action = command.get('format')
    if create_only:
        _require(action == _SAVE and 'identity' in command and command['identity'] is None
                 and type(command.get('base_version')) is int and command['base_version'] == 0,
                 'agent_create_only')
    fields = {'format', 'operation_key', 'submitted_revision', 'identity', 'base_version'}
    _require(action in (_SAVE, _RETIRE)
             and command.keys() == fields | ({'document'} if action == _SAVE else {'definition_digest'})
             and all(isinstance(command[k], str) and _HEX.fullmatch(command[k])
                     for k in ('operation_key', 'submitted_revision'))
             and type(command['base_version']) is int and 0 <= command['base_version'] <= _MAX
             and not re.search(rb'(?<!\\)(?:\\\\)*\\u0000', raw), 'author_request_invalid')
    return command


def active_head(conn: sqlite3.Connection, org: str, identity: str) -> int:
    _require(_owner(org, identity), 'author_identity_invalid')
    _require(not conn.execute('SELECT 1 FROM workflow_seq_retirements WHERE org_slug=? AND identity=?',
                              (org, identity)).fetchone(), 'retired')
    row = conn.execute('SELECT max(version) FROM workflow_seq_author_versions WHERE org_slug=? AND identity=?',
                       (org, identity)).fetchone()
    return row[0] or 0


def _one(conn, table, budget, where, args):
    rows = _engine_rows(conn, table, budget, where, args)
    _require(len(rows) == 1, 'author_link_conflict')
    return rows[0]


def _receipt(org, command, pin, definition_id, settings_id, generation, provenance=None):
    receipt = dict(
        format='org-workflow-receipt@1', org_slug=org, principal=_principal(provenance),
        operation_key=command['operation_key'], submitted_revision=command['submitted_revision'],
        action='save' if settings_id else 'retire', request_digest=_digest(_bytes(command)),
        target=command['identity'], base_version=command['base_version'],
        identity=pin.identity, version=pin.version, definition_id=definition_id,
        definition_digest=pin.definition_digest, source_digest=pin.source_digest,
        settings_id=settings_id, generation=generation)
    if provenance is not None:
        receipt.update(format='org-workflow-receipt@2', provenance=provenance)
    return receipt


def _operation(conn, org, key, budget, principal='founder'):
    args = (org, principal, key)
    where = 'org_slug=? AND principal=? AND operation_key=?'
    rows = _engine_rows(conn, 'workflow_seq_author_operations', budget, where, args)
    if not rows:
        return None
    op = rows[0]
    saving = op['action'] == 'save'
    table, other = ('workflow_seq_author_versions', 'workflow_seq_retirements')
    if not saving:
        table, other = other, table
    link = _one(conn, table, budget, where, args)
    _require(not conn.execute(f'SELECT 1 FROM {other} WHERE {where}', args).fetchone(), 'author_link_conflict')
    definition = _one(conn, 'workflow_seq_definitions', budget, 'id=?', (link['definition_id'],))
    compiled = _parse(_hashed(definition['definition_bytes'], definition['definition_digest']),
                 compile_generic_definition, budget, source_digest=definition['source_digest'])
    pin = compiled.pin
    _require((pin.identity, pin.version, pin.compiler, pin.validator, pin.interpreter, pin.capabilities) ==
             tuple(definition[k] for k in ('identity', 'version', 'compiler_pin', 'validator_pin',
                                            'interpreter_pin', 'capability_pin')), 'author_pin_conflict')
    if saving:
        _require(reserved_pin(definition['id'], compiled) is None, 'author_pin_conflict')
        return _selected_publication(conn, org, op, link, compiled, budget)
    if pin.identity != _CODING:
        budget.step()
        latest = conn.execute('SELECT max(version) FROM workflow_seq_author_versions '
                              'WHERE org_slug=? AND identity=?', (org, pin.identity)).fetchone()
        _require(latest[0] == pin.version, 'author_retirement_conflict')
    return _verify_operation(org, op, link, pin, budget)


def _save_operation(conn: sqlite3.Connection, org: str, version: dict, budget: _ReadBudget) -> dict:
    args = (org, version['principal'], version['operation_key'])
    where = 'org_slug=? AND principal=? AND operation_key=?'
    op = _one(conn, 'workflow_seq_author_operations', budget, where, args)
    _require(op['action'] == 'save'
             and not conn.execute(f'SELECT 1 FROM workflow_seq_retirements WHERE {where}', args).fetchone(),
             'author_link_conflict')
    return op


def _selected_publication(conn: sqlite3.Connection, org: str, op: dict, link: dict,
                          compiled: GenericCompiledDefinition, budget: _ReadBudget) -> tuple[bytes, dict]:
    pin = compiled.pin
    saved = _one(conn, 'workflow_seq_settings', budget, 'id=?', (link['settings_id'],))
    operation = _one(conn, 'workflow_seq_settings_operations', budget, 'settings_id=?', (saved['id'],))
    _, snapshots = _selected_settings(conn, dict(workflow_seq_settings=[saved],
        workflow_seq_settings_operations=[operation]), {link['definition_id']: compiled}, org, budget)
    original = _verify_operation(org, op, link, pin, budget, compiled, saved, operation,
                                 snapshots[saved['id']].admission)
    _transition(conn, org, link, compiled, saved, original, budget, None)
    return original


def _revision(link: dict) -> int:
    # All version columns come from the matched layout. Only the exact
    # predecessor lacks this column. A stored NULL is never a default.
    revision = link.get('publication_revision', 1)
    _require(type(revision) is int and revision in (1, 2), 'author_revision_invalid')
    return revision


def _verify_operation(org, op, link, pin, budget, compiled=None, saved=None, operation=None, admission=None):
    """Same canonical command and receipt check for selected and complete joins."""
    key, principal = op['operation_key'], op['principal']
    saving = op['action'] == 'save'
    encoded = _hashed(op['receipt_bytes'], op['receipt_digest'])
    revision = _revision(link) if saving else 1
    provenance = None
    if principal != 'founder':
        provenance = _decode(encoded, budget).get('provenance')
        _require(saving and (revision == 2 or (pin.version == 1 and link['base_version'] == 0))
                 and _principal(provenance) == principal, 'author_owner_invalid')
    _require(op['org_slug'] == link['org_slug'] == org and link['principal'] == principal
             and link['operation_key'] == key, 'author_link_conflict')
    _require(pin.identity == link['identity'] and pin.version == link['base_version'] + int(saving),
             'author_pin_conflict')
    command = dict(format=_SAVE if saving else _RETIRE, operation_key=key,
                   submitted_revision=op['submitted_revision'], base_version=link['base_version'],
                   identity=link['identity'] if link['base_version'] else None)
    settings_id = generation = None
    if saving:
        document = _hashed(link['document_bytes'], link['document_digest'])
        command['document'] = _json(document, 98304)
        _require(link['author_format'] == 'org-workflow@1' and link['compiler_revision'] == 1
                 and link['version'] == pin.version, 'author_pin_conflict')
        budget.reserve(48 * (len(document) + len(compiled.raw)) + 512)
        try:
            exact = translate(document, pin.identity, pin.version)
        except ValueError:
            _require(False, 'author_translation_conflict')
        _require(exact == compiled, 'author_translation_conflict')
        _require(_owner(org, pin.identity) and link['definition_id'] == _identity('definition', pin.definition_digest)
                 and pin.source_digest == link['document_digest'], 'author_pin_conflict')
        settings_id = link['settings_id']
        internal = _internal_key(org, key, principal)
        owner = principal if revision == 2 else 'founder'
        _require(operation['operation_key'] == internal and operation['principal'] == owner
                 and saved['id'] == operation['settings_id'] == settings_id
                 and settings_id == _identity('settings', org, owner, internal)
                 and saved['definition_id'] == link['definition_id'], 'author_settings_conflict')
        _require(operation['id'] == _identity('settings-operation', org, owner, internal), 'author_settings_conflict')
        _require(_json(operation['request_bytes'], 16384).get('format') ==
                 'workflow-sequential-settings-operation-storage@1', 'author_settings_conflict')
        generation = saved['generation']
    else:
        command['definition_digest'] = link['definition_digest']
        _require(pin.definition_digest == link['definition_digest'], 'author_pin_conflict')
        if pin.identity == _CODING:
            _require(pin == STAGED_GENERIC[(_CODING, 3)].pin, 'author_pin_conflict')
        else:
            _require(_owner(org, pin.identity), 'author_identity_invalid')
    # The public parser remains @1-only. Validate the same closed fields
    # before reconstructing the stored @2 bytes.
    _command(_bytes(command))
    if revision == 2:
        command['format'] = 'org-workflow-save@2'
    receipt = _receipt(org, command, pin, link['definition_id'], settings_id, generation, provenance)
    if revision == 2:
        if admission is None:
            admission = _storage_settings(_hashed(saved['snapshot_bytes'], saved['snapshot_digest']), budget).admission
        receipt.update(format='org-workflow-receipt@3', publication_revision=2, admission=admission)
    _require(encoded == _bytes(receipt)
             and op['request_digest'] == receipt['request_digest'], 'author_receipt_conflict')
    return _bytes(command), receipt


def _snapshot(compiled, previous=None, *, revision=1):
    limits = compiled.definition.limits
    admission = 'Allowed' if revision == 2 else 'Disabled'
    if previous is not None:
        admission = previous.admission
        values = _generic_limits_value(previous.limits)
        revisions = dict(generic_limits(compiled).node_revisions)
        if 'node_revisions' in values:
            values['node_revisions'] = {k: v for k, v in values['node_revisions'].items() if k in revisions}
        _require(all(values[k] <= getattr(limits, k) for k in ('max_visits', 'max_events', 'max_recoveries'))
                 and all(v <= revisions[k] for k, v in values.get('node_revisions', {}).items()), 'incompatible_caps')
        limits = GenericLimits.model_validate(values)
    return GenericStorageSettings(format='workflow-sequential-settings-storage@2',
                                  definition=compiled.pin, limits=limits, admission=admission)


def _predecessor(conn, org, identity, base, budget, publications=None):
    if not base:
        return None
    if publications is not None:
        return publications.version(identity, base)
    return _one(conn, 'workflow_seq_author_versions', budget,
                'org_slug=? AND identity=? AND version=?', (org, identity, base))


def _high_water(previous, keys):
    mark, retained = '0' * 16, set()
    if previous is not None:
        mark = previous['high_water']
        retained = set(_keys(_json(_hashed(previous['document_bytes'], previous['document_digest']), 98304)))
    _require(all(key in retained or key > mark for key in keys), 'retired_node_key')
    return max(mark, *keys)


class PublicationIndex:
    """One complete, schema-checked snapshot. Never used for selected reads."""

    def __init__(self, org, data, budget):
        def unique(rows, *fields):
            budget.reserve(512 + 256 * len(rows))
            result = {}
            for row in rows:
                budget.step()
                _require(row['org_slug'] == org, 'author_owner_invalid')
                key = tuple(row[field] for field in fields)
                _require(key not in result, 'author_link_conflict')
                result[key] = row
            return result

        self.operations = unique(data['workflow_seq_author_operations'], 'principal', 'operation_key')
        self.versions = unique(data['workflow_seq_author_versions'], 'identity', 'version')
        self.settings = unique(data['workflow_seq_settings'], 'id')
        self.generations = unique(data['workflow_seq_settings'], 'definition_identity', 'generation')
        self.settings_ops = unique(data['workflow_seq_settings_operations'], 'settings_id')

    def version(self, identity, number):
        version = self.versions.get((identity, number))
        _require(version is not None, 'author_link_conflict')
        return version

    def consume(self, link, action):
        # Exactly one forward link per operation, across both companion tables.
        op = self.operations.pop((link['principal'], link['operation_key']), None)
        _require(op is not None and op['action'] == action, 'author_link_conflict')
        return op

    def finish(self, org, data, definitions, pins, budget):
        # Each org definition matched its own identity, version AND id below.
        # Count equality excludes a version with no matching definition.
        _require(len(self.versions) == sum(row['identity'].startswith('org/')
                 for row in data['workflow_seq_definitions']), 'author_link_conflict')
        for link in data['workflow_seq_retirements']:
            with budget.record():
                budget.step()
                op = self.consume(link, 'retire')
                model = definitions.get(link['definition_id'])
                pin = model.pin if model is not None else pins.get(link['definition_id'])
                _require(link['org_slug'] == org and pin is not None, 'author_link_conflict')
                _verify_operation(org, op, link, pin, budget)
                # Every higher version requires its immediate predecessor.
                _require((pin.identity, pin.version + 1) not in self.versions, 'author_retirement_conflict')
        _require(not self.operations, 'author_link_conflict')


def check_version(conn, org, definition_id, compiled, budget, publications=None):
    pin = compiled.pin
    _require(_owner(org, pin.identity), 'author_owner_invalid')
    if publications is None:
        _require(conn.execute("SELECT 1 FROM sqlite_schema WHERE name='workflow_seq_author_versions'").fetchone(),
                 'author_owner_invalid')
        version = _one(conn, 'workflow_seq_author_versions', budget,
                       'definition_id=? OR (org_slug=? AND identity=? AND version=?)',
                       (definition_id, org, pin.identity, pin.version))
        _require(version['definition_id'] == definition_id, 'author_link_conflict')
        op = _save_operation(conn, org, version, budget)
        _selected_publication(conn, org, op, version, compiled, budget)
    else:
        version = publications.version(pin.identity, pin.version)
        _require(version['definition_id'] == definition_id, 'author_link_conflict')
        op = publications.consume(version, 'save')
        saved = publications.settings.get((version['settings_id'],))
        operation = publications.settings_ops.get((version['settings_id'],))
        _require(saved is not None and operation is not None, 'author_link_conflict')
        original = _verify_operation(org, op, version, pin, budget, compiled, saved, operation)
        _transition(conn, org, version, compiled, saved, original, budget, publications)


def _transition(conn: sqlite3.Connection, org: str, version: dict, compiled: GenericCompiledDefinition,
                saved: dict, original: tuple[bytes, dict], budget: _ReadBudget,
                publications: PublicationIndex | None) -> None:
    pin = compiled.pin
    keys = _keys(_json(original[0], 131072)['document'])
    predecessor = _predecessor(conn, org, pin.identity, pin.version - 1, budget, publications)
    _require(version['high_water'] == _high_water(predecessor, keys)
             and [node.id for node in compiled.definition.nodes] == ['n_' + key for key in keys],
             'author_node_conflict')
    previous = None
    if pin.version > 1:
        if publications is None:
            prior = _one(conn, 'workflow_seq_settings', budget,
                         'org_slug=? AND definition_identity=? AND generation=?',
                         (org, pin.identity, saved['generation'] - 1))
            prior_def = _one(conn, 'workflow_seq_definitions', budget, 'id=?', (prior['definition_id'],))
            prior_op = _one(conn, 'workflow_seq_settings_operations', budget, 'settings_id=?', (prior['id'],))
            prior_model = _parse(_hashed(prior_def['definition_bytes'], prior_def['definition_digest']),
                                 compile_generic_definition, budget, source_digest=prior_def['source_digest'])
            # A Founder Setup may intervene. Authenticate both the inherited
            # generation and the base publication once, without following a
            # second predecessor or resetting the caller's meter.
            rows, operations = [prior], [prior_op]
            if prior['id'] != predecessor['settings_id']:
                _require(prior_op['principal'] == 'founder', 'author_settings_conflict')
                rows.append(_one(conn, 'workflow_seq_settings', budget, 'id=?', (predecessor['settings_id'],)))
                operations.append(_one(conn, 'workflow_seq_settings_operations', budget,
                                       'settings_id=?', (predecessor['settings_id'],)))
            paired = rows[-1]
            _, snapshots = _selected_settings(
                conn, dict(workflow_seq_settings=rows, workflow_seq_settings_operations=operations),
                {prior['definition_id']: prior_model}, org, budget)
            previous = snapshots[prior['id']]
            _require(tuple(prior_def[k] for k in ('identity', 'version', 'compiler_pin', 'validator_pin',
                     'interpreter_pin', 'capability_pin')) == (prior_model.pin.identity, prior_model.pin.version,
                     prior_model.pin.compiler, prior_model.pin.validator, prior_model.pin.interpreter,
                     prior_model.pin.capabilities), 'author_pin_conflict')
            prior_author = _save_operation(conn, org, predecessor, budget)
            _verify_operation(org, prior_author, predecessor, prior_model.pin, budget,
                              prior_model, paired, operations[-1], snapshots[paired['id']].admission)
        else:
            # _settings authenticates every snapshot, request and receipt against
            # the complete verified pin set, including intervening Setup writes.
            prior = publications.generations.get((pin.identity, saved['generation'] - 1))
            _require(prior is not None, 'author_link_conflict')
            paired = publications.settings.get((predecessor['settings_id'],))
            previous = _storage_settings(_hashed(prior['snapshot_bytes'], prior['snapshot_digest']), budget)
        _require(paired is not None and paired['generation'] <= prior['generation']
                 and _identity('definition', previous.definition.definition_digest) == predecessor['definition_id']
                 and previous.definition.identity == pin.identity and previous.definition.version == pin.version - 1
                 and prior['definition_id'] == predecessor['definition_id'], 'author_settings_conflict')
    else:
        _require(saved['generation'] == 1, 'author_settings_conflict')
    expected = _snapshot(compiled, previous, revision=_revision(version))
    _require(saved['snapshot_bytes'] == _bytes(expected.model_dump(mode='json')), 'author_settings_conflict')


def prepare_save(org: str, command: dict, compiler: Compiler) -> tuple[str, GenericCompiledDefinition]:
    base = command['base_version']
    identity = command['identity']
    if identity is None:
        _require(base == 0, 'base_version_stale')
        identity = f'org/{org}/{secrets.token_hex(16)}'
    else:
        _require(base > 0 and _owner(org, identity), 'author_identity_invalid')
    _require(base < _MAX and _owner(org, identity), 'author_identity_invalid')
    document = _bytes(command['document'])
    validate(command['document'])
    try:
        prepared = compiler(document, identity, base + 1)
    except InvalidDocument:
        raise
    except ValueError:
        _require(False, 'compiler_invariant')
    _require(isinstance(prepared, GenericCompiledDefinition) and len(prepared.raw) <= 131072
             and (prepared.pin.identity, prepared.pin.version) == (identity, base + 1), 'author_pin_conflict')
    return identity, prepared


def _save(conn, org, command, preparation, budget, provenance):
    principal = _principal(provenance)
    base, key = command['base_version'], command['operation_key']
    _require(preparation is not None, 'author_pin_conflict')
    identity, prepared = preparation
    _require(command['identity'] == (identity if base else None) and _owner(org, identity), 'author_identity_invalid')
    _require(base < _MAX and active_head(conn, org, identity) == base, 'base_version_stale')
    document = _bytes(command['document'])
    keys = _keys(_json(document, 98304))
    high = _high_water(_predecessor(conn, org, identity, base, budget), keys)
    _require(len(prepared.raw) <= 131072, 'author_pin_conflict')
    compiled = _parse(prepared.raw, compile_generic_definition, budget, source_digest=_digest(document))
    pin = compiled.pin
    definition_id = _identity('definition', pin.definition_digest)
    _require(compiled == prepared and (pin.identity, pin.version) == (identity, base + 1)
             and reserved_pin(definition_id, compiled) is None
             and _generic_limits_value(compiled.definition.limits) == dict(max_visits=64, max_events=4096, max_recoveries=4)
             and [node.id for node in compiled.definition.nodes] == ['n_' + key for key in keys],
             'author_pin_conflict')
    current = current_settings(conn, org, identity, budget)
    previous, generation = None, 0
    if base:
        _require(len(current) == 1, 'author_settings_conflict')
        row = current[0]
        previous = _storage_settings(_hashed(row['snapshot_bytes'], row['snapshot_digest']), budget)
        generation = row['generation']
        _require(generation < _MAX and previous.definition.version == base
                 and previous.definition.identity == identity, 'author_settings_conflict')
        checked = read_setup_history(conn, expected_org_slug=org, settings_ids=frozenset({row['id']}),
                                     deadline=budget.deadline)
        if checked is None:
            read_sequential_history(conn, expected_org_slug=org, deadline=budget.deadline)
    else:
        _require(not current, 'author_settings_conflict')
    snapshot = _snapshot(compiled, previous)
    internal = _internal_key(org, key, principal)
    _require(not conn.execute("SELECT 1 FROM workflow_seq_settings_operations "
                              "WHERE org_slug=? AND principal='founder' AND operation_key=?",
                              (org, internal)).fetchone(), 'author_settings_conflict')
    conn.execute('INSERT INTO workflow_seq_definitions VALUES (?,?,?,?,?,?,?,?,?,?)',
                 (definition_id, identity, pin.version, compiled.raw, pin.definition_digest,
                  pin.source_digest, pin.compiler, pin.validator, pin.interpreter, pin.capabilities))
    settings_id = append_settings(conn, org, internal, definition_id, snapshot, generation)
    return (_receipt(org, command, pin, definition_id, settings_id, generation + 1, provenance),
            (org, principal, key, identity, pin.version, base, definition_id, settings_id,
             high, 'org-workflow@1', 1, document, pin.source_digest))


def _retire(conn, org, command, budget):
    identity, base = command['identity'], command['base_version']
    if identity == _CODING:
        _require(base == 3, 'base_version_stale')
        _require(not conn.execute('SELECT 1 FROM workflow_seq_retirements WHERE org_slug=? AND identity=?',
                                  (org, identity)).fetchone(), 'retired')
    else:
        _require(base > 0 and active_head(conn, org, identity) == base, 'base_version_stale')
    row = _one(conn, 'workflow_seq_definitions', budget, 'identity=? AND version=?', (identity, base))
    from runtime.workflows.sequential_history import _definitions
    pin = _definitions(conn, {'workflow_seq_definitions': [row]}, budget, org)[row['id']].pin
    if identity == _CODING:
        _require(pin == STAGED_GENERIC[(_CODING, 3)].pin, 'author_pin_conflict')
    _require(pin.definition_digest == command['definition_digest'], 'author_pin_conflict')
    return (_receipt(org, command, pin, row['id'], None, None),
            (org, 'founder', command['operation_key'], identity, base, row['id'], pin.definition_digest))


def _replay(conn, org, raw, command, budget, principal):
    layout = read_sequential_layout(conn, deadline=budget.deadline)
    _require(layout.authoring, 'migration_required')
    _require([tuple(row) for row in conn.execute('SELECT version FROM workflow_seq_schema_versions')] == [(2,)],
             'schema_marker_invalid')
    original = _operation(conn, org, command['operation_key'], budget, principal)
    if original is not None:
        _require(original[0] == raw, 'operation_conflict')
        checked = read_setup_history(conn, expected_org_slug=org, deadline=budget.deadline,
                                     definition_ids=frozenset({original[1]['definition_id']}), include_current=False)
        if checked is None:
            read_sequential_history(conn, expected_org_slug=org, deadline=budget.deadline)
        return original[1]
    _require(layout.authoring == 1, 'author_target_read_only')
    return None


def publish_uncommitted(conn: sqlite3.Connection, org: str, raw: bytes,
                        preparation: tuple[str, GenericCompiledDefinition] | None, *,
                        provenance: dict | None = None) -> dict:
    """Caller owns the org writer, rollback on any error and acknowledgment after commit."""
    _require(conn.in_transaction and conn.execute('PRAGMA foreign_keys').fetchone()[0] == 1,
             'author_writer_required')
    command, budget = _command(raw, create_only=provenance is not None), _ReadBudget()
    principal = _principal(provenance)
    with _sql_budget(conn, budget):
        prior = _replay(conn, org, raw, command, budget, principal)
        if prior is not None:
            return prior
        saving = command['format'] == _SAVE
        if saving:
            receipt, link = _save(conn, org, command, preparation, budget, provenance)
        else:
            receipt, link = _retire(conn, org, command, budget)
        encoded = _bytes(receipt)
        conn.execute('INSERT INTO workflow_seq_author_operations VALUES (?,?,?,?,?,?,?,?)',
                     (org, principal, command['operation_key'], receipt['action'], command['submitted_revision'],
                      _digest(raw), encoded, _digest(encoded)))
        if saving:
            conn.execute('INSERT INTO workflow_seq_author_versions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)', link)
        else:
            conn.execute('INSERT INTO workflow_seq_retirements VALUES (?,?,?,?,?,?,?)', link)
        if provenance is not None:
            details = {k: receipt[k] for k in ('identity', 'version', 'definition_id', 'operation_key')}
            details.update(session_id=provenance['session_id'], receipt_digest=_digest(encoded))
            conn.execute('INSERT INTO audit_log(task_id,agent,action,payload,timestamp) VALUES (?,?,?,?,?)',
                         (provenance['task_id'], provenance['agent_id'], 'workflow_agent_created',
                          _bytes(details).decode(), datetime.now(timezone.utc).isoformat()))
        selected = read_setup_history(conn, expected_org_slug=org, deadline=budget.deadline,
                                      definition_ids=frozenset({receipt['definition_id']}))
        if selected is None:
            read_sequential_history(conn, expected_org_slug=org, deadline=budget.deadline)
        _require(_operation(conn, org, command['operation_key'], budget, principal) == (raw, receipt), 'author_receipt_conflict')
        return receipt


@contextmanager
def _author_binding(org: Any, provenance: dict | None,
                    revalidate: Callable[[], None]) -> Iterator[Callable[[], None]]:
    if provenance is None:
        yield revalidate
        return

    from runtime.orchestrator.canonical_roster import canonical_roster
    from runtime.orchestrator.teams import TeamsRegistry
    from runtime.workflows.sequential_views import ProjectionRefusal

    task_id, agent, sid = (provenance[k] for k in ('task_id', 'agent_id', 'session_id'))
    sessions = org.sessions
    # No await under either fence. Load the roster before DB ownership and
    # keep it stable through the last check and commit.
    with sessions.binding_lease(task_id, agent), canonical_roster(org.root):
        teams = TeamsRegistry.load(org.root)

        def check() -> None:
            revalidate()
            if (sessions.get_context_by_session(sid) != (org.slug, task_id, agent)
                    or sessions.get_active(task_id, agent) != sid):
                raise ProjectionRefusal('session_not_current', 403)
            if sessions.is_recovery_session(task_id, agent, sid):
                raise ProjectionRefusal('recovery_purpose_forbidden', 403)
            task = org.db.get_task(task_id)
            if task is None:
                raise ProjectionRefusal('task_not_found', 422)
            if task.assigned_agent != agent or task.current_session_id != sid or task.status != 'in_progress':
                raise ProjectionRefusal('session_not_current', 403)
            if not teams.is_team_manager(agent):
                raise ProjectionRefusal('team_manager_required', 403)

        yield check


async def author_operation(org, raw: bytes, compiler: Compiler, revalidate: Callable[[], None],
                           *, provenance: dict | None = None) -> dict:
    """Preserve the org attachment and existing publisher/authority locks."""
    from runtime.orchestrator.producer_move import native_writer
    from runtime.org_secrets.content import workflow_content
    from runtime.workflows.sequential_coding_evidence import _current_authority

    command, budget = _command(raw, create_only=provenance is not None), _ReadBudget()
    principal = _principal(provenance)
    authority = org.workflow_authority
    _require(authority._db is org.db and authority._org_slug == org.slug
             and org.db._task_ownership_org == org.slug, 'author_owner_invalid')
    capture = authority.capture_admission()
    async with authority._async_writer_lock, org.teams_lock, org.db_lock:
        with ExitStack() as locks:
            check = locks.enter_context(_author_binding(org, provenance, revalidate))
            for name in capture.profile_names:
                locks.enter_context(authority._profile_coordinator.profile_read(name))
            locks.enter_context(authority._publisher_lock)
            conn = locks.enter_context(org.db.coherent_read_view())
            locks.enter_context(_sql_budget(conn, budget))
            check()
            _current_authority(conn, authority, capture, budget)
            receipt = _replay(conn, org.slug, raw, command, budget, principal)
            check()
            if receipt:
                return receipt
            target = command['identity']
            if target is not None and not (target == _CODING and command['format'] == _RETIRE):
                head = active_head(conn, org.slug, target)
                _require(head > 0, 'author_not_found')
                _require(head == command['base_version'], 'base_version_stale')
                if command['format'] == _SAVE:
                    previous = _one(conn, 'workflow_seq_author_versions', budget,
                                    'org_slug=? AND identity=? AND version=?', (org.slug, target, head))
                    retained = _keys(_json(_hashed(previous['document_bytes'], previous['document_digest']), 98304))
                    validate(command['document'], mark=previous['high_water'], retained=frozenset(retained))
            if command['format'] == _RETIRE:
                _retire(conn, org.slug, command, budget)

        workflow_content(org.root, command)
        preparation = prepare_save(org.slug, command, compiler) if command['format'] == _SAVE else None
        if preparation:
            workflow_content(org.root, preparation[1].definition.model_dump(mode='json'))
        with (native_writer(org.db, publisher='org_settings') as writer,
              _author_binding(org, provenance, revalidate) as check,
              authority.admission_writer(capture) as conn):
            # Only a binding refusal with successful rollback is validation-only.
            # Publication, commit and cleanup failures retain native uncertainty.
            validation = writer.validation if provenance is not None else nullcontext
            with validation():
                check()
            _current_authority(conn, authority, capture, budget)
            receipt = publish_uncommitted(conn, org.slug, raw, preparation, provenance=provenance)
            _current_authority(conn, authority, capture, budget)
            with validation():
                check()
        return receipt


def audit_record(conn: sqlite3.Connection, org: str, domain: str, row: dict, budget: _ReadBudget) -> None:
    from runtime.workflows.sequential_history import _definitions
    definition = row
    if domain != 'definitions':
        _require(row['org_slug'] == org, 'author_owner_invalid')
        original = _operation(conn, org, row['operation_key'], budget, row['principal'])
        _require(original is not None, 'author_link_conflict')
        receipt = original[1]
        if domain != 'author_operations':
            _require(receipt['definition_id'] == row['definition_id'], 'author_link_conflict')
        if receipt['action'] == 'save':
            # _operation authenticated this exact definition and transition.
            return
        definition = _one(conn, 'workflow_seq_definitions', budget, 'id=?', (receipt['definition_id'],))
    _definitions(conn, {'workflow_seq_definitions': [definition]}, budget, org)
