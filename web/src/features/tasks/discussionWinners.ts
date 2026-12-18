/**
 * THR-441 ui-gaps finding 2: authoritative discussion winners seen in this tab.
 *
 * A preview showing an existing link, or a direct `already_linked` refusal,
 * is the server's answer that the tree is linked. The cached task views may
 * still say "none" until they refetch, so the steps that answer names (the
 * selected step and its root) are recorded here, in memory, per target + org,
 * and Discuss task is hidden for them. A linked tree never becomes unlinked,
 * so a record never needs clearing. Nothing here is persisted, sent or read
 * from storage; it is separate from the pending-send store.
 */
import { useMemo, useSyncExternalStore } from 'react';

const enc = encodeURIComponent;
const winners = new Map<string, string>();
const listeners = new Set<() => void>();
const winnerKey = (target: string, slug: string, taskId: string) => `${enc(target)}:${enc(slug)}:${enc(taskId)}`;

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
};

/** Records the winning thread for these steps; true when anything was new. */
export function noteDiscussionWinner(target: string, slug: string, taskIds: string[], threadId: string): boolean {
  let changed = false;
  for (const taskId of taskIds) {
    if (!taskId) continue;
    const key = winnerKey(target, slug, taskId);
    if (winners.get(key) === threadId) continue;
    winners.set(key, threadId);
    changed = true;
  }
  if (changed) listeners.forEach((l) => l());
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
