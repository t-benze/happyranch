/**
 * Read + remove hooks for the machine-global custom adapter store
 * (THR-107 TASK-3792). The routes are daemon-GLOBAL (not org-scoped), so
 * these hooks take no slug. Compositions import from here — never from
 * `@/lib/api/*` directly (the cross-boundary lint forbids it).
 *
 * List/remove are founder-facing MANAGEMENT routes on the standard session
 * bearer, consumed by the Settings ▸ Executors adapter-management view.
 * Approve/reject/bind-profile stay backend-only (THR-107 slice 3 cutover
 * removed the pending-approval/bind UI — see
 * @/shared/connect/useRuntimeConnect's useDirectConnect for the normal
 * connect path); their TS bindings live in @/lib/api/adapters unused by
 * any UI, preserved as one-time disposition tooling outside the normal
 * flow, not re-exported here.
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import * as adaptersApi from '@/lib/api/adapters';
import type {
  AdapterEntry,
  RemoveAdapterRequest,
  RemoveAdapterResponse,
} from '@/lib/api/adapters';
import type { QueryLike } from '@/design-system/providers/DataContext';

export type { AdapterEntry, RemoveAdapterRequest, RemoveAdapterResponse } from '@/lib/api/adapters';
export type { AdapterEligibility } from '@/lib/api/adapters';

const ADAPTERS_KEY = ['runtime-adapters'] as const;

/** The custom adapters registered in the machine-global durable store,
 *  each with server-authoritative eligibility for recovery actions. */
export function useAdapters(generation?: string | null, visit?: number | null, enabled = true): QueryLike<AdapterEntry[]> {
  const query = useQuery({
    queryKey: generation === undefined ? ADAPTERS_KEY : [...ADAPTERS_KEY, 'settings', generation, visit],
    enabled: generation !== null && enabled,
    refetchOnMount: generation === undefined ? undefined : 'always',
    queryFn: ({ signal }) => adaptersApi.listAdapters(generation ?? undefined, signal),
    staleTime: 10_000,
  });
  return generation === undefined || query.isFetchedAfterMount ? query : {
    ...query, data: undefined, isLoading: query.isFetching,
  };
}

/** Remove an APPROVED adapter by id with an exact snapshot body.
 *  Invalidates the adapters query on success so the list drops the
 *  removed row immediately. */
export function useRemoveAdapter() {
  const qc = useQueryClient();
  return useMutation<RemoveAdapterResponse, unknown, { id: string; body: RemoveAdapterRequest }>({
    mutationFn: ({ id, body }) => adaptersApi.removeAdapter(id, body),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ADAPTERS_KEY });
    },
  });
}

/** The adapters query key, exported so a graceful 404-race handler can
 *  force a refetch even when the remove mutation rejected. */
export { ADAPTERS_KEY };
