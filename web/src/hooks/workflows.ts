import { useEffect, useMemo, useState } from 'react';
import { useParams } from 'react-router-dom';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { getSequentialRunV2, getTaskSequentialWorkflows, listSequentialRunsV2 } from '@/lib/api/workflowSequential';
import { useData } from '@/design-system/providers/DataContext';
import { admittedSequentialRead, isNetworkFailure } from '@/design-system/providers/_real-workflows';
export type { SetupPin, GenericDefinitionPin, DefinitionPin, SequentialLimits, GenericSequentialLimits, SetupCommand } from '@/lib/api/workflowSequential';
export const useWorkflowSetupStatus: ReturnType<typeof useData>['workflows']['useWorkflowSetupStatus'] = (scope) => useData().workflows.useWorkflowSetupStatus(scope);
export const useSequentialDefinitions: ReturnType<typeof useData>['workflows']['useSequentialDefinitions'] = () => useData().workflows.useSequentialDefinitions();
export const useSequentialDefinition: ReturnType<typeof useData>['workflows']['useSequentialDefinition'] = (id) => useData().workflows.useSequentialDefinition(id);
export const useSequentialSettings: ReturnType<typeof useData>['workflows']['useSequentialSettings'] = (id) => useData().workflows.useSequentialSettings(id);
export const useSequentialRuns: ReturnType<typeof useData>['workflows']['useSequentialRuns'] = () => useData().workflows.useSequentialRuns();
export const useSequentialRun: ReturnType<typeof useData>['workflows']['useSequentialRun'] = (id) => useData().workflows.useSequentialRun(id);
export const useTaskSequentialWorkflow: ReturnType<typeof useData>['workflows']['useTaskSequentialWorkflow'] = (id) => useData().workflows.useTaskSequentialWorkflow(id);
export const useSequentialSettingsActions: ReturnType<typeof useData>['workflows']['useSequentialSettingsActions'] = () => useData().workflows.useSequentialSettingsActions();
export const useSequentialSettingsFence: ReturnType<typeof useData>['workflows']['useSequentialSettingsFence'] = () => useData().workflows.useSequentialSettingsFence();


/** Additive @2 reads share @1/original-save admission and refusal fencing (AC11). */
function useSequentialProjection<T extends { org_slug: string }>(kind: string, id: string,
  load: (slug: string, signal: AbortSignal) => Promise<T>) {
  const { slug = '' } = useParams();
  const qc = useQueryClient();
  const owner = useMemo(() => ({ slug, kind, id, active: true, sequence: 0 }), [slug, kind, id]);
  const query = useQuery({ queryKey: ['workflow-sequential', slug, 'v2', kind, id],
    queryFn: ({ signal }) => {
      const sequence = ++owner.sequence;
      const current = () => owner.active && owner.sequence === sequence && !signal.aborted;
      return admittedSequentialRead(qc, slug, () => false, async readSignal => {
        try {
          const value = await load(slug, readSignal);
          if (!current() || value.org_slug !== slug) throw new Error('late_org_response');
          return value;
        } catch (error) {
          if (!current()) throw new Error('late_org_response');
          throw error;
        }
      }, signal);
    }, enabled: !!slug && !!id, retry: false, staleTime: 0, gcTime: 0,
    placeholderData: undefined, refetchOnMount: 'always', refetchOnWindowFocus: 'always' });
  useEffect(() => {
    owner.active = true;
    return () => {
      owner.active = false;
      owner.sequence++;
      const queryKey = ['workflow-sequential', slug, 'v2', kind, id];
      void qc.cancelQueries({ queryKey, exact: true });
      qc.removeQueries({ queryKey, exact: true });
    };
  }, [qc, owner, slug, kind, id]);
  const loaded = query.isFetchedAfterMount && query.data?.org_slug === slug;
  const retained = loaded && query.isError && isNetworkFailure(query.error);
  return { ...query, isError: query.isError && !retained,
    data: loaded && (!query.isError || retained) ? query.data : undefined,
    refreshFailed: retained, refreshError: retained ? query.error : null };
}

function useSequentialPage<T extends { org_slug: string; next_cursor: string | null }>(kind: string, id: string,
  load: (slug: string, signal: AbortSignal, cursor?: string) => Promise<T | import('@/lib/api/types').SequentialProjectionUnavailable>) {
  const { slug = '' } = useParams();
  const scope = JSON.stringify([slug, kind, id]);
  const [page, setPage] = useState<{ scope: string; cursor?: string }>({ scope });
  const cursor = page.scope === scope ? page.cursor : undefined;
  useEffect(() => { setPage({ scope }); }, [scope]);
  const query = useSequentialProjection(kind, JSON.stringify([id, cursor]), (org, signal) => load(org, signal, cursor));
  const data = query.data;
  const nextCursor = data && 'next_cursor' in data ? data.next_cursor : null;
  return { ...query,
    nextPage: () => { if (nextCursor && !query.isFetching) setPage({ scope, cursor: nextCursor }); },
    refetch: async () => {
      if (cursor !== undefined) { setPage({ scope }); return; }
      return query.refetch();
    },
  };
}

export const useSequentialRunsV2 = () => useSequentialPage('runs', 'all', listSequentialRunsV2);
export const useSequentialRunV2 = (id: string) => useSequentialProjection('run', id, (slug, signal) => getSequentialRunV2(slug, id, signal));
export const useTaskSequentialWorkflows = (id: string) => useSequentialPage('task', id, (slug, signal, cursor) => getTaskSequentialWorkflows(slug, id, signal, cursor));

export const useSequentialSetupDefinitions: ReturnType<typeof useData>['workflows']['useSequentialSetupDefinitions'] = (enabled, scope) => useData().workflows.useSequentialSetupDefinitions(enabled, scope);
export const useSequentialSetupSettings: ReturnType<typeof useData>['workflows']['useSequentialSetupSettings'] = (id, scope) => useData().workflows.useSequentialSetupSettings(id, scope);

/** Task detail groups all cursor pages before sorting by the existing run number.
 * A refused later page discards the whole projection; no partial empty claim. */
export const useTaskRunGroups = (id: string) => useSequentialProjection('task-groups', id, async (slug, signal) => {
  const first = await getTaskSequentialWorkflows(slug, id, signal);
  if (!('runs' in first)) return first;
  const runs = [...first.runs];
  const cursors = new Set<string>();
  let cursor = first.next_cursor;
  while (cursor) {
    if (cursors.has(cursor)) throw new Error('sequential_cursor_repeated');
    cursors.add(cursor);
    const page = await getTaskSequentialWorkflows(slug, id, signal, cursor);
    if (!('runs' in page)) return page;
    runs.push(...page.runs);
    cursor = page.next_cursor;
  }
  runs.sort((a, b) => (b.abi === '@1' ? b.run.run_number : b.run_number) - (a.abi === '@1' ? a.run.run_number : a.run_number));
  return { ...first, runs, next_cursor: null };
});
