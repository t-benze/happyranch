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
import type { ThreadFileComposeDestination, ThreadFileThreadDestination } from '@/lib/api/threadFiles';
import type { ThreadUploadController } from './threadUploadController';
import { draftSettlement } from './threadDraftSettlement';

/**
 * THR-413 P11a (T17): the reload journal. A page reload drops every
 * controller; the server still holds the original operations and sends by ID.
 * So each controller that still owns uncertain work (a live composer or a
 * detached custody entry) mirrors the MINIMUM needed to re-query status into
 * `sessionStorage`: org slug, scope, stable target identity, the original
 * upload operation IDs with display name/size and immutable destination, and
 * an unresolved send's `send_id` with its operation IDs. Never file bytes,
 * message text, subject, proofs or tokens. `sessionStorage` (not
 * `localStorage`): it survives a reload of this tab only, is never shared with
 * another tab that could race the same recovery, and goes away with the tab
 * like the session's auth token. A record is deleted as soon as its
 * controller has nothing unresolved left.
 */
export const CUSTODY_STORAGE_KEY = 'happyranch.threadUploadCustody.v1';
/**
 * Admission bound, never an eviction bound (review F1). Every record in the
 * journal is unresolved by construction (a controller deletes its record as
 * soon as nothing is left unresolved), so no record is ever dropped to make
 * room. At the bound a controller WITHOUT a record may not start new work that
 * would create custody (its upload stays "not started" with Retry); one that
 * already has a record keeps updating it. A record created past the bound by a
 * race is still written in full.
 */
export const MAX_CUSTODY_RECORDS = 50;

export type CustodyDestination = ThreadFileComposeDestination | ThreadFileThreadDestination;

export interface CustodyRowRecord {
  readonly rowId: string;
  readonly name: string;
  readonly sizeBytes: number | null;
  readonly operationId: string;
  readonly namingGeneration?: string;
  /** Last known row state (restored as unresolved; see controller restore). */
  readonly state: string;
  readonly destination: CustodyDestination;
}

export interface CustodySendRecord {
  readonly sendId: string;
  readonly namingGeneration?: string;
  readonly operationIds: readonly string[];
  readonly rowIds: readonly string[];
  readonly destination: CustodyDestination;
}

export interface CustodyRecord {
  readonly v: 1;
  readonly instanceId: string;
  readonly slug: string;
  readonly scope: string;
  readonly identity: string;
  readonly rows: readonly CustodyRowRecord[];
  readonly send: CustodySendRecord | null;
}

const journalRecords = new Map<string, string>();
let journalLoaded = false;
/** A failed initial read may hide prior custody; keep admission closed for this page. */
let readFailed = false;
/** The last journal write threw (quota/blocked): in-memory custody is not saved. */
let writeFailed = false;

function storage(): Storage | null {
  try { return typeof sessionStorage === 'undefined' ? null : sessionStorage; } catch { return null; }
}

const isStr = (v: unknown): v is string => typeof v === 'string' && v.length > 0;
const isOptionalGeneration = (v: unknown): boolean =>
  v === undefined || (typeof v === 'string' && /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/.test(v));

function validDestination(d: unknown): d is CustodyDestination {
  if (!d || typeof d !== 'object') return false;
  const x = d as Record<string, unknown>;
  if (!isStr(x.draft_id)) return false;
  if (x.kind === 'thread') return isStr(x.thread_id);
  if (x.kind === 'compose') return Array.isArray(x.recipients) && x.recipients.every(isStr);
  return false;
}

/** Strict shape check: anything else in storage is ignored, never trusted. */
export function validCustodyRecord(r: unknown): r is CustodyRecord {
  if (!r || typeof r !== 'object') return false;
  const x = r as Record<string, unknown>;
  if (x.v !== 1 || !isStr(x.instanceId) || !isStr(x.slug) || !isStr(x.scope) || !isStr(x.identity)) return false;
  if (!Array.isArray(x.rows) || x.rows.length > 5) return false;
  const rowsOk = x.rows.every((row: unknown) => {
    const y = row as Record<string, unknown> | null;
    return !!y && isStr(y.rowId) && typeof y.name === 'string' && isStr(y.operationId) && isStr(y.state)
      && (y.sizeBytes === null || (typeof y.sizeBytes === 'number' && Number.isFinite(y.sizeBytes)))
      && isOptionalGeneration(y.namingGeneration) && validDestination(y.destination);
  });
  if (!rowsOk) return false;
  if (x.send === null) return x.rows.length > 0;
  const s = x.send as Record<string, unknown> | undefined;
  return !!s && isStr(s.sendId) && Array.isArray(s.operationIds) && s.operationIds.every(isStr)
    && isOptionalGeneration(s.namingGeneration) && Array.isArray(s.rowIds) && s.rowIds.every(isStr) && validDestination(s.destination);
}

function loadJournal(): void {
  if (journalLoaded) return;
  journalLoaded = true;
  let raw: string | null | undefined;
  try { raw = storage()?.getItem(CUSTODY_STORAGE_KEY); } catch {
    readFailed = true;
    return;
  }
  if (!raw) return;
  let parsed: unknown;
  try { parsed = JSON.parse(raw); } catch { return; }
  if (!Array.isArray(parsed)) return;
  for (const r of parsed) {
    if (validCustodyRecord(r)) journalRecords.set(r.instanceId, JSON.stringify(r));
  }
}

function writeJournal(): void {
  const store = storage();
  if (!store) return;
  try {
    if (journalRecords.size === 0) store.removeItem(CUSTODY_STORAGE_KEY);
    else store.setItem(CUSTODY_STORAGE_KEY, `[${[...journalRecords.values()].join(',')}]`);
    writeFailed = false;
  } catch {
    // Storage full/blocked: the previously stored value is unchanged and the
    // in-memory custody still holds every ID. Refuse new custody (see
    // `admits`) and say so, rather than drop anything.
    writeFailed = true;
  }
}

/** `unsaved`: custody cannot be saved for a reload; `full`: admission bound reached. */
export type CustodyJournalStatus = 'ok' | 'full' | 'unsaved';

export const custodyJournal = {
  status(): CustodyJournalStatus {
    loadJournal();
    if (readFailed || writeFailed || storage() === null) return 'unsaved';
    return journalRecords.size >= MAX_CUSTODY_RECORDS ? 'full' : 'ok';
  },
  /** The last journal write threw (not merely storage being unavailable). */
  writeFailed(): boolean {
    return writeFailed;
  },
  /**
   * May this controller start work that creates or extends custody (an upload
   * Begin, a file send)? Only while the journal can be saved, and, for a
   * controller with no record yet, only below the admission bound.
   */
  admits(instanceId: string): boolean {
    const status = custodyJournal.status();
    if (status === 'unsaved') return false;
    return status === 'ok' || journalRecords.has(instanceId);
  },
  /** Persisted records (validated) as of this page load plus later writes. */
  records(): CustodyRecord[] {
    loadJournal();
    return [...journalRecords.values()].map((s) => JSON.parse(s) as CustodyRecord);
  },
  /** Mirror one controller; `null` deletes its record. Writes only on change. */
  record(instanceId: string, record: CustodyRecord | null): void {
    loadJournal();
    const next = record ? JSON.stringify(record) : null;
    if (next === (journalRecords.get(instanceId) ?? null)) return;
    const before = custodyJournal.status();
    if (next === null) journalRecords.delete(instanceId);
    else journalRecords.set(instanceId, next);
    writeJournal();
    // Other composers' admission (and the notice) depend on the bound.
    if (custodyJournal.status() !== before) emit();
  },
};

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
    custodyJournal.record(controller.instanceId, null);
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
