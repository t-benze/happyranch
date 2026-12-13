"""Closed org-workflow@1 document, revision-1 translation and event proof."""
from __future__ import annotations

import hashlib
import re
from functools import cache
import unicodedata

from runtime.workflows.sequential_contracts import GenericCounters, GenericOutputRef
from runtime.workflows.sequential_definition import GenericCompiledDefinition, _json, compile_generic_definition
from runtime.workflows.sequential_history import _bytes
from runtime.workflows.sequential_reducer import GenericDecision

KEY = re.compile('[0-9a-f]{16}')
FINDING_BYTES = 352
MAX_RESULT = 9223372036854775807
# Unicode 16 adds these uppercase-to-lowercase mappings to Unicode 15.
_FOLD_16 = {0x1C89: 0x1C8A, 0xA7CB: 0x264, 0xA7CC: 0xA7CD,
            0xA7DA: 0xA7DB, 0xA7DC: 0x19B,
            **{i: i + 32 for i in range(0x10D50, 0x10D66)}}
HOLD = "Can't proceed"


class InvalidDocument(ValueError):
    def __init__(self, issues: list[dict]) -> None:
        self.issues = issues
        super().__init__('invalid_document')


def _fold(text: str) -> str:
    # Reconcile supported interpreters without folding newly assigned
    # characters under an unreviewed Unicode revision.
    if unicodedata.unidata_version not in ('15.0.0', '15.1.0', '16.0.0'):
        raise ValueError('compiler_invariant')
    return text.strip().translate(_FOLD_16).casefold()


def validate(document: object, *, mark: str = '0' * 16, retained: frozenset[str] = frozenset()) -> None:
    issues: list[dict] = []

    def issue(code: str, pointer: str, related: str | None = None) -> None:
        if len(issues) < 128:
            issues.append(dict(code=code, pointer=pointer, **({'related_pointer': related} if related else {})))

    def text(value: object, pointer: str, required: str, seen: dict | None = None) -> None:
        if not isinstance(value, str):
            issue(required if value is None else 'invalid_shape', pointer)
            return
        multiline = required == 'responsibilities_required'
        if not value.strip():
            issue(required, pointer)
        elif len(value.encode()) > (4096 if multiline else 128):
            issue('text_too_long', pointer)
        elif '\0' in value or not multiline and re.search(r'[\x00-\x1f\x7f-\x9f\u2028\u2029]', value):
            issue('invalid_shape', pointer)
        elif seen is not None:
            folded = _fold(value)
            label = required == 'label_required'
            if folded in (('complete', 'block', HOLD.casefold()) if label else ('complete',)):
                issue('reserved_label' if label else 'reserved_name', pointer)
            if folded in seen:
                issue('duplicate_label' if label else 'duplicate_node_name', pointer, seen[folded])
            seen.setdefault(folded, pointer)

    if len(_bytes(document)) > 98304:
        raise InvalidDocument([dict(code='document_too_large', pointer='/document')])
    if (not isinstance(document, dict) or document.get('format') != 'org-workflow@1'
            or document.keys() - {'format', 'name', 'nodes'}):
        raise InvalidDocument([dict(code='invalid_shape', pointer='/document')])
    text(document.get('name'), '/document/name', 'workflow_name_required')
    nodes = document.get('nodes')
    if not isinstance(nodes, list) or not 1 <= len(nodes) <= 16:
        issue('node_count', '/document/nodes')
        raise InvalidDocument(issues)
    keys, names = {}, {}
    positions = {node['key']: i for i, node in enumerate(nodes)
                 if isinstance(node, dict) and isinstance(node.get('key'), str)}
    keys_valid = (len(positions) == len(nodes) and all(KEY.fullmatch(k) for k in positions))
    edges = [set() for _ in range(len(nodes) + 1)]
    for i, node in enumerate(nodes):
        ptr = f'/document/nodes/{i}'
        if not isinstance(node, dict) or node.keys() - {'key', 'name', 'responsibilities', 'paths'}:
            issue('invalid_shape', ptr)
            continue
        key = node.get('key')
        if not isinstance(key, str) or not KEY.fullmatch(key):
            issue('invalid_node_key', ptr + '/key')
        elif key in keys:
            issue('duplicate_node_key', ptr + '/key', keys[key])
        else:
            keys[key] = ptr + '/key'
            if key <= mark and key not in retained:
                issue('retired_node_key' if mark != '0' * 16 else 'invalid_node_key', ptr + '/key')
        text(node.get('name'), ptr + '/name', 'node_name_required', names)
        text(node.get('responsibilities'), ptr + '/responsibilities', 'responsibilities_required')
        paths = node.get('paths')
        if not isinstance(paths, list) or not 1 <= len(paths) <= 7:
            issue('path_count', ptr + '/paths')
            continue
        labels = {}
        for j, path in enumerate(paths):
            where = f'{ptr}/paths/{j}'
            if not isinstance(path, dict) or path.keys() - {'label', 'to'}:
                issue('invalid_shape', where)
                continue
            text(path.get('label'), where + '/label', 'label_required', labels)
            to = path.get('to')
            where += '/to'
            if to is None:
                issue('destination_required', where)
            elif to == {'kind': 'complete'}:
                edges[i].add(len(nodes))
            elif to == {'kind': 'auto'}:
                if len(paths) != 1:
                    issue('auto_requires_single_path', where)
                edges[i].add(i + 1)
            elif (isinstance(to, dict) and to.keys() == {'kind', 'key'} and to['kind'] == 'node'
                  and isinstance(to['key'], str) and KEY.fullmatch(to['key'])):
                if not keys_valid:
                    continue
                if to['key'] not in positions:
                    issue('destination_missing', where)
                elif to['key'] == key:
                    issue('self_destination', where)
                else:
                    edges[i].add(positions[to['key']])
            else:
                issue('invalid_shape', where)
    if issues:
        raise InvalidDocument(issues)

    def walk(graph: list[set[int]], start: int) -> set[int]:
        seen, stack = set(), [start]
        while stack:
            here = stack.pop()
            if here not in seen:
                seen.add(here)
                stack.extend(graph[here] - seen)
        return seen

    reverse = [set() for _ in edges]
    for i, targets in enumerate(edges):
        for target in targets:
            reverse[target].add(i)
    reachable, completing = walk(edges, 0), walk(reverse, len(nodes))
    for i in range(len(nodes)):
        if i not in reachable:
            issue('unreachable_node', f'/document/nodes/{i}')
        if i not in completing:
            issue('no_complete_path', f'/document/nodes/{i}/paths')
    if issues:
        raise InvalidDocument(issues)


def check_findings(visit_id: str, findings: tuple[str, ...]) -> None:
    from runtime.workflows.sequential_definition import SequentialContractError
    size = sum(1 + len(_bytes(dict(source_visit=visit_id, source_result=MAX_RESULT, text=text)))
               for text in findings)
    if size > FINDING_BYTES:
        raise SequentialContractError('custom_findings_too_large')


@cache
def event_bound() -> int:
    """Serialize actual ABI fields. Overestimate mutually exclusive edge members."""
    token, digest, node = 'x' * 128, 'a' * 64, 'n_' + 'f' * 16
    counters = GenericCounters(visits=64, events=4096, recoveries=64, nodes={
        f'n_{i:016x}': dict(revisions=63, attempts=64, recoveries=64) for i in range(16)
    })
    decision = GenericDecision(run_id=token, definition_digest=digest,
        source=dict(node=node, visit_id=token, task_id=token, session_id=token, ordinal=64,
                    input_selection_digest=digest), source_result=MAX_RESULT, result_digest=digest,
        outcome=token, before=counters, after=counters, reason='x' * 64,
        edge=dict(action='next', node=node, consume_counter='node_revisions', invalidate_dependents=True),
        activation=dict(node=node, ordinal=64, inputs=[]), selections=[], invalidated=[], findings=[])
    body = decision.model_dump(mode='json')
    body['edge'].update(action='terminal', condition='end_' + 'f' * 16, owner='initiator', remedy='no_automatic_retry')
    fixed = _bytes(dict(format='workflow-sequential-storage-event@2', kind='transition', run_id=token,
                        sequence=4096, operation_key='result-' + token, prior_digest=digest, decision=body))
    ref = GenericOutputRef(slot='s_' + 'f' * 16, contract='canonical-json-object@1', version=64,
        producer_visit=token, task_id=token, session_id=token, result_id=MAX_RESULT, digest=digest)
    # Invalidation partitions at most 16 selections. Activation reads at most 16 more.
    return max(4608, len(fixed)) + 32 * (1 + len(_bytes(ref.model_dump(mode='json')))) + 64 * FINDING_BYTES


def translate(raw: bytes, identity: str, version: int) -> GenericCompiledDefinition:
    """Revision 1 only. Replays always use the original grammar and source bytes."""
    doc = _json(raw, 98304)
    validate(doc)
    nodes = doc['nodes']
    order = {node['key']: i for i, node in enumerate(nodes)}
    roles, terminals, compiled = {}, {}, []
    incoming: list[list[str]] = [[] for _ in nodes]
    for i, node in enumerate(nodes):
        key = node['key']
        slot, role, end = 's_' + key, 'r_' + key, 'end_' + key
        outcomes, independent, choices = {}, set(), []
        for j, path in enumerate(node['paths'], 1):
            token, to = f'p{j}', path['to']
            target = order[to['key']] if to['kind'] == 'node' else i + 1 if to['kind'] == 'auto' else len(nodes)
            if target == len(nodes):
                outcomes[token] = dict(action='terminal', condition=end)
                terminals[end] = dict(output=slot)
                dest, name = end, 'Complete'
            else:
                other = nodes[target]['key']
                dest, name = 'n_' + other, nodes[target]['name'].strip()
                outcomes[token] = dict(action='next', node=dest)
                if target < i:
                    outcomes[token].update(consume_counter='node_revisions', invalidate_dependents=True)
                    independent.add('r_' + other)
                elif slot not in incoming[target]:
                    incoming[target].append(slot)
            choices.append(dict(token=token, label=path['label'].strip(), destination=dest, name=name))
        roles[role] = dict(kind='agent', eligibility='worker', executable=True, independent_of=sorted(independent))
        outcomes['BLOCK'] = dict(action='hold', owner='initiator', remedy='no_automatic_retry')
        choices.append(dict(token='BLOCK', label=HOLD, destination='hold'))
        legend = dict(name=node['name'].strip(), choices=choices, attributed_finding_bytes=FINDING_BYTES,
                      finding_cost='Sum 1 + canonical UTF-8 bytes of {source_visit,source_result:9223372036854775807,text} per finding')
        inputs = [dict(name='request', source='run.request', required=True),
                  dict(name='returned_findings', source='returned_findings', required=False)]
        inputs.extend(dict(name=s, source='current.' + s, required=False) for s in incoming[i])
        compiled.append(dict(id='n_' + key, role=role, inputs=inputs, outcomes=outcomes,
            responsibilities=[node['responsibilities'], _bytes(legend).decode()],
            output_contract=dict(slot=slot, type='canonical-json-object@1'),
            limits=dict(revisions=2, attempts=64, recoveries=1)))
    value = _bytes(dict(format='workflow-sequential-definition@2', identity=identity, version=version,
        description=doc['name'].strip(), entry_node=compiled[0]['id'], roles=roles, nodes=compiled,
        required_inputs=[dict(name='request', contract='bounded-text@1', required=True)],
        terminal_conditions=terminals, limits=dict(max_visits=64, max_events=4096, max_recoveries=4)))
    if len(value) > 131072:
        raise InvalidDocument([dict(code='compiled_too_large', pointer='/document')])
    result = compile_generic_definition(value, source_digest=hashlib.sha256(raw).hexdigest())
    definition = result.definition
    if (event_bound() > 47008 or len(definition.nodes) > 16 or definition.limits.max_visits > 64
            or any(len(node.id) > 18 or len(node.output_contract.slot) > 18
                   or node.output_contract.type != 'canonical-json-object@1'
                   or sum(item.source.startswith('current.') for item in node.inputs) > 15
                   for node in definition.nodes)
            or any(len(name) > 20 for name, _ in definition.terminal_conditions)):
        raise ValueError('compiler_invariant')
    return result
