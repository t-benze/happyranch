/** Mirror of src/daemon/routes/threads.py — founder-facing surface only.
 *
 * Excluded (agent invocation-token only): POST /threads/{id}/reply,
 * POST /threads/{id}/decline, POST /threads/{id}/dispatch,
 * POST /threads/{id}/close-out. See spec §2 + §7.4.
 */
import { ApiError, NotSentError, request } from './client';
import { NamingDeliveryError, namingDeliveryPath } from './identities';
import type { FileCommit } from './threadMessageOperations';
import type {
  TaskStatus,
  ThreadAttachmentRef,
  ThreadDetailResponse,
  ThreadMessagesPage,
  ThreadRecord,
  ThreadListPage,
  ThreadGuest,
} from './types';

export type { ThreadGuest } from './types';

export interface InviteThreadGuestBody {
  app_id: 'codex_desktop' | 'claude_desktop';
  expires?: '1h' | '24h' | '7d';
  from_now?: boolean;
}

export interface ThreadGuestInviteResponse {
  guest: ThreadGuest;
  invite_code: string;
  prompt: string;
}

export const inviteThreadGuest = (
  slug: string, threadId: string, body: InviteThreadGuestBody,
): Promise<ThreadGuestInviteResponse> =>
  request(`/orgs/${slug}/threads/${threadId}/guests`, { method: 'POST', body });

export const replaceThreadGuestCode = (
  slug: string, threadId: string, guestId: string,
): Promise<ThreadGuestInviteResponse> =>
  request(`/orgs/${slug}/threads/${threadId}/guests/${guestId}/new-code`, { method: 'POST' });

export const revokeThreadGuest = (
  slug: string, threadId: string, guestId: string,
): Promise<ThreadGuest> =>
  request(`/orgs/${slug}/threads/${threadId}/guests/${guestId}/revoke`, { method: 'POST' });

/**
 * A direct dispatch, associated root revisit or manually linked root. Mirrors the summary dict the
 * daemon returns from GET /threads/{thread_id}/tasks — see
 * `Database.list_tasks_by_thread`.
 */
export type ThreadTaskSummary = {
  id: string;
  status: TaskStatus;
  assigned_agent: string | null;
  created_at: string;
  parent_task_id: string | null;
  dispatched_from_thread_id?: string | null;
  originating_thread_id?: string | null;
  originating_task_id?: string | null;
} & ({ manual: true; brief?: never } | { manual?: false; brief: string });

/** Agent-only response mirrors; these routes require an invocation token. */
export interface ThreadDispatchResponse {
  task_id: string;
  team: string;
  assigned_agent: string;
  dispatched_from_thread_id: string;
  system_message_seq: number;
  superseded_task_id: string | null;
  replayed: boolean;
}

export interface ThreadResolveEscalationResponse {
  ok: boolean;
  task_id: string;
  new_status: string;
  replayed: boolean;
}

export interface ComposeThreadBody {
  subject: string;
  recipients: string[];
  body_markdown: string;
  attachments?: ThreadAttachmentRef[];
  forwarded_from_id?: string;
  forwarded_from_kind?: 'thread';
  /** THR-413 P5 opt-in commit of Ready upload operations (P8 composer). */
  file_commit?: FileCommit;
}

/**
 * THR-413 P8: `pinnedTarget` pins the request to the native target generation
 * captured by the upload/send controller; a changed generation is Not sent
 * (client.ts `repinBeforeSend`), never forwarded to the replacement target.
 */
export interface ThreadSendOptions {
  pinnedTarget?: string;
  namingGeneration?: string;
  namingComparison?: string;
}

export interface FileSendResult {
  thread_id: string;
  send_id?: string;
  message_seq?: number;
  seq?: number;
}

export function matchesNamingReceipt(
  result: { send_id?: string; thread_id: string | null; message_seq?: number | null },
  sendId: string, threadId?: string,
): boolean {
  return result?.send_id === sendId
    && typeof result.message_seq === 'number' && Number.isSafeInteger(result.message_seq) && result.message_seq > 0
    && typeof result.thread_id === 'string'
    // next_thread_id pads positive numbers to a minimum of three digits.
    && (threadId === undefined
      ? /^THR-(?:00[1-9]|0[1-9][0-9]|[1-9][0-9]{2,})$/.test(result.thread_id)
      : result.thread_id === threadId);
}

async function postNamingText<T extends FileSendResult>(
  slug: string, suffix: string, body: { file_commit?: FileCommit }, opts: ThreadSendOptions, threadId?: string,
): Promise<T> {
  try {
    const result = await request<T>(`${namingDeliveryPath(slug)}/${opts.namingGeneration}${suffix}`, {
      method: 'POST', body, redirect: 'error', replayOnUnauthorized: false, pinnedTarget: opts.pinnedTarget,
      headers: opts.namingComparison ? { 'X-HappyRanch-Naming-Comparison': opts.namingComparison } : undefined,
    });
    // Refuse unattributable success before the mutation invalidates thread queries.
    if (body.file_commit && !matchesNamingReceipt(result, body.file_commit.send_id, threadId)) {
      throw new NamingDeliveryError('unknown');
    }
    return result;
  } catch (error) {
    if (error instanceof NotSentError) throw new NamingDeliveryError('notSent');
    if (opts.namingComparison && error instanceof ApiError && error.status === 409
        && error.code === 'naming_comparison_required') {
      // The receiver may have consumed the comparison before the reply was lost.
      throw new NamingDeliveryError('unknown');
    }
    if (error instanceof ApiError && error.status >= 400 && error.status < 500) {
      if (error.code) throw error;
      throw new NamingDeliveryError('notSent');
    }
    if (error instanceof ApiError && error.code === 'naming_unavailable') throw error;
    throw new NamingDeliveryError('unknown');
  }
}

export const composeThread = (
  slug: string,
  body: ComposeThreadBody,
  opts: ThreadSendOptions = {},
): Promise<{
  thread_id: string; started_at: string; pending_replies: string[];
  send_id?: string; message_seq?: number;
}> =>
  // An opt-in file_commit is sent once; a lost response is reconciled by
  // send-ID status, never by a blind re-send.
  opts.namingGeneration ? postNamingText(slug, '/threads', body, opts) : request(`/orgs/${slug}/threads`, {
    method: 'POST', body, ...(body.file_commit ? { replayOnUnauthorized: false } : {}),
    ...(opts.pinnedTarget !== undefined ? { pinnedTarget: opts.pinnedTarget } : {}),
  });

export function listThreads(
  slug: string,
  params: { status?: 'open' | 'archived'; page_size: number; cursor?: string | null },
  signal?: AbortSignal,
): Promise<ThreadListPage>;
export function listThreads(
  slug: string,
  params?: { status?: string; limit?: number },
  signal?: AbortSignal,
): Promise<{ threads: ThreadRecord[] }>;
export function listThreads(
  slug: string,
  params?: { status?: string; limit?: number; page_size?: number; cursor?: string | null },
  signal?: AbortSignal,
): Promise<{ threads: ThreadRecord[] } | ThreadListPage> {
  return request(`/orgs/${slug}/threads`, { params, signal });
}

export const getThread = (
  slug: string,
  threadId: string,
): Promise<ThreadDetailResponse> =>
  request(`/orgs/${slug}/threads/${threadId}`);

export const listThreadTasks = (
  slug: string,
  threadId: string,
): Promise<ThreadTaskSummary[]> =>
  request(`/orgs/${slug}/threads/${threadId}/tasks`);

export const listThreadMessages = (
  slug: string,
  threadId: string,
  params?: { since_seq?: number; limit?: number },
): Promise<ThreadMessagesPage> =>
  request(`/orgs/${slug}/threads/${threadId}/messages`, { params });

export const sendThreadFollowUp = (
  slug: string,
  threadId: string,
  body: { body_markdown: string; attachments?: ThreadAttachmentRef[]; file_commit?: FileCommit },
  opts: ThreadSendOptions = {},
): Promise<{ seq: number; thread_id: string; send_id?: string; message_seq?: number }> =>
  opts.namingGeneration ? postNamingText(slug, `/threads/${encodeURIComponent(threadId)}/send`, body, opts, threadId) : request(`/orgs/${slug}/threads/${threadId}/send`, {
    method: 'POST', body, ...(body.file_commit ? { replayOnUnauthorized: false } : {}),
    ...(opts.pinnedTarget !== undefined ? { pinnedTarget: opts.pinnedTarget } : {}),
  });

export const inviteToThread = (
  slug: string,
  threadId: string,
  body: { agent_name: string },
): Promise<{ thread_id: string; agent_name: string; system_message_seq: number }> =>
  request(`/orgs/${slug}/threads/${threadId}/invite`, { method: 'POST', body });

export const removeParticipantFromThread = (
  slug: string,
  threadId: string,
  body: { agent_name: string },
): Promise<{ thread_id: string; agent_name: string; system_message_seq: number }> =>
  request(`/orgs/${slug}/threads/${threadId}/remove-participant`, { method: 'POST', body });

export const extendThreadCap = (
  slug: string,
  threadId: string,
  body: { new_cap: number },
): Promise<{ thread_id: string; turn_cap: number }> =>
  request(`/orgs/${slug}/threads/${threadId}/extend`, { method: 'POST', body });

export const archiveThread = (
  slug: string,
  threadId: string,
  body: { summary: string },
): Promise<{ thread_id: string; status: string }> =>
  request(`/orgs/${slug}/threads/${threadId}/archive`, { method: 'POST', body });

export const resumeThread = (
  slug: string,
  threadId: string,
): Promise<{ thread_id: string; status: string; idempotent?: boolean }> =>
  request(`/orgs/${slug}/threads/${threadId}/resume`, { method: 'POST' });

export const renameThread = (
  slug: string,
  threadId: string,
  body: { subject: string },
): Promise<{ thread_id: string; subject: string; idempotent?: boolean }> =>
  request(`/orgs/${slug}/threads/${threadId}/rename`, { method: 'POST', body });

export const setThreadPinned = (
  slug: string,
  threadId: string,
  body: { pinned: boolean },
): Promise<{ thread_id: string; pinned: boolean; idempotent?: boolean }> =>
  request(`/orgs/${slug}/threads/${threadId}/pin`, { method: 'POST', body });

export const abortReplies = (
  slug: string,
  threadId: string,
): Promise<{ thread_id: string; aborted_count: number }> =>
  request(`/orgs/${slug}/threads/${threadId}/abort-replies`, { method: 'POST' });

// SSE paths — pass to subscribeSSE
export const threadInboxEventsPath = (slug: string): string =>
  `/orgs/${slug}/threads/events`;

export const threadTailPath = (
  slug: string,
  threadId: string,
  sinceSeq: number,
): { path: string; query: { since_seq: number } } => ({
  path: `/orgs/${slug}/threads/${threadId}/tail`,
  query: { since_seq: sinceSeq },
});
