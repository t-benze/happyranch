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
 */
import { ApiError } from '@/lib/api/client';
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

export type UploadDestination = ThreadFileComposeDestination | ThreadFileThreadDestination;

/** Visible row state; the U-state it renders is noted per member. */
export type UploadRowState =
  | 'queued' // U02
  | 'uploading' // U03 (size known) / U04 (unmeasurable)
  | 'checking' // U05: end-check / finalize, indeterminate
  | 'ready' // U06
  | 'failed' // U07 / U08 (server) / U10 / U11 / U12t / U12r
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
  | 'secret' // U12r
  | 'expired'
  | 'disabled'
  | 'generic'; // U07

export interface UploadRow {
  readonly rowId: string;
  readonly file: File;
  readonly name: string;
  readonly sizeBytes: number | null;
  readonly destination: UploadDestination;
  readonly operationId: string | null;
  readonly state: UploadRowState;
  /** Pass label while uploading: 1 = check pass, 2 = store pass. */
  readonly pass: 1 | 2 | null;
  /** Server-confirmed bytes across both passes; denominator is 2 × size (U03). */
  readonly confirmedBytes: number;
  readonly attachmentId: string | null;
  readonly failure: UploadFailureKind | null;
  readonly capacityError: ThreadFileCapacityError | null;
  /** True while a Check status / settle request is in flight. */
  readonly busy: boolean;
}

export type SendState = 'idle' | 'sending' | 'failed' | 'unknown' | 'checking' | 'committed';

export interface SendSnapshot {
  readonly sendId: string;
  readonly operationIds: readonly string[];
  readonly rowIds: readonly string[];
  readonly destination: UploadDestination;
}

export interface SendReceipt {
  readonly threadId: string;
  readonly messageSeq: number | null;
}

export interface UploadControllerState {
  readonly rows: readonly UploadRow[];
  readonly send: SendState;
  readonly snapshot: SendSnapshot | null;
  readonly receipt: SendReceipt | null;
  /** Sixth file / over-five refs refusal for the last selection (U09). */
  readonly overLimit: boolean;
}

const TERMINAL: ReadonlySet<ThreadFileStatus['state']> = new Set(['failed', 'cancelled', 'expired']);
const PREPARING: ReadonlySet<UploadRowState> = new Set(['queued', 'uploading', 'checking', 'cancelling']);
const UNRESOLVED: ReadonlySet<UploadRowState> = new Set(['unknown', 'cancelUnknown']);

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
    case 'usage_unavailable':
    case 'operation_held':
      return 'unavailable';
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
 * A response we can trust as a definite protocol refusal (no effect beyond
 * what the stored Status says). Anything else — network loss, 5xx without a
 * closed code, aborted fetch — is UNCERTAIN and must go through Status.
 */
function isDefiniteRefusal(error: unknown): error is ApiError {
  if (!(error instanceof ApiError)) return false;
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
  /** Refs already attached to this message by other means (U09 counting). */
  existingRefCount?: () => number;
  uuid?: () => string;
}

export class ThreadUploadController {
  private state: UploadControllerState = {
    rows: [], send: 'idle', snapshot: null, receipt: null, overLimit: false,
  };
  private readonly listeners = new Set<() => void>();
  private disposed = false;
  private pumping = false;
  private abort: AbortController | null = null;
  private readonly uuid: () => string;
  private rowSeq = 0;
  /**
   * Send ID whose status read `not_started` after an uncertain attempt. The
   * next Send reuses it: a delayed original and the new request then share
   * one ID, so the server's replay/409 rule allows at most one message.
   */
  private reuseSendId: string | null = null;
  /** Draft identity bound into every Begin destination of this instance. */
  readonly draftId: string;

  constructor(private readonly opts: UploadControllerOptions) {
    this.uuid = opts.uuid ?? (() => crypto.randomUUID());
    this.draftId = this.uuid();
  }

  get instanceId(): string { return this.opts.instanceId; }

  // -- store plumbing (useSyncExternalStore) -------------------------------
  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };
  getSnapshot = (): UploadControllerState => this.state;

  private set(next: Partial<UploadControllerState>): void {
    if (this.disposed) return;
    this.state = { ...this.state, ...next };
    for (const l of this.listeners) l();
  }

  private patchRow(rowId: string, operationId: string | null, patch: Partial<UploadRow>): boolean {
    if (this.disposed) return false;
    const row = this.state.rows.find((r) => r.rowId === rowId);
    // Exact custody match: a stale callback for an older operation is dropped.
    if (!row || row.operationId !== operationId) return false;
    this.set({ rows: this.state.rows.map((r) => (r.rowId === rowId ? { ...r, ...patch } : r)) });
    return true;
  }

  private row(rowId: string): UploadRow | undefined {
    return this.state.rows.find((r) => r.rowId === rowId);
  }

  // -- derived gates --------------------------------------------------------
  /** Recipient edits are locked while preparing, unresolved or sending. */
  recipientsLocked(): boolean {
    const { rows, send } = this.state;
    return send === 'sending' || send === 'unknown' || send === 'checking'
      || rows.some((r) => PREPARING.has(r.state) || UNRESOLVED.has(r.state));
  }

  /** Send AND Enter are blocked unless every live row is Ready (U05/U17/U19). */
  canSend(): boolean {
    const { rows, send } = this.state;
    if (send === 'sending' || send === 'unknown' || send === 'checking') return false;
    // Failed/cancelled/refused rows are simply not committed; preparing and
    // unresolved rows block (U05/U15/U16).
    return rows.every((r) => r.state === 'ready' || r.state === 'refused' || r.state === 'cancelled' || r.state === 'failed');
  }

  /** Attachment add/remove is frozen while a send is in flight or unresolved. */
  mutationsLocked(): boolean {
    const { send } = this.state;
    return send === 'sending' || send === 'unknown' || send === 'checking';
  }

  readyRows(): UploadRow[] {
    return this.state.rows.filter((r) => r.state === 'ready' && r.operationId);
  }

  /** Count of refs this composer will attach (U09: all refs together). */
  private liveRefCount(): number {
    return this.state.rows.filter((r) => r.state !== 'refused' && r.state !== 'cancelled').length
      + (this.opts.existingRefCount?.() ?? 0);
  }

  // -- selection ------------------------------------------------------------
  /**
   * Queue selected files for `destination`. Files over the exact maximum are
   * kept as `refused` rows (U08, no operation). If the selection would exceed
   * five total refs the whole new selection is refused and the existing rows
   * are preserved (U09).
   */
  addFiles(files: readonly File[], destination: UploadDestination): void {
    if (this.disposed || this.mutationsLocked() || files.length === 0) return;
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
        operationId: null,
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
        if (this.disposed) return;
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
    if (!row || row.state !== 'queued') return;
    const operationId = this.uuid();
    const abort = new AbortController();
    this.abort = abort;
    const { slug } = this.opts;
    const size = row.sizeBytes;
    // Bind the new operation ID to the row before any network effect.
    this.set({
      rows: this.state.rows.map((r) => (r.rowId === rowId
        ? { ...r, operationId, state: 'uploading', pass: 1, confirmedBytes: 0, failure: null, capacityError: null }
        : r)),
    });
    const alive = () => !abort.signal.aborted && this.row(rowId)?.operationId === operationId
      && this.row(rowId)?.state === 'uploading';
    const progress = (s: ThreadFileStatus, pass: 1 | 2) => {
      if (alive()) this.patchRow(rowId, operationId, { pass, confirmedBytes: s.check_bytes + s.store_bytes });
    };

    let phase: 'begin' | 'transfer' = 'begin';
    try {
      await this.withBusyRetry(() => beginThreadFile(slug, operationId, {
        destination: row.destination,
        display_name: row.name,
        content_type: row.file.type || null,
        size_bytes: size,
      }, undefined, abort.signal));
      phase = 'transfer';
      // Pass 1: check, hashing incrementally.
      const hasher = new Sha256();
      const total = row.file.size;
      let index = 0;
      for (let off = 0; off < total; off += THREAD_FILE_CHUNK_BYTES, index++) {
        if (!alive()) return;
        const chunk = row.file.slice(off, Math.min(off + THREAD_FILE_CHUNK_BYTES, total));
        hasher.update(new Uint8Array(await chunk.arrayBuffer()));
        progress(await this.withBusyRetry(() => checkThreadFileChunk(slug, operationId, index, chunk, undefined, abort.signal)), 1);
      }
      if (!alive()) return;
      const sha256 = hasher.hex();
      progress(await this.withBusyRetry(() => checkedThreadFile(slug, operationId, { byte_count: total, sha256 }, undefined, abort.signal)), 2);
      // Pass 2: store.
      index = 0;
      for (let off = 0; off < total; off += THREAD_FILE_CHUNK_BYTES, index++) {
        if (!alive()) return;
        const chunk = row.file.slice(off, Math.min(off + THREAD_FILE_CHUNK_BYTES, total));
        progress(await this.withBusyRetry(() => storeThreadFileChunk(slug, operationId, index, chunk, undefined, abort.signal)), 2);
      }
      if (!alive()) return;
      // U05: whole-file finalize — indeterminate Checking, never "ready" yet.
      this.patchRow(rowId, operationId, { state: 'checking', pass: null });
      const final = await this.withBusyRetry(() => finalizeThreadFile(slug, operationId, undefined, abort.signal));
      await this.applyStatus(rowId, operationId, final);
    } catch (error) {
      if (abort.signal.aborted) return; // Cancel/dispose owns the outcome.
      if (phase === 'begin' && isDefiniteRefusal(error)) {
        // Begin refused: no operation was admitted.
        this.patchRow(rowId, operationId, {
          state: 'failed', pass: null, failure: failureKindOf(error), capacityError: capacityErrorOf(error),
        });
        return;
      }
      if (isDefiniteRefusal(error)) {
        // Refused mid-transfer. The stored operation may still be live; Retry
        // reconciles it to terminal (status, then cancel) before a new UUID.
        this.patchRow(rowId, operationId, {
          state: 'failed', pass: null, failure: failureKindOf(error), capacityError: capacityErrorOf(error),
        });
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
   * read), so the identical request is safe to resend after 1 s.
   */
  private async withBusyRetry(call: () => Promise<ThreadFileStatus>): Promise<ThreadFileStatus> {
    for (let attempt = 0; ; attempt++) {
      try {
        return await call();
      } catch (error) {
        if (error instanceof ApiError && error.status === 429 && error.code === 'upload_busy' && attempt < 30) {
          await sleep(1000);
          continue;
        }
        throw error;
      }
    }
  }

  /** Apply an authoritative stored Status to the row with that operation. */
  private async applyStatus(rowId: string, operationId: string, s: ThreadFileStatus): Promise<void> {
    switch (s.state) {
      case 'ready':
      case 'bound':
        this.patchRow(rowId, operationId, {
          state: 'ready', pass: null, attachmentId: s.attachment_id, confirmedBytes: s.check_bytes + s.store_bytes,
        });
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
        this.patchRow(rowId, operationId, { state: 'cancelling', pass: null });
        return;
      case 'held':
        this.patchRow(rowId, operationId, { state: 'unknown', pass: null });
        return;
      default:
        // checking/storing/finalizing on a row we are no longer driving.
        this.patchRow(rowId, operationId, { state: 'unknown', pass: null });
    }
  }

  // -- row actions -----------------------------------------------------------
  /**
   * Cancel/Remove (U02/U06/U13). Queued rows without an operation are just
   * removed. Otherwise POST cancel on the original ID and show Cancelling
   * until a terminal answer; an uncertain answer becomes U15.
   */
  async cancel(rowId: string): Promise<void> {
    const row = this.row(rowId);
    if (!row || this.mutationsLocked() || row.state === 'cancelling' || row.busy) return;
    if (!row.operationId || row.state === 'refused') {
      this.set({ rows: this.state.rows.filter((r) => r.rowId !== rowId), overLimit: false });
      return;
    }
    if (row.state === 'cancelled' || row.state === 'failed') {
      // Already terminal: removal is local only.
      this.set({ rows: this.state.rows.filter((r) => r.rowId !== rowId), overLimit: false });
      return;
    }
    const operationId = row.operationId;
    if (row.state === 'uploading' || row.state === 'checking') this.abort?.abort();
    this.patchRow(rowId, operationId, { state: 'cancelling', pass: null });
    try {
      let s = await cancelThreadFile(this.opts.slug, operationId);
      for (let i = 0; s.state === 'cancelling' && i < 60; i++) {
        await sleep(1000);
        s = await getThreadFileStatus(this.opts.slug, operationId);
      }
      if (s.state === 'bound') {
        // A bound result is the acknowledged original send, never "cancelled".
        this.patchRow(rowId, operationId, { state: 'ready', attachmentId: s.attachment_id });
        return;
      }
      if (s.state === 'cancelled' || s.state === 'expired') {
        // Kept visible as U14 so the user can Retry at byte zero or dismiss.
        this.patchRow(rowId, operationId, { state: 'cancelled' });
        return;
      }
      if (s.state === 'cancelling') {
        this.patchRow(rowId, operationId, { state: 'cancelUnknown' });
        return;
      }
      await this.applyStatus(rowId, operationId, s);
    } catch (error) {
      if (isDefiniteRefusal(error) && error.code === 'operation_not_found') {
        this.patchRow(rowId, operationId, { state: 'cancelled' });
        return;
      }
      this.patchRow(rowId, operationId, { state: 'cancelUnknown' });
    } finally {
      void this.pump();
    }
  }

  /** Drop a terminal row from the list (no network effect). */
  dismiss(rowId: string): void {
    const row = this.row(rowId);
    if (!row || this.mutationsLocked()) return;
    if (row.state === 'cancelled' || row.state === 'refused' || row.state === 'failed') {
      this.set({ rows: this.state.rows.filter((r) => r.rowId !== rowId), overLimit: false });
    }
  }

  /**
   * Check status on the ORIGINAL operation (U15/U16). Ready restores the row,
   * failed unlocks Retry, held/unknown/in-progress stays unresolved.
   */
  async checkStatus(rowId: string): Promise<void> {
    const row = this.row(rowId);
    if (!row?.operationId || row.busy) return;
    const operationId = row.operationId;
    this.patchRow(rowId, operationId, { busy: true });
    try {
      const s = await getThreadFileStatus(this.opts.slug, operationId);
      this.patchRow(rowId, operationId, { busy: false });
      if (s.state === 'checking' || s.state === 'storing' || s.state === 'finalizing' || s.state === 'cancelling') {
        this.patchRow(rowId, operationId, { state: row.state === 'cancelUnknown' ? 'cancelUnknown' : 'unknown' });
        return;
      }
      await this.applyStatus(rowId, operationId, s);
    } catch (error) {
      this.patchRow(rowId, operationId, { busy: false });
      if (isDefiniteRefusal(error) && error.code === 'operation_not_found') {
        // Never admitted: nothing is owned, Retry may start fresh.
        this.patchRow(rowId, operationId, { state: 'failed', failure: 'generic' });
      }
      // Otherwise the row stays unresolved.
    }
  }

  /**
   * Retry (U07/U11/U12t/U14): confirm the original is terminal (status, then
   * cancel if still live), then re-queue with a NEW operation UUID at byte 0.
   * Never offered for unresolved rows or for secret refusals (U12r: reselect).
   */
  async retry(rowId: string): Promise<void> {
    const row = this.row(rowId);
    if (!row || row.busy || this.mutationsLocked()) return;
    if (row.state !== 'failed' && row.state !== 'cancelled') return;
    if (row.failure === 'secret' || row.failure === 'tooLarge') return;
    const original = row.operationId;
    if (original) {
      this.patchRow(rowId, original, { busy: true });
      try {
        let s = await getThreadFileStatus(this.opts.slug, original);
        if (!TERMINAL.has(s.state)) {
          if (s.state === 'ready' || s.state === 'bound') {
            this.patchRow(rowId, original, { busy: false });
            await this.applyStatus(rowId, original, s);
            return;
          }
          s = await cancelThreadFile(this.opts.slug, original);
          if (!TERMINAL.has(s.state)) {
            this.patchRow(rowId, original, { busy: false, state: 'cancelUnknown' });
            return;
          }
        }
      } catch (error) {
        if (!(isDefiniteRefusal(error) && (error.code === 'operation_not_found' || error.code === 'operation_expired'))) {
          this.patchRow(rowId, original, { busy: false, state: 'unknown' });
          return;
        }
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
   * Recipients changed while unlocked: Ready rows for the old destination are
   * released (cancelled) and must be reselected under the new destination.
   * Uncertain rows are never transplanted (the lock prevents reaching here).
   */
  async releaseForDestination(next: UploadDestination): Promise<number> {
    if (this.recipientsLocked()) return 0;
    const stale = this.state.rows.filter((r) => !sameDestination(r.destination, next));
    for (const r of stale) {
      if (r.state === 'ready' && r.operationId) {
        try { await cancelThreadFile(this.opts.slug, r.operationId); } catch { /* staging expires on its own */ }
      }
    }
    const staleIds = new Set(stale.map((r) => r.rowId));
    this.set({ rows: this.state.rows.filter((r) => !staleIds.has(r.rowId)) });
    return stale.length;
  }

  // -- send custody (U17–U20) -----------------------------------------------
  /**
   * Freeze the send snapshot (U17). Reuses the original send ID while a
   * previous attempt is unresolved-but-not-started; a confirmed failed
   * attempt gets a NEW send ID with the same Ready operations (U18).
   */
  beginSend(destination: UploadDestination): { snapshot: SendSnapshot; fileCommit: FileCommit | null } | null {
    if (!this.canSend()) return null;
    const ready = this.readyRows().filter((r) => sameDestination(r.destination, destination));
    if (ready.length !== this.readyRows().length) return null;
    const sendId = this.reuseSendId ?? this.uuid();
    this.reuseSendId = null;
    const snapshot: SendSnapshot = {
      sendId,
      operationIds: ready.map((r) => r.operationId as string),
      rowIds: ready.map((r) => r.rowId),
      destination,
    };
    this.set({ send: 'sending', snapshot, receipt: null });
    return {
      snapshot,
      fileCommit: snapshot.operationIds.length
        ? { version: 1, send_id: snapshot.sendId, operation_ids: [...snapshot.operationIds] }
        : null,
    };
  }

  /** The send call answered. Returns true when the caller may clear the draft. */
  sendSettled(sendId: string, outcome: { receipt: SendReceipt } | { error: unknown }): boolean {
    if (this.disposed || this.state.snapshot?.sendId !== sendId) return false;
    if ('receipt' in outcome) {
      this.commit(outcome.receipt);
      return true;
    }
    const error = outcome.error;
    // Definite precommit refusal (U18): draft + Ready rows survive.
    if (error instanceof ApiError && error.status >= 400 && error.status < 500 && error.status !== 408) {
      this.set({ send: 'failed' });
      return false;
    }
    this.set({ send: 'unknown' }); // U19
    return false;
  }

  /** Check status on the ORIGINAL send ID (U19), never an upload ID. */
  async checkSendStatus(): Promise<boolean> {
    const snapshot = this.state.snapshot;
    if (!snapshot || (this.state.send !== 'unknown')) return false;
    const sendId = snapshot.sendId;
    this.set({ send: 'checking' });
    try {
      const s = await getThreadMessageOperationStatus(this.opts.slug, sendId, founderControl());
      if (this.disposed || this.state.snapshot?.sendId !== sendId) return false;
      if (s.state === 'committed' && s.thread_id) {
        this.commit({ threadId: s.thread_id, messageSeq: s.message_seq });
        return true;
      }
      if (s.state === 'not_started') {
        // Never admitted (so far). Allow Send again, but only under the SAME
        // send ID so a late original cannot produce a second message.
        this.reuseSendId = sendId;
        this.set({ send: 'failed' });
        return false;
      }
      // Confirmed failed → a new send ID next time (U18); otherwise unresolved.
      this.set({ send: s.state === 'failed' ? 'failed' : 'unknown' });
    } catch {
      if (this.state.snapshot?.sendId === sendId) this.set({ send: 'unknown' });
    }
    return false;
  }

  private commit(receipt: SendReceipt): void {
    const snapshot = this.state.snapshot;
    const sent = new Set(snapshot?.rowIds ?? []);
    // U20: clear only the submitted snapshot rows in THIS composer instance.
    this.set({
      send: 'committed',
      receipt,
      rows: this.state.rows.filter((r) => !sent.has(r.rowId)),
    });
  }

  /** After the caller cleared the draft, return to idle for the next message. */
  resetAfterCommit(): void {
    if (this.state.send === 'committed') this.set({ send: 'idle', snapshot: null });
  }

  /** Discard every row (draft discarded). Live staging is cancelled best-effort. */
  async discardAll(): Promise<void> {
    if (this.mutationsLocked()) return;
    for (const r of [...this.state.rows]) await this.cancel(r.rowId);
  }

  /**
   * Composer closed/unmounted. In-flight transfer is aborted; its operation is
   * cancelled best-effort. Results arriving afterwards are ignored, so they can
   * never clear a reopened/new draft.
   */
  dispose(): void {
    if (this.disposed) return;
    const live = this.state.rows.filter((r) => r.operationId && (PREPARING.has(r.state) || r.state === 'ready'));
    this.abort?.abort();
    this.disposed = true;
    this.listeners.clear();
    if (this.state.send === 'idle' || this.state.send === 'failed') {
      for (const r of live) {
        void cancelThreadFile(this.opts.slug, r.operationId as string).catch(() => undefined);
      }
    }
  }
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
