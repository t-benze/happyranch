/**
 * THR-441 ui-gaps finding 1: a refused, unsent discussion message survives a
 * reload of THIS tab.
 *
 * At most one draft per (target, org, selected step) lives in
 * `window.sessionStorage`, so it is never shared with another tab (a
 * duplicated tab gets its own copy). It holds only the active destination's
 * draft fields — never a preview digest, request key or command — and is
 * not a send: restoring it still needs a fresh preview and an explicit click.
 * There are no locks, listeners or cross-tab coordination. Every operation is
 * synchronous and best-effort: a refused or unavailable storage simply keeps
 * nothing. This is separate from the pending-command store
 * (`discussionStore.ts`).
 */
import { hasDiscussionMessage, type DiscussionFormDraft, type DiscussionScope } from './discussionStore';

export type RefusedDraft =
  | { mode: 'new'; subject: string; agents: string; question: string }
  | { mode: 'existing'; threadId: string; question: string };

const PREFIX = 'happyranch.taskDiscussionRefused.v1';
const enc = encodeURIComponent;
const keyFor = (s: DiscussionScope) => `${PREFIX}:${enc(s.target)}:${enc(s.slug)}:${enc(s.taskId)}`;

/** Refusals whose text must never be kept, even in this tab. */
const SENSITIVE_CODES = new Set(['org_secret_content_refused', 'reserved_content']);
export const isSensitiveRefusal = (code: string | null): boolean => code !== null && SENSITIVE_CODES.has(code);

function storage(): Storage | null {
  try {
    return typeof window === 'undefined' ? null : window.sessionStorage;
  } catch {
    return null;
  }
}

/** Only the fields for the active destination. */
function fromForm(form: DiscussionFormDraft): RefusedDraft | null {
  if (!hasDiscussionMessage(form.question)) return null;
  if (form.mode === 'new') return { mode: 'new', subject: form.subject, agents: form.agents, question: form.question };
  return form.threadId ? { mode: 'existing', threadId: form.threadId, question: form.question } : null;
}

const str = (v: unknown): v is string => typeof v === 'string';

function parse(raw: string | null): RefusedDraft | null {
  if (!raw) return null;
  try {
    const v = JSON.parse(raw) as Record<string, unknown> | null;
    if (!v || !str(v.question) || !hasDiscussionMessage(v.question)) return null;
    if (v.mode === 'new' && str(v.subject) && str(v.agents)) {
      return { mode: 'new', subject: v.subject, agents: v.agents, question: v.question };
    }
    if (v.mode === 'existing' && str(v.threadId) && v.threadId) {
      return { mode: 'existing', threadId: v.threadId, question: v.question };
    }
    return null;
  } catch {
    return null;
  }
}

export function readRefusedDraft(scope: DiscussionScope): RefusedDraft | null {
  const store = storage();
  if (!store) return null;
  try {
    return parse(store.getItem(keyFor(scope)));
  } catch {
    return null;
  }
}

/**
 * Replaces this tab's draft for the step with the refused form (best-effort).
 * Returns false when refused text could not be kept (storage unavailable or
 * full): the now-obsolete older entry for the step is then removed, so it is
 * never offered as the latest refusal, and the text survives only in the open
 * composer.
 */
export function saveRefusedDraft(scope: DiscussionScope, form: DiscussionFormDraft): boolean {
  const draft = fromForm(form);
  // A blank refusal has no text to save and must leave another draft intact.
  if (!draft) return true;
  const store = storage();
  if (!store) return false;
  try {
    store.setItem(keyFor(scope), JSON.stringify(draft));
    return true;
  } catch {
    removeRefusedDraft(scope);
    return false;
  }
}

export function removeRefusedDraft(scope: DiscussionScope): void {
  try {
    storage()?.removeItem(keyFor(scope));
  } catch {
    // Storage unavailable: there is nothing this tab could have kept.
  }
}

/**
 * Removes this tab's draft for the step only when it describes the submitted
 * command (best-effort, synchronous): the pending command now owns that text.
 * `isSubmitted` is the caller's single definition of equality: the stored
 * draft normalized through the same path that builds the preview and commit
 * body (resolved recipients), compared with the body actually sent. A draft
 * that differs, or cannot be normalized (unknown recipient, blank field), stays.
 */
export function retireRefusedDraft(scope: DiscussionScope, isSubmitted: (draft: RefusedDraft) => boolean): void {
  const stored = readRefusedDraft(scope);
  if (stored && isSubmitted(stored)) removeRefusedDraft(scope);
}
