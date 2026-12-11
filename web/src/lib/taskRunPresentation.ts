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
  sourceId: string | null; sourceAgent: string | null; heldCause: string | null;
}
export function taskRunView(detail: GenericSequentialRunDetail | SequentialRunDetail, definitionText?: string, definitionOverride?: SetupDefView): TaskRunView {
  const generic = detail.format === 'workflow-sequential-run-view@2';
  const definition = definitionOverride ?? parseSetupDefinition(generic ? detail.definition_json : definitionText ?? '');
  const counts = new Map<string, number>();
  const ordered = [...detail.visits].sort((a, b) => a.ordinal - b.ordinal);
  const heldId = generic ? detail.run.hold?.visit_id : detail.run.state === 'held'
    ? detail.holds[0]?.visit_id ?? [...ordered].reverse().find(v => v.selected)?.id : null;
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
  return { steps, definition, position: index >= 0 ? index + 1 : null,
    sourceId: generic ? detail.run.initiator_task_id : detail.run.tasks.find(t => t.relationship === 'source')?.task_id ?? null,
    sourceAgent: generic ? detail.run.initiator_agent_id : null,
    heldCause: generic ? detail.run.hold?.cause ?? null : detail.run.state === 'held' ? detail.holds[0]?.cause ?? null : null };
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
