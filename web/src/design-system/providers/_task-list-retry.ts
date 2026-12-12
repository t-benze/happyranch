import { ApiError } from '@/lib/api/client';

// Daemon roots-route 503 reasons that mean "transient contention, try again"
// (THR-404). The route sends them as a plain string detail, so ApiError.code
// is null and the reason is in ApiError.detail; a structured {code} is
// accepted too. Every other 503 (attribute storage, size/scan limits, the
// client-level native `busy` already retried in client.ts) is not retried.
const TRANSIENT_TASK_LIST_REASONS: ReadonlySet<string> = new Set([
  'census_database_busy',
  'census_database_deadline',
  'census_read_deadline',
  'task_thread_origin_unavailable',
]);

export const TASK_LIST_RETRY_DELAY_MS = 300;

function transientReason(error: ApiError): string | null {
  if (typeof error.code === 'string') return error.code;
  return typeof error.detail === 'string' ? error.detail : null;
}

/**
 * React Query `retry` for one Tasks-page list owner: a single retry, only for
 * an ApiError 503 whose reason is exactly one of the transient daemon reasons.
 */
export function retryTransientTaskList(failureCount: number, error: unknown): boolean {
  if (failureCount >= 1) return false;
  if (!(error instanceof ApiError) || error.status !== 503) return false;
  const reason = transientReason(error);
  return reason !== null && TRANSIENT_TASK_LIST_REASONS.has(reason);
}
