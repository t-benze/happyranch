/** Shared task/run step rows; the native task read owns status, the run owns hold. */
import { Link } from 'react-router-dom';
import { ArrowRight, CircleCheck, CirclePause, CircleX, Clock, Lock, Undo2 } from 'lucide-react';
import { useTask } from '@/hooks/tasks';
import { useTranslation } from '@/hooks/i18n';
import { IdentityName } from '@/shared/identities/IdentityName';
import { StatusBadge, STATUS_TONE } from '@/design-system/patterns/StatusBadge';
import { Pill, PROGRESS } from './SequentialTaskBanner';
import type { MessageKey } from '@/lib/i18n';
import type { TaskRecallNode, TaskRecord } from '@/lib/api/types';
import type { GenericSequentialRun } from '@/lib/api/workflowSequential';
import type { RunStep } from '@/lib/taskRunPresentation';

const RESULT: Record<string, MessageKey> = {
  APPROVE: 'taskRuns.approve', REQUEST_CHANGES: 'taskRuns.requestChanges', PASS: 'taskRuns.pass',
  FAIL: 'taskRuns.fail', REVISE: 'taskRuns.revise',
};
const TASK_STATUS: Record<string, MessageKey> = {
  pending: 'taskRuns.queued', in_progress: 'taskRuns.inProgress', completed: 'taskRuns.completed',
  failed: 'taskRuns.failed', cancelled: 'taskRuns.cancelled', superseded: 'taskRuns.superseded',
  escalated: 'taskRuns.escalated', blocked: 'taskRuns.blocked',
};
const ROLE: Record<string, MessageKey> = { developer: 'taskRuns.roleDeveloper', reviewer: 'taskRuns.roleReview', qa: 'taskRuns.roleQA', final_manager: 'taskRuns.roleFinal', author: 'taskRuns.roleDraft' };
export function useWorkflowRoleLabel(): (role: string) => string {
  const { t } = useTranslation();
  return role => ROLE[role] ? t(ROLE[role]) : role;
}
/** A step's node name: the pinned custom title when served, else the P1 role label. */
export function useStepName(): (step: { role: string; title?: string | null }) => string {
  const roleLabel = useWorkflowRoleLabel();
  return step => step.title || roleLabel(step.role);
}
export function WorkflowStepRow({ step, base }: { step: RunStep; base: string }): JSX.Element {
  const { t } = useTranslation();
  const roleLabel = useWorkflowRoleLabel();
  return <li aria-current={step.current || step.held ? 'step' : undefined}
    className={`grid min-h-14 min-w-0 grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-1 border-l-2 px-3 py-3 text-sm sm:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_minmax(0,1fr)_auto] ${step.held ? 'border-feedback-warning bg-attention-soft' : step.current ? 'border-accent-default bg-info-soft' : 'border-l-surface-raised'} ${step.taskId ? 'text-text-primary' : 'text-text-secondary'}`}>
    <span className="min-w-0 font-medium wrap-anywhere">{roleLabel(step.role)}{step.attempt > 1 && <span className="text-text-secondary font-normal"> · {t('taskRuns.attempt', { count: step.attempt })}</span>}</span>
    <span className="col-span-2 col-start-1 row-start-2 flex min-w-0 flex-wrap items-center gap-x-2 sm:col-span-1 sm:col-start-2 sm:row-start-1">
      {step.taskId && <Link title={step.taskId} to={`${base}/tasks/${encodeURIComponent(step.taskId)}`} className={`${step.current || step.held ? 'text-text-primary' : 'text-id-task'} inline-flex min-h-11 min-w-0 max-w-full items-center font-mono text-xs hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-default`}><span className="truncate select-all">{step.taskId}</span></Link>}
      {step.agent && <span className="text-text-secondary min-w-0 break-all sm:hidden"><IdentityName canonicalId={step.agent} /></span>}
    </span>
    <span className="text-text-secondary hidden min-w-0 break-all sm:block">{step.agent && <IdentityName canonicalId={step.agent} />}</span>
    <span className="col-start-2 row-start-1 flex max-w-48 flex-wrap justify-end gap-1 sm:col-start-4 [&_.text-info]:text-text-primary [&_.text-status-archived]:text-text-secondary [&_.text-status-escalated]:text-text-primary">
      {step.taskId ? <StepResult step={step} /> : t('taskRuns.notStarted')}
      {step.held && <Pill tone="attention">{t('taskRuns.heldHere')}</Pill>}
      {step.current && <span className="text-accent-text text-xs">{t('taskRuns.current')}</span>}
    </span>
  </li>;
}
function StepResult({ step }: { step: RunStep }): JSX.Element {
  const { t } = useTranslation();
  const result = step.outcome && RESULT[step.outcome];
  if (result) return <Pill tone={['REQUEST_CHANGES', 'FAIL', 'REVISE'].includes(step.outcome!) ? 'attention' : 'positive'}>{t(result)}</Pill>;
  return <NativeStepStatus step={step} />;
}
export function WorkflowTaskStatusBadge({ status, waitingQualifier }: { status: TaskRecord['status']; waitingQualifier?: string | null }): JSX.Element {
  const { t } = useTranslation();
  const label = TASK_STATUS[status] ? t(TASK_STATUS[status]) : status;
  const tone = status === 'pending' ? 'neutral' : STATUS_TONE[status];
  return <StatusBadge tone={tone} label={<span className={tone === 'info' ? 'text-text-primary' : undefined}>{label}{waitingQualifier && <> · {waitingQualifier}</>}</span>} />;
}
function NativeStepStatus({ step }: { step: RunStep }): JSX.Element {
  const { t } = useTranslation();
  const task = useTask(step.taskId!);
  if (task.data?.task_id === step.taskId && !task.isError) return <WorkflowTaskStatusBadge status={task.data.status} />;
  return <span className="text-text-secondary text-xs">{t(task.isError ? 'taskRuns.statusUnavailable' : 'taskRuns.statusLoading')}</span>;
}
/** A visit without a workflow outcome: the native task status is a separate, labelled fact in neutral text,
 * never an outcome or a success colour (the run's outcome stays "No outcome", also after cancellation). */
function NativeStatusFact({ taskId }: { taskId: string }): JSX.Element {
  const { t } = useTranslation();
  const task = useTask(taskId);
  const status = task.data?.task_id === taskId && !task.isError ? task.data.status : null;
  return <p className="text-text-secondary mt-0.5 text-xs wrap-anywhere">{status ? t('taskRuns.nativeStatus', { status: TASK_STATUS[status] ? t(TASK_STATUS[status]) : status })
    : t(task.isError ? 'taskRuns.statusUnavailable' : 'taskRuns.statusLoading')}</p>;
}
export function WorkflowRunSteps({ steps, base }: { steps: RunStep[]; base: string }): JSX.Element {
  const { t } = useTranslation();
  return <ol aria-label={t('taskRuns.steps')} className="divide-border-default divide-y">{steps.map(step => <WorkflowStepRow key={step.key} step={step} base={base} />)}</ol>;
}

/** THR-424 v4: one row per recorded visit, in time order. Destination and revision are
 * server facts (run-view@2 P1); an older daemon omits them and the row shows the outcome alone. */
const NO_OUTCOME_CAUSE: Record<string, MessageKey> = {
  task_timed_out_without_result: 'taskRuns.noOutcomeTimeout', task_failed_without_result: 'taskRuns.noOutcomeFailed',
};
const REPEAT: Record<number, MessageKey> = { 2: 'taskRuns.repeat2', 3: 'taskRuns.repeat3', 4: 'taskRuns.repeat4', 5: 'taskRuns.repeat5' };
export function useOutcomeLabel(): (outcome: string) => string {
  const { t } = useTranslation();
  return outcome => outcome === 'BLOCK' ? t('taskRuns.cantProceed') : RESULT[outcome] ? t(RESULT[outcome]) : outcome;
}
function destinationTone(destination: RunStep['destination']): string {
  if (!destination) return 'text-text-primary';
  if (destination.kind === 'terminal') return 'text-accent-text';
  if (destination.kind === 'fail') return 'text-status-escalated';
  if (destination.kind === 'hold' || destination.is_return) return 'text-attention-text';
  return 'text-text-primary';
}
function Destination({ step, nodeLabel }: { step: RunStep; nodeLabel: (nodeId: string) => string }): JSX.Element | null {
  const { t } = useTranslation();
  const d = step.destination;
  if (!d) return null;
  const icon = d.kind === 'terminal' ? <CircleCheck size={14} aria-hidden="true" /> : d.kind === 'hold' ? <CirclePause size={14} aria-hidden="true" />
    : d.kind === 'fail' ? <CircleX size={14} aria-hidden="true" /> : d.is_return ? <Undo2 size={14} aria-hidden="true" /> : <ArrowRight size={14} aria-hidden="true" />;
  const label = d.kind === 'terminal' ? t('taskRuns.destComplete') : d.kind === 'hold' ? t('taskRuns.destHold') : d.kind === 'fail' ? t('taskRuns.destFail')
    : <><span className="sr-only">{t(d.is_return ? 'taskRuns.returnsTo' : 'taskRuns.goesTo')} </span>{nodeLabel(d.node_id)}</>;
  return <span className="inline-flex min-w-0 items-center gap-1">{icon}<span className="wrap-anywhere">{label}</span></span>;
}
/** The task column is bounded (never its content width) so every row keeps the header's columns; a long
 * visit task ID truncates inside its link and keeps the full ID in the title. */
const VISIT_GRID = 'grid grid-cols-[2.5rem_minmax(0,1fr)_minmax(0,7.5rem)] gap-x-3 @2xl:grid-cols-[3rem_minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,2.4fr)_minmax(0,9rem)]';
/** Wide panes show five columns; a narrow pane (e.g. 1024px window with the side rail) stacks each visit. */
export function VisitHistory({ runLabel, visits, base, heldCause, cancellingTask, recalledSteps, progress = null, nodeTitles = {}, cancelOnlyTarget = null }: {
  cancellingTask?: string | null; recalledSteps?: TaskRecallNode[];
  runLabel: string; visits: RunStep[]; base: string; heldCause: string | null; progress?: GenericSequentialRun['progress'];
  /** Pinned custom node titles (run-view@2 `nodes`); absent keeps the P1 role labels. */
  nodeTitles?: Record<string, string>;
  /** Served return target of a cancel-only return-limit hold (`cancel_only_destination`). */
  cancelOnlyTarget?: string | null;
}): JSX.Element {
  const { t } = useTranslation();
  const roleLabel = useWorkflowRoleLabel();
  const stepName = useStepName();
  const outcomeLabel = useOutcomeLabel();
  // While the visit is fenced, use the existing classified recall. A stale live
  // snapshot cannot prove the step's terminal status. Avoid an extra task GET.
  const recalled = cancellingTask && recalledSteps?.find(n => n.task_id === cancellingTask)?.status;
  const terminal = recalled && ['cancelled', 'completed', 'failed', 'superseded'].includes(recalled) ? recalled : null;
  const roleOf = new Map(visits.map(v => [v.nodeId, v.role]));
  const nodeLabel = (nodeId: string) => nodeTitles[nodeId] || roleLabel(roleOf.get(nodeId) ?? nodeId);
  const th = 'text-text-secondary text-xs font-semibold tracking-wider uppercase';
  return <div className="@container min-w-0 text-sm">
    <div aria-hidden="true" className={`${VISIT_GRID} border-border-default hidden border-b pb-2 @2xl:grid`}>
      <span className={`${th} text-center`}>{t('taskRuns.colVisit')}</span><span className={th}>{t('taskRuns.colNode')}</span>
      <span className={th}>{t('taskRuns.colAssignee')}</span><span className={th}>{t('taskRuns.colOutcome')}</span><span className={`${th} text-right`}>{t('taskRuns.colTask')}</span>
    </div>
    <ol aria-label={t('taskRuns.visitsCaption', { run: runLabel })}>{visits.map((visit, i) => {
      const step = visit.current && progress === 'cancelling' ? { ...visit, current: false } : visit;
      // Visit ordinal = per-node attempt; revision (admitted returns into this node) is a separate indicator.
      const repeat = step.attempt;
      const noOutcome = step.held && heldCause && NO_OUTCOME_CAUSE[heldCause] ? t(NO_OUTCOME_CAUSE[heldCause]) : step.held ? t('taskRuns.noOutcome') : null;
      // A refused return keeps its recorded destination with no outcome; it was requested but never started,
      // whether the run is still held or was cancelled later. Older daemons omit the destination.
      // A cancel-only hold at a custom return target names the served target, also when the refused callback's
      // outcome was recorded (transition limit_exhausted); the normal return arrow is then not shown.
      // Once the run is no longer held (e.g. cancelled), the hold and served target are gone, so the recorded
      // visit state (held/cancelled, never completed) still marks the chosen return as requested, not started:
      // no return arrow, the choice and findings stay. While held, the served hold decides (other caps keep P1).
      const cancelOnly = step.held && cancelOnlyTarget ? { node_id: cancelOnlyTarget }
        : !step.held && step.returnNotStarted && step.destination?.kind === 'node' ? step.destination : null;
      const requested = cancelOnly ?? (!step.outcome && step.destination?.kind === 'node' && step.destination.is_return ? step.destination : null);
      const refusedReturn = !requested && step.held && heldCause === 'revision_limit_exhausted';
      const progressKey = step.current && progress && progress !== 'cancelling' ? PROGRESS[progress] : undefined;
      return <li key={step.key} aria-current={step.current || step.held ? 'step' : undefined} className={`${VISIT_GRID} border-border-default relative gap-y-1 border-b py-3 last:border-b-0`}>
        {i > 0 && <span aria-hidden="true" className="bg-border-default absolute top-0 left-5 h-3 w-px @2xl:left-6" />}
        {i < visits.length - 1 && <span aria-hidden="true" className="bg-border-default absolute top-10 bottom-0 left-5 w-px @2xl:left-6" />}
        <span className={`relative row-span-4 inline-flex size-7 items-center justify-center justify-self-center rounded-full border text-xs font-semibold @2xl:row-span-1 ${step.held ? 'border-feedback-warning bg-attention-soft' : step.current ? 'border-accent-default bg-info-soft' : 'border-border-default bg-surface-sunken'}`}>
          <span className="sr-only">{t('taskRuns.colVisit')} </span>{i + 1}</span>
        <div className="col-span-2 col-start-2 row-start-1 min-w-0 @2xl:col-span-1 @2xl:col-start-2">
          <span className="sr-only">{t('taskRuns.colNode')}: </span>
          <span className="text-text-primary block font-semibold wrap-anywhere">{stepName(step)}</span>
          {repeat > 1 && <span className="text-text-secondary block text-xs">{REPEAT[repeat] ? t(REPEAT[repeat]) : t('taskRuns.repeatN', { count: repeat })}</span>}
          {step.revision !== null && step.revision > 0 && <span className="text-text-secondary block text-xs">{t('taskRuns.revision', { count: step.revision })}</span>}
        </div>
        <div className="text-text-secondary col-span-2 col-start-2 row-start-2 min-w-0 break-all @2xl:text-text-primary @2xl:col-span-1 @2xl:col-start-3 @2xl:row-start-1">
          <span className="sr-only">{t('taskRuns.colAssignee')}: </span>{step.agent ? <IdentityName canonicalId={step.agent} /> : '—'}
        </div>
        <div className="col-span-2 col-start-2 row-start-3 min-w-0 @2xl:col-span-1 @2xl:col-start-4 @2xl:row-start-1">
          <span className="sr-only">{t('taskRuns.colOutcome')}: </span>
          {step.outcome ? <span className={`flex min-w-0 flex-wrap items-center gap-x-2 font-medium ${cancelOnly ? 'text-attention-text' : destinationTone(step.destination)}`}>
            <span className="wrap-anywhere">{step.outcomeText || outcomeLabel(step.outcome)}</span>{!cancelOnly && <Destination step={step} nodeLabel={nodeLabel} />}
          </span> : noOutcome ? <span className="text-attention-text inline-flex items-center gap-1 font-medium"><CirclePause size={14} aria-hidden="true" />{noOutcome}</span>
            : step.current ? <span className="text-info inline-flex items-center gap-1 font-medium"><Clock size={14} aria-hidden="true" /><span className="text-text-primary">{t(progressKey ?? 'taskRuns.inProgress')}</span></span>
              : step.taskId ? <span className="text-text-secondary font-medium">{t('taskRuns.noOutcome')}</span> : null}
          {!step.outcome && !step.current && step.taskId && (step.taskId === cancellingTask
            ? <p className="text-text-secondary mt-0.5 text-xs wrap-anywhere">{terminal ? t('taskRuns.nativeStatus', { status: t(TASK_STATUS[terminal]!) }) : t('taskRuns.statusUnavailable')}</p>
            : <NativeStatusFact taskId={step.taskId} />)}
          {step.findings.map((finding, j) => <p key={j} className="text-text-secondary mt-0.5 wrap-anywhere">{finding}</p>)}
          {requested && <p className="bg-attention-soft border-feedback-warning mt-2 flex gap-2 rounded-md border border-dashed px-3 py-2 text-xs wrap-anywhere">
            <Undo2 size={14} className="text-attention-text mt-0.5 shrink-0" aria-hidden="true" />
            <span><strong>{t('taskRuns.returnRequested', { node: nodeLabel(requested.node_id) })}</strong> {t(step.held && cancelOnlyTarget || !step.outcome || step.returnLimitSpent ? 'taskRuns.returnNotStartedDetail' : 'taskRuns.returnNotStartedNoVisit')}</span></p>}
          {refusedReturn && <p className="bg-attention-soft border-feedback-warning mt-2 flex gap-2 rounded-md border border-dashed px-3 py-2 text-xs wrap-anywhere">
            <Lock size={14} className="text-attention-text mt-0.5 shrink-0" aria-hidden="true" />
            <span><strong>{t('taskRuns.returnNotStarted')}</strong> {t('taskRuns.returnNotStartedDetail')}</span></p>}
        </div>
        {/* Narrow (1024px pane): the task link sits below the visit's reasons; wide: its own column. */}
        <div className="col-span-2 col-start-2 row-start-4 min-w-0 @2xl:col-span-1 @2xl:col-start-5 @2xl:row-start-1 @2xl:text-right">
          {step.taskId && <Link title={step.taskId} to={`${base}/tasks/${encodeURIComponent(step.taskId)}`} className="text-id-task inline-flex min-h-11 max-w-full items-center font-mono text-xs hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-default"><span className="sr-only">{t('taskRuns.colTask')}: </span><span className="truncate">{step.taskId}</span></Link>}
        </div>
      </li>;
    })}</ol>
  </div>;
}
