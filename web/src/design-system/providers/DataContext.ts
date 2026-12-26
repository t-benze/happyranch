/**
 * Provider-agnostic data layer for compositions.
 *
 * Compositions never call TanStack Query or `lib/api` directly. They call
 * provider-aware hooks from `@/hooks/`, which forward to whatever
 * `ThreadsApi` (and future feature APIs) the surrounding provider installs.
 *
 * Two implementations exist:
 *
 * - `<AppProvider>` (production) — wires the real TanStack Query bodies in
 *   `_real-threads.ts` against the daemon.
 * - `<PrototypeProvider>` (designer sandbox) — wires the canned fixtures in
 *   `_mock-threads.ts` from `@/mocks/`.
 *
 * The hook signatures intentionally drop the `slug` argument so the same
 * composition file can render against either provider. The active slug is a
 * concern of the provider, not the consumer.
 *
 * See `web/DESIGN_SYSTEM.md` §8.
 */
import { createContext, useContext } from 'react';
import type * as Sequential from '@/lib/api/workflowSequential';
import type * as TaskAttributeTypes from '@/lib/api/taskAttributeTypes';
import type { AttributeFilter } from '@/lib/api/taskRootsFilters';
import type {
  WorkflowSetupStatus,
  HealthResponse,
  OrgsListResponse,
  SettingsSnapshot,
  ThreadDetailResponse,
  ThreadMessagesPage,
  ThreadRecord,
  ThreadListPage,
  TaskDiscussion,
} from '@/lib/api/types';
import type { threads as threadsApi } from '@/lib/api';
import type { tasks as tasksApi } from '@/lib/api';
import type { kb as kbApi } from '@/lib/api';
import type { audit as auditApi } from '@/lib/api';
import type { agents as agentsApi } from '@/lib/api';
import type { jobs as jobsApi } from '@/lib/api';
import type { DreamRecord, DreamKbCandidate, DreamListParams, DreamListResponse } from '@/lib/api/dreams';
import type {
  AssignSkillRequest,
  AssignSkillResponse,
  CatalogSkillItem,
  CreateSkillRequest,
  CreateSkillResponse,
  EditSkillRequest,
  EditSkillResponse,
  SkillDetail,
  SkillStatusResponse,
  ValidateSkillResponse,
  ValidationEvent,
} from '@/lib/api/skills';
import type { ThreadTaskSummary } from '@/lib/api/threads';
import type { workHours as workHoursApi } from '@/lib/api';
import type {
  DashboardSummaryResponse,
  JobListResponse,
  JobRecord,
  KBEntry,
  TaskEvent,
  TaskRecord,
  TaskPauseControlResponse,
  TaskRecallNode,
} from '@/lib/api/types';

// ---------------------------------------------------------------------------
// Hook-shape primitives
// ---------------------------------------------------------------------------

export interface QueryLike<T> {
  data: T | undefined;
  isLoading: boolean;
  isError: boolean;
  error: Error | null;
}

/** Minimal subset of TanStack's UseInfiniteQueryResult that consumers need.
 *  `data.pages` is the per-page payload; callers flatten as appropriate. */
export interface InfiniteQueryLike<TPage> {
  data: { pages: TPage[] } | undefined;
  isLoading: boolean;
  isError: boolean;
  error: Error | null;
  fetchNextPage: () => Promise<unknown>;
  hasNextPage: boolean;
  isFetchingNextPage: boolean;
}

export interface ThreadListQueryLike extends InfiniteQueryLike<ThreadListPage> {
  isRefreshing: boolean;
  isStale: boolean;
  retry: () => Promise<unknown>;
  refresh: () => Promise<unknown>;
}

export interface MutationLike<TArgs, TResult> {
  mutateAsync: (args: TArgs) => Promise<TResult>;
  isPending: boolean;
}

// ---------------------------------------------------------------------------
// ThreadsApi — covers every hook ThreadsPage + its dialogs consume.
// ---------------------------------------------------------------------------

export type ComposeArgs = Parameters<typeof threadsApi.composeThread>[1];
export type ComposeResult = Awaited<ReturnType<typeof threadsApi.composeThread>>;

export type SendFollowUpArgs = Parameters<typeof threadsApi.sendThreadFollowUp>[2];
export type SendFollowUpResult = Awaited<ReturnType<typeof threadsApi.sendThreadFollowUp>>;

export type InviteArgs = Parameters<typeof threadsApi.inviteToThread>[2] & { destination?: { slug: string; threadId: string } };
export type InviteResult = Awaited<ReturnType<typeof threadsApi.inviteToThread>>;

export type RemoveParticipantArgs = Parameters<typeof threadsApi.removeParticipantFromThread>[2];
export type RemoveParticipantResult = Awaited<ReturnType<typeof threadsApi.removeParticipantFromThread>>;

export type InviteGuestArgs = Parameters<typeof threadsApi.inviteThreadGuest>[2];
export type GuestInviteResult = Awaited<ReturnType<typeof threadsApi.inviteThreadGuest>>;
export type GuestSeatArgs = { guestId: string };
export type RevokeGuestResult = Awaited<ReturnType<typeof threadsApi.revokeThreadGuest>>;

export type ArchiveArgs = Parameters<typeof threadsApi.archiveThread>[2];
export type ArchiveResult = Awaited<ReturnType<typeof threadsApi.archiveThread>>;

export type ResumeArgs = void;
export type ResumeResult = Awaited<ReturnType<typeof threadsApi.resumeThread>>;

export type AbortRepliesArgs = void;
export type AbortRepliesResult = Awaited<ReturnType<typeof threadsApi.abortReplies>>;

export type RenameThreadArgs = { subject: string };
export type RenameThreadResult = Awaited<ReturnType<typeof threadsApi.renameThread>>;

export type SetThreadPinArgs = { pinned: boolean };
export type SetThreadPinResult = Awaited<ReturnType<typeof threadsApi.setThreadPinned>>;

export interface ThreadsApi {
  useThreadsInfiniteList: (status?: 'open' | 'archived') => ThreadListQueryLike;
  // Reads
  useThreadsList: (
    params?: { status?: string; limit?: number },
  ) => QueryLike<{ threads: ThreadRecord[] }>;
  useThread: (threadId: string | undefined) => QueryLike<ThreadDetailResponse>;
  useThreadMessages: (
    threadId: string | undefined,
  ) => InfiniteQueryLike<ThreadMessagesPage>;
  /** Tasks dispatched from this thread, newest-first (THR-061). Read-only. */
  useThreadTasks: (
    threadId: string | undefined,
  ) => QueryLike<ThreadTaskSummary[]>;

  // SSE (no-op under mocks)
  useThreadsInboxSSE: () => void;
  useThreadTailSSE: (threadId: string | undefined) => void;

  // Mutations — `threadId` is a per-hook argument so the call shape mirrors
  // the existing TanStack Query hooks, just with `slug` stripped.
  useComposeThread: () => MutationLike<ComposeArgs, ComposeResult>;
  useSendFollowUp: (threadId: string) => MutationLike<SendFollowUpArgs, SendFollowUpResult>;
  useInviteAgent: (threadId: string) => MutationLike<InviteArgs, InviteResult>;
  useRemoveParticipant: (
    threadId: string,
  ) => MutationLike<RemoveParticipantArgs, RemoveParticipantResult>;
  /** Founder-only desktop-app guest seats (THR-362 slice 4). The invite and
   *  new-code results carry the one-time prompt; nothing caches them. */
  useInviteGuest: (threadId: string) => MutationLike<InviteGuestArgs, GuestInviteResult>;
  useReplaceGuestCode: (threadId: string) => MutationLike<GuestSeatArgs, GuestInviteResult>;
  useRevokeGuest: (threadId: string) => MutationLike<GuestSeatArgs, RevokeGuestResult>;
  useArchiveThread: (threadId: string) => MutationLike<ArchiveArgs, ArchiveResult>;
  useResumeThread: (threadId: string) => MutationLike<ResumeArgs, ResumeResult>;
  useAbortReplies: (threadId: string) => MutationLike<AbortRepliesArgs, AbortRepliesResult>;
  /** Founder-only inline rename (THR-209). Optimistic on the detail header,
   *  list rows refetch via invalidation. */
  useRenameThread: (threadId: string) => MutationLike<RenameThreadArgs, RenameThreadResult>;
  /** Founder-only durable pin/unpin (THR-209). Optimistic with rollback. */
  useSetThreadPinned: (threadId: string) => MutationLike<SetThreadPinArgs, SetThreadPinResult>;
}

// ---------------------------------------------------------------------------
// TasksApi — covers every hook TasksPage + its dialogs consume.
// ---------------------------------------------------------------------------

export type CancelTaskArgs = Parameters<typeof tasksApi.cancelTask>[2];
export type CancelTaskResult = Awaited<ReturnType<typeof tasksApi.cancelTask>>;

export type SubmitTaskArgs = Parameters<typeof tasksApi.submitTask>[1];
export type SubmitTaskResult = Awaited<ReturnType<typeof tasksApi.submitTask>>;

export type RevisitTaskArgs = Parameters<typeof tasksApi.revisitTask>[2];
export type RevisitTaskResult = Awaited<ReturnType<typeof tasksApi.revisitTask>>;

export type ResolveEscalationArgs = Parameters<typeof tasksApi.resolveEscalation>[2];
export type ResolveEscalationResult = Awaited<ReturnType<typeof tasksApi.resolveEscalation>>;

export type DiscussionDraftArgs = Parameters<typeof tasksApi.previewTaskDiscussion>[2];
export type DiscussionPreviewResult = Awaited<ReturnType<typeof tasksApi.previewTaskDiscussion>>;
export type DiscussionCommitArgs = Parameters<typeof tasksApi.commitTaskDiscussion>[2];
export type DiscussionReceiptResult = Awaited<ReturnType<typeof tasksApi.commitTaskDiscussion>>;
export type DiscussionReceiptLookup = Awaited<ReturnType<typeof tasksApi.getTaskDiscussionReceipt>>;

/**
 * THR-441 Founder task discussion transport. `preview` has no effects;
 * `commit` is sent once per explicit click and never retried here; `receipt`
 * recovers a lost response. `settled` refreshes task and thread views after a
 * committed receipt (no request is replayed).
 */
export interface TaskDiscussionActions {
  preview: (body: DiscussionDraftArgs, signal?: AbortSignal) => Promise<DiscussionPreviewResult>;
  commit: (body: DiscussionCommitArgs) => Promise<DiscussionReceiptResult>;
  /** Receipt read pinned to `generation` (the storing target's current one); never repinned. */
  receipt: (key: string, generation: string) => Promise<DiscussionReceiptLookup>;
  /**
   * Fresh server read of this task's discussion projection, pinned to
   * `generation`. Used after a receipt proved a send absent, before any
   * action is offered. The read itself never writes the cached task views
   * (a late, superseded read cannot hide a newer link); it refreshes them
   * through their own queries.
   */
  destination: (generation: string) => Promise<TaskDiscussion | null>;
  settled: (threadId: string) => Promise<void>;
  /**
   * Re-read the task views (retry after "Discussion unavailable"). Performs
   * this call's own task and chain reads and resolves true only when both of
   * those reads succeeded; false when either failed. The result never comes
   * from shared cache state, and those reads never write it: the shown task
   * views refresh through their own queries. Never rejects for a failed read.
   */
  refresh: () => Promise<boolean>;
}

export type TasksListPage = { tasks: TaskRecord[]; next_cursor?: string | null };

/** Ordinary Tasks-list partitions, in their fixed deduplication priority order. */
export const TASK_LIST_STATUSES = [
  'pending',
  'in_progress',
  'escalated',
  'completed',
  'failed',
  'cancelled',
  'superseded',
] as const;

/** One independently paged roots traversal of the Tasks list. Each owner has
 *  its own cache entry, cursor, errors and operations; a sibling's state never
 *  changes it. `tasks` holds only loaded roots that match this owner's exact
 *  status/agent filter, once each, in page order. */
export interface TaskListStream {
  /** Lifecycle status, or `attention` for the independent Waiting-on-you owner. */
  owner: string;
  status: string;
  tasks: TaskRecord[];
  /** No successful response yet and no failure. */
  isInitialPending: boolean;
  /** The first response failed; nothing is loaded. */
  isInitialError: boolean;
  /** A refetch of loaded pages failed; the loaded rows are stale until reconciled. */
  isStale: boolean;
  /** The last continuation failed; automatic demand pauses until explicit retry. */
  isContinuationError: boolean;
  isRefreshing: boolean;
  isFetchingNextPage: boolean;
  hasNextPage: boolean;
  /** Advance by at most one page with this owner's own cursor. Refused while
   *  this owner is fetching, after a failure, or when exhausted, unless
   *  `explicit` retries a failed continuation. */
  fetchNextPage: (options?: { explicit?: boolean }) => Promise<void>;
  /** Refetch this owner's loaded traversal; coalesced while it is fetching. */
  refresh: () => Promise<void>;
  /** Failed continuation → its failed cursor; otherwise refresh. */
  retry: () => Promise<void>;
  /** THR-390 PR8: the latest owner error as `{status, code, detail}` (bounded), or null. */
  error?: TaskListStreamError | null;
}

/** Bounded projection of an owner's `ApiError`: PR5 filter detail only. */
export interface TaskListStreamError {
  status: number;
  code: string | null;
  /** PR5 `errors` map (`field -> reasons`), nothing else. */
  errors: Record<string, string[]>;
}

export interface TaskListStreams {
  /** Selected ordinary owners in TASK_LIST_STATUSES order. */
  ordinary: TaskListStream[];
  attention: TaskListStream;
}

export interface TaskTailSSECallbacks {
  onOpen?: () => void;
  onError?: (error: unknown) => void;
}

export interface TasksApi {
  usePauseTask: (taskId: string) => MutationLike<{ expected_generation: number }, TaskPauseControlResponse>;
  useResumeTask: (taskId: string) => MutationLike<{ expected_generation: number }, TaskPauseControlResponse>;
  useTasksList: (params?: {
    status?: string;
    limit?: number;
  }) => QueryLike<{ tasks: TaskRecord[] }>;
  /** Cursor-paginated variant used by the inbox page's infinite scroll.
   *  Each page is the raw server payload (`tasks` + `next_cursor`); the
   *  caller flattens `data.pages` and asks `fetchNextPage()` from a
   *  scroll-observer sentinel. */
  useTasksInfiniteList: (params?: {
    status?: string;
  }) => InfiniteQueryLike<TasksListPage>;
  /** Roots-only list with per-root severity_rollup (design-overhaul §4.3). */
  useTasksRoots: (params?: {
    status?: string;
    limit?: number;
    assigned_agent?: string;
  }) => QueryLike<{ tasks: TaskRecord[] }>;
  /** Cursor-paginated roots-only variant for infinite scroll. */
  useTasksRootsInfinite: (params?: {
    status?: string;
    assigned_agent?: string;
  }) => InfiniteQueryLike<TasksListPage>;
  /** Tasks list: one 50-root traversal per selected ordinary status (all
   *  seven unfiltered, only the filtered one otherwise) plus the independent
   *  `status=escalated` attention traversal, each with its own owner. */
  useTasksListStreams: (filters?: {
    status?: string;
    assigned_agent?: string;
    /** THR-390 PR8 (flag task_attributes_ui): a status set; absent = all. Wins over `status`. */
    statuses?: readonly string[];
    /** THR-390 PR8: repeatable `attr_*` occurrences sent by every ordinary owner (never attention). */
    attributes?: readonly AttributeFilter[];
  }) => TaskListStreams;
  useTask: (taskId: string | undefined) => QueryLike<TaskRecord>;
  useTaskRecall: (taskId: string | undefined) => QueryLike<TaskRecallNode> & {
    isFetching: boolean;
    refetch: () => Promise<unknown>;
  };

  /** Subscribes; passes each event to `onEvent`. No-op under mocks. */
  useTaskTailSSE: (
    taskId: string | undefined,
    onEvent: (ev: TaskEvent) => void,
    callbacks?: TaskTailSSECallbacks,
  ) => void;

  useCancelTask: (taskId: string) => MutationLike<CancelTaskArgs, CancelTaskResult>;
  useSubmitTask: () => MutationLike<SubmitTaskArgs, SubmitTaskResult>;
  useRevisitTask: (taskId: string) => MutationLike<RevisitTaskArgs, RevisitTaskResult>;
  useResolveEscalation: (
    taskId: string,
  ) => MutationLike<ResolveEscalationArgs, ResolveEscalationResult>;
  /** THR-441: Founder discussion preview/commit/receipt for one selected task. */
  useTaskDiscussion: (taskId: string) => TaskDiscussionActions;
}

export interface TasksRoutes {
  inbox: () => string;
  detail: (taskId: string) => string;
  inboxForOrg: (slug: string) => string;
}

// KbApi — covers every hook KbPage + its drawer + (optional) compose dialog
// consume.
// ---------------------------------------------------------------------------

export type AddKBEntryArgs = Parameters<typeof kbApi.addKBEntry>[1];
export type AddKBEntryResult = Awaited<ReturnType<typeof kbApi.addKBEntry>>;

export interface KbApi {
  useKBList: (params?: {
    type?: string;
  }) => QueryLike<Awaited<ReturnType<typeof kbApi.listKB>>> & { isFetching?: boolean };
  useKBSearch: (
    q: string,
    params?: { limit?: number },
  ) => QueryLike<Awaited<ReturnType<typeof kbApi.searchKB>>> & { isFetching?: boolean };
  useKBEntry: (entrySlug: string | undefined) => QueryLike<KBEntry>;
  useKBStats: () => QueryLike<{ entries: import('@/lib/api/kb').KBViewStat[] }>;
  /** Mutation is wired only under the real provider; mocks no-op. */
  useAddKBEntry: () => MutationLike<AddKBEntryArgs, AddKBEntryResult>;
}

export interface KbRoutes {
  inbox: () => string;
  detail: (entrySlug: string) => string;
  inboxForOrg: (slug: string) => string;
}

// ---------------------------------------------------------------------------
// DreamsApi — covers every hook the Dreams page + its detail drawer consume.
// ---------------------------------------------------------------------------

export interface DreamsApi {
  useDreamsList: (params?: DreamListParams) => QueryLike<DreamListResponse>;
  useDream: (dreamId: string | undefined) => QueryLike<DreamRecord & {
    transcript?: string;
    kb_candidates?: DreamKbCandidate[];
  }>;
}

export interface DreamsRoutes {
  inbox: () => string;
  detail: (dreamId: string) => string;
  inboxForOrg: (slug: string) => string;
}

// ---------------------------------------------------------------------------
// OrgsApi — minimal read-only surface for shell org navigation under both
// providers without the shell reaching into `@/lib/api` itself.
// ---------------------------------------------------------------------------

export interface OrgsApi {
  useOrgsList: () => QueryLike<OrgsListResponse>;
}

// ---------------------------------------------------------------------------
// HealthApi — minimal daemon liveness probe consumed by the Dashboard page.
// ---------------------------------------------------------------------------

export interface HealthApi {
  useHealth: () => QueryLike<HealthResponse>;
}

// ---------------------------------------------------------------------------
// AgentsApi — minimal read-only roster used by the Composer for
// @-mention autocomplete. Lives on DataContext so prototypes can swap
// in canned fixtures.
// ---------------------------------------------------------------------------

export type CreateAgentArgs = Parameters<typeof agentsApi.createAgent>[1];
export type CreateAgentResult = Awaited<ReturnType<typeof agentsApi.createAgent>>;

export type SetAgentExecutorArgs = Parameters<typeof agentsApi.setAgentExecutor>[2];
export type SetAgentExecutorResult = Awaited<ReturnType<typeof agentsApi.setAgentExecutor>>;

export type SetAgentModelArgs = Parameters<typeof agentsApi.setAgentModel>[2];
export type SetAgentModelResult = Awaited<ReturnType<typeof agentsApi.setAgentModel>>;

export type ManageAgentRepoArgs = Parameters<typeof agentsApi.manageAgentRepo>[2];
export type ManageAgentRepoResult = Awaited<ReturnType<typeof agentsApi.manageAgentRepo>>;

export type RetireAgentResult = Awaited<ReturnType<typeof agentsApi.retireAgent>>;

export interface AgentsApi {
  useSetAgentSystemPrompt: () => MutationLike<
    { slug: string; agentName: string; body: import('@/lib/api/types').SystemPromptBody },
    import('@/lib/api/types').SystemPromptReceipt
  >;
  /** Explicit network read for the submission's captured org/target, never query cache. */
  useReadAgentSystemPrompt: () => MutationLike<
    { slug: string; agentName: string }, import('@/lib/api/types').AgentSummary | undefined
  >;
  useAgentsList: (options?: { enabled?: boolean; scope?: SettingsReadScope }) => QueryLike<{ agents: import('@/lib/api/agents').AgentSummary[] }> & {
    fetchStatus: 'idle' | 'fetching' | 'paused';
    /** Resolves with the settled read: `isError` is true when this read failed. */
    refetch: () => Promise<{
      data: { agents: import('@/lib/api/agents').AgentSummary[] } | undefined;
      isError: boolean;
    }>;
  };
  /** Enrollment history — `status` filter narrows the file scan. */
  useEnrollmentsList: (
    params?: { status?: 'approved' | 'rejected' | 'terminated' },
  ) => QueryLike<{ enrollments: import('@/lib/api/agents').AgentEnrollment[] }>;
  /** Read-only learnings list for the agent detail drawer. */
  useAgentLearnings: (
    agentName: string | undefined,
  ) => QueryLike<{ entries: import('@/lib/api/agents').MemoryEntrySummary[] }>;
  /** Tasks where this agent was the assigned (manager) agent. */
  useAgentTasks: (
    agentName: string | undefined,
  ) => QueryLike<{ tasks: TaskRecord[] }>;
  useCleanupActivity: (agentName: string | undefined) => QueryLike<{ activities: import('@/lib/api/types').CleanupActivity[] }> & {
    refetch: () => Promise<unknown>;
  };

  useCreateAgent: () => MutationLike<CreateAgentArgs, CreateAgentResult>;
  useSetAgentExecutor: () => MutationLike<
    { agentName: string; body: SetAgentExecutorArgs },
    SetAgentExecutorResult
  >;
  useSetAgentModel: () => MutationLike<
    { agentName: string; body: SetAgentModelArgs },
    SetAgentModelResult
  >;
  useManageAgentRepo: () => MutationLike<
    { agentName: string; body: ManageAgentRepoArgs },
    ManageAgentRepoResult
  >;
  /** Founder-only retirement; the daemon alone decides eligibility. */
  useRetireAgent: () => MutationLike<{ agentName: string }, RetireAgentResult>;
}

export interface AuthorityPolicyApi {
  useTeamEscalationPolicy: (agent: {
    name: string;
    team: string;
    role: string;
  } | undefined) => QueryLike<import('@/lib/api/authorityPolicy').TeamEscalationPolicyResponse> & {
    refetch: () => Promise<unknown>;
  };
  useCreateTeamEscalationPolicyRelease: () => MutationLike<
    { agentName: string; body: import('@/lib/api/authorityPolicy').CreateAuthorityPolicyReleaseRequest },
    import('@/lib/api/authorityPolicy').CreateAuthorityPolicyReleaseResponse
  >;
  useActivateTeamEscalationPolicyRelease: () => MutationLike<
    { agentName: string; body: import('@/lib/api/authorityPolicy').ActivateAuthorityPolicyReleaseRequest },
    unknown
  >;
  /** v2 paired save+activate; the two texts travel together. */
  useCreateTeamEscalationPolicyV2Release: () => MutationLike<
    { agentName: string; body: import('@/lib/api/authorityPolicy').V2PairedControlRequest },
    import('@/lib/api/authorityPolicy').V2AuthorityPolicyControlResponse
  >;
  /** v2 select/rollback of an already-saved immutable release. */
  useActivateTeamEscalationPolicyV2Release: () => MutationLike<
    { agentName: string; body: import('@/lib/api/authorityPolicy').V2ActivationControlRequest },
    import('@/lib/api/authorityPolicy').V2AuthorityPolicyControlResponse
  >;
  useTeamEscalationPolicyHistory: (agent: { name: string; team: string; role: string } | undefined) =>
    InfiniteQueryLike<import('@/lib/api/authorityPolicy').AuthorityPolicyHistoryResponse>;
  useTeamEscalationPolicyV2History: (agent: { name: string; team: string; role: string } | undefined) =>
    InfiniteQueryLike<import('@/lib/api/authorityPolicy').AuthorityPolicyV2HistoryResponse> & {
      refetch: () => Promise<unknown>;
    };
  useTeamEscalationPolicyOutcomes: (agent: { name: string; team: string; role: string } | undefined) =>
    InfiniteQueryLike<import('@/lib/api/authorityPolicy').AuthorityPolicyOutcomesResponse>;
}

export interface AgentsRoutes {
  inbox: () => string;
  detail: (agentName: string) => string;
  policy: (agentName: string) => string;
  inboxForOrg: (slug: string) => string;
}

// ---------------------------------------------------------------------------
// TeamsApi — minimal read-only roster driving the Add Agent team dropdown.
// ---------------------------------------------------------------------------

export interface TeamsApi {
  useTeamsList: () => QueryLike<{ teams: import('@/lib/api/teams').TeamSummary[] }> & {
    fetchStatus: 'idle' | 'fetching' | 'paused';
    refetch: () => Promise<unknown>;
  };
}

// ---------------------------------------------------------------------------
// JobsApi — founder-facing surface for background jobs (formerly script requests).
// ---------------------------------------------------------------------------

export type RejectJobArgs = Parameters<typeof jobsApi.rejectJob>[2];
export type RejectJobResult = Awaited<ReturnType<typeof jobsApi.rejectJob>>;


export type StopJobResult = Awaited<ReturnType<typeof jobsApi.stopJob>>;

export type JobOutputResult = Awaited<ReturnType<typeof jobsApi.getJobOutput>>;

export interface JobsApi {
  useJobsList: (params?: {
    status?: string;
    agent?: string;
    task_id?: string;
    review_required?: string;
    persistent?: string;
    limit?: number;
  }) => QueryLike<JobListResponse>;
  useJob: (jobId: string | undefined) => QueryLike<JobRecord>;
  useJobOutput: (jobId: string | undefined) => QueryLike<JobOutputResult>;
  useRejectJob: () => MutationLike<{ jobId: string; body: RejectJobArgs }, RejectJobResult>;
  useStopJob: () => MutationLike<{ jobId: string }, StopJobResult>;
}

export interface JobsRoutes {
  inbox: () => string;
  detail: (jobId: string) => string;
  inboxForOrg: (slug: string) => string;
}

// ---------------------------------------------------------------------------
// AuditApi — read-only audit-log surface for the Audit feature page.
// ---------------------------------------------------------------------------

/** One page of the audit list — mirrors the daemon's paginated response. */
export type AuditListPage = Awaited<ReturnType<typeof auditApi.listAudit>>;

export interface AuditApi {
  /** Keyset-paginated audit list (most-recent-first). `data.pages` carries
   *  each fetched page; callers flatten across pages before day-grouping. */
  useAuditList: (params?: {
    task_id?: string | null;
    agent?: string | null;
    action?: string | null;
    since?: string | null;
    limit?: number;
  }) => InfiniteQueryLike<AuditListPage>;
}

// ---------------------------------------------------------------------------
// SkillsApi — read-only Skills surface (THR-092). Slice 1: Catalog list
// (Bundled / Custom filter → daemon `?filter=`). Slice 2: single-skill detail
// + per-agent effective/provenance. Guidance visibility only.
// ---------------------------------------------------------------------------

export interface SkillsApi {
  useSkillsCatalog: (params?: {
    filter?: 'Bundled' | 'Custom';
  }) => QueryLike<{ items: CatalogSkillItem[] }>;
  /** Single-skill detail (source, validation, per-agent assignments[]).
   *  Backs the Slice-2 Skill Detail + provenance surface. */
  useSkillDetail: (skillId: string | undefined) => QueryLike<SkillDetail>;
  /** Author / import a user-authored custom skill (Slice-3). Runs the
   *  technical validate guard synchronously; a content-validation failure
   *  still persists an editable draft (`validation.ok=false`), so the
   *  mutation resolves rather than rejects on that path. */
  useCreateSkill: () => MutationLike<CreateSkillRequest, CreateSkillResponse>;
  /** Re-run the technical validate guard for an existing draft (Slice-3). */
  useValidateSkill: () => MutationLike<
    { skillId: string },
    ValidateSkillResponse
  >;
  /** Edit a user-authored custom skill and re-validate (Slice-4). The PATCH
   *  can never mint/alter a system_contract (no policy_class field). A
   *  content-validation failure still persists an editable draft
   *  (`validation.ok=false`), so the mutation resolves rather than rejects on
   *  that path (spec v3 §9.5 / §9.1a). */
  useEditSkill: () => MutationLike<
    { skillId: string; body: EditSkillRequest },
    EditSkillResponse
  >;
  /** Per-agent assignment status for one skill (Slice-5). Drives the custom-
   *  skill assignment table: each agent's assigned/effective state +
   *  materialized version. This is the authoritative assignment source, apart
   *  from the detail fetch's `assignments[]`. */
  useSkillStatus: (skillId: string | undefined) => QueryLike<SkillStatusResponse>;
  /** Assign / unassign one skill for one agent (Slice-5). The commit of the
   *  config-review queue calls this once per queued change. The request body
   *  verb (`allow`/`remove`) is transport only — the UI reads guidance-
   *  visibility labels (Assign / Unassign). Changing an assignment changes what
   *  an agent is SHOWN as guidance, never the tools or commands it can use. */
  useAssignSkill: () => MutationLike<
    { agentId: string; skillId: string; body: AssignSkillRequest },
    AssignSkillResponse
  >;
  /** Runtime Validation event list (Slice-6). Read-only. Filterable by skill,
   *  agent, source, time (`since`), and severity — each maps 1:1 to the daemon
   *  query params. Returns the events plus the endpoint's `label` (the surface
   *  title, "Runtime Validation" — never "Audit"). */
  useSkillValidation: (params?: {
    skill?: string;
    agent?: string;
    source?: string;
    since?: string;
    severity?: string;
    limit?: number;
  }) => QueryLike<{ events: ValidationEvent[]; label: string }>;
}

// ---------------------------------------------------------------------------
// DashboardApi — aggregated summary surface for the Dashboard page.
// Escalation resolution reuses `TasksApi.useResolveEscalation`, so this
// surface only carries the summary read.
// ---------------------------------------------------------------------------

export interface DashboardApi {
  useDashboardSummary: (enabled?: boolean) => QueryLike<DashboardSummaryResponse>;
}

// ---------------------------------------------------------------------------
// SettingsApi — read-only System + Org settings surface (Phase 1).
// Phase 2 adds useUpdateOrgSettings (mutation) for editable Org fields.
// ---------------------------------------------------------------------------

export interface SettingsReadScope {
  generation: string | null;
  visit: number | null;
}

export interface SettingsApi {
  useSettings: (scope?: SettingsReadScope) => QueryLike<SettingsSnapshot> & { accessRefused?: boolean };
  useUpdateOrgSettings: (generation?: string | null) => MutationLike<
    import('@/lib/api/types').OrgSettingsPatch,
    import('@/lib/api/types').SettingsSnapshot
  >;
  /** Capacity slot only: `QueryLike` plus refresh/receipt/ordering metadata
   *  (TASK-8537 G1). `QueryLike` itself is deliberately NOT widened. */
  useDaemonCapacity: (scope?: SettingsReadScope) => import('./_capacity-ordering').CapacityQueryLike<
    import('@/lib/api/types').DaemonCapacitySnapshot
  >;
  /** Capacity slot only: `MutationLike` plus the settlement each request
   *  produced (C3). `MutationLike` itself is deliberately NOT widened. */
  useUpdateDaemonCapacity: () => import('./_capacity-ordering').CapacityMutationLike<
    import('@/lib/api/types').DaemonCapacityWrite,
    import('@/lib/api/types').DaemonCapacitySnapshot
  >;
  /** Next-wakes preview for an agent's resolved effective schedule
   *  (work-hours config UI, THR-035). Self-gates when `agent` is undefined. */
  useNextWakes: (
    agent: string | undefined,
    count?: number,
  ) => QueryLike<import('@/lib/api/types').NextWakesResponse>;
}

// ---------------------------------------------------------------------------
// WorkHoursApi — read-only work-hours list for the Schedule feature page.
// ---------------------------------------------------------------------------

export interface WorkHoursApi {
  useWorkHoursList: (params?: {
    agent?: string;
    limit?: number;
  }) => QueryLike<Awaited<ReturnType<typeof workHoursApi.listWorkHours>>>;
}

/**
 * Per-feature URL builders. Compositions consume these via the
 * provider-aware `useThreadRoutes()` hook in `@/hooks/threads` instead of
 * hardcoding `/orgs/${slug}/...` — so the same JSX renders under
 * `/orgs/:slug/threads/...` (production) AND
 * `/__prototypes/threads-v2/...` (sandbox) without forking.
 */
export interface ThreadRoutes {
  /** Detail-pane URL for a given thread_id. */
  detail: (threadId: string) => string;
  /** Inbox URL for the active context. */
  inbox: () => string;
  /**
   * Inbox URL when switching to a specific org. Used by shell org
   * dropdown so the user lands in the right place regardless of which
   * provider is mounted. Under the real provider this is
   * `/orgs/<slug>/threads`; under the prototype it stays inside the
   * sandbox subtree, ignoring the slug.
   */
  inboxForOrg: (slug: string) => string;
}

export interface IdentitiesApi {
  useIdentities: (generation?: string | null, visit?: number | null) => QueryLike<import('@/lib/api/types').IdentityList> & {
    refetch?: () => Promise<Pick<QueryLike<import('@/lib/api/types').IdentityList>, 'data' | 'isError'>>;
  };
  useReadIdentities: () => MutationLike<{ slug: string }, import('@/lib/api/types').IdentityList>;
  useRenameIdentity: () => MutationLike<{
    slug: string; kind: 'agent' | 'founder'; canonicalId: string;
    body: import('@/lib/api/types').RenameBody;
    generation?: string;
  }, import('@/lib/api/types').IdentityView>;
  usePreflightAddresses: () => MutationLike<import('@/lib/api/identities').AddressPreflight, { recipients: string[] }>;
}

export interface WorkflowQuery<T> extends QueryLike<T> {
  isFetching: boolean;
  refetch: () => Promise<unknown>;
  /** Sequential reads (PRD F6): a network refresh failure kept this mount's last-loaded data. */
  refreshFailed?: boolean;
  refreshError?: Error | null;
}
export interface SequentialSettingsFence {
  command: Sequential.SetupCommand;
  phase: 'sending' | 'uncertain' | 'conflict';
  verificationUnavailable?: boolean;
}
export interface SequentialSettingsActions {
  save: (command: Sequential.SetupSaveCommand) => Promise<Sequential.SetupReceipt>;
  captureAdmission: (command: Sequential.SequentialAdmissionCommand, scope: SettingsReadScope,
    committed: Sequential.SetupSettings | null) => () => boolean;
  admission: (command: Sequential.SequentialAdmissionCommand, owner?: {
    generation: string;
    canAct: () => boolean;
  }) => Promise<Sequential.SetupReceipt>;
  /** Resolves true once the conflict is released (after a journal reconcile), false if it is kept. */
  adoptConflict: (key: string) => Promise<boolean>;
  readOperation: (key: string) => Promise<Sequential.SetupReceipt>;
}

export interface WorkflowsApi {
  useWorkflowSetupStatus: (scope?: SettingsReadScope) => WorkflowQuery<WorkflowSetupStatus>;
  useSequentialSettingsActions: () => SequentialSettingsActions;
  useSequentialSetupDefinitions: (enabled?: boolean, scope?: SettingsReadScope) => WorkflowQuery<Sequential.SetupDefinitions>;
  useSequentialSetupSettings: (identity: string, scope?: SettingsReadScope) => WorkflowQuery<Sequential.SetupSettings>;
  useSequentialSettingsFence: () => SequentialSettingsFence | null;
  useSequentialDefinitions: () => WorkflowQuery<Sequential.SequentialDefinitions>;
  useSequentialDefinition: (id: string) => WorkflowQuery<Sequential.SequentialDefinition>;
  useSequentialSettings: (identity: string) => WorkflowQuery<Sequential.SequentialSettings>;
  useSequentialRuns: () => WorkflowQuery<Sequential.SequentialRuns>;
  useSequentialRun: (id: string) => WorkflowQuery<Sequential.SequentialRunDetail>;
  useTaskSequentialWorkflow: (id: string) => WorkflowQuery<Sequential.SequentialTaskWorkflow>;
}

// ---------------------------------------------------------------------------
// TaskAttributesApi — Settings › Task attributes definitions (THR-390 PR6).
// Every enabling decision renders a server `editability` field; reads here
// never infer authority from definition data.
// ---------------------------------------------------------------------------

export interface TaskAttributesQuery<T> extends QueryLike<T> {
  isSuccess: boolean;
  isFetching: boolean;
  /** Time of the last successful read (0 before any). */
  dataUpdatedAt: number;
  refetch: () => Promise<unknown>;
}

export interface TaskAttributeActions {
  create: (body: TaskAttributeTypes.AttributeDefinitionCreateFields) => Promise<TaskAttributeTypes.AttributeDefinitionRead>;
  update: (
    definitionId: string,
    body: Partial<TaskAttributeTypes.AttributeDefinitionFields> & { expected_version: number },
  ) => Promise<TaskAttributeTypes.AttributeDefinitionRead>;
  archive: (definitionId: string, expectedVersion: number) => Promise<TaskAttributeTypes.AttributeDefinitionRead>;
  /** One fresh list GET (create reconciliation); it also refreshes the list. */
  readList: () => Promise<TaskAttributeTypes.AttributeDefinitionsRead>;
  /** One fresh per-definition GET (edit/archive reconciliation, Reload latest). */
  readDefinition: (definitionId: string) => Promise<TaskAttributeTypes.AttributeDefinitionRead>;
  /** MEM-300: true only while the cached per-definition read is a settled success. */
  isDefinitionCurrent: (definitionId: string) => boolean;
  /** Refetch the list and this org's per-definition reads (after a confirmed write). */
  refreshList: () => Promise<unknown>;
}

export interface TaskAttributesApi {
  /** The definitions list, archived included (one GET). */
  useDefinitionList: (enabled?: boolean, visit?: number | null) => TaskAttributesQuery<TaskAttributeTypes.AttributeDefinitionsRead>;
  /** Row-authority reads for `ids` (at most 4 in flight); none while disabled. */
  useDefinitionReads: (
    ids: readonly string[],
    enabled: boolean,
    visit?: number | null,
  ) => Record<string, TaskAttributesQuery<TaskAttributeTypes.AttributeDefinitionRead>>;
  /** One definition, always re-read when a dialog mounts (never cache-only authority). */
  useDefinition: (definitionId: string | null) => TaskAttributesQuery<TaskAttributeTypes.AttributeDefinitionRead>;
  /** One all-or-nothing history page of older versions (at most 4 in flight). */
  useDefinitionVersions: (
    definitionId: string,
    versions: readonly number[],
    enabled: boolean,
  ) => TaskAttributesQuery<TaskAttributeTypes.AttributeDefinitionRead[]>;
  useTaskAttributeActions: () => TaskAttributeActions;
}

// ---------------------------------------------------------------------------
// TaskAttributeValuesApi — Task detail › Attributes values (THR-390 PR7).
// One GET /tasks/{id}/attributes snapshot feeds the card, the editor and the
// history; every enabling decision renders its server `editability`.
// ---------------------------------------------------------------------------

export interface TaskAttributeValueActions {
  /** One atomic PUT of per-field changes; never retried or replayed. */
  save: (changes: TaskAttributeTypes.AttributeChange[]) => Promise<TaskAttributeTypes.TaskAttributesRead>;
  /** One fresh GET (Reload latest / Refresh to check); it also refreshes the shared read. */
  read: () => Promise<TaskAttributeTypes.TaskAttributesRead>;
  /** MEM-300: true only while the cached read is a settled success. */
  isCurrent: () => boolean;
  /** Replace the shared read with a confirmed server projection. */
  accept: (read: TaskAttributeTypes.TaskAttributesRead) => void;
}

export interface TaskAttributeValuesApi {
  /** The task's attribute projection; `fresh` re-reads on mount (editor, history). */
  useTaskAttributes: (taskId: string, fresh?: boolean) => TaskAttributesQuery<TaskAttributeTypes.TaskAttributesRead>;
  useTaskAttributeValueActions: (taskId: string) => TaskAttributeValueActions;
}

export interface DataContextValue {
  workflows: WorkflowsApi;
  orgs: OrgsApi;
  agents: AgentsApi;
  identities: IdentitiesApi;
  authorityPolicy: AuthorityPolicyApi;
  audit: AuditApi;
  threads: ThreadsApi;
  tasks: TasksApi;
  kb: KbApi;
  teams: TeamsApi;
  health: HealthApi;
  jobs: JobsApi;
  dashboard: DashboardApi;
  settings: SettingsApi;
  dreams: DreamsApi;
  skills: SkillsApi;
  workHours: WorkHoursApi;
  taskAttributes: TaskAttributesApi;
  taskAttributeValues: TaskAttributeValuesApi;
  /**
   * Provider-supplied React hook that returns the active feature's route
   * builders. A hook (not a plain object) so the implementation can read
   * the current URL via `useParams` / `useLocation`.
   */
  useThreadRoutes: () => ThreadRoutes;
  useTasksRoutes: () => TasksRoutes;
  useKbRoutes: () => KbRoutes;
  useAgentsRoutes: () => AgentsRoutes;
  useJobsRoutes: () => JobsRoutes;
  useDreamsRoutes: () => DreamsRoutes;
}

export const DataContext = createContext<DataContextValue | null>(null);

export function useData(): DataContextValue {
  const ctx = useContext(DataContext);
  if (!ctx) {
    throw new Error(
      'useData must be inside <AppProvider> or <PrototypeProvider>.',
    );
  }
  return ctx;
}
