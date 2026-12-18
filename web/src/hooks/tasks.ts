/**
 * Public, provider-aware tasks hooks.
 *
 * Every hook is a one-liner that reads `useData().tasks` and forwards.
 * Compositions in `features/` and `prototypes/` import from this file —
 * they never reach into `design-system/providers/` directly.
 *
 * The slug is intentionally not an argument; the provider knows its own
 * active org. Compositions that need the slug for URL navigation should
 * use `useTasksRoutes()` (provider-aware) below.
 */
import { useData } from '@/design-system/providers/DataContext';

export { TASK_LIST_STATUSES } from '@/design-system/providers/DataContext';
export type { TaskListStream, TaskListStreamError, TaskListStreams } from '@/design-system/providers/DataContext';
export type { DiscussionCommitArgs, DiscussionDraftArgs, DiscussionPreviewResult, DiscussionReceiptLookup, DiscussionReceiptResult, TaskDiscussionActions } from '@/design-system/providers/DataContext';

/**
 * Provider-aware route builder for the tasks feature. Compositions
 * use this instead of hardcoding `/orgs/${slug}/tasks/...` paths,
 * so the same JSX works under both the real and the prototype routes.
 */
export const useTasksRoutes = () => useData().useTasksRoutes();

// ---------------------------------------------------------------------------
// Reads
// ---------------------------------------------------------------------------

export const useTasksList: ReturnType<typeof useData>['tasks']['useTasksList'] = (
  params,
) => useData().tasks.useTasksList(params);

export const useTasksInfiniteList: ReturnType<typeof useData>['tasks']['useTasksInfiniteList'] = (
  params,
) => useData().tasks.useTasksInfiniteList(params);

export const useTasksRoots: ReturnType<typeof useData>['tasks']['useTasksRoots'] = (
  params,
) => useData().tasks.useTasksRoots(params);

export const useTasksRootsInfinite: ReturnType<typeof useData>['tasks']['useTasksRootsInfinite'] = (
  params,
) => useData().tasks.useTasksRootsInfinite(params);

export const useTasksListStreams: ReturnType<typeof useData>['tasks']['useTasksListStreams'] = (
  filters,
) => useData().tasks.useTasksListStreams(filters);

export const useTask: ReturnType<typeof useData>['tasks']['useTask'] = (
  taskId,
) => useData().tasks.useTask(taskId);

export const useTaskRecall: ReturnType<typeof useData>['tasks']['useTaskRecall'] = (
  taskId,
) => useData().tasks.useTaskRecall(taskId);

// ---------------------------------------------------------------------------
// SSE
// ---------------------------------------------------------------------------

export const useTaskTailSSE: ReturnType<typeof useData>['tasks']['useTaskTailSSE'] = (
  taskId,
  onEvent,
  callbacks,
) => useData().tasks.useTaskTailSSE(taskId, onEvent, callbacks);

// ---------------------------------------------------------------------------
// Mutations
// ---------------------------------------------------------------------------

export const useCancelTask: ReturnType<typeof useData>['tasks']['useCancelTask'] = (
  taskId,
) => useData().tasks.useCancelTask(taskId);

export const useSubmitTask: ReturnType<typeof useData>['tasks']['useSubmitTask'] = () =>
  useData().tasks.useSubmitTask();

export const useRevisitTask: ReturnType<typeof useData>['tasks']['useRevisitTask'] = (
  taskId,
) => useData().tasks.useRevisitTask(taskId);

export const useResolveEscalation: ReturnType<typeof useData>['tasks']['useResolveEscalation'] = (
  taskId,
) => useData().tasks.useResolveEscalation(taskId);

/** THR-441 Founder discussion transport (preview, one explicit commit, receipt recovery). */
export const useTaskDiscussion: ReturnType<typeof useData>['tasks']['useTaskDiscussion'] = (
  taskId,
) => useData().tasks.useTaskDiscussion(taskId);

export const usePauseTask: ReturnType<typeof useData>['tasks']['usePauseTask'] = (
  taskId,
) => useData().tasks.usePauseTask(taskId);

export const useResumeTask: ReturnType<typeof useData>['tasks']['useResumeTask'] = (
  taskId,
) => useData().tasks.useResumeTask(taskId);
