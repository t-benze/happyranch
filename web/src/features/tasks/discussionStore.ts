/**
 * THR-441 slice 4: the one durable piece of a Founder task discussion send.
 *
 * Before an explicit send the dialog records the exact command (draft,
 * preview digest and request key). Each record is keyed by the stable
 * desktop target identity, the org, the selected step AND its own request
 * key, so another tab's send is never overwritten and a different target
 * never sees (or resolves) this target's draft. A record stays until a
 * receipt lookup proves the outcome (committed, or absent after expiry), the
 * daemon definitively refuses the command, or the Founder discards a draft
 * that was proven undelivered. A reload or lost response never loses the
 * draft and never resends automatically.
 */
import { useMemo, useSyncExternalStore } from 'react';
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

/** Stable target identity (`browser` or desktop `kind:id`), org and selected step. */
export interface DiscussionScope {
  target: string;
  slug: string;
  taskId: string;
}

export interface PendingDiscussionSend {
  scope: DiscussionScope;
  form: DiscussionFormDraft;
  command: DiscussionCommitArgs;
  savedAt: number;
  /** Set once a receipt proved the command absent after its expiry: a kept, unsent draft. */
  undelivered?: boolean;
}

const PREFIX = 'happyranch.taskDiscussion.v2';
const enc = encodeURIComponent;
const orgPrefix = (target: string, slug: string) => `${PREFIX}:${enc(target)}:${enc(slug)}:`;
const scopePrefix = (s: DiscussionScope) => `${orgPrefix(s.target, s.slug)}${enc(s.taskId)}:`;
const keyFor = (s: DiscussionScope, requestKey: string) => `${scopePrefix(s)}${enc(requestKey)}`;

function storage(): Storage | null {
  try {
    return typeof window === 'undefined' ? null : window.localStorage;
  } catch {
    return null;
  }
}

function parse(raw: string | null, target: string, slug: string): PendingDiscussionSend | null {
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as PendingDiscussionSend;
    if (!value?.command?.request_key || typeof value.form?.question !== 'string') return null;
    if (value.scope?.target !== target || value.scope?.slug !== slug || !value.scope.taskId) return null;
    return value;
  } catch {
    return null;
  }
}

/** Every record of one target + org (optionally one selected step), oldest first. */
export function listPendingDiscussions(target: string, slug: string, taskId?: string): PendingDiscussionSend[] {
  const store = storage();
  if (!store) return [];
  const prefix = taskId === undefined ? orgPrefix(target, slug) : scopePrefix({ target, slug, taskId });
  const out: PendingDiscussionSend[] = [];
  for (let i = 0; i < store.length; i += 1) {
    const key = store.key(i);
    if (!key?.startsWith(prefix)) continue;
    const value = parse(store.getItem(key), target, slug);
    if (value && (taskId === undefined || value.scope.taskId === taskId)) out.push(value);
  }
  return out.sort((a, b) => a.savedAt - b.savedAt);
}

const listeners = new Set<() => void>();
const notify = () => listeners.forEach((l) => l());

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  // Another tab's write arrives as a `storage` event.
  const onStorage = (event: StorageEvent) => {
    if (event.key === null || event.key.startsWith(PREFIX)) listener();
  };
  window.addEventListener('storage', onStorage);
  return () => {
    listeners.delete(listener);
    window.removeEventListener('storage', onStorage);
  };
}

/** Throws when the browser refuses the write: never send without a recoverable key. */
export function writePendingDiscussion(pending: PendingDiscussionSend): void {
  const store = storage();
  if (!store) throw new Error('discussion_storage_unavailable');
  store.setItem(keyFor(pending.scope, pending.command.request_key), JSON.stringify(pending));
  notify();
}

/** Removes exactly this command's record; other tabs' and targets' records are untouched. */
export function clearPendingDiscussion(scope: DiscussionScope, requestKey: string): void {
  storage()?.removeItem(keyFor(scope, requestKey));
  notify();
}

/** `<expires_at>.<random UUID>` per the slice-3 contract. */
export function newRequestKey(expiresAt: number): string {
  return `${expiresAt}.${crypto.randomUUID()}`;
}

/** Commands this tab is still waiting on directly (its own commit is in flight). */
const inFlight = new Set<string>();
export function markInFlight(requestKey: string, on: boolean): void {
  if (on) inFlight.add(requestKey);
  else inFlight.delete(requestKey);
  notify();
}
export function isInFlight(requestKey: string): boolean {
  return inFlight.has(requestKey);
}

/**
 * Live records for a target + org (+ optional step). A null target (desktop
 * with no current Host) yields nothing: no draft is shown or resolved there.
 */
export function usePendingDiscussions(target: string | null, slug: string, taskId?: string): PendingDiscussionSend[] {
  const snapshot = useSyncExternalStore(
    subscribe,
    () => (target ? JSON.stringify(listPendingDiscussions(target, slug, taskId).map((p) => [p, isInFlight(p.command.request_key)])) : '[]'),
    () => '[]',
  );
  return useMemo(
    () => (JSON.parse(snapshot) as [PendingDiscussionSend, boolean][]).filter(([, flying]) => !flying).map(([p]) => p),
    [snapshot],
  );
}
