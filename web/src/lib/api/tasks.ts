/** Mirror of src/daemon/routes/tasks.py.
 *
 * Excluded (agent-subprocess-only): POST /tasks/{id}/completion,
 * POST /tasks/{id}/progress. See spec §2.
 */
import { API_PREFIX, fencedText, nativeRecoveryErrorFor, pinnedToken, pinTarget, request, schemeFetch } from './client';
import { prepareMultipartUpload } from './multipart';
import { encodeQuery, type AttributeFilter, type AttributeValues } from './taskRootsFilters';
import type {
  TaskAttachmentRecord,
  TaskAttachmentRef,
  TaskDetailResponse,
  TaskRecallNode,
  TaskRecord,
  TaskPauseControlResponse,
  TaskPauseOverview,
  RetryVerificationInput,
  RetryVerificationResponse,
} from './types';

/** Additive HTTP409 fields; older code-only clients remain supported. */
export interface CancelConflictDetail {
  code: string;
  cause?: import('../workflowRefusal').WorkflowRefusal['cause'] | null;
  journal_bytes?: number | null;
  current_status?: string | null;
}

/** Filtered roots rows (THR-390 PR5) also carry the filtered keys' current values. */
export type TaskListItem = TaskRecord & { attribute_values?: AttributeValues };

/** Reads are advisory. No UI or browser write grant accompanies this helper. */
export const verifyRetryLink = (
  slug: string,
  taskId: string,
  input: RetryVerificationInput,
): Promise<RetryVerificationResponse> => {
  if (input.mode === 'preflight') {
    const { session_id, ...params } = input;
    return request(`/orgs/${slug}/tasks/${taskId}/retry-verification`, {
      params, headers: { 'X-HappyRanch-Task-Session': session_id },
    });
  }
  return request(`/orgs/${slug}/tasks/${taskId}/retry-verification`, { params: input });
};

export interface PreparationRecovery {
  version: number;
  task_id: string;
  invocation_id: string | null;
  attempt_id: string | null;
  owner: Record<string, unknown> | null;
  state_digest: string;
  eligible: boolean;
  missing_predicates: string[];
  first_cause: Record<string, unknown> | null;
  committed: boolean;
  code?: string | null;
}

export interface ReconcilePreparationCommand {
  version: 1;
  operation_key: string;
  expected_state_digest: string;
  invocation_id: string;
  attempt_id: string;
}

export const getPreparationRecovery = (
  slug: string, taskId: string, operationKey?: string,
): Promise<PreparationRecovery> => request(`/orgs/${slug}/tasks/${taskId}/preparation-recovery`, {
  params: operationKey === undefined ? {} : { operation_key: operationKey },
});

/** Existing human bearer authority applies; no browser UI action is added. */
export const reconcilePreparation = (
  slug: string, taskId: string, body: ReconcilePreparationCommand,
): Promise<PreparationRecovery> => request(`/orgs/${slug}/tasks/${taskId}/reconcile-preparation`, {
  method: 'POST', body,
});

export const submitTask = (
  slug: string,
  body: {
    team?: string;
    brief: string;
    owner?: string;
    attachments?: TaskAttachmentRef[];
    /** Optional per-task override; omitted or null uses the assigned agent's default. */
    model?: string | null;
    reasoning_effort?: string | null;
  },
): Promise<{ task_id: string; team: string; assigned_agent: string }> =>
  request(`/orgs/${slug}/tasks`, { method: 'POST', body });

export const listTasks = (
  slug: string,
  params?: {
    limit?: number;
    status?: string;
    assigned_agent?: string;
    before?: string;
    blocked_on_job_id?: string;
  },
): Promise<{ tasks: TaskListItem[]; next_cursor?: string | null }> =>
  request(`/orgs/${slug}/tasks`, { params });

export const listTaskRoots = (
  slug: string,
  params?: {
    limit?: number;
    status?: string;
    assigned_agent?: string;
    before?: string;
    blocked_on_job_id?: string;
  },
  /** THR-390 PR8: repeatable `attr_*` occurrences, sent in the given order. */
  attributeFilters?: readonly AttributeFilter[],
): Promise<{ tasks: TaskListItem[]; next_cursor?: string | null }> => {
  if (!attributeFilters || attributeFilters.length === 0) return request(`/orgs/${slug}/tasks/roots`, { params });
  // `request()` params cannot repeat a name, so the full query rides the path.
  const pairs: [string, string][] = [];
  for (const [name, value] of Object.entries(params ?? {})) {
    if (value !== undefined && value !== null) pairs.push([name, String(value)]);
  }
  return request(`/orgs/${slug}/tasks/roots?${encodeQuery([...pairs, ...attributeFilters])}`);
};

/** `pinnedRead` keeps the read on one target generation (THR-441 recovery). */
export const getTask = (slug: string, taskId: string, opts?: { pinnedRead?: string; signal?: AbortSignal }): Promise<TaskDetailResponse> =>
  request(`/orgs/${slug}/tasks/${taskId}`, { pinnedRead: opts?.pinnedRead, signal: opts?.signal });

export const recallTask = (
  slug: string,
  taskId: string,
  params?: { tree?: boolean; include_output?: boolean },
): Promise<TaskRecallNode> =>
  request(`/orgs/${slug}/tasks/${taskId}/recall`, { params });

export const resolveEscalation = (
  slug: string,
  taskId: string,
  body: { decision: 'supersede' | 'continue'; rationale?: string; brief?: string },
): Promise<Record<string, unknown>> =>
  request(`/orgs/${slug}/tasks/${taskId}/resolve-escalation`, {
    method: 'POST',
    body: { ...body, rationale: body.rationale ?? '', brief: body.brief ?? '' },
  });

/** The route's real body (`revisit_task` in runtime/daemon/routes/tasks.py). */
export interface RevisitTaskResponse {
  new_root_task_id: string;
  predecessor_root_task_id: string;
  flagged_task_id: string;
  /** Task ids from the predecessor root down to the flagged task. */
  cascade: string[];
  predecessor_status: string;
}

export const revisitTask = (
  slug: string,
  taskId: string,
  body: {
    founder_note?: string;
    session_timeout_seconds?: number;
    /** Omitted carries the predecessor's override; explicit null clears that
     *  field to the current agent default (per field). */
    model?: string | null;
    reasoning_effort?: string | null;
  },
): Promise<RevisitTaskResponse> =>
  request(`/orgs/${slug}/tasks/${taskId}/revisit`, { method: 'POST', body });

export const cancelTask = (
  slug: string,
  taskId: string,
  body?: { rationale?: string },
): Promise<Record<string, unknown>> =>
  request(`/orgs/${slug}/tasks/${taskId}/cancel`, { method: 'POST', body });

/** SSE path — pass to subscribeSSE. */
export const taskEventsPath = (slug: string, taskId: string): string =>
  `/orgs/${slug}/tasks/${taskId}/events`;

// ── Task attachments (THR-109) ───────────────────────────────────────────────

/** Upload a file to the task-attachment private store using multipart.
 *  Uses direct fetch to avoid the JSON Content-Type default on the shared
 *  request() helper (which would break multipart body encoding). */
export const uploadTaskAttachment = async (
  slug: string,
  file: File,
  agent: string = 'founder',
): Promise<{
  storage_key: string;
  display_name: string;
  size_bytes: number;
  content_type: string | null;
  uploaded_by: string;
}> => {
  // F1: pin the target before the bearer and multipart preparation awaits.
  const pinned = await pinTarget(false);
  const token = await pinnedToken(false);
  const params = new URLSearchParams({ agent });
  const form = new FormData();
  form.set('file', file, file.name);
  const upload = await prepareMultipartUpload(
    form,
    Object.assign(new Error('Upload failed: 413'), { status: 413 }),
  );
  const fenced = await schemeFetch(
    `${API_PREFIX}/orgs/${slug}/tasks/attachments?${params.toString()}`,
    {
      method: 'POST',
      headers: {
        Authorization: `Bearer ${token}`,
        Accept: 'application/json',
        ...upload.headers,
      },
      body: upload.body,
      credentials: 'same-origin',
    },
    pinned,
  );
  const res = fenced.res;
  const text = await fencedText(fenced, false);
  if (!res.ok) {
    let body: unknown = null;
    try {
      body = JSON.parse(text);
    } catch {
      body = null;
    }
    const recovery = nativeRecoveryErrorFor(res.status, body);
    if (recovery) throw recovery;
    const code = (body as Record<string, unknown> | null)?.code;
    const err: Error & { status: number } = Object.assign(
      new Error(`Upload failed: ${res.status}${code ? ` (${code})` : ''}`),
      { status: res.status },
    );
    throw err;
  }
  return JSON.parse(text);
};

export const listTaskAttachments = (
  slug: string,
  taskId: string,
): Promise<{ task_id: string; attachments: TaskAttachmentRecord[] }> =>
  request(`/orgs/${slug}/tasks/${taskId}/attachments`);

export const downloadTaskAttachmentUrl = (
  slug: string,
  taskId: string,
  storageKey: string,
): string =>
  `/orgs/${slug}/tasks/${taskId}/attachments/${encodeURIComponent(storageKey)}`;


export const pauseTask = (
  slug: string,
  taskId: string,
  expectedGeneration: number,
): Promise<TaskPauseControlResponse> => {
  if (!Number.isSafeInteger(expectedGeneration) || expectedGeneration < 0) {
    return Promise.reject(new RangeError('Pause generation must be a non-negative safe integer'));
  }
  return request(`/orgs/${slug}/tasks/${taskId}/pause`, {
    method: 'POST', body: { expected_generation: expectedGeneration },
  });
};

export const resumeTask = (
  slug: string,
  taskId: string,
  expectedGeneration: number,
): Promise<TaskPauseControlResponse> => {
  if (!Number.isSafeInteger(expectedGeneration) || expectedGeneration < 0) {
    return Promise.reject(new RangeError('Pause generation must be a non-negative safe integer'));
  }
  return request(`/orgs/${slug}/tasks/${taskId}/resume`, {
    method: 'POST', body: { expected_generation: expectedGeneration },
  });
};

export const getTaskPauseOverview = (
  slug: string,
  params?: { limit?: number; before?: string },
): Promise<TaskPauseOverview> =>
  request(`/orgs/${slug}/tasks/pause-overview`, { params });

export type DiscussionDraft = { question: string } & (
  | { new: { subject: string; agent_ids: string[] }; existing?: never }
  | { existing: { thread_id: string }; new?: never }
);

export type DiscussionPreview =
  | { eligible: false; reason: 'already_linked'; code: 'already_linked'; root_id: string; thread_id: string }
  | (import('./types').DiscussionCard & {
      question: string;
      destination: { kind: 'new' | 'existing'; thread_id: string | null; subject: string };
      audience: { founder: true; agents: string[]; inactive_agents?: string[]; archived: boolean; guests: { guest_id: string; state: string }[] };
      owner_absent: boolean;
      owner_id: string | null;
      warning: { kind: 'permanent_whole_tree'; root_id: string; later_internal_readers: true };
    } & (
      | { eligible: true; reason: null; expires_at: number; preview_digest: string }
      | { eligible: false; reason: 'thread_archived' | 'guest_audience' | 'agent_unavailable' }
    ));

export type DiscussionCommit = DiscussionDraft & {
  preview_digest: string;
  /** Prefix a fresh random UUID with the preview's expires_at and a dot. */
  request_key: string;
};

export interface DiscussionReceipt {
  state: 'committed';
  selected_id: string;
  root_id: string;
  thread_id: string;
  message_id: number;
  seq: number;
  delivery: 'inline' | 'pending';
}

const discussionPath = (slug: string, taskId: string) =>
  `/orgs/${slug}/tasks/${encodeURIComponent(taskId)}/discussion`;

export const previewTaskDiscussion = (
  slug: string, taskId: string, body: DiscussionDraft, signal?: AbortSignal,
): Promise<DiscussionPreview> =>
  request(`${discussionPath(slug, taskId)}/preview`, { method: 'POST', body, signal, replayOnUnauthorized: false });

export const commitTaskDiscussion = (
  slug: string, taskId: string, body: DiscussionCommit,
): Promise<DiscussionReceipt> =>
  request(discussionPath(slug, taskId), { method: 'POST', body, replayOnUnauthorized: false });

/**
 * Receipt lookup pinned to the generation of the target that stored the
 * command: a target switch (including during a 401 bearer refresh) is a
 * stale read, never a lookup on the replacement target.
 */
export const getTaskDiscussionReceipt = (
  slug: string, taskId: string, key: string, pinnedRead: string,
): Promise<DiscussionReceipt | { state: 'uncertain' | 'absent' }> =>
  request(`${discussionPath(slug, taskId)}/receipts/${encodeURIComponent(key)}`, { pinnedRead });
