/** Accepted read facts only. Attempt counts are per-node visits, never assignment
 * generations or content epochs; earlier visits are never replaced. */
import type { GenericSequentialRunDetail, GenericVisitDestination, SequentialRunDetail } from './api/workflowSequential';
import type { TaskWorkflowPresentation, TaskRecallNode } from './api/types';
import { parseSetupDefinition, type SetupDefView } from './workflowSequentialView';

export interface RunStep {
  key: string; nodeId: string; role: string; attempt: number;
  taskId: string | null; agent: string | null; state: string; outcome: string | null;
  current: boolean; held: boolean;
  /** THR-424 P1 server facts, null when the daemon does not send them; never re-derived here. */
  findings: string[]; destination: GenericVisitDestination | null; revision: number | null;
}
export interface ReturnCounter { nodeId: string; role: string; used: number; limit: number }
export interface RunCancellation { by: string | null; origin: 'control' | 'founder_cancel' | 'source_terminal' }
export interface TaskRunView {
  steps: RunStep[]; definition: SetupDefView | null; position: number | null;
  sourceId: string | null; sourceAgent: string | null; heldCause: string | null; failureCause: string | null;
  historical: boolean; legacyHold: SequentialRunDetail['holds'][number] | null;
  /** Recorded visits only (no unreached placeholders), in time order. */
  visits: RunStep[]; returnCounters: ReturnCounter[] | null; cancellation: RunCancellation | null; scope: string | null;
}
export function taskRunView(detail: GenericSequentialRunDetail | SequentialRunDetail, definitionText?: string, definitionOverride?: SetupDefView): TaskRunView {
  const generic = detail.format === 'workflow-sequential-run-view@2';
  const definition = definitionOverride ?? parseSetupDefinition(generic ? detail.definition_json : definitionText ?? '');
  const counts = new Map<string, number>();
  const ordered = [...detail.visits].sort((a, b) => a.ordinal - b.ordinal);
  const heldId = generic ? detail.run.hold?.visit_id : detail.run.state === 'held'
    ? detail.run.active_visit_id ?? [...ordered].reverse().find(v => v.selected)?.id : null;
  const steps: RunStep[] = ordered.map(v => {
    const attempt = (counts.get(v.node_id) ?? 0) + 1;
    counts.set(v.node_id, attempt);
    const native = 'native' in v ? v.native : v;
    const assignment = generic && 'assignment_id' in v ? detail.assignments.find(a => a.id === v.assignment_id) : null;
    return { key: v.id, nodeId: v.node_id, role: assignment?.role ?? definition?.nodes.find(n => n.id === v.node_id)?.role ?? v.node_id,
      attempt, taskId: native.task_id, agent: native.principal, state: v.state, outcome: v.outcome,
      current: detail.run.active_visit_id === v.id, held: detail.run.state === 'held' && heldId === v.id,
      findings: v.findings, destination: 'destination' in v && v.destination ? v.destination : null,
      revision: 'revision' in v && typeof v.revision === 'number' ? v.revision : null };
  });
  const visits = [...steps];
  for (const n of definition?.nodes ?? []) {
    if (!counts.has(n.id)) steps.push({ key: `unreached:${n.id}`, nodeId: n.id, role: n.role, attempt: 0,
      taskId: null, agent: null, state: 'not_started', outcome: null, current: false, held: false, findings: [], destination: null, revision: null });
  }
  const roleOf = (nodeId: string) => definition?.nodes.find(n => n.id === nodeId)?.role ?? nodeId;
  const returnCounters = generic && Array.isArray(detail.return_counters)
    ? detail.return_counters.map(c => ({ nodeId: c.node_id, role: roleOf(c.node_id), used: c.used, limit: c.limit })) : null;
  const cancelled = generic ? detail.run.terminal_outcome === 'cancelled' || detail.run.progress === 'cancelling' : detail.run.state === 'cancelled';
  const control = generic ? detail.controls.find(c => c.action === 'cancel') : undefined;
  const native = generic ? detail.native_cancellations.find(c => c.kind === 'cancelled') : undefined;
  const cancellation: RunCancellation | null = !cancelled ? null : control ? { by: control.actor_principal, origin: 'control' }
    : native ? { by: null, origin: native.origin } : { by: null, origin: 'control' };
  const scope = generic ? detail.request.split('\n').map(line => line.trim()).find(Boolean) ?? null : null;
  const stopped = steps.find(s => s.held || s.current);
  const last = steps.filter(s => s.taskId).at(-1);
  const terminal = generic ? detail.run.state === 'finished' : ['completed', 'failed', 'cancelled'].includes(detail.run.state);
  const finalNode = definition?.nodes.at(-1);
  // Only an actually completed last declared step justifies full terminal progress.
  const finalCompleted = last?.nodeId === finalNode?.id && last?.state === 'completed';
  const node = terminal ? finalCompleted ? last?.nodeId : null : stopped?.nodeId;
  const index = definition?.nodes.findIndex(n => n.id === node) ?? -1;
  const lastVisit = ordered.at(-1);
  const edge = definition?.nodes.find(n => n.id === lastVisit?.node_id)?.outcomes.find(o => o.outcome === lastVisit?.outcome)?.edge;
  const failureCause = lastVisit?.findings[0] ?? (edge?.action === 'fail' ? edge.code : null);
  const legacyHold = !generic && detail.run.state === 'held' ? detail.holds.find(h => h.visit_id === heldId) ?? null : null;
  return { failureCause, steps, visits, returnCounters, cancellation, scope, definition, historical: !generic, legacyHold, position: index >= 0 ? index + 1 : null,
    sourceId: generic ? detail.run.initiator_task_id : detail.run.tasks.find(t => t.relationship === 'source')?.task_id ?? null,
    sourceAgent: generic ? detail.run.initiator_agent_id : null,
    heldCause: generic ? detail.run.hold?.cause ?? null : legacyHold?.cause ?? null };
}

/** Whitelist the classified snapshot, hide carrier nodes and optionally promote
 * their plain step children for unavailable workflow reads. Never mutate recall. */
export function presentTaskTree(node: TaskRecallNode, presentation: TaskWorkflowPresentation, includeSteps: boolean): TaskRecallNode {
  const known = new Set(presentation.task_ids);
  const carriers = new Set(presentation.carrier_task_ids);
  const steps = new Set(presentation.step_task_ids);
  function children(nodes: TaskRecallNode[]): TaskRecallNode[] {
    return nodes.flatMap(n => {
      if (!known.has(n.task_id)) return [];
      if (carriers.has(n.task_id)) return includeSteps ? children(n.children) : [];
      if (!includeSteps && steps.has(n.task_id)) return [];
      return [{ ...n, children: children(n.children) }];
    });
  }
  return { ...node, children: children(node.children) };
}

/** Hide native carrier references in expandable structured event payloads.
 * Authored prose is kept verbatim. This does not change the underlying event. */
export function presentEventPayload(value: unknown, hiddenTaskIds: ReadonlySet<string>): unknown {
  if (typeof value === 'string') return hiddenTaskIds.has(value) ? undefined : value;
  if (Array.isArray(value)) return value.map(v => presentEventPayload(v, hiddenTaskIds)).filter(v => v !== undefined);
  if (value && typeof value === 'object') {
    const object = value as Record<string, unknown>;
    if (typeof object.task_id === 'string' && hiddenTaskIds.has(object.task_id)) return undefined;
    return Object.fromEntries(Object.entries(object).filter(([key]) => key !== 'carrier_task_id').flatMap(([key, v]) => {
      const shown = presentEventPayload(v, hiddenTaskIds);
      return shown === undefined ? [] : [[key, shown]];
    }));
  }
  return value;
}

/** THR-424 P8: one Subtasks list. Each item is a shown recall row or a run placed where its carrier task
 * sits in the raw recall children. Runs whose carrier is not in recall (historical @1, truncated recall) go
 * after the other items by run number. Each run appears once; `shown` keeps presentTaskTree's filtering. */
export interface PlaceableRun<R> { id: string; runNumber: number; carrierIds: string[]; entry: R }
export type SubtaskSlot<R> = { kind: 'node'; node: TaskRecallNode } | { kind: 'run'; run: PlaceableRun<R> };
export function placeSubtaskSlots<R>(raw: TaskRecallNode[], shown: TaskRecallNode[], runs: PlaceableRun<R>[]): SubtaskSlot<R>[] {
  const shownById = new Map(shown.map(n => [n.task_id, n]));
  const byCarrier = new Map<string, PlaceableRun<R>>();
  for (const run of runs) for (const id of run.carrierIds) if (!byCarrier.has(id)) byCarrier.set(id, run);
  const slots: SubtaskSlot<R>[] = [];
  const placedRuns = new Set<string>(), placedNodes = new Set<string>();
  const visit = (node: TaskRecallNode): void => {
    const run = byCarrier.get(node.task_id);
    if (run && !placedRuns.has(run.id)) { placedRuns.add(run.id); slots.push({ kind: 'run', run }); }
    const own = shownById.get(node.task_id);
    if (own && !placedNodes.has(own.task_id)) { placedNodes.add(own.task_id); slots.push({ kind: 'node', node: own }); return; }
    // A hidden carrier may have promoted step rows (unavailable workflow read): keep them in its place.
    for (const child of node.children) visit(child);
  };
  for (const node of raw) visit(node);
  for (const node of shown) if (!placedNodes.has(node.task_id)) slots.push({ kind: 'node', node });
  const rest = runs.filter(run => !placedRuns.has(run.id)).sort((a, b) => a.runNumber - b.runNumber);
  for (const run of rest) slots.push({ kind: 'run', run });
  return slots;
}
