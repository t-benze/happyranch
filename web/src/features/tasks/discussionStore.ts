/**
 * THR-441 slice 4: the one durable piece of a Founder task discussion send.
 *
 * Before an explicit send the dialog records the exact command (draft,
 * preview digest and request key) here, scoped to the org and selected task.
 * It stays until a receipt lookup proves the outcome (committed, or absent
 * after expiry) or the daemon definitively refuses the command, so a reload
 * or a lost response never loses the draft and never resends automatically.
 */
import type { DiscussionCommitArgs } from '@/hooks/tasks';

export type DiscussionMode = 'new' | 'existing';

/** The editable form, kept verbatim (agent text as typed, IDs resolved at send). */
export interface DiscussionFormDraft {
  mode: DiscussionMode;
  subject: string;
  agents: string;
  threadId: string | null;
  question: string;
}

export interface PendingDiscussionSend {
  form: DiscussionFormDraft;
  command: DiscussionCommitArgs;
}

const PREFIX = 'happyranch.taskDiscussion.v1';

const keyFor = (slug: string, taskId: string) => `${PREFIX}:${slug}:${taskId}`;

function storage(): Storage | null {
  try {
    return typeof window === 'undefined' ? null : window.localStorage;
  } catch {
    return null;
  }
}

export function readPendingDiscussion(slug: string, taskId: string): PendingDiscussionSend | null {
  const raw = storage()?.getItem(keyFor(slug, taskId));
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as PendingDiscussionSend;
    if (!value?.command?.request_key || typeof value.form?.question !== 'string') return null;
    return value;
  } catch {
    return null;
  }
}

/** Throws when the browser refuses the write: never send without a recoverable key. */
export function writePendingDiscussion(slug: string, taskId: string, pending: PendingDiscussionSend): void {
  const store = storage();
  if (!store) throw new Error('discussion_storage_unavailable');
  store.setItem(keyFor(slug, taskId), JSON.stringify(pending));
}

export function clearPendingDiscussion(slug: string, taskId: string, requestKey: string): void {
  const store = storage();
  const current = readPendingDiscussion(slug, taskId);
  // Only the send this caller owns; another tab may have started a newer one.
  if (store && current?.command.request_key === requestKey) store.removeItem(keyFor(slug, taskId));
}

/** `<expires_at>.<random UUID>` per the slice-3 contract. */
export function newRequestKey(expiresAt: number): string {
  return `${expiresAt}.${crypto.randomUUID()}`;
}
