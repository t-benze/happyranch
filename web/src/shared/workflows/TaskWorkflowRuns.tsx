import { useId, useLayoutEffect, useState, type ReactNode } from 'react';
import { Link } from 'react-router-dom';
import { Ban, Check, ChevronDown, CircleAlert, CircleCheck, CirclePause, CircleX, Clock, Lock, Undo2, Workflow } from 'lucide-react';
import { Button } from '@/design-system/primitives/Button';
import { useTranslation } from '@/hooks/i18n';
import { useTask } from '@/hooks/tasks';
import { useTaskHistory, type TaskGroups } from '@/hooks/taskRunGroups';
import type { TaskRecallNode } from '@/lib/api/types';
import type { TaskRunSummary, TaskRunPresentation, GenericHoldCause, GenericSequentialRun, SequentialRun } from '@/lib/api/workflowSequential';
import { IdentityName } from '@/shared/identities/IdentityName';
import { HOLD_CAUSE, Pill, PROGRESS } from './SequentialTaskBanner';
import { useRecordedToken } from './SequentialRunPresentation';
import { VisitHistory, WorkflowRunSteps, useOutcomeLabel, useStepName } from './WorkflowRunSteps';
import type { MessageKey } from '@/lib/i18n';
import { formatDateShapeFor } from '@/lib/i18n/format';

function useWorkflowName() {
  const { t } = useTranslation();
  return (pin: { identity: string; version: number }) => pin.identity === 'release/happyranch/coding'
    ? t('taskRuns.codingName', { version: pin.version }) : pin.identity === 'release/happyranch/draft-review'
      ? t('taskRuns.draftName') : t('seqwf.versionLink', pin);
}
/** A failed read is never shown as zero runs. `task` = the task's run list, `run` = one run's history,
 * `stale` = a refresh failed and the last loaded run list is still shown. */
const UNAVAILABLE: Record<'task' | 'run' | 'stale' | 'runStale', MessageKey> = { task: 'taskRuns.unavailableTask', run: 'taskRuns.unavailableRun', stale: 'taskRuns.unavailableStale', runStale: 'taskRuns.unavailableRunStale' };
export function WorkflowUnavailable({ retry, scope = 'task' }: { retry: () => unknown; scope?: 'task' | 'run' | 'stale' | 'runStale' }): JSX.Element {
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
export function TaskRunStatus({ run }: { run: GenericSequentialRun | SequentialRun }): JSX.Element {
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
export const runEntrySummary = ({ binding }: TaskRunSummary) => ({ ...binding, id: binding.run_id });
/** DOM id of a run row's disclosure button, keyed by the run's display ID (deep link and focus target). */
export const runToggleId = (displayId: string) => `run-toggle-${displayId}`;

/* THR-424 P8: workflow runs are rows in the task's Subtasks list. Open rows are kept per initiating task in
 * session storage, so refreshes, data reloads, Retry and Back keep them. One run opens by default; with several,
 * all start collapsed unless a deep link names one. Bulk controls use verified summaries and skip refused rows. */
const openKey = (scope: string) => `happyranch.taskRuns.open.${scope}`;
function readOpen(scope: string): Record<string, boolean> {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(openKey(scope)) ?? 'null');
    if (!value || typeof value !== 'object' || Array.isArray(value)) return {};
    return Object.fromEntries(Object.entries(value).filter((pair): pair is [string, boolean] => typeof pair[1] === 'boolean'));
  } catch { return {}; }
}
export function useTaskRunRows(scope: string, runIds: readonly string[], groups: TaskGroups) {
  const [state, setState] = useState(() => ({ scope, open: readOpen(scope) }));
  useLayoutEffect(() => {
    if (!Object.keys(state.open).length) return;
    try { sessionStorage.setItem(openKey(state.scope), JSON.stringify(state.open)); } catch { /* storage unavailable: keep in memory */ }
  }, [state]);
  const open = state.scope === scope ? state.open : readOpen(scope);
  const isOpen = (id: string) => Object.hasOwn(open, id) ? open[id]! : runIds.length === 1;
  const set = (ids: readonly string[], value: boolean) => {
    const choices = Object.fromEntries(ids.map(id => [id, value]));
    setState(previous => ({ scope, open: { ...(previous.scope === scope ? previous.open : open), ...choices } }));
  };
  const openable = runIds.filter(id => !groups.histories.get(id)?.refused);
  const allOpen = openable.length > 0 && openable.every(isOpen);
  return { isOpen, set, openable, allOpen, toggleAll: () => set(allOpen ? runIds : openable, !allOpen) };
}
export function ExpandAllRuns({ rows }: { rows: ReturnType<typeof useTaskRunRows> }): JSX.Element {
  const { t } = useTranslation();
  return <button type="button" aria-pressed={rows.allOpen} onClick={rows.toggleAll}
    className="text-caption text-info group relative -my-3 inline-flex min-h-11 cursor-pointer items-center font-semibold focus-visible:outline-none">
    {/* 44px hit area; the focus ring hugs the visible label. */}
    <span className="group-focus-visible:outline-info rounded-sm px-1 py-0.5 group-focus-visible:outline-2 group-focus-visible:outline-offset-2">
      {t(rows.allOpen ? 'taskRuns.collapseAllRuns' : 'taskRuns.expandAllRuns')}</span></button>;
}
/** Inline Subtasks row while the run list loads or after it failed; ordinary rows and Tracks stay visible. */
export function RunsListNote({ state, retry, base, fallbackSteps = [] }: { state: 'loading' | 'fail' | 'stale'; retry: () => unknown; base: string; fallbackSteps?: TaskRecallNode[] }): JSX.Element {
  const { t } = useTranslation();
  if (state === 'loading') return <div role="status" data-subtasks-loading="" className="flex items-center gap-3 px-1.5 py-3 text-sm">
    <span aria-hidden="true" className="bg-surface-sunken h-2.5 w-36 shrink-0 animate-pulse rounded-full" />
    <span className="text-text-secondary">{t('taskRuns.loading')}</span>
  </div>;
  // Permitted plain native step links stay grouped under this row, never loose Subtasks rows (web-and-cli.md).
  return <div className="px-1.5 pb-3 [&>div:first-child]:mt-2"><WorkflowUnavailable scope={state === 'stale' ? 'stale' : 'task'} retry={retry} />
    {state === 'fail' && fallbackSteps.length > 0 && <div className="mt-2 ml-1.5 pl-2.5 sm:ml-3 sm:pl-4"><PlainSteps base={base} nodes={fallbackSteps} /></div>}
  </div>;
}
/** Plain native step rows for an unavailable run read: task link, agent and task status only, no run metadata. */
function PlainSteps({ base, nodes }: { base: string; nodes: TaskRecallNode[] }): JSX.Element {
  const { t } = useTranslation();
  return <WorkflowRunSteps base={base} steps={nodes.map(node => ({ key: node.task_id, nodeId: '', role: t('taskRuns.stepTask'), attempt: 0, taskId: node.task_id, agent: node.assigned_agent ?? null, state: node.status, outcome: null, current: false, held: false, findings: [], destination: null, revision: null }))} />;
}
type RunKind = 'running' | 'completed' | 'held' | 'failed' | 'cancelled' | 'cancelling';
function runKind(run: TaskRunPresentation): RunKind {
  if (run.progress === 'cancelling') return 'cancelling';
  if (run.terminal_outcome) return run.terminal_outcome;
  return run.state === 'active' || run.state === 'finished' ? 'running' : run.state;
}
const KIND: Record<RunKind, { label: MessageKey; tone: 'positive' | 'attention' | 'info' | 'danger' | 'neutral' }> = {
  running: { label: 'taskRuns.running', tone: 'info' },
  cancelling: { label: 'taskRuns.cancelling', tone: 'info' },
  completed: { label: 'taskRuns.completed', tone: 'positive' },
  held: { label: 'taskRuns.held', tone: 'attention' },
  failed: { label: 'taskRuns.failed', tone: 'danger' },
  cancelled: { label: 'taskRuns.cancelled', tone: 'neutral' },
};
function KindIcon({ kind }: { kind: RunKind }): JSX.Element {
  const props = { size: 14, 'aria-hidden': true, className: 'mr-1 shrink-0' } as const;
  return kind === 'completed' ? <CircleCheck {...props} /> : kind === 'held' ? <CirclePause {...props} /> : kind === 'failed' ? <CircleX {...props} />
    : kind === 'cancelled' ? <Ban {...props} /> : <Clock {...props} />;
}
/** Same chevron and glyph sizing as the Track row (features/tasks/ExecutionTracks.tsx). */
function RowChevron({ open }: { open: boolean }): JSX.Element {
  return <ChevronDown size={14} strokeWidth={2.2} aria-hidden="true" className={`text-text-muted shrink-0 transition-transform max-sm:mt-0.5 ${open ? '' : '-rotate-90'}`} />;
}
function RowShell({ kind, children }: { kind: RunKind | 'unavailable' | 'loading'; children: ReactNode }): JSX.Element {
  return <div className="border-border-default min-w-0 border-b last:border-b-0" data-run-state={kind}>{children}</div>;
}
type ChipTone = 'done' | 'run' | 'ret' | 'held' | 'fail' | 'none' | 'sum' | 'end';
const CHIP: Record<ChipTone, string> = {
  done: 'text-accent-text bg-accent-soft border-accent-soft',
  run: 'text-info bg-info-soft border-info-soft font-semibold',
  ret: 'text-attention-text bg-attention-soft border-attention-soft',
  held: 'text-attention-text bg-attention-soft border-attention-soft font-semibold',
  fail: 'text-danger bg-danger-soft border-danger-soft font-semibold',
  none: 'text-text-secondary bg-surface-sunken border-border-default',
  sum: 'text-text-secondary bg-surface-sunken border-border-default',
  end: 'text-accent-text border-accent-default',
};
/** The actual path in visit order: forward visits green, returns amber with the outcome, the active visit blue,
 * a recorded terminal failure red. No future placeholder or progress fraction. After four visits a grey
 * "N earlier visits" chip replaces all but the last two. */
function RunPath({ view, kind, runLabel }: { view: TaskRunPresentation; kind: RunKind; runLabel: string }): JSX.Element | null {
  const { t } = useTranslation();
  const stepName = useStepName();
  const outcomeLabel = useOutcomeLabel();
  const { earlier, path: shown } = view;
  const last = shown.at(-1);
  const chip = (step: TaskRunPresentation['path'][number]): { tone: ChipTone; icon: ReactNode; sr: MessageKey; text: string } => {
    const node = stepName(step.node);
    const icon = { size: 12, 'aria-hidden': true, className: 'shrink-0' } as const;
    const d = step.destination;
    const outcome = step.outcome ? step.choice_label || outcomeLabel(step.outcome) : '';
    // A cancel-only return-limit hold: the refused return to the served target was requested, never started.
    // Once the run is no longer held (e.g. cancelled): the recorded visit state shows the chosen return never started.
    const refused = step.held && kind === 'held' && view.cancel_only_destination ? view.cancel_only_destination
      : kind !== 'held' && step.return_not_started && d?.kind === 'node' ? d.node_id : null;
    if (step.current) return { tone: 'run', icon: <svg viewBox="0 0 12 12" aria-hidden="true" className="size-3 shrink-0"><circle cx="6" cy="6" r="3.5" fill="currentColor" /></svg>, sr: 'taskRuns.pathActive', text: node };
    if (d?.kind === 'fail' || kind === 'failed' && step === last) return { tone: 'fail', icon: <CircleX {...icon} />, sr: 'taskRuns.pathFailed', text: step.outcome ? `${node} · ${outcome}` : node };
    if (refused) return { tone: 'ret', icon: <Lock {...icon} />, sr: kind === 'held' ? 'taskRuns.pathHeld' : 'taskRuns.pathReturnRequested', text: t('taskRuns.pathReturnNotStarted', { node: `${node} → ${stepName(view.counters.find(c => c.node.node_id === refused)?.node ?? shown.find(v => v.node.node_id === refused)?.node ?? { role: refused })}` }) };
    if (!step.outcome && step.held && (d?.kind === 'node' && d.is_return || view.cause === 'revision_limit_exhausted'))
      return { tone: 'ret', icon: <Lock {...icon} />, sr: 'taskRuns.pathHeld', text: t('taskRuns.pathReturnNotStarted', { node }) };
    if (step.held) return { tone: 'held', icon: <CirclePause {...icon} />, sr: 'taskRuns.pathHeld', text: node };
    if (step.outcome && d?.kind === 'node' && d.is_return) return { tone: 'ret', icon: <Undo2 {...icon} />, sr: 'taskRuns.pathReturned', text: `${node} · ${outcome}` };
    if (step.outcome) return { tone: 'done', icon: <Check {...icon} />, sr: 'taskRuns.pathDone', text: node };
    return { tone: 'none', icon: <Ban {...icon} />, sr: 'taskRuns.pathNoOutcome', text: node };
  };
  const arrow = <span className="text-text-muted text-overline font-normal" aria-hidden="true">→</span>;
  const chipClass = 'text-caption inline-flex max-w-full min-w-0 items-center gap-1 rounded-full border py-px pr-2 pl-1.5';
  const complete = kind === 'completed';
  return <ol className="mt-1.5 flex min-w-0 flex-wrap items-center gap-1" aria-label={t('taskRuns.pathAria', { run: runLabel })}>
    {earlier > 0 && <li className="contents"><span className={`${chipClass} ${CHIP.sum}`}>{t('taskRuns.earlierVisits', { count: earlier })}</span>{arrow}</li>}
    {shown.map((step, i) => {
      const c = chip(step);
      return <li key={step.ordinal} className="contents">
        <span className={`${chipClass} ${CHIP[c.tone]}`}>{c.icon}<span className="sr-only">{t(c.sr)} </span><span className="wrap-anywhere">{c.text}</span></span>
        {(i < shown.length - 1 || complete) && arrow}
      </li>;
    })}
    {complete && <li className="contents"><span className={`${chipClass} ${CHIP.end}`}><CircleCheck size={12} aria-hidden="true" className="shrink-0" />{t('taskRuns.destComplete')}</span></li>}
  </ol>;
}
/** Always visible: what is happening now (running, cancelling) or how a completed run went. Held, failed and
 * cancelled runs use the cause box (RunCause) instead. */
function RunStatusLine({ kind, view }: { kind: RunKind; view: TaskRunPresentation }): JSX.Element | null {
  const { t, render } = useTranslation();
  const stepName = useStepName();
  const { returns, current, fixing_from: fixing } = view;
  const line = (icon: ReactNode, body: ReactNode) => <p className="text-text-secondary flex min-w-0 items-start gap-1.5 text-sm wrap-anywhere">{icon}<span className="min-w-0">{body}</span></p>;
  const icon = { size: 14, 'aria-hidden': true, className: 'mt-0.5 shrink-0' } as const;
  if (kind === 'completed') {
    return line(<CircleCheck {...icon} className="text-accent-text mt-0.5 shrink-0" />, <>{t('taskRuns.lineCompleted', { count: view.visit_count })}
      {returns.length > 0 && <> · {t('taskRuns.lineReturns', { count: returns.length, list: returns.map(({ node, ordinal }) => t('taskRuns.lineReturnItem', { node: stepName(node), count: ordinal })).join(t('taskRuns.listSeparator')) })}</>}</>);
  }
  if (kind !== 'running' && kind !== 'cancelling') return null;
  const progress = view.progress && view.progress !== 'cancelling' ? PROGRESS[view.progress] : undefined;
  return line(<Clock {...icon} className="text-info mt-0.5 shrink-0" />, <>
    <strong className="text-text-primary">{t('taskRuns.now')}</strong>{' '}
    {current ? t('taskRuns.nowVisit', { node: stepName(current.node), count: current.ordinal }) : null}
    {progress && <>{current ? ' · ' : ''}{t(progress)}</>}
    {current?.agent && <> · {render(fixing ? 'taskRuns.nowFixing' : 'taskRuns.nowHas', { agent: <IdentityName canonicalId={current.agent} />, node: fixing ? stepName(fixing) : '' })}</>}
    {kind === 'cancelling' && <> {t('taskRuns.cancellingLine')}</>}
  </>);
}
export interface WorkflowRunRowProps {
  entry: TaskRunSummary; base: string; open: boolean; onToggle: () => void;
  groups: TaskGroups; fallbackSteps: TaskRecallNode[];
  /** Retained data after a failed refresh: the clock time of the last successful load. */
  staleAt: string | null;
}
/** A run row with the Track row anatomy: chevron, workflow glyph, WORKFLOW label, name · request summary,
 * status pill with icon, right-aligned run ID, path strip and an always-visible status line or box. Expanded,
 * it shows the P1 visit history. */
export function WorkflowRunRow({ entry, base, open, onToggle, groups, fallbackSteps, staleAt }: WorkflowRunRowProps): JSX.Element {
  const { locale, t } = useTranslation();
  const workflowName = useWorkflowName();
  const summary = runEntrySummary(entry);
  const loaded = useTaskHistory(groups, entry, open);
  const history = loaded?.value?.view;
  const detailStale = loaded?.stale && loaded.at ? formatDateShapeFor(locale, loaded.at, 'clock24') : null;
  const id = useId();
  const retry = () => {
    if (loaded?.pending) return;
    if (!open) onToggle();
    groups.page.retry(summary.id);
  };
  if (loaded?.refused) {
    const ids = new Set(summary.tasks.filter(link => link.relationship === 'visit').map(link => link.task_id));
    const plain: TaskRecallNode[] = [];
    const pending = [...fallbackSteps];
    while (pending.length) { const node = pending.shift()!; if (ids.has(node.task_id)) plain.push(node); pending.push(...node.children); }
    // Fixed message, Retry and permitted plain native step rows only; no run metadata (web-and-cli.md).
    return <RowShell kind="unavailable">
      <div className="px-1.5 pb-2 [&>div]:mt-2"><WorkflowUnavailable scope="run" retry={retry} />
        {open && <Button variant="outline" className="min-h-11" onClick={onToggle}>{t('taskRuns.hideHistory')}</Button>}
      </div>
      {plain.length > 0 && <div className="mb-2.5 ml-1.5 pl-2.5 sm:ml-3 sm:pl-4"><PlainSteps base={base} nodes={plain} /></div>}
    </RowShell>;
  }
  const run = summary;
  const view = entry.presentation;
  const kind = runKind(view);
  const name = run.definition.identity.startsWith('org/') ? view.workflow_name : workflowName(run.definition);
  const title = [name, view.scope].filter(Boolean).join(' · ');
  const runPage = `${base}/workflows/runs/${encodeURIComponent(run.id)}`;
  return <RowShell kind={kind}>
    <section aria-labelledby={`${id}-heading`} className="min-w-0">
      {/* The status group stacks under the title when the list column is narrow (Card container, e.g. 1024px
        * beside the rail), so the title keeps its width and the stale chip never overlaps it. */}
      <div className="flex flex-col gap-x-3.5 gap-y-1.5 px-1.5 pt-3 pb-2 @2xl:flex-row @2xl:items-start">
        <div className="min-w-0 flex-1">
          <h3 id={`${id}-heading`} className="min-w-0">
            <button type="button" id={runToggleId(run.display_id)} aria-expanded={open} aria-controls={`${id}-history`} title={title} onClick={onToggle}
              className="text-text-primary group relative flex min-h-11 max-w-full min-w-0 cursor-pointer items-center text-left focus-visible:outline-none sm:-my-3">
              {/* 44px hit area (negative margins keep the row compact); the focus ring hugs the visible title. */}
              <span className="group-focus-visible:outline-info flex min-w-0 items-center gap-2 rounded-sm group-focus-visible:outline-2 group-focus-visible:outline-offset-2 max-sm:items-start">
              <RowChevron open={open} />
              <Workflow size={16} aria-hidden="true" className="text-text-secondary shrink-0 max-sm:mt-0.5" />
              <span className="text-2xs text-text-secondary border-border-strong shrink-0 rounded-full border px-1.5 font-semibold tracking-wider uppercase max-sm:mt-0.5">{t('taskRuns.rowLabel')}</span>
              <span className="text-nav min-w-0 wrap-anywhere font-semibold">{title}</span>
              {/* The run ID is part of the name: two runs of one workflow can share a title. */}
              <span className="sr-only"> {run.display_id}, {t(KIND[kind].label)}. {t(open ? 'taskRuns.hideHistory' : 'taskRuns.showHistory')}</span>
              </span>
            </button>
          </h3>
          <div className="ml-5"><RunPath view={view} kind={kind} runLabel={run.display_id} /></div>
        </div>
        <div className="ml-5 flex min-w-0 flex-wrap items-center gap-2.5 pt-px @2xl:ml-0 @2xl:shrink-0 @2xl:justify-end">
          {staleAt && <span className="text-overline text-text-secondary border-border-strong inline-flex items-center gap-1 rounded-full border border-dashed px-2 py-0.5">
            <CircleAlert size={12} aria-hidden="true" />{t('taskRuns.staleAt', { time: staleAt })}</span>}
          <Pill tone={KIND[kind].tone}><KindIcon kind={kind} /><span className={KIND[kind].tone === 'info' ? 'text-text-primary' : undefined}>{t(KIND[kind].label)}</span></Pill>
          <Link to={runPage} title={t('taskRuns.view')} aria-label={`${t('taskRuns.view')} ${run.display_id}`}
            className="text-2xs text-text-secondary hover:text-info group relative -my-[15px] inline-flex min-h-11 min-w-14 items-center justify-end font-mono whitespace-nowrap hover:underline focus-visible:outline-none">
            <span className="group-focus-visible:outline-info rounded-sm group-focus-visible:outline-2 group-focus-visible:outline-offset-2">{run.display_id}</span></Link>
        </div>
      </div>
      <p aria-live="polite" className="sr-only">{t('taskRuns.updated', { run: run.display_id, state: t(KIND[kind].label) })}</p>
      <div className="min-w-0 px-1.5 pb-3 pl-7">
        {detailStale && <div className="mb-2 [&>div]:mt-0"><WorkflowUnavailable scope="runStale" retry={retry} />
          <span className="text-text-secondary border-border-strong rounded-full border border-dashed px-2 text-xs">{t('taskRuns.staleAt', { time: detailStale })}</span></div>}
        {kind === 'held' || kind === 'failed' || kind === 'cancelled' ? <RunCause kind={kind} view={view} /> : <RunStatusLine kind={kind} view={view} />}
      </div>
      <div id={`${id}-history`} hidden={!open} className="mb-2.5 ml-1.5 pl-2.5 sm:ml-3 sm:pl-4">
        {open && !history && <div data-subtasks-loading=""><WorkflowSkeleton /></div>}
        {open && history && <>
          <VisitHistory runLabel={run.display_id} visits={history.visits} base={base} heldCause={kind === 'held' ? view.cause : null} progress={view.progress}
            nodeTitles={history.nodeTitles} cancelOnlyTarget={kind === 'held' ? view.cancel_only_destination : null} />
          <div className="mt-1 flex justify-end">
            <Link className="text-accent-text inline-flex min-h-11 min-w-11 items-center text-sm hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-default" to={runPage}>{t('taskRuns.view')}</Link>
          </div>
        </>}
      </div>
    </section>
  </RowShell>;
}
function CancelledBy({ view }: { view: TaskRunPresentation }): JSX.Element {
  const { t, render } = useTranslation();
  const c = view.cancellation;
  if (c?.actor) return <>{render('taskRuns.cancelledBy', { agent: <IdentityName canonicalId={c.actor} /> })}</>;
  return <>{t(c?.origin === 'founder_cancel' ? 'taskRuns.cancelledByFounder' : c?.origin === 'source_terminal' ? 'taskRuns.cancelledBySource' : 'taskRuns.cancelledUnknown')}</>;
}
/** Shown whether or not the row is expanded: the recorded cause, the owner and what can happen next. */
function RunCause({ kind, view }: { kind: 'held' | 'failed' | 'cancelled'; view: TaskRunPresentation }): JSX.Element {
  const { t, render } = useTranslation();
  const stepName = useStepName();
  const recordedToken = useRecordedToken();
  const owner = view.owner;
  const ownerNode = owner ? <IdentityName canonicalId={owner} /> : '—';
  const stopped = view.stopped;
  const causeKey = view.cause && Object.prototype.hasOwnProperty.call(HOLD_CAUSE, view.cause) ? HOLD_CAUSE[view.cause as GenericHoldCause] : null;
  // Paused/cancel-only copy, never retry/rebrief/reassign (the server refuses them there).
  const limit = kind === 'held' && view.recovery === 'return-limit';
  const tone = kind === 'held' ? 'bg-attention-soft' : kind === 'failed' ? 'bg-tier-red-tint' : 'bg-surface-sunken';
  const icon = kind === 'held' ? <CirclePause size={16} className="text-attention-text mt-0.5 shrink-0" aria-hidden="true" />
    : kind === 'failed' ? <CircleX size={16} className="text-status-escalated mt-0.5 shrink-0" aria-hidden="true" /> : <Ban size={16} className="text-text-secondary mt-0.5 shrink-0" aria-hidden="true" />;
  // A recorded "Can't proceed" (BLOCK) holds the run: the held visit names the node and its finding is the reason.
  // A terminally failed run (e.g. an older Coding run) shows only its recorded failure cause.
  const reason = kind === 'held' ? view.reason : null;
  return <div className={`${tone} flex min-w-0 gap-2 rounded-md px-3 py-2 text-sm wrap-anywhere`}>
    {icon}
    <div className="min-w-0 space-y-1">
      {kind === 'cancelled' ? <p><strong><CancelledBy view={view} /></strong></p>
        : <p><strong>{t(kind === 'held' ? 'taskRuns.causeHeld' : 'taskRuns.causeFailed')}</strong>{' '}
          {kind === 'held' ? stopped && view.path.some(v => v.ordinal === stopped.ordinal && v.outcome === 'BLOCK') ? t('taskRuns.causeBlocked', { node: stepName(stopped.node) })
            : causeKey ? t(causeKey) : view.cause ? recordedToken(view.cause) : t('taskRuns.causeNone')
            : view.reason ?? view.cause ?? t('taskRuns.causeNone')}</p>}
      {stopped && <p>{render('taskRuns.stoppedAt', { node: stepName(stopped.node), agent: <IdentityName canonicalId={stopped.agent} /> })}</p>}
      {reason && <p>{t('taskRuns.reason', { reason })}</p>}
      {limit && view.counters && view.counters.length > 0 && <ul className="font-medium">
        {view.counters.map(c => <li key={c.node.node_id}>{t('taskRuns.returnsUsed', { node: stepName(c.node), used: c.used, limit: c.limit })}</li>)}
      </ul>}
      <p className="text-text-secondary">{render('taskRuns.owner', { agent: ownerNode })}{' '}
        {limit ? render('taskRuns.limitNote', { agent: ownerNode }) : kind === 'held' ? view.recovery === 'historical' ? t('taskRuns.historicalRecovery')
          : view.recovery === 'exhausted' ? render('taskRuns.recoveryExhausted', { agent: ownerNode }) : t('taskRuns.recovery')
          : t(kind === 'failed' ? 'taskRuns.failedNote' : 'taskRuns.cancelledNote')}</p>
      {kind === 'held' && view.next_owner && view.action && <p className="text-text-secondary">
        {t('seqwf.hold.nextOwner')}: {recordedToken(view.next_owner)} · {t('seqwf.hold.action')}: {recordedToken(view.action)}</p>}
    </div>
  </div>;
}
export function WorkflowStepContext({ entry, groups, taskId, base }: { entry: TaskRunSummary; groups: TaskGroups; taskId: string; base: string }): JSX.Element {
  const { t, render, locale } = useTranslation();
  const workflowName = useWorkflowName();
  const stepName = useStepName();
  const read = useTaskHistory(groups, entry, true);
  const sourceTask = useTask(read?.value?.view.sourceId ?? '');
  const retry = () => groups.page.retry(entry.binding.run_id);
  if (read?.refused) return <WorkflowUnavailable scope="run" retry={retry} />;
  if (!read?.value) return <WorkflowSkeleton />;
  const { view, detail: { run } } = read.value;
  const step = view.visits.find(s => s.taskId === taskId && s.key === entry.binding.direct.visit_id);
  if (!view.sourceId || !step) return <WorkflowUnavailable scope="run" retry={retry} />;
  const source = <Link className="text-id-task inline-flex min-h-11 min-w-0 items-center font-mono break-all hover:underline" to={`${base}/tasks/${encodeURIComponent(view.sourceId)}`}>{view.sourceId}<span className="ml-2 hidden max-w-64 truncate font-sans sm:inline" title={sourceTask.data?.brief}>{sourceTask.data?.brief.split('\n')[0]}</span></Link>;
  const runLink = <Link className="text-accent-text inline-flex min-h-11 shrink-0 items-center font-mono hover:underline" to={`${base}/workflows/runs/${encodeURIComponent(run.id)}`}>{run.display_id}</Link>;
  return <div className="mt-3 min-w-0 text-sm">
    {read.stale && read.at && <><WorkflowUnavailable scope="runStale" retry={retry} />{t('taskRuns.staleAt', { time: formatDateShapeFor(locale, read.at, 'clock24') })}</>}
    <nav aria-label={t('taskRuns.breadcrumb')} className="flex min-w-0 flex-wrap items-center gap-x-2">
      {source}<span aria-hidden="true">›</span>{runLink}<span aria-hidden="true">›</span>
      <Link to={`${base}/tasks/${encodeURIComponent(taskId)}`} aria-current="page" className="inline-flex min-h-11 items-center break-words hover:underline">{stepName(step)}{<> ({t('taskRuns.attempt', { count: step.attempt })})</>}</Link>
    </nav>
    <p className="text-text-secondary flex flex-wrap items-center gap-x-1">{render('taskRuns.partOf', { run: runLink, workflow: view.workflowName ?? workflowName(run.definition), task: source })}</p>
    <div className="mt-1"><span className="text-text-secondary mr-2">{t('seqwf.banner.runState')}</span><TaskRunStatus run={run} /></div>
  </div>;
}
