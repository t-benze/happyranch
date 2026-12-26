/**
 * Real task-attribute definitions slice (THR-390 PR6) over the PR2 typed
 * client. Query keys are org-scoped: `[org, 'task-attributes', ...]`, so an
 * org switch never shows another org's rows or reads.
 *
 * - The list is one GET with archived definitions included.
 * - Row-authority reads and history pages share one per-QueryClient limiter
 *   (at most 4 per-definition GETs in flight).
 * - `useDefinition` always re-reads on mount: a dialog never takes authority
 *   from a cached prefetch (MEM-300).
 * - No `refetchInterval`: these reads are never polled.
 * - The list and row-authority reads wait while a native recovery state is
 *   active: the recovery fence keeps the section mounted but hidden, and it
 *   must send no definitions request then, even when a cached list is still
 *   shown as loaded. Retry clears the state and the reads run.
 * - Mutations are plain sends: never retried, never replayed.
 */
import { useSyncExternalStore } from 'react';
import { useQueries, useQuery, useQueryClient, type QueryClient } from '@tanstack/react-query';
import { useParams } from 'react-router-dom';
import { taskAttributes } from '@/lib/api';
import { StaleTargetError } from '@/lib/api/client';
import type { AttributeDefinitionRead, AttributeDefinitionsRead } from '@/lib/api/taskAttributeTypes';
import { getNativeRecoveryState, subscribeNativeRecovery } from '@/lib/nativeRecovery';
import { currentGeneration } from '@/lib/native/target';
import { useTargetGeneration } from '@/lib/native/hooks';
import { useOrgSlugOptional } from '@/lib/orgSlug';
import type { TaskAttributeActions, TaskAttributesApi, TaskAttributesQuery } from './DataContext';

export const taskAttributeKeys = {
  all: (slug: string) => [slug, 'task-attributes'] as const,
  list: (slug: string) => [slug, 'task-attributes', 'list'] as const,
  definition: (slug: string, id: string) => [slug, 'task-attributes', 'definition', id] as const,
  versions: (slug: string, id: string, versions: readonly number[]) =>
    [slug, 'task-attributes', 'versions', id, versions.join(',')] as const,
};

function useSlug(): string {
  const scoped = useOrgSlugOptional();
  const { slug } = useParams<{ slug: string }>();
  return scoped ?? slug ?? '';
}

/** At most `max` tasks run at once; the rest wait in FIFO order. */
function createLimiter(max: number): <T>(run: () => Promise<T>) => Promise<T> {
  let active = 0;
  const waiting: (() => void)[] = [];
  const release = (): void => {
    const next = waiting.shift();
    if (next) next(); // transfer the occupied slot to the queued read
    else active -= 1;
  };
  return async <T>(run: () => Promise<T>): Promise<T> => {
    if (active >= max) await new Promise<void>((resolve) => waiting.push(resolve));
    else active += 1;
    try {
      return await run();
    } finally {
      release();
    }
  };
}

const limiters = new WeakMap<QueryClient, ReturnType<typeof createLimiter>>();
function limiterFor(qc: QueryClient): ReturnType<typeof createLimiter> {
  let limiter = limiters.get(qc);
  if (!limiter) {
    limiter = createLimiter(4);
    limiters.set(qc, limiter);
  }
  return limiter;
}

type Shaped<T> = {
  data: T | undefined;
  isLoading: boolean;
  isError: boolean;
  error: Error | null;
  isSuccess: boolean;
  isFetching: boolean;
  dataUpdatedAt: number;
  refetch: () => Promise<unknown>;
};
const shape = <T>(q: Shaped<T>): TaskAttributesQuery<T> => ({
  data: q.data,
  isLoading: q.isLoading,
  isError: q.isError,
  error: q.error,
  isSuccess: q.isSuccess,
  isFetching: q.isFetching,
  dataUpdatedAt: q.dataUpdatedAt,
  refetch: q.refetch,
});

function readAtTarget(target: string | null, signal: AbortSignal) {
  signal.throwIfAborted();
  if (target === null || target !== currentGeneration()) throw new StaleTargetError();
  return { pinnedRead: target, signal };
}

export const realTaskAttributesApi: TaskAttributesApi = {
  useDefinitionList: (enabled = true, visit) => {
    const slug = useSlug();
    const recovery = useSyncExternalStore(subscribeNativeRecovery, getNativeRecoveryState, getNativeRecoveryState);
    const target = useTargetGeneration();
    const query = useQuery({
      queryKey: [...taskAttributeKeys.list(slug), target, visit],
      queryFn: ({ signal }) => taskAttributes.listDefinitions(slug, { include_archived: true }, readAtTarget(target, signal)),
      enabled: enabled && !!slug && target !== null && recovery === null,
      refetchOnMount: 'always',
      staleTime: 0,
    });
    return shape({
      ...query,
      data: query.isFetchedAfterMount && query.isSuccess ? query.data : undefined,
      isSuccess: query.isFetchedAfterMount && query.isSuccess,
    });
  },
  useDefinitionReads: (ids, enabled, visit) => {
    const slug = useSlug();
    const qc = useQueryClient();
    const limit = limiterFor(qc);
    const target = useTargetGeneration();
    const recovery = useSyncExternalStore(subscribeNativeRecovery, getNativeRecoveryState, getNativeRecoveryState);
    const results = useQueries({
      queries: ids.map((id) => ({
        queryKey: [...taskAttributeKeys.definition(slug, id), target, 'row', visit],
        queryFn: ({ signal }) => limit(() => taskAttributes.getDefinition(slug, id, undefined, readAtTarget(target, signal))),
        enabled: enabled && !!slug && target !== null && recovery === null,
        staleTime: 0,
        refetchOnMount: 'always' as const,
      })),
    });
    const byId: Record<string, TaskAttributesQuery<AttributeDefinitionRead>> = {};
    ids.forEach((id, index) => {
      const result = results[index];
      if (result) byId[id] = shape({
        ...result,
        data: result.isFetchedAfterMount && result.isSuccess ? result.data : undefined,
        isSuccess: result.isFetchedAfterMount && result.isSuccess,
      });
    });
    return byId;
  },
  useDefinition: (definitionId) => {
    const slug = useSlug();
    const target = useTargetGeneration();
    const query = useQuery({
      queryKey: [...taskAttributeKeys.definition(slug, definitionId ?? ''), target],
      queryFn: ({ signal }) => taskAttributes.getDefinition(slug, definitionId ?? '', undefined, readAtTarget(target, signal)),
      enabled: !!slug && !!definitionId && target !== null,
      refetchOnMount: 'always',
      staleTime: 0,
    });
    return shape({
      ...query,
      data: query.isFetchedAfterMount && query.isSuccess ? query.data : undefined,
      isSuccess: query.isFetchedAfterMount && query.isSuccess,
    });
  },
  useDefinitionVersions: (definitionId, versions, enabled) => {
    const slug = useSlug();
    const qc = useQueryClient();
    const limit = limiterFor(qc);
    const target = useTargetGeneration();
    const query = useQuery({
      queryKey: [...taskAttributeKeys.versions(slug, definitionId, versions), target],
      // All-or-nothing: one failed version GET fails the whole page.
      queryFn: ({ signal }) => Promise.all(versions.map((version) =>
        limit(() => taskAttributes.getDefinition(slug, definitionId, { version }, readAtTarget(target, signal))))),
      enabled: enabled && !!slug && target !== null && versions.length > 0,
      refetchOnMount: 'always',
      staleTime: 0,
    });
    const admitted = query.isFetchedAfterMount && query.isSuccess && !query.isFetching;
    return shape({ ...query, data: admitted ? query.data : undefined, isSuccess: admitted });
  },
  useTaskAttributeActions: () => {
    const slug = useSlug();
    const qc = useQueryClient();
    const target = useTargetGeneration();
    const actions: TaskAttributeActions = {
      create: (body) => taskAttributes.createDefinition(slug, { ...body, expected_version: 0 }),
      update: (definitionId, body) => taskAttributes.updateDefinition(slug, definitionId, body),
      archive: (definitionId, expectedVersion) => taskAttributes.archiveDefinition(slug, definitionId, expectedVersion),
      readList: () => qc.fetchQuery<AttributeDefinitionsRead>({
        queryKey: [...taskAttributeKeys.list(slug), target],
        queryFn: ({ signal }) => taskAttributes.listDefinitions(slug, { include_archived: true }, readAtTarget(target, signal)),
        staleTime: 0,
      }),
      readDefinition: (definitionId) => qc.fetchQuery<AttributeDefinitionRead>({
        queryKey: [...taskAttributeKeys.definition(slug, definitionId), target],
        queryFn: ({ signal }) => taskAttributes.getDefinition(slug, definitionId, undefined, readAtTarget(target, signal)),
        staleTime: 0,
      }),
      isDefinitionCurrent: (definitionId) => {
        const state = qc.getQueryState([...taskAttributeKeys.definition(slug, definitionId), target]);
        return state?.status === 'success' && state.fetchStatus === 'idle';
      },
      // After a confirmed write: the list and every per-definition read of this org.
      refreshList: () => qc.invalidateQueries({ queryKey: taskAttributeKeys.all(slug) }),
    };
    return actions;
  },
};
