"""Closed task-only presentation from authenticated visits and pinned labels."""
from __future__ import annotations

from typing import Any, Literal

from runtime.workflows.sequential_contracts import Closed, GenericLimits, GenericNextEdge, GenericNode
from runtime.workflows.sequential_control import return_limit_target
from runtime.workflows.sequential_definition import generic_limits, parse_generic_callback, parse_generic_result, parse_result
from runtime.workflows.sequential_history import _ReadBudget, _decode, _parse, _require
from runtime.workflows.sequential_reducer import GenericStorageCapacityError, require_generic_event_capacity
from runtime.workflows.sequential_views import EndDestination, GenericRunView, NodeDestination, _pinned_labels


class NodeRef(Closed):
    node_id: str
    role: str
    title: str | None


class Occurrence(Closed):
    node: NodeRef
    ordinal: int


class Position(Occurrence):
    attempt: int
    agent: str


class Chip(Occurrence):
    outcome: str | None
    choice_label: str | None
    destination: NodeDestination | EndDestination | None
    state: str
    current: bool
    held: bool
    return_not_started: bool


class Counter(Closed):
    node: NodeRef
    used: int
    limit: int


class Cancellation(Closed):
    origin: Literal['control', 'founder_cancel', 'source_terminal']
    actor: str | None


class Presentation(Closed):
    run_id: str
    workflow_name: str
    scope: str | None
    state: Literal['running', 'active', 'held', 'finished', 'completed', 'failed', 'cancelled']
    terminal_outcome: Literal['completed', 'failed', 'cancelled'] | None
    progress: Literal['queued', 'executing', 'result_pending_settlement', 'cancelling'] | None
    visit_count: int
    earlier: int
    path: tuple[Chip, ...]
    current: Position | None
    stopped: Position | None
    fixing_from: NodeRef | None
    returns: tuple[Occurrence, ...]
    cause: str | None
    reason: str | None
    owner: str
    next_owner: str | None
    action: str | None
    recovery: Literal['qualified', 'exhausted', 'return-limit', 'historical'] | None
    cancel_only_destination: str | None
    counters: tuple[Counter, ...]
    cancellation: Cancellation | None


def _cancellation(row, data, events, budget):
    if (row['terminal_outcome'] != 'cancelled' and row['progress'] != 'cancelling'
            and row['state'] != 'cancelled'):
        return None
    for control in data['workflow_seq_controls']:
        budget.step()
        if control['run_id'] == row['id'] and control['action'] == 'cancel':
            return Cancellation(origin='control', actor=control['actor_principal'])
    for event in events:
        budget.step()
        if event['kind'] == 'cancelled':
            origin = _decode(event['event_bytes'], budget).get('origin')
            if origin:
                return Cancellation(origin=origin['kind'], actor=None)
    return None


def _exhausted(run: GenericRunView, node: GenericNode, effective: GenericLimits, ceiling: int,
               visits: list[dict], data: dict, budget: _ReadBudget) -> bool:
    """Mirror replacement limits using only the replayed rows in this snapshot."""
    if (run.recoveries >= effective.max_recoveries or run.visits >= effective.max_visits
            or run.result_events >= effective.max_events):
        return True
    try:
        require_generic_event_capacity(run.stored_events, resulting_state='running')
    except GenericStorageCapacityError:
        return True

    # result_counters attributes a control to the node of its new visit.
    budget.work(len(visits))
    budget.reserve(256 + 128 * len(visits))
    attempts = {v['id'] for v in visits if v['node_id'] == node.id}
    recoveries = 0
    for control in data['workflow_seq_controls']:
        budget.step()
        if control['run_id'] == run.id and control['new_visit_id'] in attempts:
            recoveries += 1
    revisions = 0
    for counter in data['workflow_seq_node_counters']:
        budget.step()
        if counter['run_id'] == run.id and counter['node_id'] == node.id:
            revisions = counter['revisions']
            break
    # A zero ceiling disables returns, but still allows recovery at revision zero.
    return (len(attempts) >= node.limits.attempts or recoveries >= node.limits.recoveries
            or not (revisions < ceiling or ceiling == 0 and revisions == 0))


def present(conn, data: dict, row: dict, run: Any, compiled: Any, start: Any,
            visits: list[dict], events: list[dict], budget: _ReadBudget) -> Presentation:
    from runtime.workflows.sequential_business_hold import generic_callback_bytes

    generic = row['engine_version'] == 2
    nodes = {n.id: n for n in compiled.definition.nodes}
    budget.work(len(nodes) + len(events) + len(visits))
    name, labels = _pinned_labels(compiled)
    custom = compiled.pin.identity.startswith('org/')
    titles = {label.node_id: label.title for label in labels} if custom else {}
    choices = {(label.node_id, c.token): c.label for label in labels for c in label.choices} if custom else {}
    refs = {key: NodeRef(node_id=key, role=n.role, title=titles.get(key)) for key, n in nodes.items()}
    held_id = cause = reason = next_owner = action = recovery = target = None
    used = {}
    limits = {}
    if generic:
        original = GenericLimits.model_validate(_decode(row['original_limits_bytes'], budget))
        effective = generic_limits(compiled, original, start.lower_limits)
        limits = dict(effective.node_revisions)
        used = {edge.node: 0 for node in nodes.values() for _, edge in node.outcomes
                if isinstance(edge, GenericNextEdge) and edge.consume_counter == 'node_revisions'}
        if run.hold:
            held_id, cause = run.hold.visit_id, run.hold.cause
            target = return_limit_target(conn, row, compiled, visits, events, limits, budget)
            if cause == 'revision_limit_exhausted' or target is not None:
                recovery = 'return-limit'
            elif _exhausted(run, nodes[run.hold.node_id], effective, limits[run.hold.node_id],
                            visits, data, budget):
                recovery = 'exhausted'
            else:
                recovery = 'qualified'
    elif run.state == 'held':
        recovery = 'historical'
        held_id = run.active_visit_id or next((v['id'] for v in reversed(visits) if v['selected']), None)
        for item in data['workflow_seq_evidence']:
            budget.step()
            if item['run_id'] == run.id and item['kind'] == 'observation' and item['visit_id'] == held_id:
                value = _decode(item['evidence_bytes'], budget)
                cause, next_owner, action = value['cause'], value['next_owner'], value['action']
                break

    predecessors = {v['predecessor_event_id'] for v in visits}
    advanced = {e['source_visit_id'] for e in events if e['kind'] == 'transition' and e['id'] in predecessors}
    refused = {e['source_visit_id']: e['source_result_id'] for e in events
               if generic and e['kind'] == 'held' and e['source_result_id'] is not None
               and _decode(e['event_bytes'], budget)['cause'] == 'revision_limit_exhausted'}
    attempts = {}
    path, returns = [], []
    current = stopped = fixing = None
    earlier = len(visits) - 2 if len(visits) > 4 else 0
    previous = None
    for index, visit in enumerate(visits):
        budget.step()
        key, identity = visit['node_id'], visit['id']
        attempts[key] = attempts.get(key, 0) + 1
        result = None if visit['result_bytes'] is None else _parse(
            visit['result_bytes'], parse_generic_result if generic else parse_result, budget)
        outcome = result.outcome if result else None
        chosen = outcome
        if identity in refused:
            payload = generic_callback_bytes(conn, refused[identity], budget)
            _require(payload is not None, 'refused_return_missing')
            chosen = parse_generic_callback(payload[0], contract=nodes[key].output_contract.type).outcome
        edge = dict(nodes[key].outcomes).get(chosen)
        destination = None
        is_return = False
        if edge and edge.action == 'next':
            is_return = edge.consume_counter is not None
            destination = NodeDestination(node_id=edge.node, is_return=is_return)
            if is_return and identity in advanced:
                if generic:
                    used[edge.node] += 1
                if row['terminal_outcome'] == 'completed' or run.state == 'completed':
                    returns.append(Occurrence(node=refs[key], ordinal=visit['ordinal']))
        elif edge:
            destination = EndDestination(kind=edge.action)
        active, held = run.active_visit_id == identity, held_id == identity
        if active or held:
            position = Position(node=refs[key], ordinal=visit['ordinal'], attempt=attempts[key],
                                agent=visit['principal'])
            if active:
                current = position
                if previous and previous[1] == key:
                    fixing = previous[0]
            if held:
                stopped = position
        previous = (refs[key], edge.node) if is_return and identity in advanced else None
        if index >= earlier:
            path.append(Chip(node=refs[key], ordinal=visit['ordinal'], outcome=outcome,
                choice_label=choices.get((key, outcome)) if outcome != 'BLOCK' else None,
                destination=destination, state=visit['state'], current=active, held=held,
                return_not_started=is_return and visit['state'] in ('held', 'cancelled')))
        failed = index == len(visits)-1 and (row['terminal_outcome'] == 'failed' or run.state == 'failed')
        if held or failed:
            guarded = result and not generic and any(o.contract == 'guarded-repository-merge@1' for o in result.outputs)
            if result and result.findings and not guarded:
                reason = result.findings[0].text
            if failed and edge and edge.action == 'fail':
                cause = edge.code

    scope = next((line.strip() for line in start.request.split('\n') if line.strip()), None)
    return Presentation(run_id=run.id, workflow_name=name, scope=scope, state=run.state,
        terminal_outcome=row['terminal_outcome'], progress=row['progress'], visit_count=len(visits),
        earlier=earlier, path=tuple(path), current=current, stopped=stopped, fixing_from=fixing,
        returns=tuple(returns), cause=cause, reason=reason, owner=row['source_principal'],
        next_owner=next_owner, action=action, recovery=recovery, cancel_only_destination=target,
        counters=tuple(Counter(node=refs[k], used=used[k], limit=limits[k]) for k in nodes if k in used),
        cancellation=_cancellation(row, data, events, budget))
