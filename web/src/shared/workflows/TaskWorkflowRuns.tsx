import { useId, useState } from 'react';
import { Link } from 'react-router-dom';
import { ChevronDown, ChevronRight, CircleAlert } from 'lucide-react';
import { Button } from '@/design-system/primitives/Button';
import { useTranslation } from '@/hooks/i18n';
import { useTask } from '@/hooks/tasks';
import { useSequentialRunV2, useSequentialDefinition } from '@/hooks/workflows';
import type { TaskRecallNode } from '@/lib/api/types';
import type { SequentialRunLinkV2, GenericHoldCause } from '@/lib/api/workflowSequential';
import { taskRunView } from '@/lib/taskRunPresentation';
import { IdentityName } from '@/shared/identities/IdentityName';
import { HOLD_CAUSE, isProjectionUnavailable, Pill } from './SequentialTaskBanner';
import { useRecordedToken } from './SequentialRunPresentation';
import { WorkflowRunSteps, useWorkflowRoleLabel } from './WorkflowRunSteps';

function useWorkflowName() {
  const { t } = useTranslation();
  return (pin: { identity: string; version: number }) => pin.identity === 'release/happyranch/coding'
    ? t('taskRuns.codingName', { version: pin.version }) : pin.identity === 'release/happyranch/draft-review'
      ? t('taskRuns.draftName') : t('seqwf.versionLink', pin);
}
export function useTaskRunView(runId: string) {
  const query = useSequentialRunV2(runId);
  const accepted = !query.isError && query.data && !isProjectionUnavailable(query.data) ? query.data : null;
  const detail = accepted?.format === 'workflow-sequential-history-view@2' ? accepted.detail : accepted;
  const definition = useSequentialDefinition(detail?.format === 'workflow-sequential-run-view@1' ? detail.run.definition_id : '');
  const readUnavailable = query.isError || isProjectionUnavailable(query.data) ||
    detail?.format === 'workflow-sequential-run-view@1' && definition.isError;
  const loading = !readUnavailable && (!detail || detail.format === 'workflow-sequential-run-view@1' && !definition.data);
  const parsed = !readUnavailable && !loading && detail ? taskRunView(detail, definition.data?.definition_json) : null;
  const unavailable = readUnavailable || !!parsed && !parsed.definition;
  const view = unavailable ? null : parsed;
  const retry = () => { void query.refetch(); if (detail?.format === 'workflow-sequential-run-view@1') void definition.refetch(); };
  return { query, detail: view ? detail : null, view, unavailable, loading, definition, retry };
}
export function WorkflowUnavailable({ retry }: { retry: () => unknown }): JSX.Element {
  const { t } = useTranslation();
  return <div role="status" className="border-border-default bg-attention-soft mt-3 flex min-w-0 flex-wrap items-center gap-2 rounded-md border p-3 text-sm">
    <CircleAlert size={16} aria-hidden="true" /><span>{t('taskRuns.unavailable')}</span>
    <Button variant="outline" className="min-h-11 min-w-11" onClick={() => void retry()}>{t('taskRuns.retry')}</Button>
  </div>;
}
export function WorkflowSkeleton(): JSX.Element {
  const { t } = useTranslation();
  return <div role="status" className="border-border-default mt-3 space-y-2 rounded-md border p-4">
    <span className="sr-only">{t('taskRuns.loading')}</span>
    <div className="bg-surface-sunken h-6 w-3/4 animate-pulse rounded-md" /><div className="bg-surface-sunken h-12 animate-pulse rounded-md" />
  </div>;
}
export function RunHeldBadge({ count }: { count: number }): JSX.Element | null {
  const { t } = useTranslation();
  return count ? <Pill tone="attention"><CircleAlert size={14} className="mr-1" aria-hidden="true" />{t(count === 1 ? 'taskRuns.heldOne' : 'taskRuns.heldMany', { count })}</Pill> : null;
}
export function TaskRunStatus({ run }: { run: NonNullable<ReturnType<typeof useTaskRunView>['detail']>['run'] }): JSX.Element {
  const { t } = useTranslation();
  const generic = 'terminal_outcome' in run;
  const cancelled = generic ? run.terminal_outcome === 'cancelled' : run.state === 'cancelled';
  const cancelling = generic && run.progress === 'cancelling';
  const finished = generic ? run.state === 'finished' : ['completed', 'failed'].includes(run.state);
  const failed = generic ? run.terminal_outcome === 'failed' : run.state === 'failed';
  const label = cancelled ? 'taskRuns.cancelled' : cancelling ? 'taskRuns.cancelling' : finished ? 'taskRuns.finished' : run.state === 'held' ? 'taskRuns.held' : 'taskRuns.running';
  const tone = run.state === 'held' ? 'attention' : failed ? 'danger' : finished || cancelled ? 'neutral' : 'info';
  return <span className="inline-flex flex-wrap items-center gap-1">
    <Pill tone={tone}><span className={tone === 'info' ? 'text-text-primary' : undefined}>{t(label)}</span></Pill>
    {finished && !cancelled && <Pill tone={failed ? 'danger' : 'positive'}>{t(failed ? 'taskRuns.failed' : 'taskRuns.completed')}</Pill>}
    {generic && !cancelling && run.progress && <span className="text-text-secondary text-xs">{t(run.progress === 'queued' ? 'taskRuns.queued' : run.progress === 'executing' ? 'taskRuns.executing' : 'taskRuns.finishing')}</span>}
  </span>;
}
export function HeldRunPanel({ view }: { view: NonNullable<ReturnType<typeof useTaskRunView>['view']> }): JSX.Element {
  const { t, render } = useTranslation();
  const roleLabel = useWorkflowRoleLabel();
  const recordedToken = useRecordedToken();
  const initiator = useTask(view.sourceId ?? '');
  const agent = view.sourceAgent ?? initiator.data?.assigned_agent;
  const stopped = view.steps.find(s => s.held);
  const causeKey = view.heldCause && HOLD_CAUSE[view.heldCause as GenericHoldCause];
  return <div className="bg-attention-soft border-border-default space-y-2 border-t px-4 py-3 text-sm wrap-anywhere">
    {view.heldCause && <p className="font-medium">{causeKey ? t(causeKey) : recordedToken(view.heldCause)}</p>}
    {stopped && <p>{t('taskRuns.stopped', { role: roleLabel(stopped.role) })}{stopped.agent && <> · <IdentityName canonicalId={stopped.agent} /></>}</p>}
    {agent && <p>{render('taskRuns.waiting', { agent: <IdentityName canonicalId={agent} /> })}</p>}
    {view.historical ? <div className="text-text-secondary space-y-1">
      {view.legacyHold && <>
        <p>{t('seqwf.hold.nextOwner')}: {recordedToken(view.legacyHold.next_owner)}</p>
        <p>{t('seqwf.hold.action')}: {recordedToken(view.legacyHold.action)}</p>
      </>}
      <p>{t('taskRuns.historicalRecovery')}</p>
    </div> : <p className="text-text-secondary">{t('taskRuns.recovery')}</p>}
  </div>;
}
export function TaskWorkflowRuns({ entries, base, paused, fallbackSteps }: { entries: SequentialRunLinkV2[]; base: string; paused: boolean; fallbackSteps: TaskRecallNode[] }): JSX.Element | null {
  const { t } = useTranslation();
  if (!entries.length) return null;
  return <section className="mt-6 min-w-0" aria-label={t('taskRuns.heading')}>
    <h2 className="text-text-secondary mb-3 text-xs font-semibold tracking-wider uppercase">{t('taskRuns.heading')}</h2>
    {paused && <p className="bg-info-soft mb-3 rounded-md p-3 text-sm">{t('taskRuns.paused')}</p>}
    <div className="space-y-4">{entries.map(entry => <RunGroup key={entry.abi === '@1' ? entry.run.id : entry.id} entry={entry} base={base} count={entries.length} fallbackSteps={fallbackSteps} />)}</div>
  </section>;
}
function RunGroup({ entry, base, count, fallbackSteps }: { entry: SequentialRunLinkV2; base: string; count: number; fallbackSteps: TaskRecallNode[] }): JSX.Element {
  const { t } = useTranslation();
  const workflowName = useWorkflowName();
  const summary = entry.abi === '@1' ? entry.run : entry;
  const loaded = useTaskRunView(summary.id);
  const terminal = summary.state === 'finished' || ['completed', 'failed', 'cancelled'].includes(summary.state);
  const [open, setExpanded] = useState(() => !terminal || count < 3);
  const id = useId();
  if (loaded.unavailable) {
    const ids = new Set(summary.tasks.filter(link => link.relationship === 'visit').map(link => link.task_id));
    const plain: TaskRecallNode[] = [];
    const pending = [...fallbackSteps];
    while (pending.length) { const node = pending.shift()!; if (ids.has(node.task_id)) plain.push(node); pending.push(...node.children); }
    return <div><WorkflowUnavailable retry={loaded.retry} /><WorkflowRunSteps base={base} steps={plain.map(node => ({ key: node.task_id, nodeId: '', role: t('taskRuns.stepTask'), attempt: 0, taskId: node.task_id, agent: node.assigned_agent ?? null, state: node.status, outcome: null, current: false, held: false }))} /></div>;
  }
  if (!loaded.detail || !loaded.view) return <WorkflowSkeleton />;
  const { run } = loaded.detail;
  const view = loaded.view;
  return <section aria-labelledby={`${id}-heading`} className={`bg-surface-raised min-w-0 overflow-hidden rounded-lg border-l-4 border ${run.state === 'held' ? 'border-feedback-warning' : 'border-border-default border-l-accent-default'}`}>
    <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 px-3 py-2">
      <h3 id={`${id}-heading`} className="min-w-0 flex-1">
        <button type="button" aria-expanded={open} aria-controls={`${id}-steps`} onClick={() => setExpanded(!open)}
          className="text-text-primary flex min-h-11 w-full min-w-0 flex-wrap items-center gap-x-2 gap-y-1 rounded-sm text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-default">
          {open ? <ChevronDown size={16} aria-hidden="true" /> : <ChevronRight size={16} aria-hidden="true" />}
          <span className="shrink-0 font-mono font-semibold">{run.display_id}</span><span aria-hidden="true">·</span>
          <span className="min-w-0 break-words font-medium">{workflowName(run.definition)}</span>
          <TaskRunStatus run={run} />
          {view.position && <span className="text-text-secondary text-xs">{t('taskRuns.step', { position: view.position, total: view.definition!.nodes.length })}</span>}
        </button>
      </h3>
      <Link className="text-accent-text inline-flex min-h-11 min-w-11 items-center text-sm hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-default" to={`${base}/workflows/runs/${encodeURIComponent(run.id)}`}>{t('taskRuns.view')}</Link>
    </div>
    <p aria-live="polite" className="sr-only">{run.display_id} <TaskRunStatus run={run} /></p>
    {loaded.query.refreshFailed && <WorkflowUnavailable retry={() => loaded.query.refetch()} />}
    {('terminal_outcome' in run ? run.terminal_outcome === 'failed' : run.state === 'failed') && view.failureCause && <p className="text-status-abandoned border-border-default border-t px-4 py-3 text-sm wrap-anywhere">{view.failureCause}</p>}
    <div id={`${id}-steps`} hidden={!open}>
      {open && <>
        {run.state === 'held' && <HeldRunPanel view={view} />}
        <WorkflowRunSteps steps={view.steps} base={base} />
      </>}
    </div>
  </section>;
}
export function WorkflowStepContext({ runId, taskId, base }: { runId: string; taskId: string; base: string }): JSX.Element {
  const { t, render } = useTranslation();
  const workflowName = useWorkflowName();
  const roleLabel = useWorkflowRoleLabel();
  const loaded = useTaskRunView(runId);
  const sourceTask = useTask(loaded.view?.sourceId ?? '');
  if (loaded.unavailable) return <WorkflowUnavailable retry={loaded.retry} />;
  if (!loaded.view || !loaded.detail) return <WorkflowSkeleton />;
  const view = loaded.view;
  const step = view.steps.find(s => s.taskId === taskId);
  const run = loaded.detail.run;
  if (!view.sourceId || !step) return <WorkflowUnavailable retry={() => loaded.query.refetch()} />;
  const source = <Link className="text-id-task inline-flex min-h-11 min-w-0 items-center font-mono break-all hover:underline" to={`${base}/tasks/${encodeURIComponent(view.sourceId)}`}>{view.sourceId}<span className="ml-2 hidden max-w-64 truncate font-sans sm:inline" title={sourceTask.data?.brief}>{sourceTask.data?.brief.split('\n')[0]}</span></Link>;
  const runLink = <Link className="text-accent-text inline-flex min-h-11 shrink-0 items-center font-mono hover:underline" to={`${base}/workflows/runs/${encodeURIComponent(run.id)}`}>{run.display_id}</Link>;
  return <div className="mt-3 min-w-0 text-sm">
    <nav aria-label={t('taskRuns.breadcrumb')} className="flex min-w-0 flex-wrap items-center gap-x-2">
      {source}<span aria-hidden="true">›</span>{runLink}<span aria-hidden="true">›</span>
      <Link to={`${base}/tasks/${encodeURIComponent(taskId)}`} aria-current="page" className="inline-flex min-h-11 items-center break-words hover:underline">{roleLabel(step.role)}{<> ({t('taskRuns.attempt', { count: step.attempt })})</>}</Link>
    </nav>
    <p className="text-text-secondary flex flex-wrap items-center gap-x-1">{render('taskRuns.partOf', { run: runLink, workflow: workflowName(run.definition), task: source })}</p>
    <div className="mt-1"><span className="text-text-secondary mr-2">{t('seqwf.banner.runState')}</span><TaskRunStatus run={run} /></div>
  </div>;
}
