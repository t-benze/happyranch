import { getTaskRunSummaries, getTaskRunHistory, getSequentialDefinition,
  type GenericHoldCause, type TaskRunBinding, type TaskRunSummary, type TaskRunPresentation } from './api/workflowSequential';
import { taskRunView } from './taskRunPresentation';

function requireFact(ok: unknown): asserts ok {
  if (!ok) throw new Error('invalid_task_workflow_read');
}
function exact(value: unknown, names: string) {
  requireFact(value && typeof value === 'object' && !Array.isArray(value));
  const keys = names.split(' ');
  requireFact(Object.keys(value).length === keys.length && keys.every(k => Object.hasOwn(value, k)));
}
function equal(a: unknown, b: unknown): boolean {
  if (Object.is(a, b)) return true;
  if (!a || !b || typeof a !== 'object' || typeof b !== 'object' || Array.isArray(a) !== Array.isArray(b)) return false;
  return Object.keys(a).length === Object.keys(b).length && Object.entries(a).every(([k, v]) =>
    Object.hasOwn(b, k) && equal(v, (b as Record<string, unknown>)[k]));
}
const text = (v: unknown) => typeof v === 'string' && v.length > 0;
const nullable = (v: unknown) => v === null || typeof v === 'string';
const token = (v: string) => text(v) && /^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,127}$/.test(v);
const digest = (v: string) => text(v) && /^[0-9a-f]{64}$/.test(v);
const count = (v: number) => Number.isSafeInteger(v) && v >= 0;

function binding(b: TaskRunBinding, task: string) {
  exact(b, 'run_id run_number display_id definition_id settings_id settings tasks direct revision abi history_label definition');
  requireFact(token(b.run_id) && count(b.run_number) && b.run_number > 0 && b.display_id === `RUN-${b.run_number}` &&
    digest(b.revision) && text(b.definition_id) && text(b.settings_id));
  requireFact(b.abi === '@1' && b.history_label === 'historical_v1' || b.abi === '@2' && b.history_label === 'current_v2');
  exact(b.settings, 'generation snapshot_digest');
  requireFact(count(b.settings.generation) && b.settings.generation > 0 && digest(b.settings.snapshot_digest));
  const pin = b.definition;
  exact(pin, 'identity version definition_digest source_digest compiler validator interpreter capabilities');
  requireFact(text(pin.identity) && count(pin.version) && pin.version > 0 && digest(pin.definition_digest) && digest(pin.source_digest));
  for (const key of ['compiler', 'validator', 'interpreter', 'capabilities'] as const)
    requireFact(pin[key] === `workflow-sequential-${key}${b.abi}`);
  requireFact(Array.isArray(b.tasks) && b.tasks.length >= 3 && new Set(b.tasks.map(l => l.task_id)).size === b.tasks.length);
  const visits = new Set<string>();
  for (const [i, link] of b.tasks.entries()) {
    exact(link, 'task_id relationship visit_id');
    requireFact(text(link.task_id) && link.relationship === (i === 0 ? 'source' : i === 1 ? 'carrier' : 'visit'));
    if (i < 2) requireFact(link.visit_id === null);
    else {
      requireFact(link.visit_id && token(link.visit_id) && !visits.has(link.visit_id));
      visits.add(link.visit_id);
    }
  }
  requireFact(b.direct && equal(b.direct, b.tasks.find(l => l.task_id === task)));
}

type NodeRef = NonNullable<TaskRunPresentation['fixing_from']>;
function node(n: NodeRef) {
  exact(n, 'node_id role title');
  requireFact(text(n.node_id) && text(n.role) && nullable(n.title));
}
const visitStates = new Set(['queued', 'running', 'waiting', 'held', 'completed', 'failed', 'cancelled']);
const holdCauses = new Set<string>([
  'missing_callback', 'task_blocked_after_clean_exit', 'task_failed_after_clean_exit',
  'task_failed_without_result', 'task_timed_out_without_result', 'task_failed_after_result',
  'task_timed_out_after_result', 'result_bad_shape', 'result_too_large', 'unknown_outcome',
  'assignee_unavailable', 'launch_refused', 'history_allowance_exhausted', 'revision_limit_exhausted',
  'declared_edge', 'undeclared_outcome', 'limit_exhausted', 'settlement_unverified', 'output_evidence_mismatch',
  'exhausted', 'required_input_unavailable', 'terminal_evidence_unavailable',
] satisfies GenericHoldCause[]);

function presentation(p: TaskRunPresentation, b: TaskRunBinding) {
  exact(p, 'run_id workflow_name scope state terminal_outcome progress visit_count earlier path current stopped fixing_from returns cause reason owner next_owner action recovery cancel_only_destination counters cancellation');
  requireFact(p.run_id === b.run_id && text(p.workflow_name) && text(p.owner) &&
    [p.scope, p.cause, p.reason, p.action, p.next_owner, p.cancel_only_destination].every(nullable) &&
    (p.scope === null || p.scope.trim() === p.scope && !p.scope.includes('\n')));
  requireFact(b.abi === '@1'
    ? ['active', 'held', 'completed', 'failed', 'cancelled'].includes(p.state) && p.progress === null && p.terminal_outcome === null
    : ['running', 'held', 'finished'].includes(p.state) && [null, 'completed', 'failed', 'cancelled'].includes(p.terminal_outcome)
      && (p.state === 'finished') === (p.terminal_outcome !== null)
      && (p.state === 'running') === (p.progress !== null)
      && [null, 'queued', 'executing', 'result_pending_settlement', 'cancelling'].includes(p.progress));
  requireFact([null, 'qualified', 'exhausted', 'return-limit', 'historical'].includes(p.recovery));
  const size = b.tasks.length - 2;
  const held = p.state === 'held';
  // Historical holds keep the active pointer. Current holds clear it.
  const active = b.abi === '@1' ? p.state === 'active' || held : p.state === 'running';
  requireFact((p.current !== null) === active && (p.stopped !== null) === held &&
    (p.recovery !== null) === held && (p.recovery === 'historical') === (held && b.abi === '@1'));
  if (held && b.abi === '@2') requireFact(p.cause !== null && holdCauses.has(p.cause));
  if (held && b.abi === '@1') requireFact(equal(p.current, p.stopped));
  requireFact(p.visit_count === size && p.earlier === (size > 4 ? size - 2 : 0)
    && Array.isArray(p.path) && p.path.length === size - p.earlier);
  for (const [i, c] of p.path.entries()) {
    exact(c, 'node ordinal outcome choice_label destination state current held return_not_started');
    node(c.node);
    requireFact(c.ordinal === p.earlier + i + 1 && visitStates.has(c.state) && nullable(c.outcome) && nullable(c.choice_label)
      && [c.current, c.held, c.return_not_started].every(v => typeof v === 'boolean'));
    requireFact(c.current === (active && c.ordinal === size) && c.held === (held && c.ordinal === size));
    requireFact(['queued', 'running', 'waiting'].includes(c.state) === (c.current && !c.held));
    if (c.held) requireFact(c.state === 'held' || b.abi === '@2' && c.state === 'cancelled');
    if (c.destination !== null) {
      const d = c.destination;
      exact(d, d.kind === 'node' ? 'kind node_id is_return' : 'kind');
      requireFact(d.kind === 'node' ? text(d.node_id) && typeof d.is_return === 'boolean' : ['hold', 'terminal', 'fail'].includes(d.kind));
    }
  }
  if (p.fixing_from !== null) node(p.fixing_from);
  for (const position of [p.current, p.stopped]) {
    if (position === null) continue;
    exact(position, 'node ordinal attempt agent');
    node(position.node);
    requireFact(text(position.agent) && position.ordinal === size && equal(position.node, p.path.at(-1)?.node)
      && count(position.attempt) && position.attempt > 0 && position.attempt <= position.ordinal);
  }
  requireFact(Array.isArray(p.returns) && Array.isArray(p.counters));
  for (const item of p.returns) {
    exact(item, 'node ordinal');
    node(item.node);
    requireFact(count(item.ordinal) && item.ordinal > 0 && item.ordinal < size);
  }
  for (const c of p.counters) {
    exact(c, 'node used limit');
    node(c.node);
    requireFact(count(c.used) && count(c.limit) && c.used <= c.limit);
  }
  if (p.cancellation !== null) {
    exact(p.cancellation, 'origin actor');
    requireFact(['control', 'founder_cancel', 'source_terminal'].includes(p.cancellation.origin) && nullable(p.cancellation.actor));
  }
}

function cursorFor(org: string, task: string, after: string) {
  const bytes = new TextEncoder().encode(JSON.stringify({ after, kind: 'task', org, task, v: 1 }));
  return btoa(String.fromCharCode(...bytes)).replaceAll('+', '-').replaceAll('/', '_').replace(/=+$/, '');
}

/** Expose only a complete drain. On transport loss the caller checks the accepted prefix before retention. */
export async function taskSummaries(slug: string, task: string, signal: AbortSignal, entries: TaskRunSummary[]) {
  const numbers = new Set<number>();
  let after = '';
  let cursor: string | undefined;
  for (;;) {
    signal.throwIfAborted();
    const page = await getTaskRunSummaries(slug, task, signal, cursor);
    exact(page, 'format org_slug task_id storage entries next_cursor');
    requireFact(page.format === 'task-workflow-summaries@1' && page.org_slug === slug && page.task_id === task);
    requireFact(Array.isArray(page.entries) && page.entries.length <= 32 && (page.storage === 'readable' ||
      page.storage === 'absent' && !cursor && !page.entries.length && page.next_cursor === null));
    for (const entry of page.entries) {
      exact(entry, 'binding presentation');
      const b = entry.binding;
      binding(b, task);
      presentation(entry.presentation, b);
      requireFact(b.run_id > after && !numbers.has(b.run_number));
      numbers.add(b.run_number);
      after = b.run_id;
      entries.push(entry);
    }
    if (page.next_cursor === null) return entries;
    requireFact(page.entries.length && text(page.next_cursor) && page.next_cursor.length <= 2048 &&
      page.next_cursor === cursorFor(slug, task, after));
    cursor = page.next_cursor;
  }
}
export function matchesPrefix(previous: TaskRunSummary[], prefix: TaskRunSummary[]) {
  return previous.length > prefix.length && prefix.every((entry, i) => equal(previous[i], entry));
}

export class TaskBindingChanged extends Error {}

export async function taskHistory(slug: string, task: string, entry: TaskRunSummary, signal: AbortSignal) {
  const { binding: b, presentation: p } = entry;
  const page = await getTaskRunHistory(slug, task, b.run_id, signal);
  exact(page, 'format org_slug task_id binding history');
  requireFact(page.format === 'task-workflow-history@1' && page.org_slug === slug && page.task_id === task);
  if (!equal(page.binding, b)) throw new TaskBindingChanged();
  const h = page.history;
  requireFact(h.org_slug === slug);
  let definition: string | undefined;
  if (h.format === 'workflow-sequential-history-view@2') {
    exact(h, 'format org_slug abi history_label detail');
    requireFact(b.abi === '@1' && h.abi === b.abi && h.history_label === b.history_label && h.detail.format === 'workflow-sequential-run-view@1');
    exact(h.detail.run, 'id run_number display_id definition_id definition settings_id settings state active_visit_id counters tasks');
    exact(h.detail, 'format run request bindings inputs holds limits effective_limits reducer_counters visits outputs');
  } else {
    exact(h, 'format org_slug workflow_name nodes cancel_only_destination run definition_json request inputs assignments visits return_counters controls native_cancellations latest_refusal outputs');
    exact(h.run, 'abi history_label id run_number display_id definition_id definition settings_id settings initiator_task_id initiator_agent_id state terminal_outcome progress active_visit_id hold visits result_events stored_events recoveries tasks');
    requireFact(b.abi === '@2' && h.format === 'workflow-sequential-run-view@2' && h.run.abi === b.abi &&
      h.run.history_label === b.history_label && h.run.initiator_task_id === b.tasks[0]?.task_id && h.run.initiator_agent_id === p.owner &&
      h.run.progress === p.progress && h.run.terminal_outcome === p.terminal_outcome && h.run.visits === p.visit_count &&
      h.workflow_name === p.workflow_name && h.cancel_only_destination === p.cancel_only_destination);
    const hold = h.run.hold;
    if (p.stopped === null) requireFact(hold === null);
    else {
      requireFact(hold);
      exact(hold, 'event_id node_id visit_id cause');
      requireFact(text(hold.event_id) && hold.node_id === p.stopped.node.node_id &&
        hold.visit_id === b.tasks[p.stopped.ordinal + 1]?.visit_id && hold.cause === p.cause);
    }
  }
  const detail = h.format === 'workflow-sequential-history-view@2' ? h.detail : h;
  const { run, visits } = detail;
  requireFact(detail.request.split('\n').map(line => line.trim()).find(Boolean) === (p.scope ?? undefined));
  requireFact(run.active_visit_id === (p.current ? b.tasks[p.current.ordinal + 1]?.visit_id : null));
  requireFact(run.id === b.run_id && run.state === p.state && run.run_number === b.run_number && run.display_id === b.display_id &&
    run.definition_id === b.definition_id && run.settings_id === b.settings_id && equal(run.definition, b.definition) &&
    equal(run.settings, b.settings) && equal(run.tasks, b.tasks) && Array.isArray(visits) && visits.length === p.visit_count);
  for (const [i, visit] of visits.entries()) {
    requireFact(visit.selected === (visit.id === run.active_visit_id));
    if (b.abi === '@2') {
      exact(visit, 'id node_id ordinal state selected assignment_id assignment_generation native accepted_result_id outcome destination revision findings content_provenance');
      requireFact('native' in visit && visit.content_provenance === 'agent_reported' && count(visit.revision));
      exact(visit.native, 'kind task_id principal session_id result_id terminal_digest outer_digest');
      requireFact(visit.native.kind === 'engine_authenticated');
    } else exact(visit, 'id node_id ordinal epoch task_id principal state selected outcome findings');
    const native = 'native' in visit ? visit.native : visit;
    const link = b.tasks[i + 2];
    requireFact(visit.ordinal === i + 1 && visit.id === link?.visit_id && native.task_id === link.task_id && text(native.principal) &&
      text(visit.node_id) && visitStates.has(visit.state) && nullable(visit.outcome) && Array.isArray(visit.findings) && visit.findings.every(text));
    const chip = p.path[i - p.earlier];
    if (chip) requireFact(chip.node.node_id === visit.node_id && chip.state === visit.state && chip.outcome === visit.outcome);
    if ('assignment_id' in visit && detail.format === 'workflow-sequential-run-view@2') {
      if (chip) requireFact(equal(chip.destination, visit.destination));
      const a = detail.assignments.find(x => x.id === visit.assignment_id);
      requireFact(a && a.generation === visit.assignment_generation && a.node_id === visit.node_id && a.principal === native.principal);
    }
  }
  if (b.abi === '@1') {
    signal.throwIfAborted();
    const pinned = await getSequentialDefinition(slug, b.definition_id, signal);
    requireFact(pinned.id === b.definition_id && equal(pinned.pin, b.definition));
    definition = pinned.definition_json;
  }
  const view = taskRunView(detail, definition);
  requireFact(view.definition && view.sourceId === b.tasks[0]?.task_id);
  for (const item of [p.current, p.stopped]) {
    if (item === null) continue;
    const step = view.visits[item.ordinal - 1];
    requireFact(step && step.nodeId === item.node.node_id && step.attempt === item.attempt && step.agent === item.agent);
  }
  return { view, detail };
}
