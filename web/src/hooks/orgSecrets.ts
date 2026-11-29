/**
 * Settings → Secrets data access (org secrets v1, Slice C).
 *
 * One metadata query per org (`['orgSecrets', slug]`). Mutations and checks
 * are plain calls over `@/lib/api/orgSecrets`: the client never retries a
 * non-GET request, and nothing here retries either (an unknown result is
 * reconciled only by an explicit Check result).
 */
import { useQuery, useQueryClient, type UseQueryResult } from '@tanstack/react-query';
import { useCallback } from 'react';
import {
  checkOrgSecretKey,
  createOrgSecret,
  deleteOrgSecret,
  getOrgSecretOutcome,
  listOrgSecrets,
  replaceOrgSecret,
} from '@/lib/api/orgSecrets';

export type OrgSecretsList = Awaited<ReturnType<typeof listOrgSecrets>>;

export const orgSecretsKey = (slug: string): readonly unknown[] => ['orgSecrets', slug];

export function useOrgSecretsList(slug: string, enabled: boolean): UseQueryResult<OrgSecretsList> {
  return useQuery({
    queryKey: orgSecretsKey(slug),
    queryFn: () => listOrgSecrets(slug),
    enabled: enabled && slug !== '',
    // Metadata only; a refetch on focus is harmless and keeps state current.
    retry: false,
  });
}

export interface OrgSecretActions {
  create: (slug: string, name: string, value: string, operationId: string) => Promise<unknown>;
  replace: (slug: string, name: string, value: string, operationId: string) => Promise<unknown>;
  remove: (slug: string, name: string, operationId: string) => Promise<unknown>;
  outcome: (slug: string, operationId: string) => Promise<unknown>;
  checkKey: (slug: string) => Promise<unknown>;
  /** Refetch this org's metadata; resolves false when the read failed. */
  refresh: (slug: string) => Promise<boolean>;
}

export function useOrgSecretActions(): OrgSecretActions {
  const queryClient = useQueryClient();
  const refresh = useCallback(
    async (slug: string): Promise<boolean> => {
      await queryClient.refetchQueries({ queryKey: orgSecretsKey(slug), exact: true });
      return queryClient.getQueryState(orgSecretsKey(slug))?.status === 'success';
    },
    [queryClient],
  );
  return {
    create: createOrgSecret,
    replace: replaceOrgSecret,
    remove: deleteOrgSecret,
    outcome: getOrgSecretOutcome,
    checkKey: checkOrgSecretKey,
    refresh,
  };
}
