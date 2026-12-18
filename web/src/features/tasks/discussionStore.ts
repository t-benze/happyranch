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
 * draft and never resends automatically. Every change of a stored record is
 * serialized across tabs by one Web Lock per target + org (see underLock).
 */
import { useEffect, useMemo, useSyncExternalStore } from 'react';
import type { DiscussionCommitArgs, TaskDiscussionActions } from '@/hooks/tasks';
import type { TaskDiscussion } from '@/lib/api/types';
import { currentTargetIdentity, verifiedRepin } from '@/lib/native/target';

export type DiscussionMode = 'new' | 'existing';

/** The editable form, kept verbatim (agent text as typed, IDs resolved at send). */
export interface DiscussionFormDraft {
  mode: DiscussionMode;
  subject: string;
  agents: string;
  threadId: string | null;
  question: string;
}

/**
 * Only the active destination's fields: a new thread keeps its subject and
 * agents, an existing thread keeps its thread ID, and the inactive fields are
 * empty. Text typed for the other destination (never checked by the preview
 * that confirmed this send, and possibly refused as sensitive) is never
 * persisted or restored.
 */
export function activeForm(form: DiscussionFormDraft): DiscussionFormDraft {
  return form.mode === 'new'
    ? { mode: 'new', subject: form.subject, agents: form.agents, threadId: null, question: form.question }
    : { mode: 'existing', subject: '', agents: '', threadId: form.threadId, question: form.question };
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
    return { ...value, form: activeForm(value.form) };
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

// ---------------------------------------------------------------------------
// Cross-tab serialization (THR-441 round 6 re-scope)
//
// localStorage has no atomic read-modify-write across tabs, so every change
// of a discussion key (command or refused draft) runs inside ONE exclusive
// Web Lock per target + org (`navigator.locks.request`). Inside the hold the
// current durable values are re-read, the decision is taken from them and the
// writes are applied synchronously; a transition that touches several keys
// (consume a command and create its draft, or create a command and release
// its source) happens in one hold. No discussion key is set or removed outside
// a held lock, with one exception: when Web Locks are unavailable the
// Send-click create still writes its new, randomly keyed command directly
// (no other writer can know that key), and nothing else is written durably
// at all: refusal text stays in the open composer only. Older builds of this
// page do not take the lock, so their writes are not serialized.
// ---------------------------------------------------------------------------

const LOCK_PREFIX = 'happyranch.taskDiscussion.lock';
const lockName = (target: string, slug: string) => `${LOCK_PREFIX}:${enc(target)}:${enc(slug)}`;

function locksAvailable(): boolean {
  try {
    return typeof navigator !== 'undefined' && typeof navigator.locks?.request === 'function';
  } catch {
    return false;
  }
}

/**
 * Runs `body` (synchronous re-read, decision and writes) while this tab holds
 * the exclusive lock of this target + org, and resolves to its result. Resolves
 * to null without running anything when Web Locks or storage is unavailable,
 * and to null when `body` throws (for example a refused write): callers order
 * their writes so that a throw leaves no partial transition behind.
 */
async function underLock<T>(target: string, slug: string, body: (store: Storage) => T): Promise<{ value: T } | null> {
  if (!locksAvailable()) return null;
  const store = storage();
  if (!store) return null;
  try {
    return await navigator.locks.request(lockName(target, slug), { mode: 'exclusive' }, () => ({ value: body(store) }));
  } catch {
    return null;
  }
}

/** The stored record under this key still is this exact command (identity, body and digest). */
function isSameCommand(current: string | null, expected: PendingDiscussionSend): boolean {
  const value = parse(current, expected.scope.target, expected.scope.slug);
  return !!value && value.scope.taskId === expected.scope.taskId && JSON.stringify(value.command) === JSON.stringify(expected.command);
}

function keysWithPrefix(store: Storage, prefix: string): string[] {
  const keys: string[] = [];
  for (let i = 0; i < store.length; i += 1) {
    const key = store.key(i);
    if (key?.startsWith(prefix)) keys.push(key);
  }
  return keys;
}

/**
 * Records written before stored forms were limited to the active destination
 * (by the shipped base build, possibly still open in another tab) can hold
 * the other destination's text. Under the lock, rewrites such records of
 * this target + org (or only `onlyKey`) in place with only their active
 * fields; the key, exact command, `savedAt` and `undelivered` state are kept
 * byte for byte, and a key that no longer exists is never written back.
 * 'failed' when storage refused a rewrite: that record is left as it is.
 * Nothing is written when Web Locks are unavailable (reads already show only
 * the active fields).
 */
async function sanitizePendingDiscussions(target: string, slug: string, onlyKey?: string): Promise<'ok' | 'failed'> {
  const result = await underLock(target, slug, (store) => {
    const keys = onlyKey === undefined ? keysWithPrefix(store, orgPrefix(target, slug)) : [onlyKey];
    let changed = false;
    let failed = false;
    for (const key of keys) {
      const current = store.getItem(key);
      if (current === null || !parse(current, target, slug)) continue;
      const value = JSON.parse(current) as Record<string, unknown> & { form: DiscussionFormDraft };
      const form = activeForm(value.form);
      if (JSON.stringify(form) === JSON.stringify(value.form)) continue;
      try {
        store.setItem(key, JSON.stringify({ ...value, form }));
        changed = true;
      } catch {
        failed = true;
        break;
      }
    }
    if (changed) notify();
    return failed ? 'failed' : 'ok';
  });
  return result?.value ?? 'ok';
}

const listeners = new Set<() => void>();
const notify = () => listeners.forEach((l) => l());

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  // Another tab's write arrives as a `storage` event.
  const onStorage = (event: StorageEvent) => {
    if (event.key === null || event.key.startsWith(PREFIX) || event.key.startsWith(DRAFT_PREFIX)) listener();
  };
  window.addEventListener('storage', onStorage);
  return () => {
    listeners.delete(listener);
    window.removeEventListener('storage', onStorage);
  };
}

/** The saved copy a new command replaces (the composer's one recovery source). */
export interface ReplacedSource {
  pending?: PendingDiscussionSend;
  draft?: Pick<RefusedDiscussionDraft, 'scope' | 'id' | 'form'>;
}

/**
 * The Send-click create. Stores a new command under its own (new, random)
 * request key and, in the same lock hold, removes the saved copy it replaces
 * (only while that copy is still the exact version the composer knows).
 * Throws when the browser refuses the write or the key already exists: never
 * send without a recoverable record of exactly this command. Without Web
 * Locks only the create is written; the replaced copy stays stored.
 */
export async function writePendingDiscussion(pending: PendingDiscussionSend, replaces: ReplacedSource = {}): Promise<void> {
  const key = keyFor(pending.scope, pending.command.request_key);
  const value = JSON.stringify({ ...pending, form: activeForm(pending.form) });
  const { target, slug } = pending.scope;
  if (!locksAvailable()) {
    const store = storage();
    if (!store) throw new Error('discussion_storage_unavailable');
    if (store.getItem(key) !== null) throw new Error('discussion_key_exists');
    store.setItem(key, value);
    notify();
    return;
  }
  const result = await underLock(target, slug, (store) => {
    if (store.getItem(key) !== null) return false;
    // The command first: if it is refused, nothing else changes.
    store.setItem(key, value);
    if (replaces.pending) {
      const pendingKey = keyFor(replaces.pending.scope, replaces.pending.command.request_key);
      if (pendingKey !== key && isSameCommand(store.getItem(pendingKey), replaces.pending)) store.removeItem(pendingKey);
    }
    if (replaces.draft) {
      const k = draftKey(replaces.draft.scope, replaces.draft.id);
      if (isSameDraft(store.getItem(k), replaces.draft)) store.removeItem(k);
    }
    notify();
    return true;
  });
  if (!result?.value) throw new Error('discussion_storage_refused');
}

/**
 * Removes this command's record only while the stored record is still this
 * exact command (send success, a definitive refusal that keeps no draft, a
 * committed receipt, Discard); other tabs', targets' and commands' records
 * are untouched.
 */
export async function clearPendingDiscussion(expected: PendingDiscussionSend): Promise<void> {
  const key = keyFor(expected.scope, expected.command.request_key);
  await underLock(expected.scope.target, expected.scope.slug, (store) => {
    if (!isSameCommand(store.getItem(key), expected)) return;
    store.removeItem(key);
    notify();
  });
}

/**
 * A receipt proved this command absent after its expiry. Under the lock, the
 * record is marked undelivered only while this exact command is still present
 * and unresolved; a record already removed (sent, discarded, refused, removed
 * as sensitive in any tab) is never recreated. True while the record is
 * present (now, or already, undelivered). Without Web Locks, or when storage
 * refuses the write, nothing is written and the answer is read-only.
 */
async function markPendingUndelivered(expected: PendingDiscussionSend): Promise<boolean> {
  const key = keyFor(expected.scope, expected.command.request_key);
  const result = await underLock(expected.scope.target, expected.scope.slug, (store) => {
    const current = store.getItem(key);
    if (!isSameCommand(current, expected)) return false;
    const value = JSON.parse(current as string) as Record<string, unknown> & { form: DiscussionFormDraft; undelivered?: boolean };
    if (value.undelivered === true) return true;
    store.setItem(key, JSON.stringify({ ...value, form: activeForm(value.form), undelivered: true }));
    notify();
    return true;
  });
  if (result) return result.value;
  return isSameCommand(storage()?.getItem(key) ?? null, expected);
}

// ---------------------------------------------------------------------------
// Refused-send drafts (PRD acceptance: "Failure retains text" after reload)
//
// When the daemon definitively refuses a send after a valid preview (403, or
// 409 such as already_linked or preview_changed), the composer that sent it
// turns its still-present command into a refused draft
// (convertRefusedDiscussion). Every draft has its own local identity
// (target + org + step + random draft ID), so tabs and composers never
// overwrite or delete each other's drafts. A draft is never sent from
// storage: reopening it requires a fresh preview and another explicit click,
// and it can always be discarded. Cancel never writes one. A draft holds the
// editable form only (no preview digest, request key or command), so nothing
// here can ever be replayed or resolved as a send. Content the server refused
// as sensitive is never kept (removeSensitiveCopies), and only the active
// destination's fields are kept (activeForm).
// ---------------------------------------------------------------------------

export interface RefusedDiscussionDraft {
  /** Local identity of this draft (random; never sent to the server). */
  id: string;
  scope: DiscussionScope;
  form: DiscussionFormDraft;
  savedAt: number;
  /** The refusal code, verbatim (display only). */
  code: string | null;
}

const DRAFT_PREFIX = 'happyranch.taskDiscussionDraft.v2';
const draftOrgPrefix = (target: string, slug: string) => `${DRAFT_PREFIX}:${enc(target)}:${enc(slug)}:`;
const draftKey = (s: DiscussionScope, id: string) => `${draftOrgPrefix(s.target, s.slug)}${enc(s.taskId)}:${enc(id)}`;

function parseDraft(raw: string | null, target: string, slug: string): RefusedDiscussionDraft | null {
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as RefusedDiscussionDraft;
    if (typeof value?.id !== 'string' || typeof value.form?.question !== 'string' || !value.form.question.trim()) return null;
    if (value.scope?.target !== target || value.scope?.slug !== slug || !value.scope.taskId) return null;
    return { ...value, form: activeForm(value.form) };
  } catch {
    return null;
  }
}

/** Every refused draft of one target + org (optionally one step), oldest first. */
export function listRefusedDiscussionDrafts(target: string, slug: string, taskId?: string): RefusedDiscussionDraft[] {
  const store = storage();
  if (!store) return [];
  const out: RefusedDiscussionDraft[] = [];
  for (const key of keysWithPrefix(store, draftOrgPrefix(target, slug))) {
    const value = parseDraft(store.getItem(key), target, slug);
    if (value && (taskId === undefined || value.scope.taskId === taskId)) out.push(value);
  }
  return out.sort((a, b) => a.savedAt - b.savedAt);
}

export function readRefusedDiscussionDraft(scope: DiscussionScope, id: string): RefusedDiscussionDraft | null {
  return listRefusedDiscussionDrafts(scope.target, scope.slug, scope.taskId).find((d) => d.id === id) ?? null;
}

/**
 * A definitive refusal of this send turns its stored command into a refused
 * draft, as one transition in one lock hold. Under the lock, and only while
 * `owns()` still holds (the composer that sent it is still mounted and still
 * owns this exact command) and the stored record is still this exact,
 * unresolved command (not removed, replaced or marked undelivered by another
 * tab's receipt lookup), the draft is created first and the command then
 * removed. Otherwise nothing durable is written: an open composer keeps the
 * text in memory only. Resolves to the draft, or null.
 */
export async function convertRefusedDiscussion(
  expected: PendingDiscussionSend,
  code: string | null,
  owns: () => boolean,
): Promise<RefusedDiscussionDraft | null> {
  const key = keyFor(expected.scope, expected.command.request_key);
  const result = await underLock(expected.scope.target, expected.scope.slug, (store) => {
    if (!owns()) return null;
    const current = store.getItem(key);
    if (!isSameCommand(current, expected)) return null;
    const record = parse(current, expected.scope.target, expected.scope.slug);
    if (!record || record.undelivered === true) return null;
    const draft: RefusedDiscussionDraft = { id: crypto.randomUUID(), scope: record.scope, form: activeForm(record.form), savedAt: Date.now(), code };
    const k = draftKey(draft.scope, draft.id);
    if (store.getItem(k) !== null) return null;
    // The draft first: if storage refuses it, the command stays as it is.
    store.setItem(k, JSON.stringify(draft));
    store.removeItem(key);
    notify();
    return draft;
  });
  return result?.value ?? null;
}

/** The stored draft under this key still has exactly this active form. */
function isSameDraft(current: string | null, expected: Pick<RefusedDiscussionDraft, 'scope' | 'id' | 'form'>): boolean {
  const value = parseDraft(current, expected.scope.target, expected.scope.slug);
  return !!value && value.id === expected.id && value.scope.taskId === expected.scope.taskId
    && JSON.stringify(value.form) === JSON.stringify(activeForm(expected.form));
}

/**
 * Removes this draft only while its stored copy still has the identity and
 * active form the caller knows; a newer, different version (another tab's
 * edit) is kept, and every other draft is untouched.
 */
export async function clearRefusedDiscussionDraft(expected: Pick<RefusedDiscussionDraft, 'scope' | 'id' | 'form'>): Promise<void> {
  const key = draftKey(expected.scope, expected.id);
  await underLock(expected.scope.target, expected.scope.slug, (store) => {
    if (!isSameDraft(store.getItem(key), expected)) return;
    store.removeItem(key);
    notify();
  });
}

/** The text a refusal judged: destination, its subject or thread, and the question. */
export interface DiscussionBodyText {
  mode: DiscussionMode;
  subject: string;
  threadId: string | null;
  question: string;
}

const bodyTextKey = (b: DiscussionBodyText) => JSON.stringify(
  b.mode === 'new' ? ['new', b.subject, b.question] : ['existing', b.threadId ?? '', b.question],
);

/**
 * The server refused this body as sensitive (preview or send). Under the lock,
 * removes every present copy of this target + org, stored command or refused
 * draft, whose active destination text and question equal the refused body
 * (agent lists are not compared). The text stays only in the open composer.
 */
export async function removeSensitiveCopies(target: string, slug: string, refused: DiscussionBodyText): Promise<void> {
  const wanted = bodyTextKey(refused);
  await underLock(target, slug, (store) => {
    let changed = false;
    for (const key of keysWithPrefix(store, orgPrefix(target, slug))) {
      const value = parse(store.getItem(key), target, slug);
      if (value && bodyTextKey(value.form) === wanted) {
        store.removeItem(key);
        changed = true;
      }
    }
    for (const key of keysWithPrefix(store, draftOrgPrefix(target, slug))) {
      const value = parseDraft(store.getItem(key), target, slug);
      if (value && bodyTextKey(value.form) === wanted) {
        store.removeItem(key);
        changed = true;
      }
    }
    if (changed) notify();
  });
}

/** Live refused drafts for a target + org (+ optional step); none without a target. */
export function useRefusedDiscussionDrafts(target: string | null, slug: string, taskId?: string): RefusedDiscussionDraft[] {
  const snapshot = useSyncExternalStore(
    subscribe,
    () => (target ? JSON.stringify(listRefusedDiscussionDrafts(target, slug, taskId)) : '[]'),
    () => '[]',
  );
  return useMemo(() => JSON.parse(snapshot) as RefusedDiscussionDraft[], [snapshot]);
}

// ---------------------------------------------------------------------------
// Authoritative winners seen in this tab
//
// A preview showing an existing link, or a direct already_linked refusal, is
// the server's answer that the tree is linked. The cached task views may still
// say "none" until they refetch, so the steps the answer names are recorded
// here (per target + org) and the Discuss task action is suppressed for them.
// A linked tree never becomes unlinked, so the record never needs clearing.
// ---------------------------------------------------------------------------

const winners = new Map<string, string>();
const winnerKey = (target: string, slug: string, taskId: string) => `${enc(target)}:${enc(slug)}:${enc(taskId)}`;

/** Records the winner for these steps; true when anything was new. */
export function noteDiscussionWinner(target: string, slug: string, taskIds: string[], threadId: string): boolean {
  let changed = false;
  for (const taskId of taskIds) {
    if (!taskId) continue;
    const key = winnerKey(target, slug, taskId);
    if (winners.get(key) === threadId) continue;
    winners.set(key, threadId);
    changed = true;
  }
  if (changed) notify();
  return changed;
}

/** Task IDs (of this target + org) known to be linked, with their winning thread. */
export function useDiscussionWinners(target: string | null, slug: string): Record<string, string> {
  const raw = useSyncExternalStore(
    subscribe,
    () => {
      if (!target) return '{}';
      const prefix = `${enc(target)}:${enc(slug)}:`;
      const out: Record<string, string> = {};
      for (const [key, threadId] of winners) {
        if (key.startsWith(prefix)) out[decodeURIComponent(key.slice(prefix.length))] = threadId;
      }
      return JSON.stringify(out);
    },
    () => '{}',
  );
  return useMemo(() => JSON.parse(raw) as Record<string, string>, [raw]);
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
  // Older records keep inactive fields in durable storage: rewrite them now
  // (under the lock), and rewrite any such record another tab (an older
  // build) writes later. A refused rewrite is left as it is, logged once and
  // not retried or restored for the rest of this mount.
  useEffect(() => {
    if (!target) return;
    let failed = false;
    let live = true;
    const run = (onlyKey?: string) => {
      if (failed) return;
      void sanitizePendingDiscussions(target, slug, onlyKey).then((result) => {
        if (result !== 'failed' || failed || !live) return;
        failed = true;
        console.warn('[discussionStore] could not rewrite a stored discussion record; left as is');
      });
    };
    run();
    const prefix = orgPrefix(target, slug);
    const onStorage = (event: StorageEvent) => {
      if (event.key?.startsWith(prefix) && event.newValue !== null) run(event.key);
    };
    window.addEventListener('storage', onStorage);
    return () => {
      live = false;
      window.removeEventListener('storage', onStorage);
    };
  }, [target, slug]);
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

// ---------------------------------------------------------------------------
// Shared recovery resolution (one per stored command, per tab)
//
// Every surface that shows a stored command (task detail header, composer)
// reads the same in-memory resolution, so a command is looked up once per
// tab however many panels show it. A resolution only ever updates what those
// panels display; it never closes a composer or navigates (only the send that
// owns an active composer does that).
// ---------------------------------------------------------------------------

/** Display state of one stored command. */
export type DiscussionResolution =
  | { state: 'checking' }
  | { state: 'uncertain' }
  /** Proven absent (or stored as undelivered); reading the task's current destination. */
  | { state: 'reconciling' }
  /** Not delivered. `discussion` is the fresh server projection, null when that read failed. */
  | { state: 'undelivered'; discussion: TaskDiscussion | null };

/** A command a receipt proved committed (its stored record is already removed). */
export interface DeliveredDiscussion {
  id: string;
  scope: DiscussionScope;
  question: string;
  threadId: string;
}

const recordId = (scope: DiscussionScope, requestKey: string) => keyFor(scope, requestKey);
export const pendingDiscussionId = (record: PendingDiscussionSend) => recordId(record.scope, record.command.request_key);

const resolutions = new Map<string, DiscussionResolution>();
const delivered = new Map<string, DeliveredDiscussion>();
const running = new Map<string, Promise<void>>();
const autoStarted = new Set<string>();

function setResolution(id: string, next: DiscussionResolution | null): void {
  if (next) resolutions.set(id, next);
  else resolutions.delete(id);
  notify();
}

const subscribeLocal = (listener: () => void) => {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
};

export function useDiscussionResolution(record: PendingDiscussionSend): DiscussionResolution | null {
  const id = pendingDiscussionId(record);
  const raw = useSyncExternalStore(subscribeLocal, () => JSON.stringify(resolutions.get(id) ?? null), () => 'null');
  return useMemo(() => JSON.parse(raw) as DiscussionResolution | null, [raw]);
}

/** Commands proven delivered in this tab for one target + org + step, until dismissed. */
export function useDeliveredDiscussions(target: string | null, slug: string, taskId: string): DeliveredDiscussion[] {
  const raw = useSyncExternalStore(
    subscribeLocal,
    () => JSON.stringify(target ? [...delivered.values()].filter((d) => d.scope.target === target && d.scope.slug === slug && d.scope.taskId === taskId) : []),
    () => '[]',
  );
  return useMemo(() => JSON.parse(raw) as DeliveredDiscussion[], [raw]);
}

export function dismissDeliveredDiscussion(id: string): void {
  delivered.delete(id);
  notify();
}

/**
 * Resolve one stored command: its own receipt (skipped once it is known to be
 * undelivered), then, when absent, a fresh read of the task's discussion
 * projection before any action is offered. Concurrent calls share one run;
 * `auto` runs at most once per command per tab. Both reads are pinned to the
 * storing target's generation; off that target nothing is read.
 */
/**
 * Panels currently showing each stored command in this tab. A settled draft
 * that becomes visible again (no panel was showing it) re-reads its task's
 * destination, so a sibling that linked the tree meanwhile is not missed.
 */
const shownBy = new Map<string, number>();
export function showDiscussion(record: PendingDiscussionSend, actions: TaskDiscussionActions): () => void {
  const id = pendingDiscussionId(record);
  const before = shownBy.get(id) ?? 0;
  shownBy.set(id, before + 1);
  if (before === 0 && record.undelivered && resolutions.get(id)?.state === 'undelivered') {
    void resolveDiscussion(record, actions, false);
  }
  return () => {
    const left = (shownBy.get(id) ?? 1) - 1;
    if (left > 0) shownBy.set(id, left);
    else shownBy.delete(id);
  };
}

export function resolveDiscussion(
  record: PendingDiscussionSend,
  actions: TaskDiscussionActions,
  auto: boolean,
): Promise<void> {
  const id = pendingDiscussionId(record);
  const existing = running.get(id);
  // Share the running read; an automatic request is reconsidered once it ends
  // (a no-op unless the stored state changed meanwhile).
  if (existing) return auto ? existing.then(() => resolveDiscussion(record, actions, true)) : existing;
  if (auto) {
    // Once per command and stored state: a record another tab marked
    // undelivered still gets its destination read here.
    const autoKey = `${id}:${record.undelivered ? 'draft' : 'sent'}`;
    if (autoStarted.has(autoKey)) return Promise.resolve();
    autoStarted.add(autoKey);
  }
  const run = (async () => {
    const generation = verifiedRepin(record.scope.target);
    if (generation === null) {
      setResolution(id, record.undelivered ? { state: 'undelivered', discussion: null } : { state: 'uncertain' });
      return;
    }
    const key = record.command.request_key;
    if (!record.undelivered) {
      setResolution(id, { state: 'checking' });
      let result: Awaited<ReturnType<TaskDiscussionActions['receipt']>> | null = null;
      try {
        result = await actions.receipt(key, generation);
      } catch {
        // A failed or stale lookup never proves absence.
      }
      if (result?.state === 'committed' && currentTargetIdentity() === record.scope.target) {
        delivered.set(id, { id, scope: record.scope, question: record.form.question, threadId: result.thread_id });
        setResolution(id, null);
        await clearPendingDiscussion(record);
        await actions.settled(result.thread_id).catch(() => undefined);
        return;
      }
      if (result?.state !== 'absent') {
        setResolution(id, { state: 'uncertain' });
        return;
      }
      // This run already reads the destination: the stored-state change it
      // writes must not start a second automatic read in this tab.
      autoStarted.add(`${id}:draft`);
      // Only a still-present record of this command is marked; one removed
      // meanwhile (in any tab) stays removed and has nothing left to show.
      if (!(await markPendingUndelivered(record))) {
        setResolution(id, null);
        return;
      }
    }
    // Absent: the tree may have been linked by another send meanwhile. Read
    // its current destination before offering Edit and send.
    setResolution(id, { state: 'reconciling' });
    let discussion: TaskDiscussion | null = null;
    try {
      discussion = await actions.destination(generation);
    } catch {
      discussion = null;
    }
    setResolution(id, { state: 'undelivered', discussion });
  })().finally(() => {
    running.delete(id);
    notify();
  });
  running.set(id, run);
  return run;
}
