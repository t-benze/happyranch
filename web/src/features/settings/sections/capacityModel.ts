/**
 * Pure capacity domain model for the Daemon / Capacity panel.
 *
 * Everything here is deliberately free of React so the state semantics can be
 * asserted directly. Three independent objects plus a submission record
 * (settled semantics S1):
 *
 *   base       — reviewed active, saved, raw and effective values
 *   draft      — what the operator is editing
 *   latest     — an observation; NEVER writes base on its own
 *   submission — captured immutably BEFORE the request is awaited
 *
 * Numeric honesty (Q8) is NOT solved here and must never be claimed solved.
 * Two sites exist and only one is fixable in this radius:
 *
 *   Write site (fixed): the operator's input TEXT is validated with a canonical
 *   positive-decimal grammar BEFORE any `Number` conversion, so
 *   `9007199254740993` is refused rather than silently sent as
 *   `9007199254740992`.
 *
 *   Read site (NOT recoverable here): `client.ts` does
 *   `JSON.parse(await res.text())` and discards the text, so an unsafe raw
 *   token has already been rounded before this module sees it. The guard below
 *   therefore CLASSIFIES and does not repair: consumed numerics must be safe
 *   integers, and an unsafe one withholds the number rather than showing a
 *   rounded stand-in. A parsed safe integer cannot prove an exact or integral
 *   raw token — raw `9007199254740990.5` parses to `9007199254740990` and raw
 *   `1.0000000000000001` parses to `1`, both safe integers that PASS this
 *   guard. That false accept is characterized, not fixed; closing the read site
 *   is a shared-transport/API decision outside this radius.
 */
import type { CapacityPair } from '@/lib/api/types';
import { translate, type Locale } from '@/lib/i18n';
import { samePair, type LiveCapacity } from '@/design-system/providers/_capacity-ordering';

// ---------------------------------------------------------------------------
// Write-site numeric grammar — canonical positive decimal BEFORE Number (G3)
// ---------------------------------------------------------------------------

export type NumericTextRejection = 'blank' | 'grammar' | 'representation';

export type NumericTextResult =
  | { ok: true; value: number }
  | { ok: false; reason: NumericTextRejection };

/** Canonical positive decimal: no sign, no leading zero, no point, no exponent. */
const CANONICAL_POSITIVE_DECIMAL = /^[1-9][0-9]*$/;

/**
 * Validate operator input TEXT before any `Number` conversion.
 *
 * Order matters and is the manager-accepted G3 order: grammar on the TEXT,
 * then a `BigInt` magnitude bound, then a `String(Number(text)) === text`
 * round-trip. `Number()` is only reached once the text is already known to be a
 * canonical positive decimal within the exactly-representable range, so no
 * entered value is ever silently rounded.
 *
 * This bound is an EDITOR REPRESENTATION LIMIT surfaced as an editor error. It
 * is not, and must never be presented as, an API maximum or a host-safe range —
 * the backend contract remains an unbounded positive integer.
 */
export function parseCapacityText(text: string): NumericTextResult {
  if (text.length === 0) return { ok: false, reason: 'blank' };
  if (!CANONICAL_POSITIVE_DECIMAL.test(text)) return { ok: false, reason: 'grammar' };
  if (text.length > 16 || BigInt(text) > BigInt(Number.MAX_SAFE_INTEGER)) {
    return { ok: false, reason: 'representation' };
  }
  const value = Number(text);
  if (String(value) !== text) return { ok: false, reason: 'representation' };
  return { ok: true, value };
}

/**
 * Localized field-level rejection copy. `fieldLabel` is the already-localized
 * field label; `locale` is explicit because this module never calls hooks.
 */
export function numericTextMessage(
  reason: NumericTextRejection,
  fieldLabel: string,
  locale: Locale,
): string {
  if (reason === 'blank') return translate(locale, 'settings.capacity.numeric.blank', { field: fieldLabel });
  if (reason === 'grammar') {
    return translate(locale, 'settings.capacity.numeric.grammar', { field: fieldLabel });
  }
  return translate(locale, 'settings.capacity.numeric.representation', { field: fieldLabel });
}

export const REASON_MAX_LENGTH = 1000;

/** "Last received HH:MM:SS (this browser's clock)" — never a server age. */
export function formatReceipt(receiptAt: number | null, locale: Locale = 'en'): string | null {
  if (receiptAt === null) return null;
  const at = new Date(receiptAt);
  const pad = (n: number) => String(n).padStart(2, '0');
  return translate(locale, 'settings.capacity.receipt', {
    time: `${pad(at.getHours())}:${pad(at.getMinutes())}:${pad(at.getSeconds())}`,
  });
}

export type Review = Pick<LiveCapacity, 'revision' | 'active' | 'next_start' | 'persisted_yaml'
  | 'effective_admission_cap' | 'safety_cap'>;

export interface Draft {
  workers: string;
  cap: string;
  reason: string;
  base: Review;
  // Explicit replacement copies the saved pair without activating it.
  fromSaved: boolean;
  // Explicit edits may return to the old base while a request is in flight.
  touched: { workers: boolean; cap: boolean };
}

export function reviewOf(s: LiveCapacity): Review {
  const { revision, active, next_start, persisted_yaml, effective_admission_cap, safety_cap } = s;
  // Whitelist just the reviewed numeric fields, including explicit nulls.
  return {
    revision, effective_admission_cap, safety_cap,
    active: { queue_workers: active.queue_workers, host_global_session_cap: active.host_global_session_cap },
    next_start: { queue_workers: next_start.queue_workers, host_global_session_cap: next_start.host_global_session_cap },
    persisted_yaml: { queue_workers: persisted_yaml.queue_workers, host_global_session_cap: persisted_yaml.host_global_session_cap },
  };
}

export function sameReview(a: Review, b: Review): boolean {
  return a.revision === b.revision && samePair(a.active, b.active) && samePair(a.next_start, b.next_start)
    && a.effective_admission_cap === b.effective_admission_cap && a.safety_cap === b.safety_cap
    && a.persisted_yaml.queue_workers === b.persisted_yaml.queue_workers
    && a.persisted_yaml.host_global_session_cap === b.persisted_yaml.host_global_session_cap;
}

export function seed(s: LiveCapacity, fromSaved = false): Draft {
  const pair = fromSaved ? s.next_start : s.active;
  return {
    workers: String(pair.queue_workers), cap: String(pair.host_global_session_cap),
    reason: '', base: reviewOf(s), fromSaved, touched: { workers: false, cap: false },
  };
}

export function dirtyFields(draft: Draft) {
  const origin = draft.fromSaved ? draft.base.next_start : draft.base.active;
  return {
    workers: draft.workers !== String(origin.queue_workers),
    cap: draft.cap !== String(origin.host_global_session_cap),
  };
}

export function keepDraft(draft: Draft, s: LiveCapacity): Draft {
  const edited = draft.touched;
  const next = seed(s, draft.fromSaved);
  return {
    ...next,
    workers: edited.workers ? draft.workers : next.workers,
    cap: edited.cap ? draft.cap : next.cap,
    reason: draft.reason,
    touched: edited,
  };
}

// The producer envelope is not occupancy. A busy worker waiting for a lease
// or in backoff still counts against the task limit, not against the host.
export function forecast(snapshot: LiveCapacity, pair: CapacityPair) {
  const { usage, safety_cap: safety, active, effective_admission_cap: effective } = snapshot;
  if (!usage) return null;
  const workers = pair.queue_workers;
  const { total_sessions: total, busy_tasks: busy } = usage;
  const others = total - usage.task_sessions;
  // A tighter observed limit than the configured and safety bounds is
  // authoritative too. Never predict that a larger draft will lift it.
  const ceiling = effective < Math.min(active.host_global_session_cap, safety ?? Infinity)
    ? effective : safety ?? Infinity;
  const limit = Math.min(pair.host_global_session_cap, ceiling);
  const fit = Math.min(workers, Math.max(0, limit - others));
  const need = workers + others;
  // At a full host the binding limit may be other sessions, even if the
  // startup cap was higher. Explain that shortage unless work must drain.
  const constrained = fit < workers && total <= limit && busy <= workers;
  const releases = workers <= limit ? Math.max(0, others - (limit - workers)) : 0;
  return {
    fit, others, limit, busy, total, workers,
    suggested: Number.isSafeInteger(need) && need <= ceiling ? need : null,
    releases: releases || null,
    hostDrain: total > limit || (total === limit && (!constrained || workers > limit)
      && (limit < snapshot.running_at_daemon_start.host_global_session_cap || limit < active.host_global_session_cap)),
    taskDrain: busy > workers || (busy === workers && !constrained
      && (workers < snapshot.running_at_daemon_start.queue_workers || workers < active.queue_workers)),
    hostOpening: !constrained && total === limit - 1 && limit < snapshot.running_at_daemon_start.host_global_session_cap,
    taskOpening: !constrained && busy === workers - 1 && workers < snapshot.running_at_daemon_start.queue_workers && total < limit,
  };
}
