/**
 * Attachment transport (THR-413 P7): how the web app hands one large thread
 * attachment to a media element or to a Download without holding the file in
 * memory. Contract: `docs/agent-guides/browser-attachment-delivery.md`.
 *
 * Two implementations sit behind this one interface:
 * - browser on the loopback origin: `attachmentTransportBrowser.ts` plus the
 *   first-party worker `public/attachment-stream-worker.js`;
 * - desktop shells: the adapter their bridge installs with
 *   {@link installNativeAttachmentTransport}. The worker is never registered
 *   there; without an adapter the transport is honestly unavailable.
 *
 * Nothing here renders, plays or chooses copy. Callers map the states and
 * {@link AttachmentTransportErrorCode} to catalog messages.
 */
import { browserAttachmentTransport } from './attachmentTransportBrowser';
import type { AttachmentTransport } from './attachmentTransportTypes';

export * from './attachmentTransportTypes';

/**
 * The seam for P2 (GTK) and P3 (macOS). The adapter implements the same
 * interface over its bridge: it owns the native registration and target
 * generation, streams Download to the user's chosen file outside the webview
 * (reporting `saved` when it observed completion), returns a media `url` its
 * own scheme answers, and maps the connector's 502/503 to
 * `attachment_response_too_large` / `attachment_reads_busy`.
 */
export type NativeAttachmentTransport = AttachmentTransport;

let native: NativeAttachmentTransport | null = null;

/** Called once by the desktop bridge setup. Returns an uninstall function. */
export function installNativeAttachmentTransport(adapter: NativeAttachmentTransport): () => void {
  native = adapter;
  return () => {
    if (native === adapter) native = null;
  };
}

/** The transport for this page. */
export function attachmentTransport(): AttachmentTransport {
  return native ?? browserAttachmentTransport;
}
