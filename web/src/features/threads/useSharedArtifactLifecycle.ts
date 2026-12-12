/**
 * TanStack Query hooks for Shared Artifacts lifecycle (THR-417). Reads use the
 * list route only (GET …/artifacts?prefix=…), which never renews. Renew and
 * restore are explicit mutations, called only from a user's Renew/Restore
 * submit; opening, viewing, listing and downloading never call them.
 */
import { useMutation, useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import { useMemo } from 'react';
import { artifacts as artifactsApi } from '@/lib/api';
import type { ArtifactLifecycle } from '@/lib/api/types';
import { sharedArtifactLifecycleRoot } from '@/lib/sharedArtifactLifecycleKeys';

const STALE_MS = 60_000;
/**
 * Up to this many distinct names, a thread reads each by exact-name prefix;
 * beyond it one unfiltered list read covers all of them (bounded requests).
 */
const PER_NAME_LIMIT = 8;

/** Prefix of every lifecycle read for an org (per-name and whole-list). */
export { sharedArtifactLifecycleRoot };
const lifecycleKey = (slug: string, name: string) => ['sharedArtifactLifecycle', slug, name] as const;
const listKey = (slug: string) => ['sharedArtifactLifecycle', slug, '*list*'] as const;

/** Lifecycle of one shared artifact; `data === null` means the list has no entry. */
export function useSharedArtifactLifecycle(slug: string, name: string | null) {
  return useQuery({
    queryKey: lifecycleKey(slug, name ?? ''),
    queryFn: () => artifactsApi.getArtifactLifecycle(slug, name ?? ''),
    enabled: Boolean(slug && name),
    staleTime: STALE_MS,
    retry: false,
  });
}

/**
 * Lifecycle entries for a thread's shared attachments, keyed by exact name.
 * Names without an entry (or still loading/failed) are absent from the map.
 */
export function useSharedArtifactLifecycles(slug: string, names: readonly string[]): ReadonlyMap<string, ArtifactLifecycle> {
  const unique = useMemo(() => [...new Set(names.filter(Boolean))].sort(), [names]);
  const perName = Boolean(slug) && unique.length > 0 && unique.length <= PER_NAME_LIMIT;
  const whole = Boolean(slug) && unique.length > PER_NAME_LIMIT;
  const single = useQueries({
    queries: (perName ? unique : []).map((name) => ({
      queryKey: lifecycleKey(slug, name),
      queryFn: () => artifactsApi.getArtifactLifecycle(slug, name),
      staleTime: STALE_MS,
      retry: false,
    })),
  });
  const list = useQuery({
    queryKey: listKey(slug),
    queryFn: () => artifactsApi.listArtifacts(slug),
    enabled: whole,
    staleTime: STALE_MS,
    retry: false,
  });
  // Cheap per render (a thread has few shared names); no memo over query arrays.
  const map = new Map<string, ArtifactLifecycle>();
  if (whole) {
    const wanted = new Set(unique);
    for (const entry of list.data?.artifacts ?? []) if (wanted.has(entry.name)) map.set(entry.name, entry);
  } else {
    for (const query of single) if (query.data) map.set(query.data.name, query.data);
  }
  return map;
}

export interface GrantRequest extends artifactsApi.ArtifactGrantArgs {
  action: 'renew' | 'restore';
}

/** Explicit Renew/Restore; refreshes every lifecycle read for the org on success. */
export function useGrantSharedArtifact(slug: string, name: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ action, ...args }: GrantRequest) =>
      action === 'restore'
        ? artifactsApi.restoreArtifact(slug, name, args)
        : artifactsApi.renewArtifact(slug, name, args),
    onSuccess: (entry) => {
      queryClient.setQueryData(lifecycleKey(slug, name), entry);
      void queryClient.invalidateQueries({ queryKey: sharedArtifactLifecycleRoot(slug) });
    },
  });
}
