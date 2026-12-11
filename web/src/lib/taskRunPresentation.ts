/** Accepted read facts only. Attempt counts are per-node visits, never assignment
 * generations or content epochs; earlier visits are never replaced. */
import type { GenericSequentialRunDetail, SequentialRunDetail } from './api/workflowSequential';
import type { TaskWorkflowPresentation, TaskRecallNode } from './api/types';
import { parseSetupDefinition, type SetupDefView } from './workflowSequentialView';

export interface RunStep {
  key: string; nodeId: string; role: string; attempt: number;
  taskId: string | null; agent: string | null; state: string; outcome: string | null;
  current: boolean; held: boolean;
}
export interface TaskRunView {
  steps: RunStep[]; definition: SetupDefView | null; position: number | null;
  sourceId: string | null; sourceAgent: string | null; heldCause: string | null; failureCause: string | null;
  historical: boolean; legacyHold: SequentialRunDetail['holds'][number] | null;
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
      current: detail.run.active_visit_id === v.id, held: detail.run.state === 'held' && heldId === v.id };
  });
  for (const n of definition?.nodes ?? []) {
    if (!counts.has(n.id)) steps.push({ key: `unreached:${n.id}`, nodeId: n.id, role: n.role, attempt: 0,
      taskId: null, agent: null, state: 'not_started', outcome: null, current: false, held: false });
  }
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
  return { failureCause, steps, definition, historical: !generic, legacyHold, position: index >= 0 ? index + 1 : null,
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
