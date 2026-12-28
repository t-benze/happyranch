/**
 * Tasks daemon error codes -> typed catalog keys (THR-118 W3b-1).
 *
 * Dialogs hold a locale-neutral `TaskErrorView` in state and render it through
 * `t` on every render, so a mapped message re-translates in place on a locale
 * switch while an unmapped daemon code stays byte-for-byte verbatim.
 */
import type { MessageKey, MessageParams } from '@/lib/i18n';
import { ORG_SECRET_CONTENT_REFUSED, ORG_SECRET_CONTENT_REFUSED_KEY } from '@/lib/orgSecretRefusal';

import { parseWorkflowRefusal, renderWorkflowRefusal, type WorkflowRefusal } from '@/lib/workflowRefusal';

const TASKS_ERROR_KEYS: Record<string, MessageKey> = {
  [ORG_SECRET_CONTENT_REFUSED]: ORG_SECRET_CONTENT_REFUSED_KEY,
  control_generation_conflict: 'tasks.pause.error.conflict',
  root_task_required: 'tasks.pause.error.rootRequired',
  task_not_in_progress: 'tasks.pause.error.notInProgress',
  task_terminal: 'tasks.pause.error.terminal',
  pause_control_unavailable: 'tasks.pause.error.unavailable',
  root_paused: 'tasks.pause.error.rootPaused',
  unknown_task: 'tasks.error.notFound',
  task_not_escalated: 'tasks.error.notEscalated',
  cannot_continue_generation_fenced: 'tasks.error.continuationFenced',
  cannot_revisit: 'tasks.error.cannotRevisit',
  invalid_decision: 'tasks.error.invalidDecision',
  not_found: 'tasks.error.notFound',
};

export type TaskErrorView = { kind: 'message'; key: MessageKey } | { kind: 'raw'; text: string } | { kind: 'workflowRefusal'; value: WorkflowRefusal };

/**
 * Classify a thrown value as a descriptor instead of an English string:
 *  - a recognized product code -> its catalog key;
 *  - any other non-empty code -> the raw code, verbatim;
 *  - no/empty code but a non-empty string diagnostic -> that text, verbatim
 *    (an ApiError-shaped value's string `detail`, or a plain Error's message /
 *    a thrown string; ApiError's synthetic 'API <status>' message is never one);
 *  - otherwise -> the localized `fallback`, so an error is never blank.
 */
export function classifyTaskError(err: unknown, fallback: MessageKey): TaskErrorView {
  const status = (err as { status?: number } | null | undefined)?.status;
  if (status === 401) return { kind: 'message', key: 'tasks.pause.error.unauthorized' };
  if (status === 403) return { kind: 'message', key: 'tasks.pause.error.forbidden' };
  const code = (err as { code?: string } | null | undefined)?.code;
  if (code === 'sequential_cancellation_reconciliation_required') {
    const refusal = parseWorkflowRefusal((err as { detail?: unknown }).detail);
    if (refusal) return { kind: 'workflowRefusal', value: refusal };
  }
  if (code) {
    if (Object.prototype.hasOwnProperty.call(TASKS_ERROR_KEYS, code)) {
      return { kind: 'message', key: TASKS_ERROR_KEYS[code] };
    }
    return { kind: 'raw', text: code };
  }
  const diagnostic = rawDiagnostic(err);
  return diagnostic === null ? { kind: 'message', key: fallback } : { kind: 'raw', text: diagnostic };
}

function rawDiagnostic(err: unknown): string | null {
  let text: unknown = null;
  if (typeof err === 'string') text = err;
  else if (err !== null && typeof err === 'object' && 'detail' in err) text = err.detail;
  else if (err instanceof Error) text = err.message;
  return typeof text === 'string' && text.trim() !== '' ? text : null;
}

export function renderTaskError(view: TaskErrorView, t: (key: MessageKey, params?: MessageParams) => string): string {
  if (view.kind === 'workflowRefusal') return renderWorkflowRefusal(view.value, t);
  return view.kind === 'raw' ? view.text : t(view.key);
}
