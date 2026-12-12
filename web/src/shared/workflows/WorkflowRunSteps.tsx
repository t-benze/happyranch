/** Shared task/run step rows; the native task read owns status, the run owns hold. */
import { Link } from 'react-router-dom';
import { useTask } from '@/hooks/tasks';
import { useTranslation } from '@/hooks/i18n';
import { IdentityName } from '@/shared/identities/IdentityName';
import { StatusBadge, STATUS_TONE } from '@/design-system/patterns/StatusBadge';
import { Pill } from './SequentialTaskBanner';
import type { MessageKey } from '@/lib/i18n';
import type { TaskRecord } from '@/lib/api/types';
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
export function WorkflowRunSteps({ steps, base }: { steps: RunStep[]; base: string }): JSX.Element {
  const { t } = useTranslation();
  return <ol aria-label={t('taskRuns.steps')} className="divide-border-default divide-y">{steps.map(step => <WorkflowStepRow key={step.key} step={step} base={base} />)}</ol>;
}
