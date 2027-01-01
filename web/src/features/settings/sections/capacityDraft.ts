import type { OwnerRecord } from '@/lib/owners/ownerRegistry';
import type { Draft } from './capacityModel';

// A copy of sessionStorage can exist in a newly opened tab. Require the
// original navigation entry too, and only recover on an actual reload.
const SLOT = 'happyranch.capacity.draft.v1';

export function recoveryOwner(owner: OwnerRecord | null, context: string): string | null {
  const navigation = (window as Window & { navigation?: { currentEntry?: { key?: string } } }).navigation;
  const entry = navigation?.currentEntry?.key;
  if (!entry || !context || !owner?.org || owner.page !== 'settings.capacity'
    || owner.section !== 'daemon-capacity' || owner.computer !== null) return null;
  return JSON.stringify([entry, context, owner.scope, owner.page, owner.subject, owner.section, owner.org]);
}

export function recoverDraft(owner: string): Draft | null {
  try {
    const nav = performance.getEntriesByType('navigation')[0] as PerformanceNavigationTiming | undefined;
    if (nav?.type !== 'reload') return null;
    const record = JSON.parse(sessionStorage.getItem(SLOT) ?? 'null');
    if (record?.owner !== owner) return null;
    const { workers, cap, reason, base, fromSaved } = record.draft;
    if (typeof workers !== 'string' || typeof cap !== 'string' || typeof reason !== 'string'
      || typeof fromSaved !== 'boolean' || !base?.active || !base.next_start || !base.persisted_yaml) return null;
    // Recovered content is text for comparison, never a reviewed request.
    return { workers, cap, reason, base, fromSaved };
  } catch {
    return null;
  }
}

export function storeDraft(owner: string | null, draft: Draft | null): boolean {
  if (!owner) return false;
  try {
    if (draft) {
      const { workers, cap, reason, base, fromSaved } = draft;
      sessionStorage.setItem(SLOT, JSON.stringify({ owner, draft: { workers, cap, reason, base, fromSaved } }));
    } else if (JSON.parse(sessionStorage.getItem(SLOT) ?? 'null')?.owner === owner) {
      sessionStorage.removeItem(SLOT);
    }
    return true;
  } catch {
    return false;
  }
}
