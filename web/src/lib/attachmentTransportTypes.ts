/** Types shared by the attachment transports. Import them from `attachmentTransport.ts`. */

/** The one file a registration is bound to; it cannot be retargeted later. */
export type AttachmentSource =
  | { kind: 'thread'; org: string; threadId: string; attachmentId: string }
  /** `generation` pins one exact shared file version; null reads the current one, bound by ETag. */
  | { kind: 'shared'; org: string; name: string; generation: number | null };

/** What the daemon said the bytes are. Every later read must match `etag` and `size`. */
export interface AttachmentIdentity {
  size: number;
  /** Strong validator, `"sha256-<hex>"`, quotes included. */
  etag: string;
  contentType: string;
}

export type AttachmentTransportErrorCode =
  // No transport in this page. Other actions and drafts are unaffected.
  | 'insecure_origin' | 'worker_unsupported' | 'worker_failed' | 'worker_not_controlling'
  | 'worker_updating' | 'worker_version' | 'native_adapter_missing'
  // The daemon (or connector) refused or could not answer.
  | 'unauthorized' | 'access_denied' | 'not_found' | 'source_changed' | 'server_error'
  /** 429 `attachment_stream_busy` after the bounded retries. */
  | 'busy'
  /** Connector only: 503 `attachment_reads_busy`, 502 `attachment_response_too_large`. */
  | 'attachment_reads_busy' | 'attachment_response_too_large'
  // The answer was not the exact requested bytes; none of that slice was passed on.
  | 'range_ignored' | 'bad_range' | 'bad_length' | 'closed_early'
  | 'network' | 'timeout'
  // Local custody.
  | 'expired' | 'not_intercepted' | 'not_registered' | 'invalid_registration'
  | 'retired' | 'owner_unresponsive' | 'browser_cancelled' | 'worker_stopped' | 'worker_unreachable'
  /** Native only: the user closed the Save dialog, or the destination failed. */
  | 'save_dismissed' | 'destination_failed';

export class AttachmentTransportError extends Error {
  public override readonly name = 'AttachmentTransportError';

  constructor(
    public readonly code: AttachmentTransportErrorCode,
    /** Daemon HTTP status when there was one. */
    public readonly status: number | null = null,
  ) {
    super(`attachment transport: ${code}`);
  }
}

export type TransportAvailability =
  | { available: true }
  | { available: false; reason: AttachmentTransportErrorCode };

/**
 * - `preparing`: checking access and identity; nothing is handed over yet.
 * - `started`: the browser (or native destination) accepted the first checked
 *   bytes. Only now may the UI say "Download started".
 * - `delivered`: every byte was checked and taken by the browser. The page
 *   cannot see the browser write its file, so this is never "Saved".
 * - `saved`: completion was observed (native adapters only).
 * - `failed`: ended before anything was handed over.
 * - `interrupted`: ended after the start. Chrome shows a failed download, but
 *   when the browser kills the worker Firefox can list the cut file as
 *   completed under its final name, so the UI must say the file is incomplete
 *   and should be deleted.
 * - `cancelled`: {@link AttachmentDownload.cancel} stopped it.
 * - `unknown`: contact was lost and the outcome cannot be established.
 */
export type DownloadState =
  | 'preparing' | 'started' | 'delivered' | 'saved' | 'failed' | 'interrupted' | 'cancelled' | 'unknown';

export interface DownloadSnapshot {
  readonly state: DownloadState;
  /** Bytes taken by the browser so far. */
  readonly bytes: number;
  /** Null until the identity is known. */
  readonly size: number | null;
  /** Set for `failed`, `interrupted` and `unknown`. */
  readonly error: AttachmentTransportErrorCode | null;
}

/** `snapshot`/`subscribe` fit `useSyncExternalStore`; snapshots are stable between changes. */
export interface AttachmentDownload {
  snapshot(): DownloadSnapshot;
  subscribe(listener: () => void): () => void;
  /** Resolves (never rejects) with the final snapshot. */
  readonly done: Promise<DownloadSnapshot>;
  /** Stop it. No effect once it has ended. */
  cancel(): Promise<DownloadSnapshot>;
}

export interface MediaSnapshot {
  /** `error`: the last read failed with `error`; a later successful read returns to `ready`. */
  readonly state: 'ready' | 'error' | 'retired';
  readonly error: AttachmentTransportErrorCode | null;
}

/** One live media address. The owner must retire it when the player goes away. */
export interface AttachmentMedia {
  /** Same-origin address for `<audio>`/`<video>` in THIS page only. Set `preload="metadata"`. */
  readonly url: string;
  readonly identity: AttachmentIdentity;
  snapshot(): MediaSnapshot;
  subscribe(listener: () => void): () => void;
  /** Aborts reads in flight; the address stops answering. Idempotent. */
  retire(): void;
}

export interface DownloadOptions {
  /** Name offered to the user; any Unicode. */
  filename: string;
  /** From {@link AttachmentTransport.identify}; read again when omitted. */
  identity?: AttachmentIdentity;
}

export interface AttachmentTransport {
  /** Prepares the worker when needed. Never throws. */
  availability(): Promise<TransportAvailability>;
  /**
   * One authenticated one-byte read. The first read of a large file can take
   * seconds while the daemon hashes it. Rejects with AttachmentTransportError,
   * or with an AbortError after `signal`.
   */
  identify(source: AttachmentSource, signal?: AbortSignal): Promise<AttachmentIdentity>;
  /** Rejects with AttachmentTransportError. */
  registerMedia(source: AttachmentSource, identity: AttachmentIdentity): Promise<AttachmentMedia>;
  /**
   * Call from the user's click. Returns at once; failures are states. The
   * transfer belongs to the page, not to the component: closing the viewer
   * keeps it, leaving the page stops it.
   */
  startDownload(source: AttachmentSource, options: DownloadOptions): AttachmentDownload;
  /** Stop every Download and media address of this page (target or org left). */
  retireAll(): void;
}
