/**
 * Shared Artifacts lifecycle presentation model (THR-417, product_lead msg 8
 * item 2). Pure: maps one list-route entry (`ArtifactLifecycle`) to the state
 * the thread UI shows. It only reports dates the server returned; a missing
 * date stays missing (never derived from upload or modification times).
 *
 * Contract: docs/agent-guides/contracts/shared-artifacts.md. Renewal is an
 * explicit action only; nothing here, nor any read, renews a file.
 */
import type { ArtifactLifecycle } from '@/lib/api/types';

/** Default and reference grant ceilings (`DEFAULT_DAYS` / `REFERENCE_DAYS`). */
export const DEFAULT_GRANT_DAYS = 90;
export const REFERENCE_GRANT_DAYS = 180;
/**
 * Requested expiry stays this far inside the ceiling, so a browser clock a few
 * minutes ahead of the daemon is not refused as "outside bounded grant".
 */
const GRANT_MARGIN_MS = 10 * 60 * 1000;
const DAY_MS = 24 * 60 * 60 * 1000;

export type LifecycleView =
  /**
   * Active (or pending-attribution) with a recorded expiry. `cleanupOff`: the
   * org's automatic cleanup is off, so the date is metadata, not a deadline.
   */
  | { kind: 'expires'; expiresAt: string; legacy: boolean; held: string | null; cleanupOff: boolean; canRenew: true }
  /** Pre-activation legacy file: the server has recorded no expiry yet. */
  | { kind: 'noExpiry' }
  /** Pending attribution without an expiry recorded yet. */
  | { kind: 'pendingNoExpiry'; canRenew: true }
  /** Expired, recoverable until `recoverableUntil`, then deleted. */
  | { kind: 'recoverable'; expiredOn: string | null; recoverableUntil: string | null; canRestore: boolean; cleanupOff: boolean }
  | { kind: 'deleted'; deletedAt: string | null }
  /** Held compose custody (`publication_pending`): null generation and expiry. */
  | { kind: 'held' }
  /** Any other server state, shown verbatim. */
  | { kind: 'other'; state: string };

export function lifecycleView(entry: ArtifactLifecycle): LifecycleView {
  const held = entry.hold_reason ?? null;
  // Only an explicit false from the server means OFF; an absent field keeps the dated copy.
  const cleanupOff = entry.automatic_cleanup === false;
  switch (entry.state) {
    case 'active':
      return entry.expires_at
        ? { kind: 'expires', expiresAt: entry.expires_at, legacy: entry.retention_class === 'legacy_grace', held, cleanupOff, canRenew: true }
        : { kind: 'other', state: entry.state };
    case 'pending-attribution':
      return entry.expires_at
        ? { kind: 'expires', expiresAt: entry.expires_at, legacy: false, held, cleanupOff, canRenew: true }
        : { kind: 'pendingNoExpiry', canRenew: true };
    case 'legacy_unclassified':
      return { kind: 'noExpiry' };
    case 'recoverable':
      return {
        kind: 'recoverable',
        expiredOn: entry.expired_on ?? null,
        recoverableUntil: entry.recoverable_until ?? null,
        canRestore: entry.can_restore === true,
        cleanupOff,
      };
    case 'deleted':
      return { kind: 'deleted', deletedAt: entry.deleted_at ?? null };
    case 'publication_pending':
      return { kind: 'held' };
    default:
      return { kind: 'other', state: entry.state };
  }
}

/** The bounded grant a renew/restore requests: ceiling minus a clock margin. */
export function grantExpiry(retention: 'default' | 'reference', nowMs: number): Date {
  const days = retention === 'reference' ? REFERENCE_GRANT_DAYS : DEFAULT_GRANT_DAYS;
  return new Date(nowMs + days * DAY_MS - GRANT_MARGIN_MS);
}

/**
 * The grant class a renewal should start from. A legacy-grace deadline later
 * than a default grant can reach would be refused as shortening
 * (`artifact_legacy_deadline_shortening_refused`), so start from reference.
 */
export function initialRetention(entry: ArtifactLifecycle, nowMs: number): 'default' | 'reference' {
  if (entry.retention_class === 'reference') return 'reference';
  if (entry.retention_class === 'legacy_grace' && entry.expires_at) {
    const deadline = Date.parse(entry.expires_at);
    if (Number.isFinite(deadline) && deadline > grantExpiry('default', nowMs).getTime()) return 'reference';
  }
  return 'default';
}
