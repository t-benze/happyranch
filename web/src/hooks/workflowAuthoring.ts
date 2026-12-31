/**
 * Founder workflow authoring data access (THR-424 v4 Workflows tab).
 *
 * Reads are no-store server views (`/workflows/sequential/authoring/v1`). Saves
 * and original-operation lookups go only through `lib/api/workflowSequential`,
 * whose journal (`lib/workflowDrafts`) owns the operation key, CAS base and
 * receipt check. Nothing here retries a save.
 */
import { useId, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { ApiError, NativeRecoveryError, workflowSequential } from '@/lib/api';
import { NotSentError, RemoteReadOnlyError, ThrottledError } from '@/lib/api/client';
import { WorkflowDrafts, type RetireClaim, type RetireCoverage } from '@/lib/workflowDrafts';
import type { AuthorDetail, AuthorSummary } from '@/lib/api/workflowSequential';

export type { AuthorDetail, AuthorIssue, AuthorSummary } from '@/lib/api/workflowSequential';

/** Only a completed chain can grant creation or resolve a saved identity. */
export async function readAuthorWorkflows(slug: string, signal?: AbortSignal, show?: (rows: AuthorSummary[]) => void) {
  const all: AuthorSummary[] = [];
  const seen = new Set<string>();
  let after: string | undefined;
  for (;;) {
    const { workflows, next_after } = await workflowSequential.listAuthorWorkflows(slug, after, signal);
    signal?.throwIfAborted();
    all.push(...workflows);
    if (next_after === null) return all;
    if (!next_after || seen.has(next_after)) throw new Error('workflow_list_cursor_repeated');
    seen.add(next_after);
    if (workflows.length) show?.(all.slice());
    after = next_after;
  }
}

export const authorDetailQuery = (slug: string, id: string) => ({
  queryKey: ['workflow-authoring', slug, 'detail', id] as const,
  queryFn: ({ signal }: { signal?: AbortSignal }): Promise<AuthorDetail> => workflowSequential.getAuthorWorkflow(slug, id, signal),
});

export function useAuthorWorkflows(slug: string) {
  // A mount owns its read. Preview rows never enter the query cache or
  // create a successful state between pages. Invalidation still uses the org prefix.
  const qc = useQueryClient();
  const queryKey = ['workflow-authoring', slug, 'list', useId()] as const;
  const [partial, setPartial] = useState<AuthorSummary[]>([]);
  const q = useQuery({ queryKey, enabled: !!slug, retry: false, gcTime: 0, refetchOnWindowFocus: false,
    queryFn: ({ signal }) => {
      setPartial([]);
      return readAuthorWorkflows(slug, signal, setPartial);
    },
  });
  const restart = () => {
    // refetch alone coalesces with an unfinished first read.
    void qc.cancelQueries({ queryKey });
    void q.refetch();
  };
  return { q, queryKey, partial, restart };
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
  covered: RetireCoverage, onPending: () => void) =>
  new WorkflowDrafts(slug).retire(target, covered, body => {
    // The journal verified the claim. A list refresh can evict the sending row before the reply.
    onPending();
    return workflowSequential.retireAuthorWorkflow(slug, body);
  }, retireRefusal);
/** Check status of a Delete: reads ONLY that claim's original operation; never resends. */
export const recoverRetireAuthorWorkflow = (slug: string, claim: RetireClaim) =>
  new WorkflowDrafts(slug).recoverRetire(claim, key => workflowSequential.getAuthorOperation(slug, key));
