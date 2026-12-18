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
// The one way a discussion key is changed (THR-441 round 4)
//
// Several tabs (and older builds of this page) share these keys. A tab's
// in-memory copy of a record can be stale by the time it writes or removes
// it, so every write, removal and resolution of a discussion key goes through
// mutateDiscussionKey: it re-reads the key at mutation time and lets the
// caller decide from the CURRENT durable value. Callers only act when that
// value still has the identity and version/body they expect; otherwise the
// key is left exactly as it is (a newer record is kept, a removed key stays
// removed). Read, decision and write run in one synchronous step.
// ---------------------------------------------------------------------------

type KeyMutation = { kind: 'keep' } | { kind: 'set'; value: string } | { kind: 'remove' };
const KEEP: KeyMutation = { kind: 'keep' };

/**
 * Re-reads `key`, asks `decide` what to do with the current value (null when
 * absent) and applies it. Returns what was applied. Throws when storage is
 * unavailable or refuses the write (callers that may not lose a write rely on
 * that). Never called for keys outside this module's prefixes.
 */
function mutateDiscussionKey(key: string, decide: (current: string | null) => KeyMutation): KeyMutation['kind'] {
  const store = storage();
  if (!store) throw new Error('discussion_storage_unavailable');
  const next = decide(store.getItem(key));
  if (next.kind === 'set') store.setItem(key, next.value);
  else if (next.kind === 'remove') store.removeItem(key);
  if (next.kind !== 'keep') notify();
  return next.kind;
}

/** Best effort: false when storage is unavailable or refused. */
function tryMutate(key: string, decide: (current: string | null) => KeyMutation): KeyMutation['kind'] | null {
  try {
    return mutateDiscussionKey(key, decide);
  } catch {
    return null;
  }
}

const createOnly = (value: string) => (current: string | null): KeyMutation => (current === null ? { kind: 'set', value } : KEEP);

/** The stored record under this key still is this exact command (identity, body and digest). */
function isSameCommand(current: string | null, expected: PendingDiscussionSend): boolean {
  const value = parse(current, expected.scope.target, expected.scope.slug);
  return !!value && value.scope.taskId === expected.scope.taskId && JSON.stringify(value.command) === JSON.stringify(expected.command);
}

/**
 * Records written before stored forms were limited to the active destination
 * (including by an older build still open in another tab) can hold the other
 * destination's text. Rewrites one such record in place with only its active
 * fields. The key, exact command, `savedAt` and `undelivered` state are kept
 * byte for byte; a key that no longer exists is never written back.
 */
function sanitizePendingKey(key: string, target: string, slug: string): void {
  tryMutate(key, (current) => {
    if (current === null || !parse(current, target, slug)) return KEEP;
    const value = JSON.parse(current) as Record<string, unknown> & { form: DiscussionFormDraft };
    const form = activeForm(value.form);
    if (JSON.stringify(form) === JSON.stringify(value.form)) return KEEP;
    return { kind: 'set', value: JSON.stringify({ ...value, form }) };
  });
}

function sanitizePendingDiscussions(target: string, slug: string): void {
  const store = storage();
  if (!store) return;
  const prefix = orgPrefix(target, slug);
  const keys: string[] = [];
  for (let i = 0; i < store.length; i += 1) {
    const key = store.key(i);
    if (key?.startsWith(prefix)) keys.push(key);
  }
  for (const key of keys) sanitizePendingKey(key, target, slug);
}

const listeners = new Set<() => void>();
const notify = () => listeners.forEach((l) => l());

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  // Another tab's write arrives as a `storage` event.
  const onStorage = (event: StorageEvent) => {
    if (event.key === null || event.key.startsWith(PREFIX) || event.key.startsWith('happyranch.taskDiscussionDraft.')) listener();
  };
  window.addEventListener('storage', onStorage);
  return () => {
    listeners.delete(listener);
    window.removeEventListener('storage', onStorage);
  };
}

/**
 * Stores a new command under its own (new, random) request key. Throws when
 * the browser refuses the write or the key already exists: never send without
 * a recoverable record of exactly this command.
 */
export function writePendingDiscussion(pending: PendingDiscussionSend): void {
  const applied = mutateDiscussionKey(
    keyFor(pending.scope, pending.command.request_key),
    createOnly(JSON.stringify({ ...pending, form: activeForm(pending.form) })),
  );
  if (applied !== 'set') throw new Error('discussion_key_exists');
}

/**
 * Removes this command's record only while the stored record is still this
 * exact command; other tabs', targets' and commands' records are untouched.
 */
export function clearPendingDiscussion(expected: PendingDiscussionSend): void {
  tryMutate(keyFor(expected.scope, expected.command.request_key), (current) => (isSameCommand(current, expected) ? { kind: 'remove' } : KEEP));
}

/**
 * A receipt proved this command absent after its expiry: marks the STILL
 * PRESENT record undelivered (keeping its current stored fields). A record
 * already removed (discarded, sent again, refused as sensitive in any tab) is
 * never recreated. True when the record is still present.
 */
function markPendingUndelivered(expected: PendingDiscussionSend): boolean {
  const applied = tryMutate(keyFor(expected.scope, expected.command.request_key), (current) => {
    if (!isSameCommand(current, expected)) return KEEP;
    const value = JSON.parse(current as string) as Record<string, unknown> & { form: DiscussionFormDraft; undelivered?: boolean };
    const form = activeForm(value.form);
    if (value.undelivered === true && JSON.stringify(form) === JSON.stringify(value.form)) return KEEP;
    return { kind: 'set', value: JSON.stringify({ ...value, form, undelivered: true }) };
  });
  if (applied === 'set') return true;
  // Kept (already undelivered, vanished or replaced) or refused by storage:
  // present only while the stored record is still this command.
  return isSameCommand(storage()?.getItem(keyFor(expected.scope, expected.command.request_key)) ?? null, expected);
}

// ---------------------------------------------------------------------------
// Refused-send drafts (PRD acceptance: "Failure retains text" after reload)
//
// When the daemon definitively refuses a send after a valid preview (403, or
// 409 such as already_linked or preview_changed), its still-present command
// record is consumed and its unsent form kept here (convertRefusedDiscussion).
// Every draft has its own
// local identity (target + org + step + random draft ID), so tabs and
// composers never overwrite or delete each other's drafts: a composer only
// replaces or discards the one draft it restored or wrote. A draft is never
// sent from storage: reopening it requires a fresh preview and another
// explicit click, and it can always be discarded. Cancel never writes one.
// A draft holds the editable form only (no preview digest, request key or
// command), so nothing here can ever be replayed or resolved as a send.
// Content the server refused as a stored secret is never written, and only
// the active destination's fields are kept (activeForm).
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
/**
 * Before drafts had their own identity, one draft per step was kept under
 * `v1:<target>:<org>:<step>` with the whole form. Such entries are migrated
 * on every mount of the drafts view (and on arrival while it is mounted): each
 * v1 entry is consumed and becomes a draft with a new draft ID and only its
 * active destination's fields.
 */
const LEGACY_DRAFT_PREFIX = 'happyranch.taskDiscussionDraft.v1';
const draftOrgPrefix = (target: string, slug: string) => `${DRAFT_PREFIX}:${enc(target)}:${enc(slug)}:`;
const draftKey = (s: DiscussionScope, id: string) => `${draftOrgPrefix(s.target, s.slug)}${enc(s.taskId)}:${enc(id)}`;

const newDraftId = (): string => crypto.randomUUID();

function parseDraft(raw: string | null, target: string, slug: string): RefusedDiscussionDraft | null {
  if (!raw) return null;
  try {
    const value = JSON.parse(raw) as RefusedDiscussionDraft;
    if (typeof value?.form?.question !== 'string' || !value.form.question.trim()) return null;
    if (value.scope?.target !== target || value.scope?.slug !== slug || !value.scope.taskId) return null;
    return { ...value, form: activeForm(value.form) };
  } catch {
    return null;
  }
}

/**
 * Moves one v1 draft to its own identity (active fields only) as a
 * conditional transition: the v1 entry is consumed first (only while it is
 * still present), and only the consumed value yields the new draft. A v1 entry
 * another tab already moved or discarded is never moved again, and nothing is
 * created for it. If storage refuses the new copy, exactly the consumed v1
 * entry is put back (only while its key is still absent), so nothing is lost.
 */
function migrateLegacyDraftKey(key: string, target: string, slug: string): void {
  let raw: string | null = null;
  const applied = tryMutate(key, (current) => {
    if (current === null) return KEEP;
    raw = current;
    return { kind: 'remove' };
  });
  const consumed = raw as string | null;
  if (applied !== 'remove' || consumed === null) return;
  const value = parseDraft(consumed, target, slug);
  if (!value) return;
  const id = newDraftId();
  if (tryMutate(draftKey(value.scope, id), createOnly(JSON.stringify({ ...value, id }))) !== 'set') tryMutate(key, createOnly(consumed));
}

const legacyDraftOrgPrefix = (target: string, slug: string) => `${LEGACY_DRAFT_PREFIX}:${enc(target)}:${enc(slug)}:`;

/** Moves this target + org's v1 drafts to their own identities (active fields only). */
function migrateLegacyDrafts(target: string, slug: string): void {
  const store = storage();
  if (!store) return;
  const legacy = legacyDraftOrgPrefix(target, slug);
  const keys: string[] = [];
  for (let i = 0; i < store.length; i += 1) {
    const key = store.key(i);
    if (key?.startsWith(legacy)) keys.push(key);
  }
  for (const key of keys) migrateLegacyDraftKey(key, target, slug);
}

/** Every refused draft of one target + org (optionally one step), oldest first. */
export function listRefusedDiscussionDrafts(target: string, slug: string, taskId?: string): RefusedDiscussionDraft[] {
  const store = storage();
  if (!store) return [];
  const prefix = draftOrgPrefix(target, slug);
  const legacy = legacyDraftOrgPrefix(target, slug);
  const out: RefusedDiscussionDraft[] = [];
  for (let i = 0; i < store.length; i += 1) {
    const key = store.key(i);
    const isLegacy = !!key?.startsWith(legacy);
    if (!key || (!key.startsWith(prefix) && !isLegacy)) continue;
    const value = parseDraft(store.getItem(key), target, slug);
    if (!value || (taskId !== undefined && value.scope.taskId !== taskId)) continue;
    // A not-yet-migrated v1 entry is addressed by its storage key.
    out.push(isLegacy ? { ...value, id: `legacy:${key}` } : value);
  }
  return out.sort((a, b) => a.savedAt - b.savedAt);
}

export function readRefusedDiscussionDraft(scope: DiscussionScope, id: string): RefusedDiscussionDraft | null {
  return listRefusedDiscussionDrafts(scope.target, scope.slug, scope.taskId).find((d) => d.id === id) ?? null;
}

const storageKeyOf = (scope: DiscussionScope, id: string) => (id.startsWith('legacy:') ? id.slice('legacy:'.length) : draftKey(scope, id));

/**
 * A definitive refusal of this send turns its stored command into a refused
 * draft, as one conditional transition (THR-441 round 5). The command is
 * consumed only while its stored record is still this exact command and still
 * unresolved: not removed (Discard, sensitive removal, an earlier resolution),
 * not replaced, and not already marked undelivered by another tab's receipt
 * lookup (that tab's recovery state is kept as it is). Only a consumed record
 * yields a draft: its own stored active form, under a new draft ID (create-only).
 * Otherwise nothing durable is written; an open composer keeps the text in
 * memory only. `draft` is null when nothing was consumed or storage refused
 * the draft.
 */
export function convertRefusedDiscussion(expected: PendingDiscussionSend, code: string | null): { consumed: boolean; draft: RefusedDiscussionDraft | null } {
  let consumed: PendingDiscussionSend | null = null;
  const applied = tryMutate(keyFor(expected.scope, expected.command.request_key), (current) => {
    if (!isSameCommand(current, expected)) return KEEP;
    const value = parse(current, expected.scope.target, expected.scope.slug);
    if (!value || value.undelivered === true) return KEEP;
    consumed = value;
    return { kind: 'remove' };
  });
  const record = consumed as PendingDiscussionSend | null;
  if (applied !== 'remove' || !record) return { consumed: false, draft: null };
  const draft: RefusedDiscussionDraft = { id: newDraftId(), scope: record.scope, form: activeForm(record.form), savedAt: Date.now(), code };
  const stored = tryMutate(draftKey(draft.scope, draft.id), createOnly(JSON.stringify(draft))) === 'set';
  return { consumed: true, draft: stored ? draft : null };
}

/** The stored draft under this key still has exactly this active form. */
function isSameDraft(current: string | null, expected: Pick<RefusedDiscussionDraft, 'scope' | 'form'>): boolean {
  const value = parseDraft(current, expected.scope.target, expected.scope.slug);
  return !!value && value.scope.taskId === expected.scope.taskId && JSON.stringify(value.form) === JSON.stringify(activeForm(expected.form));
}

/**
 * Removes this draft only while its stored copy still has the identity and
 * active form the caller knows; a newer, different version (another tab's
 * edit) is kept, and every other draft is untouched.
 */
export function clearRefusedDiscussionDraft(expected: Pick<RefusedDiscussionDraft, 'scope' | 'id' | 'form'>): void {
  tryMutate(storageKeyOf(expected.scope, expected.id), (current) => (isSameDraft(current, expected) ? { kind: 'remove' } : KEEP));
}

/**
 * Live refused drafts for a target + org (+ optional step); none without a
 * target. Every mount (and every re-entry after the hook was unmounted)
 * rescans and migrates any v1 drafts: a v1 entry an older build wrote while
 * no listener was mounted is moved on the next mount. Migration is
 * conditional per key, so repeated or concurrent scans never move one twice.
 */
export function useRefusedDiscussionDrafts(target: string | null, slug: string, taskId?: string): RefusedDiscussionDraft[] {
  useEffect(() => {
    if (!target) return;
    migrateLegacyDrafts(target, slug);
    // A v1 draft written later by an older build in another tab is moved on arrival.
    const legacy = legacyDraftOrgPrefix(target, slug);
    const onStorage = (event: StorageEvent) => {
      if (event.key?.startsWith(legacy) && event.newValue !== null) migrateLegacyDraftKey(event.key, target, slug);
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
  }, [target, slug]);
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
  // Older records keep inactive fields in durable storage: rewrite them now,
  // and rewrite any such record another tab (an older build) writes later.
  useEffect(() => {
    if (!target) return;
    sanitizePendingDiscussions(target, slug);
    const prefix = orgPrefix(target, slug);
    const onStorage = (event: StorageEvent) => {
      if (event.key?.startsWith(prefix) && event.newValue !== null) sanitizePendingKey(event.key, target, slug);
    };
    window.addEventListener('storage', onStorage);
    return () => window.removeEventListener('storage', onStorage);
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
        clearPendingDiscussion(record);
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
      if (!markPendingUndelivered(record)) {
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
