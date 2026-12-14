import { useCallback, useEffect, useId, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { Ban, ChevronDown, ChevronRight, CircleAlert, CircleCheck, CirclePause, CircleX, Clock } from 'lucide-react';
import { Button } from '@/design-system/primitives/Button';
import { useTranslation } from '@/hooks/i18n';
import { useTask } from '@/hooks/tasks';
import { useSequentialRunV2, useSequentialDefinition } from '@/hooks/workflows';
import type { TaskRecallNode } from '@/lib/api/types';
import type { SequentialRunLinkV2, GenericHoldCause } from '@/lib/api/workflowSequential';
import { taskRunView } from '@/lib/taskRunPresentation';
import { IdentityName } from '@/shared/identities/IdentityName';
import { HOLD_CAUSE, isProjectionUnavailable, Pill, PROGRESS } from './SequentialTaskBanner';
import { useRecordedToken } from './SequentialRunPresentation';
import { VisitHistory, WorkflowRunSteps, useWorkflowRoleLabel } from './WorkflowRunSteps';
import type { MessageKey } from '@/lib/i18n';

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
/** A failed read is never shown as zero runs. `task` = the task's run list, `run` = one run's history,
 * `stale` = a refresh failed and the last loaded run list is still shown. */
const UNAVAILABLE: Record<'task' | 'run' | 'stale', MessageKey> = { task: 'taskRuns.unavailableTask', run: 'taskRuns.unavailableRun', stale: 'taskRuns.unavailableStale' };
export function WorkflowUnavailable({ retry, scope = 'task' }: { retry: () => unknown; scope?: 'task' | 'run' | 'stale' }): JSX.Element {
  const { t } = useTranslation();
  return <div role="status" className="border-border-default bg-attention-soft mt-3 flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2 rounded-md border p-3 text-sm">
    <CircleAlert size={16} className="text-attention-text shrink-0" aria-hidden="true" />
    <p className="min-w-0 flex-1 wrap-anywhere"><strong>{t('taskRuns.unavailableTitle')}</strong> <span className="sr-only">· </span>{t(UNAVAILABLE[scope])}</p>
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
const isTerminal = (entry: SequentialRunLinkV2) => {
  const summary = entry.abi === '@1' ? entry.run : entry;
  return summary.state === 'finished' || ['completed', 'failed', 'cancelled'].includes(summary.state);
};
const entryId = (entry: SequentialRunLinkV2) => entry.abi === '@1' ? entry.run.id : entry.id;
/** THR-424 v4 task-page run cards: 0 / 1 / N runs keyed by run ID, each expandable on its own. */
/** `stale`: the latest refresh (any page) failed and `entries` are the last loaded results. An empty stale list
 * is shown as Unavailable, never as zero runs. Expand all / Collapse all acts only on cards whose history loaded;
 * an unavailable (fallback) card has no history to open, so it is hidden when no card can expand. */
export function TaskWorkflowRuns({ entries, base, paused, fallbackSteps, stale = false, retry }: { entries: SequentialRunLinkV2[]; base: string; paused: boolean; fallbackSteps: TaskRecallNode[]; stale?: boolean; retry?: () => unknown }): JSX.Element | null {
  const { t } = useTranslation();
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});
  const [expandable, setExpandable] = useState<Record<string, boolean>>({});
  const reportExpandable = useCallback((runId: string, value: boolean) =>
    setExpandable(prev => prev[runId] === value ? prev : { ...prev, [runId]: value }), []);
  if (!entries.length) return stale && retry ? <WorkflowUnavailable retry={retry} /> : null;
  const isOpen = (entry: SequentialRunLinkV2) => expanded[entryId(entry)] ?? (!isTerminal(entry) || entries.length < 3);
  const openable = entries.filter(entry => expandable[entryId(entry)]);
  const allOpen = openable.length > 0 && openable.every(isOpen);
  const toggleAll = () => setExpanded(prev => ({ ...prev, ...Object.fromEntries(openable.map(entry => [entryId(entry), !allOpen])) }));
  return <section className="mt-6 min-w-0" aria-labelledby="task-workflow-runs-heading">
    <div className="mb-2 flex min-w-0 flex-wrap items-center justify-between gap-2">
      <h2 id="task-workflow-runs-heading" className="font-display text-text-primary flex items-center gap-2 text-h2 font-medium">
        {t('taskRuns.heading')}<span className="bg-surface-sunken text-text-secondary inline-flex min-w-6 items-center justify-center rounded-full px-1.5 font-sans text-xs font-semibold">{entries.length}</span>
      </h2>
      {entries.length > 1 && openable.length > 0 && <Button variant="ghost" size="sm" className="text-accent-text min-h-11 text-sm font-semibold" aria-pressed={allOpen} onClick={toggleAll}>{t(allOpen ? 'taskRuns.collapseAll' : 'taskRuns.expandAll')}</Button>}
    </div>
    {stale && retry && <div className="mb-3"><WorkflowUnavailable scope="stale" retry={retry} /></div>}
    {entries.length > 1 && <p className="text-text-secondary mb-3 text-sm">{t('taskRuns.independent')}</p>}
    {paused && <p className="bg-info-soft mb-3 rounded-md p-3 text-sm">{t('taskRuns.paused')}</p>}
    <ul className="space-y-3">{entries.map(entry => <li key={entryId(entry)} className="min-w-0">
      <RunCard entry={entry} base={base} open={isOpen(entry)} onExpandable={reportExpandable} onToggle={() => setExpanded(prev => ({ ...prev, [entryId(entry)]: !isOpen(entry) }))} fallbackSteps={fallbackSteps} />
    </li>)}</ul>
  </section>;
}
type RunKind = 'running' | 'completed' | 'held' | 'failed' | 'cancelled' | 'cancelling';
type LoadedRun = NonNullable<ReturnType<typeof useTaskRunView>['detail']>['run'];
function runKind(run: LoadedRun): RunKind {
  const generic = 'terminal_outcome' in run;
  if (generic ? run.terminal_outcome === 'cancelled' : run.state === 'cancelled') return 'cancelled';
  if (generic && run.progress === 'cancelling') return 'cancelling';
  if (run.state === 'held') return 'held';
  if (generic ? run.terminal_outcome === 'failed' : run.state === 'failed') return 'failed';
  if (generic ? run.state === 'finished' : run.state === 'completed') return 'completed';
  return 'running';
}
const KIND: Record<RunKind, { label: MessageKey; tone: 'positive' | 'attention' | 'info' | 'danger' | 'neutral'; border: string }> = {
  running: { label: 'taskRuns.running', tone: 'info', border: 'border-l-feedback-info' },
  cancelling: { label: 'taskRuns.cancelling', tone: 'info', border: 'border-l-feedback-info' },
  completed: { label: 'taskRuns.completed', tone: 'positive', border: 'border-l-accent-default' },
  held: { label: 'taskRuns.held', tone: 'attention', border: 'border-l-feedback-warning' },
  failed: { label: 'taskRuns.failed', tone: 'danger', border: 'border-l-feedback-danger' },
  cancelled: { label: 'taskRuns.cancelled', tone: 'neutral', border: 'border-l-border-strong' },
};
function KindIcon({ kind }: { kind: RunKind }): JSX.Element {
  const props = { size: 14, 'aria-hidden': true, className: 'mr-1 shrink-0' } as const;
  return kind === 'completed' ? <CircleCheck {...props} /> : kind === 'held' ? <CirclePause {...props} /> : kind === 'failed' ? <CircleX {...props} />
    : kind === 'cancelled' ? <Ban {...props} /> : <Clock {...props} />;
}
function RunCardShell({ kind, children }: { kind: RunKind | null; children: ReactNode }): JSX.Element {
  return <div className={`bg-surface-raised border-border-default min-w-0 overflow-hidden rounded-lg border border-l-4 ${kind ? KIND[kind].border : 'border-l-border-default'}`}>{children}</div>;
}
function RunCard({ entry, base, open, onToggle, onExpandable, fallbackSteps }: { entry: SequentialRunLinkV2; base: string; open: boolean; onToggle: () => void; onExpandable: (runId: string, expandable: boolean) => void; fallbackSteps: TaskRecallNode[] }): JSX.Element {
  const { t } = useTranslation();
  const workflowName = useWorkflowName();
  const summary = entry.abi === '@1' ? entry.run : entry;
  const loaded = useTaskRunView(summary.id);
  const id = useId();
  // Only a card with loaded history can expand; loading and unavailable cards are left out of Expand all.
  const canExpand = !loaded.unavailable && !!loaded.detail && !!loaded.view;
  useEffect(() => { onExpandable(summary.id, canExpand); }, [onExpandable, summary.id, canExpand]);
  if (loaded.unavailable) {
    const ids = new Set(summary.tasks.filter(link => link.relationship === 'visit').map(link => link.task_id));
    const plain: TaskRecallNode[] = [];
    const pending = [...fallbackSteps];
    while (pending.length) { const node = pending.shift()!; if (ids.has(node.task_id)) plain.push(node); pending.push(...node.children); }
    // Fixed message, Retry and permitted plain native step rows only; no run metadata (web-and-cli.md).
    return <RunCardShell kind={null}>
      <div className="px-4 pb-3"><WorkflowUnavailable scope="run" retry={loaded.retry} /></div>
      {plain.length > 0 && <WorkflowRunSteps base={base} steps={plain.map(node => ({ key: node.task_id, nodeId: '', role: t('taskRuns.stepTask'), attempt: 0, taskId: node.task_id, agent: node.assigned_agent ?? null, state: node.status, outcome: null, current: false, held: false, findings: [], destination: null, revision: null }))} />}
    </RunCardShell>;
  }
  if (!loaded.detail || !loaded.view) return <WorkflowSkeleton />;
  const { run } = loaded.detail;
  const view = loaded.view;
  const kind = runKind(run);
  return <RunCardShell kind={kind}>
    <section aria-labelledby={`${id}-heading`} className="min-w-0">
      <div className="flex min-w-0 flex-wrap items-center gap-x-4 gap-y-1 px-3 py-2">
        <h3 id={`${id}-heading`} className="min-w-0 flex-1 basis-64">
          <button type="button" aria-expanded={open} aria-controls={`${id}-history`} onClick={onToggle}
            className="text-text-primary flex min-h-11 w-full min-w-0 items-center gap-2 rounded-sm text-left focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-default">
            {open ? <ChevronDown size={16} className="shrink-0" aria-hidden="true" /> : <ChevronRight size={16} className="shrink-0" aria-hidden="true" />}
            <span className="flex min-w-0 flex-wrap items-baseline gap-x-2">
              <span className="font-display text-h3 min-w-0 font-semibold wrap-anywhere">{workflowName(run.definition)}</span>
              <span className="text-text-secondary shrink-0 font-mono text-xs">{run.display_id}</span>
            </span>
            <span className="sr-only">, {t(KIND[kind].label)}. {t(open ? 'taskRuns.hideHistory' : 'taskRuns.showHistory')}</span>
          </button>
        </h3>
        {view.scope && <span className="text-text-secondary min-w-0 flex-1 basis-28 truncate text-sm" title={view.scope}>{view.scope}</span>}
        <span className="min-w-0 flex-1 basis-40 text-sm font-medium wrap-anywhere"><RunHeadline kind={kind} view={view} run={run} /></span>
        <Pill tone={KIND[kind].tone}><KindIcon kind={kind} /><span className={KIND[kind].tone === 'info' ? 'text-text-primary' : undefined}>{t(KIND[kind].label)}</span></Pill>
      </div>
      <p aria-live="polite" className="sr-only">{t('taskRuns.updated', { run: run.display_id, state: t(KIND[kind].label) })}</p>
      {loaded.query.refreshFailed && <div className="px-4 pb-2"><WorkflowUnavailable scope="run" retry={() => loaded.query.refetch()} /></div>}
      {(kind === 'held' || kind === 'failed' || kind === 'cancelled') && <RunCause kind={kind} view={view} run={run} />}
      <div id={`${id}-history`} hidden={!open} className="border-border-default border-t px-3 pt-2 pb-3">
        {open && <>
          <VisitHistory runLabel={run.display_id} visits={view.visits} base={base} heldCause={kind === 'held' ? view.heldCause : null} progress={'progress' in run ? run.progress : null} />
          <div className="mt-2 flex justify-end">
            <Link className="text-accent-text inline-flex min-h-11 min-w-11 items-center text-sm hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-default" to={`${base}/workflows/runs/${encodeURIComponent(run.id)}`}>{t('taskRuns.view')}</Link>
          </div>
        </>}
      </div>
    </section>
  </RunCardShell>;
}
type View = NonNullable<ReturnType<typeof useTaskRunView>['view']>;
function useRunOwner(view: View): string | null {
  const initiator = useTask(view.sourceAgent ? '' : view.sourceId ?? '');
  return view.sourceAgent ?? initiator.data?.assigned_agent ?? null;
}
function heldVisit(view: View) { return view.visits.find(s => s.held) ?? null; }
/** Collapsed one-line summary: actual visits and returns, or the hold/failure/cancel cause and who it waits on. */
function RunHeadline({ kind, view, run }: { kind: RunKind; view: View; run: LoadedRun }): JSX.Element | null {
  const { t, render } = useTranslation();
  const roleLabel = useWorkflowRoleLabel();
  const owner = useRunOwner(view);
  const last = view.visits.at(-1);
  if (kind === 'held') {
    const stopped = heldVisit(view);
    const node = roleLabel(stopped?.role ?? last?.role ?? '');
    const cause = view.returnLimitHold ? t('taskRuns.heldLimit')
      : view.heldCause === 'task_timed_out_without_result' || view.heldCause === 'task_timed_out_after_result' ? t('taskRuns.heldTimeout', { node })
        : stopped?.outcome === 'BLOCK' ? t('taskRuns.heldBlocked', { node })
          : view.heldCause === 'task_failed_without_result' || view.heldCause === 'task_failed_after_result' ? t('taskRuns.heldCrash', { node }) : t('taskRuns.heldAt', { node });
    return <span className="text-attention-text">{cause}{owner && <> · {render('taskRuns.waitingFor', { agent: <IdentityName canonicalId={owner} /> })}</>}</span>;
  }
  if (kind === 'failed') return <span className="text-status-escalated">{t('taskRuns.failedAt', { node: roleLabel(last?.role ?? '') })}</span>;
  if (kind === 'cancelled') return <span className="text-text-secondary"><CancelledBy view={view} /></span>;
  if (kind === 'running' || kind === 'cancelling') {
    const current = view.visits.find(s => s.current) ?? last;
    // Recorded progress next to the node/visit; cancelling already has its own pill.
    const progress = 'progress' in run && run.progress && run.progress !== 'cancelling' ? PROGRESS[run.progress] : undefined;
    return current ? <span className="text-info"><span className="text-text-primary">{t('taskRuns.atVisit', { node: roleLabel(current.role), count: view.visits.indexOf(current) + 1 })}{progress && <> · {t(progress)}</>}</span></span>
      : progress ? <span>{t(progress)}</span> : null;
  }
  const returns = view.returnCounters ? view.returnCounters.reduce((sum, c) => sum + c.used, 0)
    : view.visits.some(v => v.destination) ? view.visits.filter(v => v.destination?.kind === 'node' && v.destination.is_return).length : null;
  return <span className="text-text-primary">{t('taskRuns.visitCount', { count: view.visits.length })}{returns !== null && <> · {t('taskRuns.returnCount', { count: returns })}</>}</span>;
}
function CancelledBy({ view }: { view: View }): JSX.Element {
  const { t, render } = useTranslation();
  const c = view.cancellation;
  if (c?.by) return <>{render('taskRuns.cancelledBy', { agent: <IdentityName canonicalId={c.by} /> })}</>;
  return <>{t(c?.origin === 'founder_cancel' ? 'taskRuns.cancelledByFounder' : c?.origin === 'source_terminal' ? 'taskRuns.cancelledBySource' : 'taskRuns.cancelledUnknown')}</>;
}
/** Retry, rebrief and reassign all need a recovery allowance and visit/result room. The run view serves the used
 * counts and the definition's ceilings (an upper bound on the effective limits), so this only detects certain
 * exhaustion; otherwise the copy stays qualified by the remaining allowances. */
function recoveryExhausted(view: View, run: LoadedRun): boolean {
  const limits = view.definition?.limits;
  if (!limits || !('max_recoveries' in limits) || !('recoveries' in run)) return false;
  return run.recoveries >= limits.max_recoveries || run.visits >= limits.max_visits || run.result_events >= limits.max_events;
}
/** Shown whether or not the card is expanded: the recorded cause, the owner and what can happen next. */
function RunCause({ kind, view, run }: { kind: 'held' | 'failed' | 'cancelled'; view: View; run: LoadedRun }): JSX.Element {
  const { t, render } = useTranslation();
  const roleLabel = useWorkflowRoleLabel();
  const recordedToken = useRecordedToken();
  const owner = useRunOwner(view);
  const ownerNode = owner ? <IdentityName canonicalId={owner} /> : '—';
  const stopped = heldVisit(view);
  const causeKey = view.heldCause && Object.prototype.hasOwnProperty.call(HOLD_CAUSE, view.heldCause) ? HOLD_CAUSE[view.heldCause as GenericHoldCause] : null;
  // Paused/cancel-only copy, never retry/rebrief/reassign (the server refuses them there).
  const limit = kind === 'held' && view.returnLimitHold;
  const tone = kind === 'held' ? 'bg-attention-soft' : kind === 'failed' ? 'bg-tier-red-tint' : 'bg-surface-sunken';
  const icon = kind === 'held' ? <CirclePause size={16} className="text-attention-text mt-0.5 shrink-0" aria-hidden="true" />
    : kind === 'failed' ? <CircleX size={16} className="text-status-escalated mt-0.5 shrink-0" aria-hidden="true" /> : <Ban size={16} className="text-text-secondary mt-0.5 shrink-0" aria-hidden="true" />;
  const reason = kind === 'held' ? stopped?.findings[0] : null;
  return <div className={`${tone} mx-3 mb-3 flex min-w-0 gap-2 rounded-md px-3 py-2 text-sm wrap-anywhere`}>
    {icon}
    <div className="min-w-0 space-y-1">
      {kind === 'cancelled' ? <p><strong><CancelledBy view={view} /></strong></p>
        : <p><strong>{t(kind === 'held' ? 'taskRuns.causeHeld' : 'taskRuns.causeFailed')}</strong>{' '}
          {kind === 'held' ? stopped?.outcome === 'BLOCK' ? t('taskRuns.causeBlocked', { node: roleLabel(stopped.role) })
            : causeKey ? t(causeKey) : view.heldCause ? recordedToken(view.heldCause) : t('taskRuns.causeNone')
            : view.failureCause ?? t('taskRuns.causeNone')}</p>}
      {reason && <p>{t('taskRuns.reason', { reason })}</p>}
      {limit && view.returnCounters && view.returnCounters.length > 0 && <ul className="font-medium">
        {view.returnCounters.map(c => <li key={c.nodeId}>{t('taskRuns.returnsUsed', { node: roleLabel(c.role), used: c.used, limit: c.limit })}</li>)}
      </ul>}
      <p className="text-text-secondary">{render('taskRuns.owner', { agent: ownerNode })}{' '}
        {limit ? render('taskRuns.limitNote', { agent: ownerNode }) : kind === 'held' ? view.historical ? t('taskRuns.historicalRecovery')
          : recoveryExhausted(view, run) ? render('taskRuns.recoveryExhausted', { agent: ownerNode }) : t('taskRuns.recovery')
          : t(kind === 'failed' ? 'taskRuns.failedNote' : 'taskRuns.cancelledNote')}</p>
      {kind === 'held' && view.historical && view.legacyHold && <p className="text-text-secondary">
        {t('seqwf.hold.nextOwner')}: {recordedToken(view.legacyHold.next_owner)} · {t('seqwf.hold.action')}: {recordedToken(view.legacyHold.action)}</p>}
    </div>
  </div>;
}
export function WorkflowStepContext({ runId, taskId, base }: { runId: string; taskId: string; base: string }): JSX.Element {
  const { t, render } = useTranslation();
  const workflowName = useWorkflowName();
  const roleLabel = useWorkflowRoleLabel();
  const loaded = useTaskRunView(runId);
  const sourceTask = useTask(loaded.view?.sourceId ?? '');
  if (loaded.unavailable) return <WorkflowUnavailable scope="run" retry={loaded.retry} />;
  if (!loaded.view || !loaded.detail) return <WorkflowSkeleton />;
  const view = loaded.view;
  const step = view.steps.find(s => s.taskId === taskId);
  const run = loaded.detail.run;
  if (!view.sourceId || !step) return <WorkflowUnavailable scope="run" retry={() => loaded.query.refetch()} />;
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
