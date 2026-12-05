/**
 * THR-413 P8 (review F2): the separate unresolved-operations custody held
 * ABOVE the disposable composer/dialog. A controller whose composer closes,
 * whose thread is left, or whose native target switches while it still owns
 * an uncertain upload or send is detached here with its ORIGINAL operation
 * and send IDs. The page renders it as an unresolved-operations row with its
 * Check status actions until the user dismisses it after positive resolution.
 *
 * Keyed by original native target generation + org + scope (`thread:<id>` or
 * `new` for New thread drafts). Entries for another target stay retained but
 * are not shown or acted on until that target is current again.
 */
import { useSyncExternalStore } from 'react';
import type { ThreadUploadController } from './threadUploadController';

const entries = new Set<ThreadUploadController>();
const listeners = new Set<() => void>();
let version = 0;

function emit(): void {
  version += 1;
  for (const l of listeners) l();
}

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
  list(generation: string | null, slug: string | null | undefined, scope?: string): ThreadUploadController[] {
    if (!generation || !slug) return [];
    return [...entries].filter((c) => c.targetGeneration === generation && c.slug === slug
      && (scope === undefined || c.scope === scope));
  },
  /**
   * True while a detached send in this scope is unresolved: a reopened or
   * remounted composer must not submit the same content under fresh IDs.
   */
  blocksSend(generation: string | null, slug: string | null | undefined, scope: string): boolean {
    return unresolvedCustody.list(generation, slug, scope).some((c) => c.sendUnresolved());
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
