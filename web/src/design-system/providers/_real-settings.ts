/**
 * Real (daemon-backed) implementation of `SettingsApi`.
 *
 * Phase 1: read-only `useSettings` hook backed by GET /settings.
 * Phase 2: editable `useUpdateOrgSettings` mutation backed by PUT /settings/org.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { ApiError, settings as settingsApi } from '@/lib/api';
import { sharedArtifactLifecycleRoot } from '@/lib/sharedArtifactLifecycleKeys';
import { useTargetGeneration } from '@/lib/native/hooks';
import { currentGeneration, isStaleTarget } from '@/lib/native/target';
import type {
  DaemonCapacitySnapshot,
  NextWakesResponse,
  OrgSettingsPatch,
  DaemonCapacityWrite,
} from '@/lib/api/types';
import type { SettingsApi, SettingsReadScope, QueryLike } from './DataContext';
import {
  acceptCapacityWrite,
  capacityObservation,
  capacityQueryKey,
  capacityWriteSettlement,
  isUsableCapacitySnapshot,
  isDroppedCapacityRead,
  nextCapacitySeq,
  publishCapacityRead,
  publishCapacityReadFailure,
  recordCapacityWriteSettlement,
  recordUnusableCapacityWrite,
  type CapacityMutationLike,
  type CapacityQueryLike,
} from './_capacity-ordering';

function useRealOrgSlug(): string {
  const { slug } = useParams<{ slug: string }>();
  return slug ?? '';
}

function useSettings(scope?: SettingsReadScope) {
  const slug = useRealOrgSlug();
  const query = useQuery({
    queryKey: scope ? ['settings', slug, scope.generation, scope.visit] : ['settings', slug],
    queryFn: ({ signal }) => settingsApi.getSettings(slug, scope?.generation ?? undefined, signal),
    enabled: !!slug && (scope === undefined || (scope.visit !== null && scope.generation !== null)),
    refetchOnMount: scope === undefined ? undefined : 'always',
    staleTime: 30_000,
  });
  if (scope === undefined) return query;
  return {
    ...query,
    data: query.isFetchedAfterMount ? query.data : undefined,
    isLoading: query.isPending,
    accessRefused: query.error instanceof ApiError && [401, 403, 404].includes(query.error.status),
  };
}

function useUpdateOrgSettings(generation?: string | null) {
  const slug = useRealOrgSlug();
  const qc = useQueryClient();
  const mutation = useMutation({
    mutationFn: (input: { slug: string; patch: OrgSettingsPatch; generation?: string | null; cacheTarget: string | null }) =>
      settingsApi.putOrgSettings(input.slug, input.patch, input.generation),
    // Bind the cache owner when the write starts: TanStack refreshes callback
    // options on every render, so a response settling after an org switch
    // must still land in the org it was written to, never the current one.
    onSuccess: async (data, input) => {
      if (input.cacheTarget === null || isStaleTarget(input.cacheTarget)) return;
      const orgKey = ['settings', input.slug];
      const scopedKey = [...orgKey, input.cacheTarget];
      const admittedVisits = qc.getQueryCache().findAll({
        queryKey: scopedKey,
        predicate: (query) => query.isActive() && query.state.status === 'success',
      });
      await Promise.all([
        qc.cancelQueries({ queryKey: orgKey, exact: true }),
        ...admittedVisits.map(({ queryKey }) => qc.cancelQueries({ queryKey, exact: true })),
      ]);
      if (isStaleTarget(input.cacheTarget)) return;
      qc.setQueryData(orgKey, data);
      for (const visit of admittedVisits) {
        if (visit.isActive() && visit.state.status === 'success') qc.setQueryData(visit.queryKey, data);
      }
    },
    // A cleanup-setting write (THR-417) changes every lifecycle entry's
    // automatic_cleanup copy. Refresh the org's per-name and whole-list
    // lifecycle reads after success, and after a failed or unknown outcome
    // too (the write may have applied), so thread chips never keep the
    // opposite mode.
    onSettled: (_data, _error, input) => {
      if (input.patch.shared_artifacts) void qc.invalidateQueries({ queryKey: sharedArtifactLifecycleRoot(input.slug) });
    },
  });
  return {
    isPending: mutation.isPending,
    mutateAsync: (patch: OrgSettingsPatch) => mutation.mutateAsync({ slug, patch, generation, cacheTarget: currentGeneration() }),
  };
}

/**
 * Capacity read. The query key is scoped to the org slug so navigating between
 * orgs cannot serve one org's cached snapshot — and therefore one org's
 * `revision` — to another (TASK-8537 G2).
 *
 * Ordering and receipt metadata is produced HERE, before the cache write, not
 * in component state: component state cannot distinguish a genuine network
 * response from a re-render, a cache reread or a remount, and React Query's
 * structural sharing returns a reference-identical object for an identical
 * successful refetch.
 */
function useDaemonCapacity(scope?: SettingsReadScope): CapacityQueryLike<DaemonCapacitySnapshot> {
  const slug = useRealOrgSlug();
  const qc = useQueryClient();
  const cacheKey = capacityQueryKey(slug);
  const key = scope ? [...cacheKey, scope.generation, scope.visit] : cacheKey;
  const query = useQuery({
    queryKey: key,
    queryFn: async (): Promise<DaemonCapacitySnapshot> => {
      const issuedSeq = nextCapacitySeq();
      // The accepted snapshot MUST be read at SETTLEMENT, never at issue: a
      // read issued before the write settles would otherwise capture the
      // PRE-SAVE cache value and republish it over the accepted result — the
      // exact revert this rule exists to prevent.
      const acceptedNow = () => qc.getQueryData<DaemonCapacitySnapshot>(key);
      try {
        const data = await settingsApi.getDaemonCapacity(slug, scope?.generation ?? undefined);
        const settledSeq = nextCapacitySeq();
        if (isDroppedCapacityRead(slug, issuedSeq)) {
          // S5-R1/R2/R8: never publishes, never moves base, never advances the
          // receipt. Returning the already-accepted snapshot keeps the cache
          // and the rendered surface exactly as the accepted result left them.
          const accepted = acceptedNow();
          if (accepted !== undefined) return accepted;
        } else {
          publishCapacityRead(slug, issuedSeq, settledSeq, data, Date.now());
        }
        return data;
      } catch (error) {
        const settledSeq = nextCapacitySeq();
        const accepted = acceptedNow();
        if (!(error instanceof ApiError && [401, 403, 404].includes(error.status))
          && isDroppedCapacityRead(slug, issuedSeq) && accepted !== undefined) {
          // S5-R3/R8: an obsolete failure grants no ordering privilege and must
          // not downgrade a state a newer usable result already established.
          return accepted;
        }
        publishCapacityReadFailure(slug, issuedSeq, settledSeq);
        throw error;
      }
    },
    enabled: !!slug && (!scope || (scope.generation !== null && scope.visit !== null)),
    refetchOnMount: scope ? 'always' : undefined,
    retry: scope ? false : undefined,
  });
  const denied = query.error instanceof ApiError && [401, 403, 404].includes(query.error.status);
  return {
    data: !scope || (query.isFetchedAfterMount && !denied) ? query.data : undefined,
    isLoading: query.isLoading || (!!scope && !query.isFetchedAfterMount && query.isFetching),
    isError: query.isError,
    error: query.error,
    refetch: () => query.refetch(),
    isFetching: query.isFetching,
    observation: capacityObservation(slug),
  };
}

function useUpdateDaemonCapacity(): CapacityMutationLike<DaemonCapacityWrite, DaemonCapacitySnapshot> {
  const slug = useRealOrgSlug();
  const generation = useTargetGeneration();
  const qc = useQueryClient();
  const key = capacityQueryKey(slug);
  const mutation = useMutation({
    mutationFn: async (body: DaemonCapacityWrite) => {
      await qc.cancelQueries({ queryKey: key });
      const data = await settingsApi.putDaemonCapacity(slug, body, generation);
      const settledSeq = nextCapacitySeq();
      // Keyed on the write's SETTLEMENT seq: a read issued during the write
      // carries a higher ISSUE seq and would survive an issue-keyed filter.
      // A write whose body is not snapshot-shaped still settles and still
      // fences later reads, but it never becomes an accepted observation and
      // never reaches the cache — the caller classifies it as an unknown
      // outcome instead.
      // C3: record which settlement THIS request produced before anything can
      // render it, so the issuing editor recognises its own settlement exactly.
      const usable = isUsableCapacitySnapshot(data);
      recordCapacityWriteSettlement(body, {
        settledSeq,
        outcome: usable ? 'usable' : 'unusable',
      });
      if (usable) {
        acceptCapacityWrite(slug, settledSeq, data, Date.now());
      } else {
        // R7: acceptance uses the SAME capacity-local semantic classifier the
        // view applies. A body whose numerics did not survive JSON.parse as
        // safe integers — or that violates the domain/relational matrix — is
        // not a usable result, so it never becomes an accepted observation and
        // never advances the receipt. It still fences later reads.
        recordUnusableCapacityWrite(slug, settledSeq);
      }
      return data;
    },
    onSuccess: (data) => {
      // Only a usable snapshot may enter the capacity cache (accepted 15.5).
      if (isUsableCapacitySnapshot(data)) {
        qc.setQueryData(key, data);
        // Do not seed a new visit or publish into a refused read.
        qc.setQueriesData<DaemonCapacitySnapshot>({
          queryKey: [...key, generation],
          predicate: (query) => query.state.status === 'success' && query.state.data !== undefined,
        }, data);
      }
    },
  });
  return {
    mutateAsync: mutation.mutateAsync,
    isPending: mutation.isPending,
    settlementOf: capacityWriteSettlement,
  };
}

function useNextWakes(
  agent: string | undefined,
  count = 5,
): QueryLike<NextWakesResponse> {
  const slug = useRealOrgSlug();
  return useQuery({
    queryKey: ['work-hours-next-wakes', slug, agent, count],
    queryFn: () => settingsApi.getNextWakes(slug, agent as string, count),
    enabled: !!slug && !!agent,
    staleTime: 30_000,
  }) as QueryLike<NextWakesResponse>;
}

export const realSettingsApi: SettingsApi = {
  useSettings,
  useUpdateOrgSettings,
  useDaemonCapacity,
  useUpdateDaemonCapacity,
  useNextWakes,
};
