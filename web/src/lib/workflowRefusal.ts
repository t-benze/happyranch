/** Safe diagnostic vocabulary shared by cancel errors and run detail. */
import type { MessageKey, MessageParams } from './i18n';

export const WORKFLOW_REFUSAL_KEYS = {
  root_journal_exhausted: 'seqwf.refusal.rootJournal',
  call_budget_exhausted: 'seqwf.refusal.callBudget',
  call_deadline_exceeded: 'seqwf.refusal.deadline',
  native_obligation_unsettled: 'seqwf.refusal.native',
  history_allowance_exhausted: 'seqwf.refusal.historyAllowance',
  history_invalid: 'seqwf.refusal.historyInvalid',
  authority_unavailable: 'seqwf.refusal.authority',
  unclassified: 'seqwf.refusal.unclassified',
} as const satisfies Record<string, MessageKey>;

export interface WorkflowRefusal {
  cause: keyof typeof WORKFLOW_REFUSAL_KEYS;
  journal_bytes: number;
}

export function parseWorkflowRefusal(value: unknown): WorkflowRefusal | null {
  if (!value || typeof value !== 'object') return null;
  const row = value as Partial<WorkflowRefusal>;
  if (typeof row.cause !== 'string' || !Object.hasOwn(WORKFLOW_REFUSAL_KEYS, row.cause)
    || !Number.isSafeInteger(row.journal_bytes) || (row.journal_bytes ?? -1) < 0) return null;
  return { cause: row.cause, journal_bytes: row.journal_bytes! };
}

export function renderWorkflowRefusal(value: WorkflowRefusal,
  t: (key: MessageKey, params?: MessageParams) => string): string {
  return t('seqwf.refusal.detail', { cause: t(WORKFLOW_REFUSAL_KEYS[value.cause]), bytes: value.journal_bytes });
}
