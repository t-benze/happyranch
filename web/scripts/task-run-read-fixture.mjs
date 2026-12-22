/** Controlled HTTP stimuli for W09–13. The private schema cases independently check real projections. */
import { createHash } from 'node:crypto';

function example(d, task, org) {
  const r = d.run;
  const legacy = d.abi === '@1';
  const detail = legacy ? d.detail : { workflow_name: 'Coding', nodes: [], cancel_only_destination: null, latest_refusal: null, ...d };
  const history = legacy ? { format: d.format, org_slug: org, abi: d.abi, history_label: d.history_label, detail } : detail;
  const { id, run_number, display_id, definition_id, definition, settings_id, settings, tasks, state } = r;
  const binding = { run_id: id, run_number, display_id, definition_id, definition, settings_id, settings, tasks,
    abi: legacy ? '@1' : '@2', history_label: legacy ? 'historical_v1' : 'current_v2', direct: tasks.find(t => t.task_id === task),
    revision: createHash('sha256').update(JSON.stringify([org, task, history])).digest('hex') };
  const { visits, cancel_only_destination: target = null } = detail;
  const hold = legacy ? detail.holds[0] : r.hold;
  const node = node_id => ({ node_id, role: detail.assignments?.find(a => a.node_id === node_id)?.role ?? 'developer',
    title: detail.nodes?.find(n => n.node_id === node_id)?.title ?? null });
  const position = v => v ? { node: node(v.node_id), ordinal: v.ordinal, agent: (v.native ?? v).principal,
    attempt: visits.filter(w => w.node_id === v.node_id && w.ordinal <= v.ordinal).length } : null;
  const current = position(visits.find(v => v.id === r.active_visit_id));
  const stopped = position(visits.find(v => v.id === hold?.visit_id));
  const earlier = visits.length > 4 ? visits.length - 2 : 0;
  const path = visits.slice(earlier).map(v => ({
    node: node(v.node_id), ordinal: v.ordinal, state: v.state, outcome: v.outcome,
    choice_label: v.outcome === 'BLOCK' ? null : detail.nodes?.find(n => n.node_id === v.node_id)?.choices.find(c => c.token === v.outcome)?.label ?? null,
    destination: v.destination ?? null, current: current?.ordinal === v.ordinal, held: stopped?.ordinal === v.ordinal,
    return_not_started: !!v.destination?.is_return && ['cancelled', 'held'].includes(v.state),
  }));
  const previous = current && visits[current.ordinal - 2];
  const control = d.controls?.find(c => c.action === 'cancel');
  const native = d.native_cancellations?.find(c => c.kind === 'cancelled');
  const presentation = {
    run_id: id, workflow_name: detail.workflow_name ?? 'Coding', scope: detail.request.split('\n').map(s => s.trim()).find(Boolean) ?? null,
    state, terminal_outcome: r.terminal_outcome ?? null, progress: r.progress ?? null, visit_count: visits.length, earlier, path, current, stopped,
    fixing_from: previous?.destination?.is_return ? node(previous.node_id) : null,
    returns: r.terminal_outcome === 'completed' ? visits.filter(v => v.destination?.is_return && v.state === 'completed')
      .map(v => ({ node: node(v.node_id), ordinal: v.ordinal })) : [],
    cause: hold?.cause ?? null, reason: hold || r.terminal_outcome === 'failed' ? visits.at(-1).findings[0] ?? null : null,
    owner: r.initiator_agent_id ?? 's3_manager', next_owner: hold?.next_owner ?? null, action: hold?.action ?? null,
    recovery: !hold ? null : legacy ? 'historical' : target || hold.cause === 'revision_limit_exhausted' ? 'return-limit'
      : JSON.parse(detail.definition_json).limits.max_recoveries === 0 ? 'exhausted' : 'qualified',
    cancel_only_destination: target, counters: (detail.return_counters ?? []).map(c => ({ node: node(c.node_id), used: c.used, limit: c.limit })),
    cancellation: control ? { origin: 'control', actor: control.actor_principal } : native ? { origin: native.origin, actor: null } : null,
  };
  return { binding, presentation, history };
}

export function taskResponse(details, org, task, suffix, firstOnly = false) {
  const list = details.filter(d => d.run.tasks.some(t => t.task_id === task)).map(d => example(d, task, org));
  const address = { org_slug: org, task_id: task };
  if (suffix === '/sequential-workflows/summaries') {
    const entries = list.map(({ binding, presentation }) => ({ binding, presentation }))
      .sort((a, b) => a.binding.run_id < b.binding.run_id ? -1 : 1);
    const more = firstOnly && entries.length > 1;
    const next_cursor = more ? Buffer.from(JSON.stringify({ after: entries[0].binding.run_id, kind: 'task', org, task, v: 1 })).toString('base64url') : null;
    return { format: 'task-workflow-summaries@1', ...address, storage: 'readable', entries: more ? entries.slice(0, 1) : entries, next_cursor };
  }
  const selected = list.find(e => suffix === '/sequential-workflows/runs/' + e.binding.run_id);
  if (selected) return { format: 'task-workflow-history@1', ...address, binding: selected.binding, history: selected.history };
}
