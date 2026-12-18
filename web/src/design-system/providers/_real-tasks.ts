import {
  useInfiniteQuery,
  useIsMutating,
  useMutation,
  useQuery,
  useQueryClient,
} from '@tanstack/react-query';
import { useCallback, useEffect, useMemo, useRef } from 'react';
import { useParams } from 'react-router-dom';
import { ApiError, subscribeSSE, tasks as tasksApi } from '@/lib/api';
import type { TaskEvent } from '@/lib/api/types';
import type { AttributeFilter } from '@/lib/api/taskRootsFilters';
import { retryTransientTaskList, TASK_LIST_RETRY_DELAY_MS } from './_task-list-retry';
import type {
  CancelTaskArgs,
  CancelTaskResult,
  InfiniteQueryLike,
  MutationLike,
  QueryLike,
  ResolveEscalationArgs,
  ResolveEscalationResult,
  TaskListStream,
  TaskListStreamError,
  TaskListStreams,
  TaskTailSSECallbacks,
  RevisitTaskArgs,
  SubmitTaskArgs,
  SubmitTaskResult,
  RevisitTaskResult,
  TasksApi,
  TaskDiscussionActions,
  TasksListPage,
} from './DataContext';

function useRealOrgSlug(): string {
  const { slug } = useParams<{ slug: string }>();
  return slug ?? '';
}

// Shared invalidation for every surface that reads task status. The task LIST
// is served by FOUR query families — 'tasks', 'tasks-infinite', 'tasks-roots',
// and 'tasks-roots-infinite' (TasksPage reads the last one) — each keyed as
// [family, slug, params]. React Query's invalidateQueries prefix-matches array
// keys element-by-element, so invalidating ['tasks', slug] alone never reaches
// the other three families (different first element), leaving the list showing
// a stale status after a detail-page mutation (THR-069 msg78). Foreground
// polling on the infinite lists is disabled, so onSuccess invalidation is the
// only refresh path. A predicate on key[0].startsWith('tasks') covers all four
// families in one shot; 'task' and 'task-recall' don't start with 'tasks', so
// the detail/recall keys are correctly excluded and invalidated explicitly.
// 'task-chain-block' is Task detail's second read of the same Task GET (chain,
// blockers and the audit projection behind "Last start"); it follows the
// detail key so the two never disagree after a lifecycle change.
const TASK_DETAIL_KEYS = ['task', 'task-chain-block'];

function invalidateTaskViews(
  qc: ReturnType<typeof useQueryClient>,
  slug: string,
  taskId?: string,
  allDetails = false,
): Promise<void> {
  const refreshes = [qc.invalidateQueries({
    predicate: (query) => {
      const key = query.queryKey;
      return (
        Array.isArray(key) &&
        typeof key[0] === 'string' &&
        (key[0].startsWith('tasks') || (allDetails && TASK_DETAIL_KEYS.includes(key[0]))) &&
        key[1] === slug
      );
    },
  })];
  if (taskId) {
    for (const family of TASK_DETAIL_KEYS) {
      refreshes.push(qc.invalidateQueries({ queryKey: [family, slug, taskId] }));
    }
  }
  return Promise.all(refreshes).then(() => undefined);
}

// Refetch one task's shown task and chain views through their queries. A
// newer refetch cancels an older one, so a late response never wins.
function refreshTaskDetails(qc: ReturnType<typeof useQueryClient>, slug: string, taskId: string): Promise<void> {
  return Promise.all(
    TASK_DETAIL_KEYS.map((family) => qc.invalidateQueries({ queryKey: [family, slug, taskId] })),
  ).then(() => undefined);
}

function useTasksList(params?: { status?: string; limit?: number }) {
  const slug = useRealOrgSlug();
  return useQuery({
    queryKey: ['tasks', slug, params],
    queryFn: () => tasksApi.listTasks(slug, params),
    enabled: !!slug,
    refetchInterval: 10_000,
  }) as QueryLike<Awaited<ReturnType<typeof tasksApi.listTasks>>>;
}

function useTasksInfiniteList(
  params?: { status?: string },
): InfiniteQueryLike<TasksListPage> {
  const slug = useRealOrgSlug();
  // Cap the per-page payload — 50 keeps SSR + initial paint cheap while still
  // covering most viewports in a single fetch. Backend default is 20 but we
  // ask for more to reduce round-trips during scroll.
  const PAGE_SIZE = 50;
  const q = useInfiniteQuery<TasksListPage>({
    queryKey: ['tasks-infinite', slug, params],
    initialPageParam: undefined,
    queryFn: ({ pageParam }) =>
      tasksApi.listTasks(slug, {
        ...(params?.status ? { status: params.status } : {}),
        limit: PAGE_SIZE,
        ...(pageParam ? { before: pageParam as string } : {}),
      }),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    enabled: !!slug,
    // Foreground polling is disabled for the infinite list — pages would
    // re-fetch independently and confuse the cursor chain. The SSE
    // invalidation on `['tasks', slug]` already wakes the bounded list;
    // separate keying isolates the two surfaces.
  });
  return {
    data: q.data ? { pages: q.data.pages } : undefined,
    isLoading: q.isLoading,
    isError: q.isError,
    error: (q.error as Error | null) ?? null,
    fetchNextPage: () => q.fetchNextPage(),
    hasNextPage: !!q.hasNextPage,
    isFetchingNextPage: q.isFetchingNextPage,
  };
}

function useTasksRoots(
  params?: { status?: string; limit?: number; assigned_agent?: string },
) {
  const slug = useRealOrgSlug();
  return useQuery({
    queryKey: ['tasks-roots', slug, params],
    queryFn: () => tasksApi.listTaskRoots(slug, params),
    enabled: !!slug,
    refetchInterval: 10_000,
  }) as QueryLike<Awaited<ReturnType<typeof tasksApi.listTaskRoots>>>;
}

function useTasksRootsInfinite(
  params?: { status?: string; assigned_agent?: string },
): InfiniteQueryLike<TasksListPage> {
  const slug = useRealOrgSlug();
  const PAGE_SIZE = 50;
  const q = useInfiniteQuery<TasksListPage>({
    queryKey: ['tasks-roots-infinite', slug, params],
    initialPageParam: undefined,
    queryFn: ({ pageParam }) =>
      tasksApi.listTaskRoots(slug, {
        ...(params?.status ? { status: params.status } : {}),
        ...(params?.assigned_agent ? { assigned_agent: params.assigned_agent } : {}),
        limit: PAGE_SIZE,
        ...(pageParam ? { before: pageParam as string } : {}),
      }),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    enabled: !!slug,
  });
  return {
    data: q.data ? { pages: q.data.pages } : undefined,
    isLoading: q.isLoading,
    isError: q.isError,
    error: (q.error as Error | null) ?? null,
    fetchNextPage: () => q.fetchNextPage(),
    hasNextPage: !!q.hasNextPage,
    isFetchingNextPage: q.isFetchingNextPage,
  };
}

// Tasks list owners. Ordinary partitions use their own key family so an
// ordinary `status=escalated` traversal never shares a cache entry, cursor or
// error with the attention traversal, even when both send identical requests.
// Both families start with 'tasks', so invalidateTaskViews reaches them.
const TASK_LIST_ORDINARY_FAMILY = 'tasks-list-ordinary';
const TASK_LIST_ATTENTION_FAMILY = 'tasks-roots-infinite';
const TASK_LIST_PAGE_SIZE = 50;

function useTaskListStream(
  slug: string,
  family: string,
  owner: string,
  status: string,
  assignedAgent: string | undefined,
  enabled: boolean,
  attributes: readonly AttributeFilter[] = NO_ATTRIBUTES,
): TaskListStream {
  const qc = useQueryClient();
  const params = assignedAgent ? { status, assigned_agent: assignedAgent } : { status };
  // Attribute occurrences are part of the owner identity: a filter change is a
  // new traversal from page 1, so an old cursor never rides a new filter.
  const queryKey = attributes.length ? [family, slug, params, attributes] : [family, slug, params];
  const keyHash = JSON.stringify(queryKey);
  const active = enabled && !!slug;
  const q = useInfiniteQuery<TasksListPage>({
    queryKey,
    initialPageParam: undefined,
    queryFn: ({ pageParam }) =>
      tasksApi.listTaskRoots(slug, {
        status,
        ...(assignedAgent ? { assigned_agent: assignedAgent } : {}),
        limit: TASK_LIST_PAGE_SIZE,
        ...(pageParam ? { before: pageParam as string } : {}),
      }, attributes),
    getNextPageParam: (last) => last.next_cursor ?? undefined,
    enabled: active,
    // THR-404: one quiet retry for a transient daemon 503 (census contention);
    // every other failure keeps the global retry:false and shows the error box.
    retry: retryTransientTaskList,
    retryDelay: TASK_LIST_RETRY_DELAY_MS,
  });
  const latest = useRef(q);
  latest.current = q;
  // One accepted operation per owner: a second advance/refresh/retry while this
  // owner's query is fetching (for any reason) is coalesced, never queued.
  const operation = useRef<{ key: string } | null>(null);
  const run = useCallback(async (work: () => Promise<unknown>) => {
    if (!active) return;
    if (operation.current?.key === keyHash) return;
    if (qc.getQueryState(JSON.parse(keyHash) as unknown[])?.fetchStatus === 'fetching') return;
    const token = { key: keyHash };
    operation.current = token;
    try {
      await work();
    } finally {
      if (operation.current === token) operation.current = null;
    }
  }, [active, keyHash, qc]);
  const fetchNextPage = useCallback((options?: { explicit?: boolean }) => run(async () => {
    const current = latest.current;
    if (!current.hasNextPage) return;
    // A failed continuation resumes only on explicit Retry; a failed initial
    // load or refresh must reconcile before its stale chain advances again.
    if (current.isFetchNextPageError ? !options?.explicit : current.isError) return;
    // An invalidation that lands while this continuation is in flight is
    // otherwise cleared by the continuation's own success (for example after
    // remounting onto the in-flight fetch). Finish, then reconcile this owner
    // by its own key: the observer may have moved to another org/filter while
    // awaiting, so re-mark exactly this key (refetching it only if active).
    const hash = keyHash;
    let invalidated = false;
    const unsubscribe = qc.getQueryCache().subscribe((event) => {
      if (event.type === 'updated' && event.action.type === 'invalidate' &&
        JSON.stringify(event.query.queryKey) === hash) invalidated = true;
    });
    try {
      await current.fetchNextPage({ cancelRefetch: false });
    } finally {
      unsubscribe();
    }
    if (invalidated) {
      await qc.invalidateQueries({ queryKey: JSON.parse(hash) as unknown[], exact: true }, { cancelRefetch: false });
    }
  }), [keyHash, qc, run]);
  const refresh = useCallback(() => run(() => latest.current.refetch({ cancelRefetch: false })), [run]);
  const retry = useCallback(
    () => (latest.current.isFetchNextPageError ? fetchNextPage({ explicit: true }) : refresh()),
    [fetchNextPage, refresh],
  );
  const tasks = useMemo(() => {
    const seen = new Set<string>();
    return (q.data?.pages.flatMap((page) => page.tasks) ?? []).filter((task) => {
      if (
        task.status !== status ||
        (assignedAgent && task.assigned_agent !== assignedAgent) ||
        task.parent_task_id ||
        seen.has(task.task_id)
      ) return false;
      seen.add(task.task_id);
      return true;
    });
  }, [q.data, status, assignedAgent]);
  const isInitialPending = active && q.isPending && !q.isError;
  const error = useMemo(() => projectStreamError(q.error), [q.error]);
  return useMemo(() => ({
    owner,
    status,
    tasks,
    isInitialPending,
    isInitialError: q.isLoadingError,
    isStale: q.isRefetchError,
    isContinuationError: q.isFetchNextPageError,
    isRefreshing: q.isRefetching,
    isFetchingNextPage: q.isFetchingNextPage,
    hasNextPage: !!q.hasNextPage,
    fetchNextPage,
    refresh,
    retry,
    error,
  }), [owner, status, tasks, isInitialPending, q.isLoadingError, q.isRefetchError, q.isFetchNextPageError,
    q.isRefetching, q.isFetchingNextPage, q.hasNextPage, fetchNextPage, refresh, retry, error]);
}

const NO_ATTRIBUTES: readonly AttributeFilter[] = [];

/** THR-390 PR8: `{status, code, errors}` from an `ApiError`; string reasons only. */
function projectStreamError(error: unknown): TaskListStreamError | null {
  if (!(error instanceof ApiError)) return null;
  const errors: Record<string, string[]> = {};
  const detail = error.detail as { errors?: unknown } | null;
  const raw = detail && typeof detail === 'object' ? detail.errors : undefined;
  if (raw && typeof raw === 'object') {
    for (const [field, reasons] of Object.entries(raw as Record<string, unknown>)) {
      if (Array.isArray(reasons)) errors[field] = reasons.filter((r): r is string => typeof r === 'string');
    }
  }
  return { status: error.status, code: error.code, errors };
}

function useTasksListStreams(
  filters?: { status?: string; assigned_agent?: string; statuses?: readonly string[]; attributes?: readonly AttributeFilter[] },
): TaskListStreams {
  const slug = useRealOrgSlug();
  const agent = filters?.assigned_agent || undefined;
  const statusSet = filters?.statuses?.length ? filters.statuses : filters?.status ? [filters.status] : null;
  const selected = (status: string) => !statusSet || statusSet.includes(status);
  const attributes = filters?.attributes?.length ? filters.attributes : NO_ATTRIBUTES;
  const ordinary = (status: string) =>
    [slug, TASK_LIST_ORDINARY_FAMILY, status, status, agent, selected(status), attributes] as const;
  // Fixed, finite owners (hook order never varies); unselected owners are disabled.
  const pending = useTaskListStream(...ordinary('pending'));
  const inProgress = useTaskListStream(...ordinary('in_progress'));
  const escalated = useTaskListStream(...ordinary('escalated'));
  const completed = useTaskListStream(...ordinary('completed'));
  const failed = useTaskListStream(...ordinary('failed'));
  const cancelled = useTaskListStream(...ordinary('cancelled'));
  const superseded = useTaskListStream(...ordinary('superseded'));
  // Waiting on you keeps its established independent, filter-free traversal.
  const attention = useTaskListStream(slug, TASK_LIST_ATTENTION_FAMILY, 'attention', 'escalated', undefined, true);
  const statusKey = statusSet ? statusSet.join('\u0000') : '';
  const ordinaryStreams = useMemo(
    () => [pending, inProgress, escalated, completed, failed, cancelled, superseded]
      .filter((stream) => !statusKey || statusKey.split('\u0000').includes(stream.status)),
    [pending, inProgress, escalated, completed, failed, cancelled, superseded, statusKey],
  );
  return useMemo(() => ({ ordinary: ordinaryStreams, attention }), [ordinaryStreams, attention]);
}

function useTask(taskId: string | undefined) {
  const slug = useRealOrgSlug();
  return useQuery({
    queryKey: ['task', slug, taskId],
    queryFn: () => tasksApi.getTask(slug, taskId as string),
    // Daemon returns an envelope; consumers want the bare TaskRecord.
    select: (response) => ({ ...response.task, pause: response.pause ?? response.task.pause }),
    enabled: !!slug && !!taskId,
  });
}

const RECALL_MAX_RETRIES = 3;
const RECALL_RETRY_BASE_MS = 500;

function useTaskRecall(taskId: string | undefined) {
  const slug = useRealOrgSlug();
  return useQuery({
    queryKey: ['task-recall', slug, taskId],
    // tree=true expands children into nested TaskRecallNode payloads;
    // without it, `children` is a flat list of task-ID strings that the
    // TaskRecallTree component cannot render.
    queryFn: () => tasksApi.recallTask(slug, taskId as string, { tree: true }),
    enabled: !!slug && !!taskId,
    // The recall route answers a transient 503 when its per-node read budget
    // meets DB-lock contention. Retry only that status, up to 3 times with
    // 500ms/1s/2s backoff; every other failure surfaces immediately.
    retry: (failureCount, error) =>
      failureCount < RECALL_MAX_RETRIES && error instanceof ApiError && error.status === 503,
    retryDelay: (attemptIndex) => RECALL_RETRY_BASE_MS * 2 ** attemptIndex,
  });
}

function useTaskTailSSE(
  taskId: string | undefined,
  onEvent: (ev: TaskEvent) => void,
  callbacks?: TaskTailSSECallbacks,
): void {
  const slug = useRealOrgSlug();
  const qc = useQueryClient();
  useEffect(() => {
    if (!slug || !taskId) return;
    const ctl = new AbortController();
    subscribeSSE<TaskEvent>(tasksApi.taskEventsPath(slug, taskId), {
      signal: ctl.signal,
      onOpen: callbacks?.onOpen,
      onMessage: (ev) => {
        onEvent(ev);
        if (ev.type === 'task_complete' || ev.type === 'task_failed' || ev.type === 'task_blocked') {
          invalidateTaskViews(qc, slug, taskId);
        } else if (ev.type === 'progress' || ev.type === 'completion_reported') {
          // Live session beats: a session has started or just reported, so
          // the session_start audit projection ("Last start") may be stale.
          qc.invalidateQueries({ queryKey: ['task-chain-block', slug, taskId] });
        }
      },
    }).catch((error: unknown) => {
      if (!ctl.signal.aborted) callbacks?.onError?.(error);
    });
    return () => ctl.abort();
  }, [slug, taskId, qc, onEvent]);
}

function useCancelTask(taskId: string): MutationLike<CancelTaskArgs, CancelTaskResult> {
  const slug = useRealOrgSlug();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: CancelTaskArgs) => tasksApi.cancelTask(slug, taskId, body),
    onSuccess: () => {
      invalidateTaskViews(qc, slug, taskId);
    },
  });
}

function useSubmitTask(): MutationLike<SubmitTaskArgs, SubmitTaskResult> {
  const slug = useRealOrgSlug();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: SubmitTaskArgs) => tasksApi.submitTask(slug, body),
    onSuccess: () => {
      invalidateTaskViews(qc, slug);
    },
  });
}

function useRevisitTask(taskId: string): MutationLike<RevisitTaskArgs, RevisitTaskResult> {
  const slug = useRealOrgSlug();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: RevisitTaskArgs) => tasksApi.revisitTask(slug, taskId, body),
    onSuccess: () => {
      invalidateTaskViews(qc, slug, taskId);
    },
  });
}

function useResolveEscalation(taskId: string): MutationLike<ResolveEscalationArgs, ResolveEscalationResult> {
  const slug = useRealOrgSlug();
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ResolveEscalationArgs) =>
      tasksApi.resolveEscalation(slug, taskId, body),
    onSuccess: () => {
      invalidateTaskViews(qc, slug, taskId);
    },
  });
}

function useTaskDiscussion(taskId: string): TaskDiscussionActions {
  const slug = useRealOrgSlug();
  const qc = useQueryClient();
  return useMemo(() => ({
    preview: (body, signal) => tasksApi.previewTaskDiscussion(slug, taskId, body, signal),
    commit: (body) => tasksApi.commitTaskDiscussion(slug, taskId, body),
    receipt: (key, generation) => tasksApi.getTaskDiscussionReceipt(slug, taskId, key, generation),
    destination: async (generation) => {
      const response = await tasksApi.getTask(slug, taskId, { pinnedRead: generation });
      // This read only answers the lookup and never writes the shared cache:
      // a superseded lookup landing after a newer send was settled must not
      // replace the verified link. Shown views refresh through their own
      // ordered queries (the Tasks list too; other steps refetch when shown).
      void invalidateTaskViews(qc, slug);
      await refreshTaskDetails(qc, slug, taskId);
      return response.task.discussion ?? null;
    },
    settled: async (threadId) => {
      // Every task in the tree may now show the link: refresh all task details.
      await Promise.all([
        invalidateTaskViews(qc, slug, taskId, true),
        qc.invalidateQueries({ queryKey: ['threads', slug] }),
        qc.invalidateQueries({ queryKey: ['thread', slug, threadId] }),
        qc.invalidateQueries({ queryKey: ['thread-messages', slug, threadId] }),
        qc.invalidateQueries({ queryKey: ['thread-tasks', slug, threadId] }),
      ]);
    },
    refresh: async () => {
      // The outcome comes only from this call's OWN task and chain reads,
      // never from cache state: another writer (a saved draft's destination
      // lookup, a progress refresh, a receipt settle) can put success in the
      // cache, and invalidation absorbs fetch errors. These reads are
      // gate-only and never write the cache: a superseded Retry landing after
      // a newer send was settled must not replace the verified link. Shown
      // views refresh through their own ordered queries.
      void invalidateTaskViews(qc, slug);
      const [reads] = await Promise.all([
        Promise.allSettled(
          TASK_DETAIL_KEYS.map(async () => {
            const response = await tasksApi.getTask(slug, taskId);
            if (response.task?.task_id !== taskId) throw new Error('task_selection_mismatch');
          }),
        ),
        refreshTaskDetails(qc, slug, taskId),
      ]);
      return reads.every((read) => read.status === 'fulfilled');
    },
  }), [qc, slug, taskId]);
}

function usePauseTask(taskId: string): ReturnType<TasksApi['usePauseTask']> {
  const slug = useRealOrgSlug();
  const qc = useQueryClient();
  const mutationKey = ['task-pause-control', slug, taskId];
  const active = useIsMutating({ mutationKey });
  const mutation = useMutation({
    mutationKey,
    mutationFn: (body: { expected_generation: number }) => tasksApi.pauseTask(slug, taskId, body.expected_generation),
    retry: false,
    onSuccess: () => invalidateTaskViews(qc, slug, undefined, true),
    onError: () => invalidateTaskViews(qc, slug, undefined, true),
  });
  return { mutateAsync: mutation.mutateAsync, isPending: mutation.isPending || active > 0 };
}

function useResumeTask(taskId: string): ReturnType<TasksApi['useResumeTask']> {
  const slug = useRealOrgSlug();
  const qc = useQueryClient();
  const mutationKey = ['task-pause-control', slug, taskId];
  const active = useIsMutating({ mutationKey });
  const mutation = useMutation({
    mutationKey,
    mutationFn: (body: { expected_generation: number }) => tasksApi.resumeTask(slug, taskId, body.expected_generation),
    retry: false,
    onSuccess: () => invalidateTaskViews(qc, slug, undefined, true),
    onError: () => invalidateTaskViews(qc, slug, undefined, true),
  });
  return { mutateAsync: mutation.mutateAsync, isPending: mutation.isPending || active > 0 };
}

export const realTasksApi: TasksApi = {
  usePauseTask,
  useResumeTask,
  useTasksList,
  useTasksInfiniteList,
  useTasksRoots,
  useTasksRootsInfinite,
  useTasksListStreams,
  useTask: useTask as TasksApi['useTask'],
  useTaskRecall: useTaskRecall as TasksApi['useTaskRecall'],
  useTaskTailSSE,
  useCancelTask,
  useSubmitTask,
  useRevisitTask,
  useResolveEscalation,
  useTaskDiscussion,
};
