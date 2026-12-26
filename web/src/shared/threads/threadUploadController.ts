/**
 * THR-413 P8: browser upload queue + send custody for one composer instance
 * (New thread dialog or a thread's reply composer). States follow U01–U20 of
 * docs/specs/2026-12-04-large-thread-attachments.md § Web state mapping.
 *
 * Invariants:
 * - One active transfer per composer (rows are pumped one at a time).
 * - Every row owns its client File, operation UUID, composer instance, draft ID
 *   and the destination frozen when the row was added. Async results are
 *   applied only if the row still carries that exact operation ID and the
 *   controller is not disposed — a late result never touches a new draft.
 * - Transferred bytes are never "ready": only a server `ready` Status enables
 *   Send (U05/U06).
 * - Uncertain results keep the ORIGINAL operation/send ID and offer only
 *   Check status (U15/U16/U19); Retry always uses a new operation UUID and
 *   only after the original is confirmed terminal (U07/U14).
 * - A refused chunk/finalize after Begin is NOT terminal: the original
 *   operation is reconciled by Status and cancelled before the row is shown
 *   as failed; unconfirmed reconciliation stays unresolved (review F3).
 * - The whole composer is pinned to the native target generation captured at
 *   creation; every continuation, including the send/compose request itself,
 *   is fenced against it (review F6, R2-F3). It also records the stable
 *   target identity for custody (R2-F4).
 * - On dispose, anything uncertain is detached to `unresolvedCustody` with
 *   its original IDs instead of being dropped (review F2); File objects and
 *   page closures are released, the frozen send payload is kept (R2-F4).
 * - The send is performed by the controller from a frozen payload; a direct
 *   receipt and a recovered commit run the SAME settlement (review F1): the
 *   draft settlement channel (R2-F2) plus the live page's continuation. A
 *   `not_started` reissue resends that exact frozen payload under the
 *   original send ID (review F7).
 * - T17 reload: every controller with unresolved work mirrors only its
 *   original operation/send IDs, org, scope, target identity and destination
 *   to the `custodyJournal` (sessionStorage); after a reload `restore`
 *   rebuilds detached custody entries that recover by ID on the original
 *   target only when the user asks. No bytes or message text are kept, so a
 *   restored `not_started` send is released, never reissued.
 */
import { ApiError, NativeRecoveryError, NotSentError, ResultUnknownError } from '@/lib/api/client';
import { isStaleTarget, verifiedRepin } from '@/lib/native/target';
import { NamingDeliveryError } from '@/lib/api/identities';
import { composeThread, matchesNamingReceipt, sendThreadFollowUp, type FileSendResult } from '@/lib/api/threads';
import {
  beginThreadFile,
  cancelThreadFile,
  checkThreadFileChunk,
  checkedThreadFile,
  finalizeThreadFile,
  getThreadFileStatus,
  storeThreadFileChunk,
  THREAD_FILE_CHUNK_BYTES,
  THREAD_FILE_MAX_BYTES,
  THREAD_FILE_MAX_FILES,
  type NamingFileReceiver,
  type ThreadFileCapacity,
  type ThreadFileCapacityError,
  type ThreadFileComposeDestination,
  type ThreadFileStatus,
  type ThreadFileThreadDestination,
  founderControl,
} from '@/lib/api/threadFiles';
import {
  getThreadMessageOperationStatus,
  type FileCommit,
} from '@/lib/api/threadMessageOperations';
import { Sha256 } from '@/lib/sha256';
import { draftSettlement } from './threadDraftSettlement';
import { custodyJournal, unresolvedCustody, type CustodyRecord } from './unresolvedUploadCustody';

export type UploadDestination = ThreadFileComposeDestination | ThreadFileThreadDestination;

/** Visible row state; the U-state it renders is noted per member. */
export type UploadRowState =
  | 'queued' // U02
  | 'uploading' // U03 (size known) / U04 (unmeasurable)
  | 'checking' // U05: end-check / finalize, indeterminate
  | 'ready' // U06
  | 'committed' // stored Status `bound`: already part of a sent message
  | 'failed' // U07 / U08 (server) / U10 / U11 / U12t / U12r — confirmed terminal
  | 'refused' // U08 local preflight (no operation exists)
  | 'cancelling' // U13
  | 'cancelled' // U14
  | 'cancelUnknown' // U15
  | 'unknown'; // U16

export type UploadFailureKind =
  | 'tooLarge' // U08
  | 'quota' // U10
  | 'disk' // U11
  | 'unavailable' // U12t
  | 'busy' // U12t: 429 upload_busy exhausted (actor live/scan slots full)
  | 'usageRefresh' // U12t: 503 usage_unavailable until the per-org usage refresh
  | 'secret' // U12r
  | 'expired'
  | 'disabled'
  | 'custodyRefused' // review F1: recovery details can't be saved in this tab; no operation was started
  | 'generic'; // U07

export interface UploadRow {
  readonly rowId: string;
  /** Released (null) once the row is detached to custody (R2-F4). */
  readonly file: File | null;
  readonly name: string;
  readonly sizeBytes: number | null;
  readonly destination: UploadDestination;
  readonly operationId: string | null;
  readonly naming?: NamingFileReceiver;
  readonly namingGeneration?: string;
  readonly state: UploadRowState;
  /** Pass label while uploading: 1 = check pass, 2 = store pass. */
  readonly pass: 1 | 2 | null;
  /** Server-confirmed bytes across both passes; denominator is 2 × size (U03). */
  readonly confirmedBytes: number;
  readonly attachmentId: string | null;
  readonly failure: UploadFailureKind | null;
  readonly capacityError: ThreadFileCapacityError | null;
  /** True while a Check status / settle / reconcile request is in flight. */
  readonly busy: boolean;
}

/**
 * `notStarted`: the original send ID read `not_started` (or its request was
 * never forwarded). Controls stay locked; the only way forward is resending
 * the complete frozen payload under that same ID (U19, review F7).
 */
export type SendState = 'idle' | 'sending' | 'failed' | 'unknown' | 'checking' | 'notStarted' | 'committed'
  /**
   * Restored after a reload (no frozen text kept) and read `not_started`: its
   * files were cancelled on their original IDs, so the original send ID can
   * no longer commit anything. Resolved; the user writes the message again.
   */
  | 'released';

export interface SendReceipt {
  readonly threadId: string;
  readonly messageSeq: number | null;
}

export interface SendSnapshot {
  readonly sendId: string;
  readonly operationIds: readonly string[];
  readonly rowIds: readonly string[];
  readonly destination: UploadDestination;
}

/** The complete frozen message payload (data only; kept in custody). */
export type FrozenPayload = (
  | { readonly kind: 'thread'; readonly slug: string; readonly threadId: string; readonly body_markdown: string; readonly draftRevision: string }
  | {
    readonly kind: 'compose'; readonly slug: string; readonly subject: string;
    readonly recipients: readonly string[]; readonly body_markdown: string;
    readonly dialogRevision?: symbol;
  }) & { readonly naming?: NamingFileReceiver };

/**
 * Sends the frozen payload with this file_commit, pinned to `pinnedTarget`
 * (a changed generation is Not sent, never forwarded; R2-F3).
 */
export type SendPerformer = (payload: FrozenPayload, fileCommit: FileCommit, pinnedTarget: string) => Promise<FileSendResult>;

/** A frozen submission. */
export interface SendRequest {
  readonly destination: UploadDestination;
  readonly payload: FrozenPayload;
  readonly sendId?: string;
  /** The live page's performer (its TanStack mutation). Released on detach. */
  readonly perform: SendPerformer;
  /**
   * Live-page continuation on commit (direct receipt AND recovered commit,
   * F1), e.g. close the dialog. Released on detach; draft clearing goes
   * through the settlement channel instead (R2-F2).
   */
  readonly onCommitted?: (receipt: SendReceipt) => void;
}

export type SendOutcome =
  | { outcome: 'committed'; receipt: SendReceipt }
  | { outcome: 'failed' | 'unknown' | 'notStarted'; error: unknown }
  | { outcome: 'blocked' };

interface FrozenSend extends SendSnapshot {
  readonly namingGeneration?: string;
  /** Null for an entry restored after a reload: only IDs were journaled. */
  readonly payload: FrozenPayload | null;
  /** Null once detached: custody then performs the payload directly. */
  readonly perform: SendPerformer | null;
  readonly onCommitted: ((receipt: SendReceipt) => void) | null;
}

/** Detached performer: the frozen payload straight to the thread API (R2-F4). */
const performDirect: SendPerformer = async (payload, fileCommit, pinnedTarget) => {
  const options = {
    pinnedTarget,
    namingGeneration: payload.naming?.generation,
    namingComparison: payload.naming?.comparison,
  };
  if (payload.kind === 'thread') {
    return sendThreadFollowUp(payload.slug, payload.threadId, {
      body_markdown: payload.body_markdown, file_commit: fileCommit,
    }, options);
  }
  return composeThread(payload.slug, {
    subject: payload.subject, recipients: [...payload.recipients], body_markdown: payload.body_markdown,
    file_commit: fileCommit,
  }, options);
};

export interface UploadControllerState {
  readonly rows: readonly UploadRow[];
  readonly send: SendState;
  readonly snapshot: SendSnapshot | null;
  readonly receipt: SendReceipt | null;
  /** Sixth file / over-five refs refusal for the last selection (U09). */
  readonly overLimit: boolean;
  /** A submission froze the draft (from its first async boundary, F4). */
  readonly submissionPending: boolean;
  /** Latest authoritative capacity from any stored Status (F8). */
  readonly capacity: ThreadFileCapacity | null;
}

const TERMINAL: ReadonlySet<ThreadFileStatus['state']> = new Set(['failed', 'cancelled', 'expired']);
const LIVE: ReadonlySet<ThreadFileStatus['state']> = new Set(['checking', 'storing', 'finalizing', 'held', 'cancelling']);
const PREPARING: ReadonlySet<UploadRowState> = new Set(['queued', 'uploading', 'checking', 'cancelling']);
const UNRESOLVED: ReadonlySet<UploadRowState> = new Set(['unknown', 'cancelUnknown']);
/** Rows that hold no live reservation and never block Send. */
const SETTLED: ReadonlySet<UploadRowState> = new Set(['ready', 'refused', 'cancelled', 'failed', 'committed']);
const SEND_UNRESOLVED: ReadonlySet<SendState> = new Set(['sending', 'unknown', 'checking', 'notStarted']);
/** Row states with a server operation that a reload must not forget. */
const JOURNALED: ReadonlySet<UploadRowState> = new Set(['uploading', 'checking', 'ready', 'cancelling', 'cancelUnknown', 'unknown']);

const sleep = (ms: number) => new Promise<void>((resolve) => setTimeout(resolve, ms));

/** Classify a protocol refusal body/code into the row failure kind. */
export function failureKindOf(error: unknown): UploadFailureKind {
  const code = error instanceof ApiError ? error.code : (error as { code?: string } | null)?.code ?? null;
  switch (code) {
    case 'attachment_too_large':
      return 'tooLarge';
    case 'attachment_quota_exceeded':
      return 'quota';
    case 'disk_full':
    case 'disk_capacity_unavailable':
      return 'disk';
    case 'store_unavailable':
    case 'operation_held':
      return 'unavailable';
    case 'upload_busy':
      return 'busy';
    case 'usage_unavailable':
      return 'usageRefresh';
    case 'org_secret_content_refused':
      return 'secret';
    case 'operation_expired':
      return 'expired';
    case 'large_uploads_disabled':
    case 'capacity_unconfigured':
      return 'disabled';
    default:
      return 'generic';
  }
}

/**
 * A response we can trust as a definite protocol refusal of THIS request.
 * Anything else — network loss, 5xx without a closed code, aborted fetch, a
 * native target switch (Not sent / result unknown) — is UNCERTAIN and must go
 * through Status on the original ID.
 */
function isDefiniteRefusal(error: unknown): error is ApiError {
  if (!(error instanceof ApiError)) return false;
  if (error instanceof NativeRecoveryError || error instanceof ResultUnknownError) return false;
  if (error.status === 408 || error.status === 499) return false;
  if (error.status >= 400 && error.status < 500) return true;
  return (error.status === 503 || error.status === 507) && failureKindOf(error) !== 'generic';
}

function capacityErrorOf(error: unknown): ThreadFileCapacityError | null {
  if (!(error instanceof ApiError) || error.code !== 'attachment_quota_exceeded') return null;
  const d = error.detail as Partial<ThreadFileCapacityError> | null;
  if (!d || typeof d !== 'object') return null;
  const nums = [d.used_bytes, d.reserved_bytes, d.requested_bytes, d.limit_bytes];
  if (!nums.every((n) => typeof n === 'number' && Number.isFinite(n))) return null;
  return d as ThreadFileCapacityError;
}

export interface UploadControllerOptions {
  slug: string;
  /** Unique per mounted composer instance (U20 matching). */
  instanceId: string;
  /** Native target generation captured when the composer was created (F6). */
  targetGeneration: string;
  /** Stable target identity captured with that generation (R2-F4). */
  targetIdentity: string;
  /** Custody scope: `thread:<thread_id>` or `new` (New thread drafts). */
  scope: string;
  uuid?: () => string;
}

export class ThreadUploadController {
  private state: UploadControllerState = {
    rows: [], send: 'idle', snapshot: null, receipt: null, overLimit: false,
    submissionPending: false, capacity: null,
  };
  private readonly listeners = new Set<() => void>();
  /** Composer gone: no new transfers; uncertain work lives in custody. */
  private detached = false;
  private pumping = false;
  private abort: AbortController | null = null;
  private readonly uuid: () => string;
  private rowSeq = 0;
  private frozen: FrozenSend | null = null;
  /** Draft identity bound into every Begin destination of this instance. */
  readonly draftId: string;

  constructor(private readonly opts: UploadControllerOptions) {
    this.uuid = opts.uuid ?? (() => crypto.randomUUID());
    this.draftId = this.uuid();
  }

  get instanceId(): string { return this.opts.instanceId; }
  get slug(): string { return this.opts.slug; }
  get scope(): string { return this.opts.scope; }
  get targetGeneration(): string { return this.opts.targetGeneration; }
  get targetIdentity(): string { return this.opts.targetIdentity; }
  get isDetached(): boolean { return this.detached; }

  // -- store plumbing (useSyncExternalStore) -------------------------------
  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };
  getSnapshot = (): UploadControllerState => this.state;

  private set(next: Partial<UploadControllerState>): void {
    this.state = { ...this.state, ...next };
    for (const l of this.listeners) l();
    if (this.detached) unresolvedCustody.changed();
    this.journal();
  }

  // -- reload journal (T17) --------------------------------------------------
  /**
   * The minimum to re-query status after a reload: original operation IDs
   * (with name/size/destination for display) and an unresolved send's ID. No
   * bytes, no message text. Null when nothing here is unresolved.
   */
  toCustodyRecord(): CustodyRecord | null {
    const frozen = this.sendUnresolved() ? this.frozen : null;
    const inSend = new Set(frozen?.rowIds ?? []);
    const rows = this.state.rows
      .filter((r) => r.operationId !== null && (inSend.has(r.rowId) || JOURNALED.has(r.state)))
      .map((r) => ({
        rowId: r.rowId, name: r.name, sizeBytes: r.sizeBytes, operationId: r.operationId as string,
        state: r.state, destination: r.destination, namingGeneration: r.namingGeneration,
      }));
    if (rows.length === 0 && !frozen) return null;
    return {
      v: 1, instanceId: this.opts.instanceId, slug: this.opts.slug, scope: this.opts.scope,
      identity: this.opts.targetIdentity, rows,
      send: frozen ? {
        sendId: frozen.sendId, operationIds: [...frozen.operationIds], rowIds: [...frozen.rowIds],
        destination: frozen.destination, namingGeneration: frozen.namingGeneration,
      } : null,
    };
  }

  private journal(): void {
    custodyJournal.record(this.opts.instanceId, this.toCustodyRecord());
  }

  /**
   * Rebuild a detached custody entry from a journal record after a reload.
   * Pinned to a generation that is never current, so every by-ID call goes
   * through `verifiedRepin` on the ORIGINAL target identity. Nothing runs on
   * its own: rows read as unresolved (Check status / Cancel upload) and a
   * send as unknown (Check message status) until the user checks them.
   */
  static restore(record: CustodyRecord): ThreadUploadController {
    const c = new ThreadUploadController({
      slug: record.slug, scope: record.scope, targetIdentity: record.identity, instanceId: record.instanceId,
      targetGeneration: `restored:${record.instanceId}`,
    });
    c.detached = true;
    const inSend = new Set(record.send?.rowIds ?? []);
    const rows: UploadRow[] = record.rows.map((r) => ({
      rowId: r.rowId, file: null, name: r.name, sizeBytes: r.sizeBytes, destination: r.destination,
      operationId: r.operationId, namingGeneration: r.namingGeneration,
      state: inSend.has(r.rowId) && r.state === 'ready' ? 'ready'
        : r.state === 'cancelling' || r.state === 'cancelUnknown' ? 'cancelUnknown' : 'unknown',
      pass: null, confirmedBytes: 0, attachmentId: null, failure: null, capacityError: null, busy: false,
    }));
    const send = record.send;
    if (send) {
      c.frozen = {
        sendId: send.sendId, operationIds: [...send.operationIds], rowIds: [...send.rowIds],
        destination: send.destination, namingGeneration: send.namingGeneration,
        payload: null, perform: null, onCommitted: null,
      };
    }
    c.state = {
      ...c.state, rows, send: send ? 'unknown' : 'idle', snapshot: c.frozen ? snapshotOf(c.frozen) : null,
    };
    return c;
  }

  private patchRow(rowId: string, operationId: string | null, patch: Partial<UploadRow>): boolean {
    const row = this.state.rows.find((r) => r.rowId === rowId);
    // Exact custody match: a stale callback for an older operation is dropped.
    if (!row || row.operationId !== operationId) return false;
    this.set({ rows: this.state.rows.map((r) => (r.rowId === rowId ? { ...r, ...patch } : r)) });
    return true;
  }

  private removeRow(rowId: string): void {
    this.set({ rows: this.state.rows.filter((r) => r.rowId !== rowId), overLimit: false });
  }

  private row(rowId: string): UploadRow | undefined {
    return this.state.rows.find((r) => r.rowId === rowId);
  }

  /** The original native target is no longer current (F6). */
  targetStale(): boolean { return isStaleTarget(this.opts.targetGeneration); }

  /**
   * Generation for an idempotent by-ID recovery call (status by original
   * upload/send ID, cancel by original upload ID): the original one, or —
   * when stale — the current one only after `verifiedRepin` confirms the
   * same target identity and a ready app state (R2-F4). Null: nothing may
   * be sent now. Never used for transfers (no chunk is re-uploaded).
   */
  recoveryGeneration(): string | null {
    if (!this.targetStale()) return this.opts.targetGeneration;
    return verifiedRepin(this.opts.targetIdentity);
  }

  /** Keep the latest authoritative capacity (F8). */
  private note<T extends ThreadFileStatus>(s: T): T {
    if (s.capacity) this.set({ capacity: s.capacity });
    return s;
  }

  // -- derived gates --------------------------------------------------------
  sendUnresolved(): boolean { return SEND_UNRESOLVED.has(this.state.send); }

  /** Recipient edits are locked while preparing, unresolved, submitting or sending. */
  recipientsLocked(): boolean {
    const { rows, submissionPending } = this.state;
    return submissionPending || this.sendUnresolved()
      || rows.some((r) => PREPARING.has(r.state) || UNRESOLVED.has(r.state) || r.busy);
  }

  /** Send AND Enter are blocked unless every live row is settled (U05/U17/U19). */
  canSend(): boolean {
    const { rows, submissionPending } = this.state;
    if (this.detached || submissionPending || this.sendUnresolved() || this.targetStale()) return false;
    // Review F1: a file send's ID must be journaled before it is issued.
    if (rows.some((r) => r.state === 'ready') && !custodyJournal.admits(this.opts.instanceId)) return false;
    return rows.every((r) => SETTLED.has(r.state) && !r.busy);
  }

  /** Draft fields and attachments are frozen while submitting or sending (F4). */
  mutationsLocked(): boolean {
    return this.state.submissionPending || this.sendUnresolved();
  }

  readyRows(): UploadRow[] {
    return this.state.rows.filter((r) => r.state === 'ready' && r.operationId);
  }

  /** Count of refs this composer will attach (U09: all refs together). */
  private liveRefCount(): number {
    return this.state.rows.filter((r) => r.state !== 'refused' && r.state !== 'cancelled' && r.state !== 'committed').length;
  }

  private inUnresolvedSend(rowId: string): boolean {
    return this.sendUnresolved() && Boolean(this.state.snapshot?.rowIds.includes(rowId));
  }

  /**
   * True when nothing here still needs the user's attention for custody:
   * no unresolved send, no live/unknown upload.
   */
  resolved(): boolean {
    return !this.sendUnresolved()
      && this.state.rows.every((r) => !PREPARING.has(r.state) && !UNRESOLVED.has(r.state) && !r.busy);
  }

  // -- selection ------------------------------------------------------------
  /**
   * Queue selected files for `destination`. Files over the exact maximum are
   * kept as `refused` rows (U08, no operation). If the selection would exceed
   * five total refs the whole new selection is refused and the existing rows
   * are preserved (U09).
   */
  addFiles(files: readonly File[], destination: UploadDestination, naming?: NamingFileReceiver): void {
    if (this.detached || this.mutationsLocked() || files.length === 0) return;
    if (this.liveRefCount() + files.length > THREAD_FILE_MAX_FILES) {
      this.set({ overLimit: true });
      return;
    }
    const added: UploadRow[] = files.map((file) => {
      const tooLarge = file.size > THREAD_FILE_MAX_BYTES;
      return {
        rowId: `up-${this.opts.instanceId}-${++this.rowSeq}`,
        file,
        name: file.name,
        sizeBytes: Number.isFinite(file.size) ? file.size : null,
        destination,
        operationId: null, naming, namingGeneration: naming?.generation,
        state: tooLarge ? 'refused' : 'queued',
        pass: null,
        confirmedBytes: 0,
        attachmentId: null,
        failure: tooLarge ? 'tooLarge' : null,
        capacityError: null,
        busy: false,
      };
    });
    this.set({
      rows: [...this.state.rows, ...added],
      overLimit: false,
      ...(this.state.send === 'committed' ? { send: 'idle' as const, snapshot: null, receipt: null } : {}),
    });
    void this.pump();
  }

  dismissOverLimit(): void { this.set({ overLimit: false }); }

  // -- transfer pump (one active transfer per composer) ----------------------
  private async pump(): Promise<void> {
    if (this.pumping) return;
    this.pumping = true;
    try {
      for (;;) {
        if (this.detached || this.targetStale()) return;
        const next = this.state.rows.find((r) => r.state === 'queued');
        if (!next) return;
        await this.transfer(next.rowId);
      }
    } finally {
      this.pumping = false;
    }
  }

  private async transfer(rowId: string): Promise<void> {
    const row = this.row(rowId);
    if (!row || row.state !== 'queued' || !row.file) return;
    // Review F1: never start an operation whose ID a reload could lose. Not
    // started, no server effect; Retry re-queues it once custody can be saved.
    if (!custodyJournal.admits(this.opts.instanceId)) {
      this.patchRow(rowId, null, { state: 'failed', failure: 'custodyRefused' });
      return;
    }
    const file = row.file;
    const operationId = this.uuid();
    const { slug, targetGeneration: gen } = this.opts;
    const size = row.sizeBytes;
    const naming = row.naming;
    // Bind the new operation ID to the row before any network effect.
    this.set({
      rows: this.state.rows.map((r) => (r.rowId === rowId
        ? { ...r, operationId, state: 'uploading', pass: 1, confirmedBytes: 0, failure: null, capacityError: null }
        : r)),
    });
    // Review F2: that bind was journaled synchronously. If the write failed,
    // nothing has been issued: unbind the ID and leave the row not started
    // (Retry), rather than Begin an operation a reload would lose.
    if (custodyJournal.status() === 'unsaved') {
      this.patchRow(rowId, operationId, {
        operationId: null, state: 'failed', pass: null, failure: 'custodyRefused',
      });
      return;
    }
    const abort = new AbortController();
    this.abort = abort;
    const alive = () => !abort.signal.aborted && !this.detached && !this.targetStale()
      && this.row(rowId)?.operationId === operationId && this.row(rowId)?.state === 'uploading';
    const progress = (s: ThreadFileStatus, pass: 1 | 2) => {
      this.note(s);
      if (alive()) this.patchRow(rowId, operationId, { pass, confirmedBytes: s.check_bytes + s.store_bytes });
    };

    // A fenced stop on a target switch leaves the original operation
    // unresolved (never silently "uploading" with no driver) (F6).
    const halt = () => {
      if (!abort.signal.aborted && !this.detached && this.targetStale()) {
        this.patchRow(rowId, operationId, { state: 'unknown', pass: null });
      }
    };
    let phase: 'begin' | 'transfer' = 'begin';
    try {
      this.note(await this.withBusyRetry(() => beginThreadFile(slug, operationId, {
        destination: row.destination,
        display_name: row.name,
        content_type: file.type || null,
        size_bytes: size,
      }, undefined, abort.signal, gen, naming)));
      phase = 'transfer';
      // Pass 1: check, hashing incrementally.
      const hasher = new Sha256();
      const total = file.size;
      let index = 0;
      for (let off = 0; off < total; off += THREAD_FILE_CHUNK_BYTES, index++) {
        if (!alive()) return halt();
        const chunk = file.slice(off, Math.min(off + THREAD_FILE_CHUNK_BYTES, total));
        hasher.update(new Uint8Array(await chunk.arrayBuffer()));
        const i = index;
        progress(await this.withBusyRetry(() => checkThreadFileChunk(slug, operationId, i, chunk, undefined, abort.signal, gen, naming)), 1);
      }
      if (!alive()) return halt();
      const sha256 = hasher.hex();
      progress(await this.withBusyRetry(() => checkedThreadFile(slug, operationId, { byte_count: total, sha256 }, undefined, abort.signal, gen, naming)), 2);
      // Pass 2: store.
      index = 0;
      for (let off = 0; off < total; off += THREAD_FILE_CHUNK_BYTES, index++) {
        if (!alive()) return halt();
        const chunk = file.slice(off, Math.min(off + THREAD_FILE_CHUNK_BYTES, total));
        const i = index;
        progress(await this.withBusyRetry(() => storeThreadFileChunk(slug, operationId, i, chunk, undefined, abort.signal, gen, naming)), 2);
      }
      if (!alive()) return halt();
      // U05: whole-file finalize — indeterminate Checking, never "ready" yet.
      this.patchRow(rowId, operationId, { state: 'checking', pass: null });
      const final = this.note(await this.withBusyRetry(() => finalizeThreadFile(slug, operationId, undefined, abort.signal, gen, naming)));
      if (this.targetStale()) return;
      this.applyStatus(rowId, operationId, final);
    } catch (error) {
      if (abort.signal.aborted) return; // Cancel/dispose owns the outcome.
      if (this.targetStale()) {
        // F6: never repinned; the original target keeps the operation.
        this.patchRow(rowId, operationId, { state: 'unknown', pass: null });
        return;
      }
      if (phase === 'begin' && isDefiniteRefusal(error)) {
        // Begin refused: no operation was admitted.
        this.patchRow(rowId, operationId, {
          state: 'failed', pass: null, failure: failureKindOf(error), capacityError: capacityErrorOf(error),
        });
        return;
      }
      if (isDefiniteRefusal(error)) {
        // F3: a refused chunk/finalize is NOT terminal for the operation.
        await this.reconcileRefused(rowId, operationId, error);
        return;
      }
      // Lost/ambiguous response: the effect is uncertain (U16).
      this.patchRow(rowId, operationId, { state: 'unknown', pass: null });
    } finally {
      if (this.abort === abort) this.abort = null;
    }
  }

  /**
   * `upload_busy` 429 is a positive non-admission (refused before the body was
   * read), so the identical request is safe to resend after 1 s. Exhaustion
   * is a definite refusal of that REQUEST only (see reconcileRefused).
   */
  private async withBusyRetry(call: () => Promise<ThreadFileStatus>): Promise<ThreadFileStatus> {
    for (let attempt = 0; ; attempt++) {
      try {
        return await call();
      } catch (error) {
        if (error instanceof ApiError && error.status === 429 && error.code === 'upload_busy' && attempt < 30
          && !this.detached && !this.targetStale()) {
          await sleep(1000);
          continue;
        }
        throw error;
      }
    }
  }

  /**
   * Cancel the ORIGINAL operation and wait (bounded) for a stored terminal
   * answer. Returns the authoritative Status, `notFound` (never admitted), or
   * null when it could not be confirmed (lost response, still cancelling,
   * target switched) — the caller keeps that row unresolved.
   */
  private async cancelAndConfirm(
    operationId: string, gen: string | null = this.opts.targetGeneration,
  ): Promise<ThreadFileStatus | 'notFound' | null> {
    const { slug } = this.opts;
    if (gen === null) return null;
    const namingGeneration = this.state.rows.find(r => r.operationId === operationId)?.namingGeneration;
    try {
      let s = this.note(await cancelThreadFile(slug, operationId, undefined, undefined, gen, namingGeneration));
      for (let i = 0; s.state === 'cancelling' && i < 60; i++) {
        await sleep(1000);
        s = this.note(await getThreadFileStatus(slug, operationId, undefined, undefined, gen, this.state.rows.find(r => r.operationId === operationId)?.namingGeneration));
      }
      return s.state === 'cancelling' ? null : s;
    } catch (error) {
      if (isDefiniteRefusal(error) && error.code === 'operation_not_found') return 'notFound';
      return null;
    }
  }

  /**
   * F3: a later chunk/finalize was refused (including exhausted 429
   * upload_busy and pre-work 503). Read the original operation; if it is
   * still live, cancel and confirm it. Only a confirmed terminal answer shows
   * the row as failed (keeping the refusal's kind); anything else stays
   * unresolved with its original ID.
   */
  private async reconcileRefused(rowId: string, operationId: string, refusal: ApiError): Promise<void> {
    const { slug, targetGeneration: gen } = this.opts;
    this.patchRow(rowId, operationId, { state: 'checking', pass: null, busy: true });
    const failed = {
      state: 'failed' as const, busy: false, failure: failureKindOf(refusal), capacityError: capacityErrorOf(refusal),
    };
    let s: ThreadFileStatus | 'notFound' | null;
    try {
      s = this.note(await getThreadFileStatus(slug, operationId, undefined, undefined, gen, this.state.rows.find(r => r.operationId === operationId)?.namingGeneration));
      if (LIVE.has(s.state)) s = await this.cancelAndConfirm(operationId);
    } catch (error) {
      s = isDefiniteRefusal(error) && error.code === 'operation_not_found' ? 'notFound' : null;
    }
    if (s === null) {
      this.patchRow(rowId, operationId, { state: 'cancelUnknown', busy: false });
      return;
    }
    if (s === 'notFound' || TERMINAL.has(s.state)) {
      this.patchRow(rowId, operationId, failed);
      return;
    }
    this.patchRow(rowId, operationId, { busy: false });
    this.applyStatus(rowId, operationId, s);
  }

  /** Apply an authoritative stored Status to the row with that operation. */
  private applyStatus(rowId: string, operationId: string, s: ThreadFileStatus): void {
    switch (s.state) {
      case 'ready':
        this.patchRow(rowId, operationId, {
          state: 'ready', pass: null, attachmentId: s.attachment_id, confirmedBytes: s.check_bytes + s.store_bytes,
        });
        return;
      case 'bound':
        // Already part of a sent message: committed, never relabelled Ready.
        this.patchRow(rowId, operationId, { state: 'committed', pass: null, attachmentId: s.attachment_id });
        return;
      case 'failed':
      case 'expired':
        this.patchRow(rowId, operationId, {
          state: 'failed', pass: null,
          failure: s.state === 'expired' ? 'expired' : failureKindOf(s.error),
        });
        return;
      case 'cancelled':
        this.patchRow(rowId, operationId, { state: 'cancelled', pass: null });
        return;
      case 'cancelling':
        this.patchRow(rowId, operationId, { state: 'cancelUnknown', pass: null });
        return;
      default:
        // held, or checking/storing/finalizing on a row nobody is driving.
        this.patchRow(rowId, operationId, { state: 'unknown', pass: null });
    }
  }

  // -- row actions -----------------------------------------------------------
  /**
   * Cancel/Remove (U02/U06/U13). Queued rows without an operation are just
   * removed. Otherwise POST cancel on the original ID and show Cancelling
   * until a terminal answer; an uncertain answer becomes U15. Also offered
   * for unknown rows held in custody (cancel is safe on the original ID).
   */
  async cancel(rowId: string): Promise<void> {
    const row = this.row(rowId);
    if (!row || row.state === 'cancelling' || row.busy || this.inUnresolvedSend(rowId)) return;
    if (!this.detached && this.mutationsLocked()) return;
    if (!row.operationId || row.state === 'refused') {
      this.removeRow(rowId);
      return;
    }
    if (row.state === 'cancelled' || row.state === 'failed' || row.state === 'committed') {
      // Already terminal: removal is local only.
      this.removeRow(rowId);
      return;
    }
    const operationId = row.operationId;
    const gen = this.recoveryGeneration();
    if (gen === null) return; // R2-F4: not the original target / not ready
    if (row.state === 'uploading' || row.state === 'checking') this.abort?.abort();
    this.patchRow(rowId, operationId, { state: 'cancelling', pass: null });
    const s = await this.cancelAndConfirm(operationId, gen);
    if (s === null) this.patchRow(rowId, operationId, { state: 'cancelUnknown' });
    else if (s === 'notFound' || s.state === 'cancelled' || s.state === 'expired') {
      // Kept visible as U14 so the user can Retry at byte zero or dismiss;
      // a detached custody row is simply resolved.
      if (this.detached) this.removeRow(rowId);
      else this.patchRow(rowId, operationId, { state: 'cancelled' });
    } else this.applyStatus(rowId, operationId, s);
    this.afterDetachedChange();
    void this.pump();
  }

  /** Drop a terminal row from the list (no network effect). */
  dismiss(rowId: string): void {
    const row = this.row(rowId);
    if (!row || (!this.detached && this.mutationsLocked()) || this.inUnresolvedSend(rowId)) return;
    if (row.state === 'cancelled' || row.state === 'refused' || row.state === 'failed' || row.state === 'committed') {
      this.removeRow(rowId);
      this.afterDetachedChange();
    }
  }

  /**
   * Check status on the ORIGINAL operation (U15/U16). Ready restores the row,
   * failed unlocks Retry, held/unknown/in-progress stays unresolved.
   */
  async checkStatus(rowId: string): Promise<void> {
    const row = this.row(rowId);
    if (!row?.operationId || row.busy) return;
    const gen = this.recoveryGeneration();
    if (gen === null) return; // R2-F4: not the original target / not ready
    const operationId = row.operationId;
    this.patchRow(rowId, operationId, { busy: true });
    try {
      const s = this.note(await getThreadFileStatus(this.opts.slug, operationId, undefined, undefined, gen, this.state.rows.find(r => r.operationId === operationId)?.namingGeneration));
      this.patchRow(rowId, operationId, { busy: false });
      if (LIVE.has(s.state)) {
        this.patchRow(rowId, operationId, { state: row.state === 'cancelUnknown' ? 'cancelUnknown' : 'unknown' });
        return;
      }
      if (this.detached && (s.state === 'cancelled' || s.state === 'expired')) {
        this.removeRow(rowId);
        return;
      }
      this.applyStatus(rowId, operationId, s);
      if (this.detached && s.state === 'ready') {
        // Nobody can send it from a closed composer: release it.
        await this.cancel(rowId);
      }
    } catch (error) {
      this.patchRow(rowId, operationId, { busy: false });
      if (isDefiniteRefusal(error) && error.code === 'operation_not_found') {
        // Never admitted: nothing is owned, Retry may start fresh.
        if (this.detached) this.removeRow(rowId);
        else this.patchRow(rowId, operationId, { state: 'failed', failure: 'generic' });
      }
      // Otherwise the row stays unresolved.
    } finally {
      this.afterDetachedChange();
    }
  }

  /**
   * Retry (U07/U11/U12t/U14): confirm the original is terminal (status, then
   * cancel if still live), then re-queue with a NEW operation UUID at byte 0.
   * Never offered for unresolved rows or for secret refusals (U12r: reselect).
   */
  async retry(rowId: string): Promise<void> {
    const row = this.row(rowId);
    if (!row || row.busy || this.detached || this.mutationsLocked()) return;
    if (row.state !== 'failed' && row.state !== 'cancelled') return;
    if (row.failure === 'secret' || row.failure === 'tooLarge') return;
    const original = row.operationId;
    if (original) {
      this.patchRow(rowId, original, { busy: true });
      let s: ThreadFileStatus | 'notFound' | null;
      try {
        s = this.note(await getThreadFileStatus(this.opts.slug, original, undefined, undefined, this.opts.targetGeneration, row.namingGeneration));
        if (LIVE.has(s.state)) s = await this.cancelAndConfirm(original);
      } catch (error) {
        s = isDefiniteRefusal(error) && (error.code === 'operation_not_found' || error.code === 'operation_expired')
          ? 'notFound' : null;
      }
      if (s === null) {
        this.patchRow(rowId, original, { busy: false, state: 'cancelUnknown' });
        return;
      }
      if (s !== 'notFound' && !TERMINAL.has(s.state)) {
        this.patchRow(rowId, original, { busy: false });
        this.applyStatus(rowId, original, s);
        return;
      }
    }
    // Original confirmed terminal: re-queue under a fresh operation.
    if (this.row(rowId)?.operationId !== original) return;
    this.set({
      rows: this.state.rows.map((r) => (r.rowId === rowId
        ? { ...r, operationId: null, state: 'queued', busy: false, failure: null, capacityError: null, confirmedBytes: 0, attachmentId: null }
        : r)),
    });
    void this.pump();
  }

  /**
   * Recipients changed while unlocked: rows for the old destination are
   * released and must be reselected under the new destination. A Ready row is
   * removed only after its cancel is confirmed terminal; a lost/failed cancel
   * keeps the row as cancelUnknown (unresolved, recipients locked), and a
   * bound answer is shown as committed (review F2).
   * Returns true when every stale row was released.
   */
  async releaseForDestination(next: UploadDestination): Promise<boolean> {
    if (this.recipientsLocked() || this.detached) return false;
    const stale = this.state.rows.filter((r) => r.state !== 'committed' && !sameDestination(r.destination, next));
    let all = true;
    for (const r of stale) {
      if (r.state !== 'ready' || !r.operationId) {
        this.removeRow(r.rowId);
        continue;
      }
      const operationId = r.operationId;
      this.patchRow(r.rowId, operationId, { state: 'cancelling' });
      const s = await this.cancelAndConfirm(operationId);
      if (s === 'notFound' || (s && TERMINAL.has(s.state))) {
        this.removeRow(r.rowId);
      } else {
        all = false;
        if (s === null) this.patchRow(r.rowId, operationId, { state: 'cancelUnknown' });
        else this.applyStatus(r.rowId, operationId, s);
      }
    }
    return all;
  }

  // -- send custody (U17–U20) -----------------------------------------------
  /** Freeze the draft from the first async boundary (preflight) (F4). */
  freeze(): boolean {
    if (this.detached || this.mutationsLocked()) return false;
    this.set({ submissionPending: true });
    return true;
  }

  /** Preflight refused before any send: unfreeze, nothing was sent. */
  unfreeze(): void {
    if (this.state.submissionPending && !this.sendUnresolved()) this.set({ submissionPending: false });
  }

  /**
   * Freeze the send snapshot (U17) and send it with a NEW send ID. Only for
   * messages with at least one Ready file: the wire request always carries
   * file_commit, so receipt recovery by send ID is meaningful (F7).
   */
  readyNamingAttempt(): { commit: FileCommit; sources: Record<string, string> } {
    const ready = this.readyRows();
    return {
      commit: { version: 1, send_id: this.uuid(), operation_ids: ready.map(row => row.operationId!) },
      sources: Object.fromEntries(ready.flatMap(row => row.naming && row.operationId
        ? [[row.operationId, row.naming.comparison]] : [])),
    };
  }

  async send(request: SendRequest): Promise<SendOutcome> {
    const pending = this.state.submissionPending;
    this.set({ submissionPending: false });
    const ready = this.readyRows();
    if (!pending && this.mutationsLocked()) return { outcome: 'blocked' };
    if (!this.canSend() || ready.length === 0
      || ready.some((r) => !sameDestination(r.destination, request.destination))) {
      return { outcome: 'blocked' };
    }
    const frozen: FrozenSend = {
      sendId: request.sendId ?? this.uuid(),
      namingGeneration: request.payload.naming?.generation,
      operationIds: ready.map((r) => r.operationId as string),
      rowIds: ready.map((r) => r.rowId),
      destination: request.destination,
      payload: request.payload,
      perform: request.perform,
      onCommitted: request.onCommitted ?? null,
    };
    this.frozen = frozen;
    this.set({ send: 'sending', snapshot: snapshotOf(frozen), receipt: null });
    // Review F1: the send ID was just journaled synchronously. If that write
    // failed, nothing has been issued yet: withdraw rather than send an ID a
    // reload would lose (the queue shows the unsaved-custody notice).
    if (custodyJournal.status() === 'unsaved') {
      this.frozen = null;
      this.set({ send: 'idle', snapshot: null });
      return { outcome: 'blocked' };
    }
    return this.issue(frozen, this.opts.targetGeneration);
  }

  /**
   * Resend after `not_started`: the SAME send ID with the COMPLETE frozen
   * payload, user-initiated only. Edited content is never sent under this ID
   * (F7). When the original generation is stale, the reissue first confirms
   * `not_started` by the original send ID under a verified repin and then
   * uses that same repin (R2-F4); anything else is applied as status.
   */
  async resendNotStarted(): Promise<SendOutcome> {
    const frozen = this.frozen;
    if (!frozen || frozen.namingGeneration || !frozen.payload || this.state.send !== 'notStarted') return { outcome: 'blocked' };
    if (!this.targetStale()) {
      this.set({ send: 'sending' });
      return this.issue(frozen, this.opts.targetGeneration);
    }
    const gen = this.recoveryGeneration();
    if (gen === null) return { outcome: 'blocked' };
    this.set({ send: 'checking' });
    let s: Awaited<ReturnType<typeof getThreadMessageOperationStatus>>;
    try {
      s = await getThreadMessageOperationStatus(this.opts.slug, frozen.sendId, founderControl(), undefined, gen);
    } catch (error) {
      // No new answer: still never forwarded under this ID as far as we know.
      if (this.frozen?.sendId === frozen.sendId) this.set({ send: 'notStarted' });
      this.afterDetachedChange();
      return { outcome: 'notStarted', error };
    }
    if (this.frozen?.sendId !== frozen.sendId) return { outcome: 'blocked' };
    if (s.state === 'not_started') {
      this.set({ send: 'sending' });
      return this.issue(frozen, gen);
    }
    const outcome = this.applySendStatus(frozen, s);
    this.afterDetachedChange();
    return outcome;
  }

  private async issue(frozen: FrozenSend, pinnedTarget: string): Promise<SendOutcome> {
    const fileCommit: FileCommit = { version: 1, send_id: frozen.sendId, operation_ids: [...frozen.operationIds] };
    const { payload } = frozen;
    if (!payload) return { outcome: 'blocked' }; // restored: nothing to reissue
    try {
      const perform = frozen.perform ?? performDirect;
      const result = await perform(payload, fileCommit, pinnedTarget);
      if (this.frozen?.sendId !== frozen.sendId) return { outcome: 'blocked' };
      if (frozen.namingGeneration && !matchesNamingReceipt(result, frozen.sendId,
        frozen.destination.kind === 'thread' ? frozen.destination.thread_id : undefined)) {
        throw new NamingDeliveryError('unknown');
      }
      const receipt = {
        threadId: result.thread_id,
        messageSeq: result.message_seq ?? (!frozen.namingGeneration && payload.kind === 'thread' ? result.seq : null) ?? null,
      };
      this.commit(frozen.sendId, receipt);
      return { outcome: 'committed', receipt };
    } catch (error) {
      if (this.frozen?.sendId !== frozen.sendId) return { outcome: 'unknown', error };
      let next: 'failed' | 'unknown' | 'notStarted';
      // Never forwarded, including a paused mutation that resumed under a
      // changed generation (R2-F3): not sent, the same ID stays in custody.
      if (error instanceof NotSentError) next = frozen.namingGeneration ? 'failed' : 'notStarted';
      else if (error instanceof NamingDeliveryError && error.outcome === 'notSent') next = 'failed';
      else if (isDefiniteRefusal(error) && error.code !== 'operation_conflict' && error.status < 500) next = 'failed';
      else next = 'unknown';
      if (next === 'failed') {
        // U18: confirmed precommit refusal is terminal for this ID; the draft
        // and Ready rows survive, and the next Send uses a NEW send ID.
        this.frozen = null;
        this.set({ send: 'failed', snapshot: null });
      } else {
        this.set({ send: next });
      }
      this.afterDetachedChange();
      return { outcome: next, error };
    }
  }

  /** Check status on the ORIGINAL send ID (U19), never an upload ID. */
  async checkSendStatus(): Promise<SendOutcome> {
    const frozen = this.frozen;
    if (!frozen || this.state.send !== 'unknown') return { outcome: 'blocked' };
    const gen = this.recoveryGeneration();
    if (gen === null) return { outcome: 'blocked' }; // R2-F4: not the original target / not ready
    this.set({ send: 'checking' });
    try {
      const s = await getThreadMessageOperationStatus(
        this.opts.slug, frozen.sendId, founderControl(), undefined, gen, frozen.namingGeneration,
      );
      if (this.frozen?.sendId !== frozen.sendId) return { outcome: 'blocked' };
      // Restored after a reload: the frozen text is gone, so `not_started`
      // cannot be reissued under this ID. Release its files instead.
      if (s.state === 'not_started' && !frozen.payload && !frozen.namingGeneration) return await this.releaseUnsendable(frozen);
      return this.applySendStatus(frozen, s);
    } catch (error) {
      if (this.frozen?.sendId === frozen.sendId) this.set({ send: 'unknown' });
      return { outcome: 'unknown', error };
    } finally {
      this.afterDetachedChange();
    }
  }

  private applySendStatus(
    frozen: FrozenSend, s: Awaited<ReturnType<typeof getThreadMessageOperationStatus>>,
  ): SendOutcome {
    if (frozen.namingGeneration && (s.send_id !== frozen.sendId
        || (s.state === 'committed' && !matchesNamingReceipt(s, frozen.sendId,
          frozen.destination.kind === 'thread' ? frozen.destination.thread_id : undefined))
        || (s.state === 'failed' && (s.thread_id !== null || s.message_seq !== null)))) {
      this.set({ send: 'unknown' });
      return { outcome: 'unknown', error: null };
    }
    if (s.state === 'committed' && s.thread_id) {
      const receipt = { threadId: s.thread_id, messageSeq: s.message_seq };
      this.commit(frozen.sendId, receipt);
      return { outcome: 'committed', receipt };
    }
    if (s.state === 'not_started' && !frozen.namingGeneration) {
      // Linearized not_started under the ID lock: only the same ID with the
      // same frozen payload may be issued (controls stay locked).
      this.set({ send: 'notStarted' });
      return { outcome: 'notStarted', error: null };
    }
    if (s.state === 'failed') {
      this.frozen = null;
      this.set({ send: 'failed', snapshot: null });
      return { outcome: 'failed', error: s.error };
    }
    this.set({ send: 'unknown' });
    return { outcome: 'unknown', error: null };
  }

  /**
   * A restored send read `not_started` and cannot be reissued (no frozen
   * text). Cancel each of its files on the ORIGINAL operation ID so that a
   * delayed original request can no longer commit. Only when every file is
   * confirmed terminal is the send `released` (resolved); a `bound` answer or
   * an unconfirmed cancel keeps the send unknown for another Check.
   */
  private async releaseUnsendable(frozen: FrozenSend): Promise<SendOutcome> {
    const gen = this.recoveryGeneration();
    let open = gen === null;
    for (const rowId of gen === null ? [] : frozen.rowIds) {
      const row = this.row(rowId);
      if (!row?.operationId) continue;
      const operationId = row.operationId;
      this.patchRow(rowId, operationId, { state: 'cancelling', pass: null, busy: false });
      const s = await this.cancelAndConfirm(operationId, gen);
      if (s === 'notFound' || (s && TERMINAL.has(s.state))) this.removeRow(rowId);
      else {
        open = true;
        if (s === null) this.patchRow(rowId, operationId, { state: 'cancelUnknown' });
        else this.applyStatus(rowId, operationId, s);
      }
    }
    if (this.frozen?.sendId !== frozen.sendId) return { outcome: 'blocked' };
    if (open) {
      this.set({ send: 'unknown' });
      return { outcome: 'unknown', error: null };
    }
    this.frozen = null;
    this.set({ send: 'released', snapshot: null });
    return { outcome: 'failed', error: null };
  }

  private commit(sendId: string, receipt: SendReceipt): void {
    const frozen = this.frozen;
    if (!frozen || frozen.sendId !== sendId) return;
    this.frozen = null;
    const sent = new Set(frozen.rowIds);
    // U20: clear only the submitted snapshot rows in THIS composer instance.
    this.set({
      send: 'committed',
      receipt,
      rows: this.state.rows.filter((r) => !sent.has(r.rowId)),
    });
    // F1 + R2-F2: one settlement for a direct receipt and a recovered commit,
    // delivered to whichever draft owner is mounted for this org + scope.
    // A send restored after a reload kept no text, so it has no draft to
    // match: nothing is cleared (a later edit is never erased).
    const { payload } = frozen;
    if (payload) {
      draftSettlement.publish(this.opts.slug, this.opts.scope, payload.body_markdown,
        payload.kind === 'compose' ? payload.subject : null, payload.kind === 'thread' ? payload.draftRevision : payload.dialogRevision);
    }
    if (frozen.onCommitted) {
      try { frozen.onCommitted(receipt); } catch { /* continuation owns its errors */ }
    }
    this.afterDetachedChange();
  }

  /** After the caller cleared the draft, return to idle for the next message. */
  resetAfterCommit(): void {
    if (this.state.send === 'committed') this.set({ send: 'idle', snapshot: null, receipt: null });
  }

  /** Dismiss a resolved custody entry (F2). */
  dismissCustody(): void {
    if (this.detached && this.resolved()) unresolvedCustody.remove(this);
  }

  private afterDetachedChange(): void {
    if (!this.detached) return;
    if (!this.sendUnresolved()) {
      // A closed composer can never send its Ready rows: release them.
      for (const r of this.state.rows) {
        if (r.state === 'ready' && !r.busy) void this.releaseDetached(r.rowId);
      }
    }
    // Quietly resolved (nothing left to show): drop the entry.
    if (this.resolved() && this.state.rows.length === 0 && this.state.send !== 'committed'
      && this.state.send !== 'released') {
      unresolvedCustody.remove(this);
    }
  }

  /**
   * Composer closed/unmounted, thread left or target switched. The in-flight
   * transfer is aborted. Nothing uncertain is dropped: unknown rows, an
   * unresolved send (with its snapshot rows) and any row whose release cannot
   * be confirmed are detached to `unresolvedCustody` with their ORIGINAL IDs
   * (review F2). Ready/preparing rows not in a send are cancelled and removed
   * only on a confirmed terminal answer. Resources are released (R2-F4): File
   * objects, the transfer's hashing state (aborted) and the page's performer
   * and continuation closures; only IDs, display metadata and the frozen send
   * payload remain.
   */
  dispose(): void {
    if (this.detached) return;
    this.detached = true;
    this.abort?.abort();
    this.abort = null;
    this.listeners.clear();
    const inSend = new Set(this.sendUnresolved() ? this.state.snapshot?.rowIds ?? [] : []);
    const keep = this.state.rows.filter((r) => inSend.has(r.rowId)
      || (r.operationId !== null && r.state !== 'failed' && r.state !== 'cancelled' && r.state !== 'refused'
        && r.state !== 'committed' && r.state !== 'queued'))
      .map((r) => ({ ...r, file: null }));
    if (this.frozen) this.frozen = { ...this.frozen, perform: null, onCommitted: null };
    this.state = { ...this.state, rows: keep, overLimit: false, submissionPending: false };
    this.journal();
    if (keep.length === 0 && !this.sendUnresolved()) return;
    unresolvedCustody.add(this);
    for (const r of keep) {
      if (inSend.has(r.rowId) || UNRESOLVED.has(r.state)) continue;
      // ready / uploading / checking / cancelling: release on the original ID.
      void this.releaseDetached(r.rowId);
    }
  }

  private async releaseDetached(rowId: string): Promise<void> {
    const row = this.row(rowId);
    if (!row?.operationId) return;
    const operationId = row.operationId;
    const gen = this.recoveryGeneration();
    if (gen === null) {
      // R2-F4: another target is current; keep it unresolved by original ID.
      this.patchRow(rowId, operationId, { state: 'cancelUnknown', pass: null, busy: false });
      return;
    }
    this.patchRow(rowId, operationId, { state: 'cancelling', pass: null, busy: false });
    const s = await this.cancelAndConfirm(operationId, gen);
    if (s === 'notFound' || (s && TERMINAL.has(s.state))) this.removeRow(rowId);
    else if (s === null) this.patchRow(rowId, operationId, { state: 'cancelUnknown' });
    else this.applyStatus(rowId, operationId, s);
    this.afterDetachedChange();
  }
}

function snapshotOf(frozen: FrozenSend): SendSnapshot {
  return { sendId: frozen.sendId, operationIds: frozen.operationIds, rowIds: frozen.rowIds, destination: frozen.destination };
}

export function sameDestination(a: UploadDestination, b: UploadDestination): boolean {
  if (a.kind !== b.kind || a.draft_id !== b.draft_id) return false;
  if (a.kind === 'thread' && b.kind === 'thread') return a.thread_id === b.thread_id;
  if (a.kind === 'compose' && b.kind === 'compose') {
    const x = [...a.recipients].sort();
    const y = [...b.recipients].sort();
    return x.length === y.length && x.every((v, i) => v === y[i]);
  }
  return false;
}

/** Progress for U03 (fraction of 2 × size) or null for U04 indeterminate. */
export function rowProgress(row: UploadRow): number | null {
  if (row.state !== 'uploading' || row.sizeBytes === null) return null;
  if (row.sizeBytes === 0) return 0;
  return Math.min(1, row.confirmedBytes / (2 * row.sizeBytes));
}
