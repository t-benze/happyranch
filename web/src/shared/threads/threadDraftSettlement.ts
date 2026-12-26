/**
 * THR-413 P8 (review R2-F2): draft settlement channel for committed
 * file-backed sends. Owned with the upload/send custody, NOT by any page: a
 * send that commits after its composer/page was disposed (recovered by Check
 * status) is delivered to whichever Composer / New thread dialog is mounted
 * for that org + scope now, or the next one that mounts.
 *
 * A commit clears the matching reply revision even while detached. The
 * mounted owner acknowledges it. New thread still matches the submitted
 * subject and body and, for naming, the same dialog revision. Until acknowledged, Send
 * stays blocked in that scope (see `unresolvedCustody.blocksSend`).
 *
 * Keyed by org + scope (`thread:<id>` or `new`). Page-lifetime module state.
 */
import { useSyncExternalStore } from 'react';
import { clearStoredThreadDraftIfUnchanged } from '@/design-system/patterns/Composer';

export interface DraftSettlement {
  readonly seq: number;
  /** Submitted message body. */
  readonly body: string;
  /** Submitted subject (New thread only); null for a reply. */
  readonly subject: string | null;
  readonly dialogRevision?: symbol;
}

const EMPTY: readonly DraftSettlement[] = [];
const pending = new Map<string, readonly DraftSettlement[]>();
const listeners = new Set<() => void>();
let seq = 0;

const keyOf = (slug: string, scope: string) => `${slug}\u0000${scope}`;

function emit(): void {
  for (const l of [...listeners]) l();
}

export const draftSettlement = {
  publish(slug: string, scope: string, body: string, subject: string | null, revision?: string | symbol): void {
    seq += 1;
    const key = keyOf(slug, scope);
    pending.set(key, [...(pending.get(key) ?? EMPTY), { seq, body, subject, dialogRevision: typeof revision === 'symbol' ? revision : undefined }]);
    // Persisted reply draft: clear it now if unchanged, so a reload (which
    // loses this module state) cannot resurrect already-sent text.
    if (scope.startsWith('thread:') && typeof revision === 'string') {
      clearStoredThreadDraftIfUnchanged(slug, scope.slice('thread:'.length), body, revision);
    }
    emit();
  },
  /** Pending settlements for this org + scope (stable reference until changed). */
  pendingFor(slug: string | null | undefined, scope: string): readonly DraftSettlement[] {
    if (!slug) return EMPTY;
    return pending.get(keyOf(slug, scope)) ?? EMPTY;
  },
  /** The mounted owner applied every settlement up to `upTo`. */
  ack(slug: string, scope: string, upTo: number): void {
    const key = keyOf(slug, scope);
    const list = pending.get(key);
    if (!list) return;
    const rest = list.filter((s) => s.seq > upTo);
    if (rest.length === 0) pending.delete(key);
    else pending.set(key, rest);
    emit();
  },
  subscribe(listener: () => void): () => void {
    listeners.add(listener);
    return () => { listeners.delete(listener); };
  },
};

/** Subscribe to pending settlements for the mounted draft's org + scope. */
export function useDraftSettlements(slug: string | null | undefined, scope: string): readonly DraftSettlement[] {
  const read = () => draftSettlement.pendingFor(slug, scope);
  return useSyncExternalStore(draftSettlement.subscribe, read, read);
}
