/**
 * Founder workflow authoring data access (THR-424 v4 Workflows tab).
 *
 * Reads are no-store server views (`/workflows/sequential/authoring/v1`). Saves
 * and original-operation lookups go only through `lib/api/workflowSequential`,
 * whose journal (`lib/workflowDrafts`) owns the operation key, CAS base and
 * receipt check. Nothing here retries a save.
 */
import { useQuery } from '@tanstack/react-query';
import { workflowSequential } from '@/lib/api';
import type { AuthorDetail, AuthorSummary } from '@/lib/api/workflowSequential';

export type { AuthorDetail, AuthorIssue, AuthorSummary } from '@/lib/api/workflowSequential';

const PAGE_LIMIT = 64;

export function useAuthorWorkflows(slug: string) {
  return useQuery({
    queryKey: ['workflow-authoring', slug, 'list'],
    enabled: !!slug, retry: false, staleTime: 0, refetchOnWindowFocus: false,
    queryFn: async ({ signal }): Promise<AuthorSummary[]> => {
      const all: AuthorSummary[] = [];
      let after: string | undefined;
      // Pass next_after unchanged until null; a bounded loop fails visibly, never silently truncates.
      for (let page = 0; page < PAGE_LIMIT; page++) {
        const { workflows, next_after } = await workflowSequential.listAuthorWorkflows(slug, after, signal);
        all.push(...workflows);
        if (next_after === null) return all;
        after = next_after;
      }
      throw new Error('workflow_list_too_long');
    },
  });
}

export function useAuthorWorkflow(slug: string, id: string) {
  return useQuery({
    queryKey: ['workflow-authoring', slug, 'detail', id],
    enabled: !!slug && !!id, retry: false, staleTime: 0, refetchOnWindowFocus: false,
    queryFn: ({ signal }): Promise<AuthorDetail> => workflowSequential.getAuthorWorkflow(slug, id, signal),
  });
}

/** One send per call; the journal refuses (and sends nothing) without verified storage or while a save is unresolved. */
export const saveAuthorWorkflow = (slug: string, key: string, revision: string) => workflowSequential.saveAuthorWorkflow(slug, key, revision);
/** Reads the ORIGINAL pending operation only; a miss or mismatch never unlocks. */
export const recoverAuthorWorkflow = (slug: string, key: string) => workflowSequential.recoverAuthorWorkflow(slug, key);
