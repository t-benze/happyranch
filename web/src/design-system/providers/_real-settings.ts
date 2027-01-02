/**
 * Real (daemon-backed) implementation of `SettingsApi`.
 *
 * Phase 1: read-only `useSettings` hook backed by GET /settings.
 * Phase 2: editable `useUpdateOrgSettings` mutation backed by PUT /settings/org.
 */
import { isOrgSecretContentRefused } from '@/lib/orgSecretRefusal';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useState, useSyncExternalStore } from 'react';
import { BootstrapError, getToken } from '@/lib/auth';
import { classifySaveError } from '@/lib/owners/ownerRegistry';
import { ApiError, NotSentError, subscribeUnauthorizedResponse, unauthorizedResponseVersion } from '@/lib/api/client';
import { captureTarget, currentGeneration, currentTargetIdentity, getAppStatus } from '@/lib/native/target';
import { useParams } from 'react-router-dom';
import { settings as settingsApi } from '@/lib/api';
import { sharedArtifactLifecycleRoot } from '@/lib/sharedArtifactLifecycleKeys';
import type {
  DaemonCapacitySnapshot,
  NextWakesResponse,
  OrgSettingsPatch,
  SettingsSnapshot,
  DaemonCapacityWrite,
} from '@/lib/api/types';
import type { SettingsApi, QueryLike } from './DataContext';
import {
  acceptCapacityWrite,
  capacityObservation,
  capacityQueryKey,
  capacityWriteSettlement,
  CapacityContextChanged,
  CapacityNotSent,
  matchesReview,
  confirmsApply,
  type CapacityObservation,
  isDroppedCapacityRead,
  fenceFailedCapacityWrite,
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

function useSettings(): QueryLike<SettingsSnapshot> {
  const slug = useRealOrgSlug();
  return useQuery({
    queryKey: ['settings', slug],
    queryFn: () => settingsApi.getSettings(slug),
    enabled: !!slug,
    staleTime: 30_000,
  }) as QueryLike<SettingsSnapshot>;
}

function useUpdateOrgSettings() {
  const slug = useRealOrgSlug();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (patch: OrgSettingsPatch) =>
      settingsApi.putOrgSettings(slug, patch),
    // Bind the cache owner when the write starts: TanStack refreshes callback
    // options on every render, so a response settling after an org switch
    // must still land in the org it was written to, never the current one.
    onMutate: () => ({ slug }),
    onSuccess: (data: SettingsSnapshot, _patch: OrgSettingsPatch, context: { slug: string } | undefined) => {
      qc.setQueryData(['settings', context?.slug ?? slug], data);
    },
    // A cleanup-setting write (THR-417) changes every lifecycle entry's
    // automatic_cleanup copy. Refresh the org's per-name and whole-list
    // lifecycle reads after success, and after a failed or unknown outcome
    // too (the write may have applied), so thread chips never keep the
    // opposite mode.
    onSettled: (_data: SettingsSnapshot | undefined, _error: unknown, patch: OrgSettingsPatch, context: { slug: string } | undefined) => {
      if (patch.shared_artifacts) void qc.invalidateQueries({ queryKey: sharedArtifactLifecycleRoot(context?.slug ?? slug) });
    },
  });
}

// Compare the existing authenticated client context across a read. This
// fingerprint cannot authorize a request. Never retain the bearer in a draft,
// a query key or a mutation. Browser generation alone is constant.
async function editingContext(slug: string, generation: string): Promise<string> {
  const target = currentTargetIdentity();
  if (!target || generation !== currentGeneration() || getAppStatus()?.target?.kind === 'remote') {
    throw new CapacityContextChanged();
  }
  const scope = ['settings.capacity', location.origin, target, generation, slug];
  const digest = await crypto.subtle.digest('SHA-256',
    new TextEncoder().encode(JSON.stringify([...scope, await getToken()])));
  if (generation !== currentGeneration() || target !== currentTargetIdentity()) {
    throw new CapacityContextChanged();
  }
  return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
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
function useDaemonCapacity(): CapacityQueryLike<DaemonCapacitySnapshot> {
  const slug = useRealOrgSlug();
  const qc = useQueryClient();
  const key = capacityQueryKey(slug);
  const contextVersion = useSyncExternalStore(subscribeUnauthorizedResponse, unauthorizedResponseVersion);
  const [reading, setReading] = useState<{ issuedSeq: number; context: string }>();
  const query = useQuery({
    queryKey: key,
    queryFn: async (): Promise<DaemonCapacitySnapshot> => {
      const issuedSeq = nextCapacitySeq();
      const version = unauthorizedResponseVersion();
      let verified: string | undefined;
      // The accepted snapshot MUST be read at SETTLEMENT, never at issue: a
      // read issued before the write settles would otherwise capture the
      // PRE-SAVE cache value and republish it over the accepted result — the
      // exact revert this rule exists to prevent.
      const acceptedNow = () => qc.getQueryData<DaemonCapacitySnapshot>(key);
      try {
        const generation = await captureTarget();
        const context = await editingContext(slug, generation);
        setReading(previous => previous && previous.issuedSeq > issuedSeq ? previous : { issuedSeq, context });
        const verify = async () => {
          if (context !== await editingContext(slug, generation) || version !== unauthorizedResponseVersion()) {
            throw new CapacityContextChanged();
          }
          // A failed read may retain values only for this verified owner.
          verified = context;
        };
        const data = await settingsApi.getDaemonCapacity(slug, generation).catch(async (error: unknown) => {
          // A final denial is safe to report, but never verifies an editor.
          if (!(error instanceof ApiError && [401, 403].includes(error.status))) await verify();
          throw error;
        });
        await verify();
        const settledSeq = nextCapacitySeq();
        if (isDroppedCapacityRead(slug, issuedSeq)) {
          // S5-R1/R2/R8: never publishes, never moves base, never advances the
          // receipt. Returning the already-accepted snapshot keeps the cache
          // and the rendered surface exactly as the accepted result left them.
          const accepted = acceptedNow();
          if (accepted !== undefined) return accepted;
        } else {
          publishCapacityRead(slug, issuedSeq, settledSeq, data, Date.now(), context, version);
        }
        return data;
      } catch (error) {
        const settledSeq = nextCapacitySeq();
        const accepted = acceptedNow();
        if (isDroppedCapacityRead(slug, issuedSeq) && accepted !== undefined) {
          // S5-R3/R8: an obsolete failure grants no ordering privilege and must
          // not downgrade a state a newer usable result already established.
          return accepted;
        }
        publishCapacityReadFailure(slug, issuedSeq, settledSeq, verified, version);
        throw error;
      }
    },
    enabled: !!slug,
    refetchOnMount: 'always',
    retry: false,
  });
  return {
    data: query.data,
    isLoading: query.isLoading,
    isError: query.isError,
    error: query.error,
    refetch: async () => {
      const result = await query.refetch();
      return { status: result.status, data: result.data, observation: capacityObservation(slug) };
    },
    isFetching: query.isFetching,
    observation: capacityObservation(slug),
    contextVersion,
    readingContext: query.isFetching ? reading?.context : undefined,
  };
}

function useUpdateDaemonCapacity(): CapacityMutationLike<DaemonCapacityWrite, DaemonCapacitySnapshot> {
  const slug = useRealOrgSlug();
  const qc = useQueryClient();
  const key = capacityQueryKey(slug);
  const mutation = useMutation({
    retry: false,
    gcTime: 0,
    mutationFn: async ({ body, reviewed }: { body: DaemonCapacityWrite; reviewed: CapacityObservation }) => {
      let generation: string;
      let context: string;
      try {
        generation = await captureTarget();
        context = await editingContext(slug, generation);
      } catch {
        throw new CapacityContextChanged();
      }
      const state = qc.getQueryState<DaemonCapacitySnapshot>(key);
      const version = unauthorizedResponseVersion();
      if (reviewed.context !== context || reviewed.contextVersion !== version) throw new CapacityContextChanged();
      if (capacityObservation(slug) !== reviewed || state?.status !== 'success' || state.fetchStatus !== 'idle'
        || !state.data || !matchesReview(state.data, body)) throw new CapacityNotSent();
      let data: DaemonCapacitySnapshot;
      try {
        data = await settingsApi.putDaemonCapacity(slug, body, generation);
      } catch (error) {
        fenceFailedCapacityWrite(slug);
        if (error instanceof NotSentError || error instanceof BootstrapError) throw new CapacityContextChanged();
        const after = await editingContext(slug, generation).catch(() => null);
        if (context !== after || version !== unauthorizedResponseVersion()) {
          if (isOrgSecretContentRefused(error)) throw new CapacityContextChanged('sensitive');
          // Only a definite refusal can release the original owner's ticket.
          const refused = error instanceof ApiError && (classifySaveError(error) === 'failed'
            || error.code === 'config_write_failed' || error.code === 'audit_failed');
          throw new CapacityContextChanged(refused ? 'refused' : 'unknown');
        }
        throw error;
      }
      const after = await editingContext(slug, generation).catch(() => null);
      if (context !== after || version !== unauthorizedResponseVersion()) {
        fenceFailedCapacityWrite(slug);
        throw new CapacityContextChanged('unknown');
      }
      const settledSeq = nextCapacitySeq();
      // Keyed on the write's SETTLEMENT seq: a read issued during the write
      // carries a higher ISSUE seq and would survive an issue-keyed filter.
      // A write whose body is not snapshot-shaped still settles and still
      // fences later reads, but it never becomes an accepted observation and
      // never reaches the cache — the caller classifies it as an unknown
      // outcome instead.
      // C3: record which settlement THIS request produced before anything can
      // render it, so the issuing editor recognises its own settlement exactly.
      const usable = confirmsApply(data, body);
      recordCapacityWriteSettlement(body, {
        settledSeq,
        outcome: usable ? 'usable' : 'unusable',
      });
      if (usable) {
        acceptCapacityWrite(slug, settledSeq, data, Date.now(), context, version);
        qc.setQueryData(key, data);
      } else {
        // R7: acceptance uses the SAME capacity-local semantic classifier the
        // view applies. A body whose numerics did not survive JSON.parse as
        // safe integers — or that violates the domain/relational matrix — is
        // not a usable result, so it never becomes an accepted observation and
        // never advances the receipt. It still fences later reads.
        recordUnusableCapacityWrite(slug, settledSeq, context, version);
      }
      return data;
    },
  });
  return {
    // Release the observer's submitted variables even on a sensitive refusal.
    mutateAsync: (body, reviewed) => mutation.mutateAsync({ body, reviewed }).finally(mutation.reset),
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
