/**
 * THR-413 P8 (review F2, R2-F4): the separate unresolved-operations custody
 * held ABOVE the disposable composer/dialog. A controller whose composer
 * closes, whose thread is left, or whose native target switches while it
 * still owns an uncertain upload or send is detached here with its ORIGINAL
 * operation and send IDs. On detach it releases its File objects, hashing
 * state and in-flight closures; it keeps only the original IDs, display
 * metadata and the frozen send payload (text, recipients, operation IDs).
 *
 * Keyed by STABLE target identity + org + scope (`thread:<id>` or `new`), not
 * by native generation (a fresh epoch on every switch/reconnect). An entry is
 * shown, and blocks Send in its scope while its send is unresolved, whenever
 * the current target identity, org and scope match — under any generation.
 * Entries for another target stay retained (IDs only) and are neither shown
 * nor acted on until that target is current again.
 *
 * Recovery on an entry whose generation is stale (Check status by the
 * original upload/send ID, Cancel by the original upload ID, and a
 * user-initiated same-send-ID reissue after a confirmed `not_started`) runs
 * under the current generation only after `verifiedRepin` confirms the same
 * target identity and a ready app state. Nothing is resent automatically, no
 * chunk is re-uploaded under a new generation, and uncertain entries are
 * never dropped; Dismiss appears only after positive resolution.
 */
import { useSyncExternalStore } from 'react';
import type { ThreadUploadController } from './threadUploadController';
import { draftSettlement } from './threadDraftSettlement';

const entries = new Set<ThreadUploadController>();
const listeners = new Set<() => void>();
let version = 0;

function emit(): void {
  version += 1;
  for (const l of listeners) l();
}

// A settlement change can change `blocksSend`: re-render custody readers.
draftSettlement.subscribe(emit);

export const unresolvedCustody = {
  add(controller: ThreadUploadController): void {
    if (entries.has(controller)) return;
    entries.add(controller);
    emit();
  },
  /** Only after the entry is resolved and the user dismissed it. */
  remove(controller: ThreadUploadController): void {
    if (entries.delete(controller)) emit();
  },
  /** Any change in a detached controller's state re-renders the row. */
  changed(): void { emit(); },
  list(identity: string | null, slug: string | null | undefined, scope?: string): ThreadUploadController[] {
    if (!identity || !slug) return [];
    return [...entries].filter((c) => c.targetIdentity === identity && c.slug === slug
      && (scope === undefined || c.scope === scope));
  },
  /**
   * True while a detached send in this scope is unresolved, or a committed
   * send's draft settlement is not yet applied (R2-F2): a reopened or
   * remounted composer must not submit the same content under fresh IDs.
   */
  blocksSend(identity: string | null, slug: string | null | undefined, scope: string): boolean {
    if (draftSettlement.pendingFor(slug, scope).length > 0) return true;
    return unresolvedCustody.list(identity, slug, scope).some((c) => c.sendUnresolved());
  },
  subscribe(listener: () => void): () => void {
    listeners.add(listener);
    return () => { listeners.delete(listener); };
  },
  version(): number { return version; },
};

/** Re-render on any custody change; read entries with `unresolvedCustody.list`. */
export function useUnresolvedCustodyVersion(): number {
  return useSyncExternalStore(unresolvedCustody.subscribe, unresolvedCustody.version, unresolvedCustody.version);
}
