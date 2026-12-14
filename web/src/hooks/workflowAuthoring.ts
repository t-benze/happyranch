/**
 * Founder workflow authoring data access (THR-424 v4 Workflows tab).
 *
 * Reads are no-store server views (`/workflows/sequential/authoring/v1`). Saves
 * and original-operation lookups go only through `lib/api/workflowSequential`,
 * whose journal (`lib/workflowDrafts`) owns the operation key, CAS base and
 * receipt check. Nothing here retries a save.
 */
import { useQuery } from '@tanstack/react-query';
import { ApiError, NativeRecoveryError, workflowSequential } from '@/lib/api';
import { NotSentError, RemoteReadOnlyError, ThrottledError } from '@/lib/api/client';
import { WorkflowDrafts, type RetireClaim, type RetireCoverage } from '@/lib/workflowDrafts';
import type { AuthorDetail, AuthorSummary } from '@/lib/api/workflowSequential';

export type { AuthorDetail, AuthorIssue, AuthorSummary } from '@/lib/api/workflowSequential';

/** List query options; also used by fresh reads outside a mounted observer (identity resolution). */
export const authorListQuery = (slug: string) => ({
  queryKey: ['workflow-authoring', slug, 'list'] as const,
  queryFn: async ({ signal }: { signal?: AbortSignal }): Promise<AuthorSummary[]> => {
    const all: AuthorSummary[] = [];
    const seen = new Set<string>();
    let after: string | undefined;
    // The server pages a few custom identities at a time, so follow next_after
    // unchanged until null. A repeated cursor fails visibly instead of looping.
    for (;;) {
      const { workflows, next_after } = await workflowSequential.listAuthorWorkflows(slug, after, signal);
      all.push(...workflows);
      if (next_after === null) return all;
      if (seen.has(next_after)) throw new Error('workflow_list_cursor_repeated');
      seen.add(next_after);
      after = next_after;
    }
  },
});

export const authorDetailQuery = (slug: string, id: string) => ({
  queryKey: ['workflow-authoring', slug, 'detail', id] as const,
  queryFn: ({ signal }: { signal?: AbortSignal }): Promise<AuthorDetail> => workflowSequential.getAuthorWorkflow(slug, id, signal),
});

export function useAuthorWorkflows(slug: string) {
  return useQuery({ ...authorListQuery(slug), enabled: !!slug, retry: false, staleTime: 0, refetchOnWindowFocus: false });
}

export function useAuthorWorkflow(slug: string, id: string) {
  return useQuery({ ...authorDetailQuery(slug, id), enabled: !!slug && !!id, retry: false, staleTime: 0, refetchOnWindowFocus: false });
}

/** One send per call; the journal refuses (and sends nothing) without verified storage or while a save is unresolved. */
export const saveAuthorWorkflow = (slug: string, key: string, revision: string) => workflowSequential.saveAuthorWorkflow(slug, key, revision);
/** Reads the ORIGINAL pending operation only; a miss or mismatch never unlocks. */
export const recoverAuthorWorkflow = (slug: string, key: string) => workflowSequential.recoverAuthorWorkflow(slug, key);

/** Only a typed pre-forward refusal or a definite daemon rejection of this PUT releases custody. */
function retireRefusal(error: unknown): string | undefined {
  if (error instanceof NotSentError) return 'target_changed';
  if (error instanceof ThrottledError) return 'too_many_requests';
  if (error instanceof RemoteReadOnlyError) return 'remote_read_only';
  // Stale targets and raw target_changed replies do not establish non-delivery.
  if (error instanceof NativeRecoveryError && error.recovery.code !== 'target_changed') return error.recovery.code;
  if (!(error instanceof ApiError) || !error.code) return;
  const { status, code } = error;
  if ((status === 409 && ['base_version_stale', 'retired', 'preset_read_only', 'org_secret_content_refused'].includes(code))
    || (status === 404 && code === 'workflow_not_found') || (status === 422 && code === 'invalid_request')
    || (status === 413 && code === 'request_too_large') || (status === 503 && code === 'store_unavailable')) return code;
}

/** Delete / Remove from organization: one send; the journal holds the claim first (see `WorkflowDrafts.retire`). */
export const retireAuthorWorkflow = (slug: string, target: Pick<AuthorSummary, 'identity' | 'version' | 'definition_digest' | 'definition_id'> & { name?: string },
  covered: RetireCoverage) =>
  new WorkflowDrafts(slug).retire(target, covered, body => workflowSequential.retireAuthorWorkflow(slug, body), retireRefusal);
/** Check status of a Delete: reads ONLY that claim's original operation; never resends. */
export const recoverRetireAuthorWorkflow = (slug: string, claim: RetireClaim) =>
  new WorkflowDrafts(slug).recoverRetire(claim, key => workflowSequential.getAuthorOperation(slug, key));
