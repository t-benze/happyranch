/**
 * Thread attachment viewer (THR-413 Phase 1). Opening an attachment chip or a
 * rail Attachments entry shows this in-page preview instead of downloading;
 * Download is an explicit action inside it.
 *
 * Design: attachments v1.2 `spec.html` (D2–D4, D7, D8; states V01–V25).
 *   - Radix Dialog: role=dialog, aria-modal, focus trap, inert background.
 *     Initial focus on the title; Esc/Close return focus to the opener (the
 *     thread scroll position and reply draft are never touched). Backdrop
 *     clicks do nothing.
 *   - Bytes come from the SAME authenticated fetch Download uses
 *     (`artifacts.fetchThreadAttachmentBlob` / `fetchArtifactBlob`): bearer
 *     token, 401 re-send, pinned-target fencing, parseArtifactError. No new
 *     route, no public URL. Every object URL is revoked on change/close.
 *   - A source-access failure (sign-in, denied, missing, expired, deleted)
 *     takes precedence over any renderer fallback, so even unsupported or
 *     over-budget files are probed before their fallback is shown.
 *   - Access generations: every deliberate access attempt (open, Retry) starts
 *     a new generation. A refusal returned by any request (preview or
 *     Download) ends the generation: in-flight preview reads are aborted and
 *     every older preview/renderer completion is dropped, so a late 200 body
 *     can never restore the filename, content or Download. Download stays
 *     disabled while access is still being checked (V01).
 *   - Work budgets run before rendering/decoding: Markdown code-point/line and
 *     node caps, the highlighting line guard, image header dimensions/frames
 *     and a bounded static-SVG inspection.
 *   - Large files (THR-413 P9, above `STREAM_THRESHOLD_BYTES`, 10 MiB) use the
 *     attachment transport (`@/lib/attachmentTransport`) instead of a Blob:
 *     media plays from a registered address with bounded Range reads, and
 *     Download streams through the browser. The Download handle lives in a
 *     page-level store outside this component, so closing the viewer keeps
 *     it; leaving the page, the target or the org retires it. Contract:
 *     `docs/agent-guides/browser-attachment-delivery.md`.
 *   - Shared Artifacts (THR-417): a shared attachment (`artifact_name`, no
 *     `thread_attachment_id`) shows its retention notice under the header
 *     (`SharedArtifactLifecycle`): expiry, the 7-day recovery window and an
 *     explicit Renew/Restore. Opening, previewing and Download never renew.
 */
import { lazy, Suspense, useCallback, useEffect, useId, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react';
import {
  Ban,
  ChevronDown,
  CircleAlert,
  Maximize,
  Minimize,
  Download,
  FileQuestion,
  FileX,
  Info,
  KeyRound,
  LoaderCircle,
  LogIn,
  RotateCcw,
  Scan,
  ShieldAlert,
  TriangleAlert,
  X,
  ZoomIn,
  ZoomOut,
  type LucideIcon,
} from 'lucide-react';
import {
  Dialog,
  DialogClose,
  DialogDescription,
  DialogOverlay,
  DialogPortal,
  DialogSurface,
  DialogTitle,
} from '@/design-system/primitives/Dialog';
import { Button } from '@/design-system/primitives/Button';
import { Markdown } from '@/design-system/patterns/Markdown';
import { artifacts as artifactsApi } from '@/lib/api';
import type { ThreadAttachment } from '@/lib/api/types';
import {
  accessFailureOf,
  admitImage,
  boundText,
  countLines,
  decodeText,
  inspectSvg,
  readImageHeader,
  fetchBudget,
  PREVIEW_BUDGETS,
  previewFamily,
  renderMimeType,
  streamReasonOf,
  streamReasonRetryable,
  usesStreamTransport,
  type AccessFailure,
  type PartialLimit,
  type PreviewFamily,
  type StreamReason,
} from '@/lib/attachmentPreview';
import {
  attachmentTransport,
  AttachmentTransportError,
  type AttachmentDownload,
  type AttachmentIdentity,
  type AttachmentMedia,
  type AttachmentSource,
  type DownloadSnapshot,
} from '@/lib/attachmentTransport';
import { formatAttachmentSizeFor, formatCountFor, type MessageKey } from '@/lib/i18n';
import { useTranslation } from '@/hooks/i18n';
import type { AttachmentPdfLabels, PdfFailure } from './AttachmentPdfView';
import { SharedArtifactLifecycle } from './SharedArtifactLifecycle';
import { MiddleTruncatedName } from '@/design-system/patterns/MiddleTruncatedName';
import { attachmentTypeLabel } from './attachmentLabels';
import { AttachmentHtmlView, type HtmlAttempt } from './AttachmentHtmlView';
import { clearViewerRange, useViewerFullscreen } from './useViewerFullscreen';
import './attachmentViewer.css';

const AttachmentPdfView = lazy(() => import('./AttachmentPdfView'));

type Notice = 'unsupported' | 'tooLarge' | 'tooComplex' | 'animated' | 'unsafeSvg' | 'codec' | 'decode' | 'notText' | 'passwordPdf';

type ViewState =
  | { kind: 'loading' }
  | { kind: 'access'; reason: AccessFailure; restored?: boolean }
  | { kind: 'failed' }
  | { kind: 'html'; attempt: HtmlAttempt; visible: boolean }
  | { kind: 'htmlUnavailable'; isolated: boolean; reason?: HtmlAttempt['reason']; bytes?: number }
  | { kind: 'notice'; notice: Notice }
  | { kind: 'empty' }
  | { kind: 'markdown'; text: string; highlight: boolean }
  | { kind: 'text'; text: string; lineCount: number; partial: PartialLimit | null }
  | { kind: 'image'; url: string; svg: boolean; width: number | null; height: number | null }
  | { kind: 'pdf'; data: Uint8Array }
  | { kind: 'media'; url: string; video: boolean; mime: string }
  /** Large media: reading the identity (the daemon may hash the whole file first). */
  | { kind: 'preparing' }
  /** Large media: a registered transport address, read in bounded ranges. */
  | { kind: 'stream'; media: AttachmentMedia; video: boolean; mime: string }
  /** Large media: the transport is unavailable or refused. */
  | { kind: 'streamFailed'; reason: StreamReason };

type DownloadState = 'idle' | 'starting' | 'started' | 'failed';

const K = (key: string) => `threads.attachmentViewer.${key}` as MessageKey;

function fetchBytes(
  slug: string,
  threadId: string,
  attachment: ThreadAttachment,
  maxBytes: number,
  signal: AbortSignal,
  onAccessGranted: () => void,
) {
  const options = { maxBytes, signal, onAccessGranted };
  return attachment.thread_attachment_id
    ? artifactsApi.fetchThreadAttachmentBlob(slug, threadId, attachment.thread_attachment_id, options)
    : artifactsApi.fetchArtifactBlob(slug, attachment.artifact_name, options);
}

/** Bounded plain-text fallback for a Markdown file that exceeds a formatting budget. */
function markdownAsText(text: string, limit: PartialLimit): ViewState {
  const bounded = boundText(text);
  return { kind: 'text', text: bounded.text, lineCount: bounded.lineCount, partial: bounded.limit ?? limit };
}

/**
 * Object URLs for one preview load. `create` returns null once the load is
 * cancelled (close, navigation, Retry or a refusal), so no URL is ever made
 * after cleanup; `revokeAll` runs at cleanup.
 */
interface UrlSink {
  create: (blob: Blob) => string | null;
  revokeAll: () => void;
}

function urlSink(live: () => boolean): UrlSink {
  const urls: string[] = [];
  let closed = false;
  return {
    create(blob) {
      if (closed || !live()) return null;
      const url = URL.createObjectURL(blob);
      urls.push(url);
      return url;
    },
    revokeAll() {
      closed = true;
      for (const url of urls.splice(0)) URL.revokeObjectURL(url);
    },
  };
}

/** After every await: stop a cancelled load before it does any more work. */
function fence(signal: AbortSignal): void {
  if (signal.aborted) throw new DOMException('Preview load cancelled', 'AbortError');
}

/** D8: prefers-reduced-motion, read once per load (open/Retry). */
function prefersReducedMotion(): boolean {
  return typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
}

/**
 * Reduced motion (D8): a still PNG of an animated raster's first frame.
 * `createImageBitmap` decodes only the first frame (GIF, APNG, animated WebP),
 * at the header-admitted size. Returns 'unavailable' when this browser cannot
 * produce a still; throws on a decode failure or a cancelled load.
 */
async function firstFrameStill(source: Blob, signal: AbortSignal): Promise<Blob | 'unavailable'> {
  if (typeof createImageBitmap !== 'function') return 'unavailable';
  const bitmap = await createImageBitmap(source);
  try {
    fence(signal);
    const canvas = document.createElement('canvas');
    canvas.width = bitmap.width;
    canvas.height = bitmap.height;
    const context = canvas.getContext('2d');
    if (!context) return 'unavailable';
    context.drawImage(bitmap, 0, 0);
    const still = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, 'image/png'));
    fence(signal);
    return still ?? 'unavailable';
  } finally {
    bitmap.close();
  }
}

/** Resolve the preview for one attachment. Object URLs come only from `urls`. */
async function loadPreview(
  slug: string,
  threadId: string,
  attachment: ThreadAttachment,
  family: PreviewFamily,
  signal: AbortSignal,
  urls: UrlSink,
  onAccessGranted: () => void,
  reducedMotion: boolean,
): Promise<ViewState> {
  const budget = fetchBudget(family);
  const declared = attachment.size_bytes;
  // Unsupported, or known to exceed the budget: probe access with a zero-byte
  // read (the body is never consumed) so a denial still wins over the fallback.
  const knownOver = budget !== null && typeof declared === 'number' && declared > budget
    && family !== 'markdown' && family !== 'text';
  let fetched;
  try {
    fetched = await fetchBytes(slug, threadId, attachment, budget === null || knownOver ? 0 : budget, signal, onAccessGranted);
  } catch (error) {
    if (signal.aborted) throw error;
    const reason = accessFailureOf(error);
    return reason ? { kind: 'access', reason } : { kind: 'failed' };
  }
  fence(signal);
  if (budget === null) return { kind: 'notice', notice: 'unsupported' };
  if (family === 'html') {
    const { blob, truncated, fullLength } = fetched;
    if (fullLength === undefined || (declared != null && declared !== fullLength)) return { kind: 'failed' };
    if (knownOver || truncated) {
      return fullLength > budget && truncated
        ? { kind: 'html', visible: false, attempt: { signal, text: null, reason: 'htmlLarge', bytes: fullLength } }
        : { kind: 'failed' };
    }
    if (fullLength !== blob.size) return { kind: 'failed' };
    const raw = new Uint8Array(await blob.arrayBuffer());
    fence(signal);
    const text = decodeText(raw, false);
    const reason = text === null ? 'notText' : text === '' ? 'empty' : undefined;
    return { kind: 'html', visible: false, attempt: { signal, text, reason, bytes: raw.byteLength } };
  }
  if (knownOver) return { kind: 'notice', notice: 'tooLarge' };
  const { blob, truncated } = fetched;

  switch (family) {
    case 'markdown':
    case 'text': {
      if (blob.size === 0 && !truncated) return { kind: 'empty' };
      const raw = new Uint8Array(await blob.arrayBuffer());
      fence(signal);
      const text = decodeText(raw, truncated);
      if (text === null) return { kind: 'notice', notice: 'notText' };
      if (text.length === 0 && !truncated) return { kind: 'empty' };
      if (family === 'markdown' && !truncated && blob.size <= PREVIEW_BUDGETS.markdownBytes) {
        // Formatted only within the text display bounds too (200k code points
        // / 10k lines); otherwise bounded text with the reached-limit notice.
        if (boundText(text).limit) return markdownAsText(text, 'markdownBytes');
        return { kind: 'markdown', text, highlight: countLines(text) <= PREVIEW_BUDGETS.highlightLines };
      }
      const bounded = boundText(text);
      const partial: PartialLimit | null = bounded.limit
        ?? (truncated ? 'textBytes' : null)
        ?? (family === 'markdown' ? 'markdownBytes' : null);
      return { kind: 'text', text: bounded.text, lineCount: bounded.lineCount, partial };
    }
    case 'image':
    case 'svg': {
      if (truncated) return { kind: 'notice', notice: 'tooLarge' };
      if (blob.size === 0) return { kind: 'notice', notice: 'decode' };
      // Admission before any byte reaches a decoder: raster dimensions and
      // frames from the header (V07/V10); static SVG by bounded inspection
      // (V07/V08/V10). SVG is still only ever shown as <img> from a blob URL.
      const bytes = new Uint8Array(await blob.arrayBuffer());
      fence(signal);
      let width: number | null = null;
      let height: number | null = null;
      let source = new Blob([bytes], { type: renderMimeType(attachment.display_name, attachment.content_type, family) });
      if (family === 'svg') {
        const text = decodeText(bytes, false);
        const verdict = text === null ? 'malformed' : inspectSvg(text);
        if (verdict === 'unsafe') return { kind: 'notice', notice: 'unsafeSvg' };
        if (verdict === 'tooComplex') return { kind: 'notice', notice: 'tooComplex' };
        if (verdict === 'malformed') return { kind: 'notice', notice: 'decode' };
      } else {
        const header = readImageHeader(bytes);
        const verdict = admitImage(header);
        if (verdict === 'tooComplex') return { kind: 'notice', notice: 'tooComplex' };
        if (verdict === 'malformed' || !header) return { kind: 'notice', notice: 'decode' };
        width = header.width;
        height = header.height;
        // Reduced motion: never hand animated bytes to <img>. Show a still
        // first frame; if this browser can't make one, explain instead.
        if (reducedMotion && header.frames > 1) {
          let still: Blob | 'unavailable';
          try {
            still = await firstFrameStill(source, signal);
          } catch (error) {
            if (signal.aborted) throw error;
            return { kind: 'notice', notice: 'decode' };
          }
          fence(signal);
          if (still === 'unavailable') return { kind: 'notice', notice: 'animated' };
          source = still;
        }
      }
      const url = urls.create(source);
      if (url === null) throw new DOMException('Preview load cancelled', 'AbortError');
      return { kind: 'image', url, svg: family === 'svg', width, height };
    }
    case 'pdf': {
      if (truncated) return { kind: 'notice', notice: 'tooLarge' };
      if (blob.size === 0) return { kind: 'notice', notice: 'decode' };
      const data = new Uint8Array(await blob.arrayBuffer());
      fence(signal);
      return { kind: 'pdf', data };
    }
    case 'audio':
    case 'video': {
      if (truncated) return { kind: 'notice', notice: 'tooLarge' };
      if (blob.size === 0) return { kind: 'notice', notice: 'decode' };
      const mime = renderMimeType(attachment.display_name, attachment.content_type, family);
      const url = urls.create(new Blob([blob], { type: mime }));
      if (url === null) throw new DOMException('Preview load cancelled', 'AbortError');
      return { kind: 'media', url, video: family === 'video', mime };
    }
    default:
      return { kind: 'notice', notice: 'unsupported' };
  }
}

// ------------------------------------------------------------ large files (P9)

/** The transport source for one attachment, bound to the org/thread it was opened under. */
function sourceOf(slug: string, threadId: string, attachment: ThreadAttachment): AttachmentSource {
  return attachment.thread_attachment_id
    ? { kind: 'thread', org: slug, threadId, attachmentId: attachment.thread_attachment_id }
    : { kind: 'shared', org: slug, name: attachment.artifact_name, generation: null };
}

function transferKeyOf(slug: string, threadId: string, attachment: ThreadAttachment): string {
  return `${slug}|${threadId}|${attachment.thread_attachment_id ?? `artifact:${attachment.artifact_name}`}`;
}

/**
 * Page-level Download custody: the latest streamed Download per attachment.
 * It lives outside the viewer so closing (and reopening) the viewer neither
 * cancels nor forgets a Download; leaving the org retires them all. The org
 * observer is {@link useAttachmentOrgOwner}, mounted by the app shell.
 */
const transfers = new Map<string, AttachmentDownload>();
const transferListeners = new Set<() => void>();
let transferOrg: string | null = null;

function subscribeTransfers(listener: () => void): () => void {
  transferListeners.add(listener);
  return () => transferListeners.delete(listener);
}

function setTransfer(key: string, download: AttachmentDownload): void {
  transfers.set(key, download);
  for (const listener of transferListeners) listener();
}

/**
 * The active org is now `org` (`null`: no org route is shown). Leaving an org,
 * for another org or for an org-less route, stops every Download (also one
 * still preparing) and media address of this page.
 */
function retireTransfersFor(org: string | null): void {
  if (org === transferOrg) return;
  const left = transferOrg !== null;
  transferOrg = org;
  if (!left) return;
  attachmentTransport().retireAll();
  transfers.clear();
  for (const listener of transferListeners) listener();
}

/**
 * The org-departure owner for large-file transfers (P9). Mounted once by the
 * app shell (`AppShell` in `routes.tsx`), which stays mounted across every
 * org page AND the org-less routes (`/`, `/onboarding`, `/settings`, not
 * found); `routeOrg` is the `/orgs/:slug` match of the current URL, else
 * `null`. Any change away from an org (`/orgs/A` -> `/orgs/B`, or -> an
 * org-less route) retires that org's Downloads and media; re-entering the
 * same org later starts clean. Closing the viewer, moving between pages of
 * the same org, and an `OrgLayout` re-render or remount for the same org
 * change nothing, because this owner sits above `OrgLayout` and only reacts
 * to the URL's org. The owner itself unmounting (the shell going away) is a
 * departure too; React StrictMode's dev double-mount of the shell happens
 * before any Download can exist, and the re-run sets the org again.
 */
export function useAttachmentOrgOwner(routeOrg: string | null): void {
  // Layout effect: retire before the new route's page effects issue requests.
  useLayoutEffect(() => retireTransfersFor(routeOrg), [routeOrg]);
  useLayoutEffect(() => () => retireTransfersFor(null), []);
}

/** A refusal reported by the transport, as the existing access states. */
function transportRefusal(code: string | null): AccessFailure | null {
  switch (code) {
    case 'unauthorized':
      return 'signIn';
    case 'access_denied':
      return 'denied';
    case 'not_found':
      return 'missing';
    default:
      return null;
  }
}

const TRANSFER_ACTIVE = new Set<DownloadSnapshot['state']>(['preparing', 'started']);

function useTransfer(key: string): AttachmentDownload | null {
  return useSyncExternalStore(subscribeTransfers, () => transfers.get(key) ?? null, () => null);
}

const IDLE_TRANSFER: DownloadSnapshot = { state: 'cancelled', bytes: 0, size: null, error: null };
const noSubscription = () => () => undefined;

function useTransferSnapshot(download: AttachmentDownload | null): DownloadSnapshot | null {
  const snapshot = useSyncExternalStore(
    download ? download.subscribe : noSubscription,
    download ? download.snapshot : () => IDLE_TRANSFER,
    download ? download.snapshot : () => IDLE_TRANSFER,
  );
  return download ? snapshot : null;
}

/** Busy identity reads: the transport retries 429 itself; the viewer adds two more spaced tries. */
const STREAM_BUSY_RETRY_MS = [2_000, 4_000];

function pause(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const timer = window.setTimeout(resolve, ms);
    signal.addEventListener('abort', () => {
      window.clearTimeout(timer);
      reject(new DOMException('Preview load cancelled', 'AbortError'));
    }, { once: true });
  });
}

/** A refusal of the identity read shown as the existing access states (V-states). */
function streamAccessFailure(error: AttachmentTransportError): AccessFailure | null {
  return transportRefusal(error.code) ?? (error.status === 410 ? 'expired' : null);
}

/**
 * Large audio/video: identify (slow on a first read while the daemon hashes),
 * then register a media address. No body is fetched here; the player reads
 * bounded ranges itself. `onMedia` receives the registration so the caller can
 * retire it; a registration that arrives after cancellation is retired here.
 */
async function loadStream(
  source: AttachmentSource,
  attachment: ThreadAttachment,
  family: 'audio' | 'video',
  signal: AbortSignal,
  onPreparing: () => void,
  onIdentity: (identity: AttachmentIdentity) => void,
  onMedia: (media: AttachmentMedia) => void,
): Promise<ViewState> {
  const transport = attachmentTransport();
  const availability = await transport.availability();
  fence(signal);
  if (!availability.available) return { kind: 'streamFailed', reason: streamReasonOf(availability.reason) };
  onPreparing();
  let identity: AttachmentIdentity;
  for (let attempt = 0; ; attempt += 1) {
    try {
      identity = await transport.identify(source, signal);
      break;
    } catch (error) {
      fence(signal);
      if (!(error instanceof AttachmentTransportError)) return { kind: 'streamFailed', reason: 'connection' };
      if (error.code === 'retired') throw new DOMException('Preview load cancelled', 'AbortError');
      const access = streamAccessFailure(error);
      if (access) return { kind: 'access', reason: access };
      const reason = streamReasonOf(error.code);
      const delay = STREAM_BUSY_RETRY_MS[attempt];
      if (reason !== 'busy' || delay === undefined) return { kind: 'streamFailed', reason };
      await pause(delay, signal);
    }
  }
  fence(signal);
  onIdentity(identity);
  let media: AttachmentMedia;
  try {
    media = await transport.registerMedia(source, identity);
  } catch (error) {
    fence(signal);
    if (error instanceof AttachmentTransportError && error.code === 'retired') {
      throw new DOMException('Preview load cancelled', 'AbortError');
    }
    return { kind: 'streamFailed', reason: streamReasonOf(error instanceof AttachmentTransportError ? error.code : null) };
  }
  if (signal.aborted) {
    media.retire();
    throw new DOMException('Preview load cancelled', 'AbortError');
  }
  onMedia(media);
  return {
    kind: 'stream',
    media,
    video: family === 'video',
    mime: renderMimeType(attachment.display_name, attachment.content_type, family),
  };
}

const NOTICE_COPY: Record<Notice, { title: string; detail?: string; icon: LucideIcon; tone: 'neutral' | 'bad' | 'warn'; retry?: boolean }> = {
  unsupported: { title: 'unsupported', icon: FileQuestion, tone: 'neutral' },
  tooLarge: { title: 'tooLargeTitle', detail: 'tooLargeDetail', icon: FileX, tone: 'neutral' },
  tooComplex: { title: 'tooComplexTitle', detail: 'tooComplexDetail', icon: FileX, tone: 'neutral' },
  animated: { title: 'animatedTitle', detail: 'animatedDetail', icon: FileX, tone: 'neutral' },
  unsafeSvg: { title: 'unsafeSvgTitle', detail: 'unsafeSvgDetail', icon: ShieldAlert, tone: 'warn' },
  codec: { title: 'codecTitle', detail: 'codecDetail', icon: FileX, tone: 'neutral' },
  decode: { title: 'decodeTitle', detail: 'decodeDetail', icon: TriangleAlert, tone: 'bad', retry: true },
  notText: { title: 'notTextTitle', detail: 'notTextDetail', icon: FileX, tone: 'neutral' },
  passwordPdf: { title: 'passwordPdf', icon: KeyRound, tone: 'neutral' },
};

const ACCESS_COPY: Record<AccessFailure, { icon: LucideIcon; tone: 'neutral' | 'bad' | 'warn' }> = {
  signIn: { icon: LogIn, tone: 'warn' },
  denied: { icon: Ban, tone: 'bad' },
  missing: { icon: FileX, tone: 'neutral' },
  expired: { icon: FileX, tone: 'neutral' },
  deleted: { icon: FileX, tone: 'neutral' },
};

const TONE_TILE: Record<'neutral' | 'bad' | 'warn', string> = {
  neutral: 'bg-surface-sunken text-text-secondary',
  bad: 'bg-danger-soft text-danger',
  warn: 'bg-attention-soft text-attention-text',
};

function StatePanel({
  icon: Icon,
  tone,
  title,
  detail,
  children,
}: {
  icon: LucideIcon;
  tone: 'neutral' | 'bad' | 'warn';
  title: string;
  detail?: string;
  children?: React.ReactNode;
}): JSX.Element {
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-3 px-6 py-10 text-center">
      <span className={`flex size-14 items-center justify-center rounded-lg ${TONE_TILE[tone]}`}>
        <Icon aria-hidden="true" className="size-6" />
      </span>
      <p className="text-body text-text-primary max-w-md font-semibold">{title}</p>
      {detail && <p className="text-body-sm text-text-secondary max-w-md">{detail}</p>}
      {children}
    </div>
  );
}

const IMAGE_ZOOM_STEPS = [0.25, 0.5, 0.75, 1, 1.5, 2, 3, 4];

function ImagePreview({
  url,
  svg,
  name,
  onTooComplex,
  onDecodeFailed,
  onDimensions,
}: {
  url: string;
  /** Static SVG: an <img> from a blob URL only (already inspected); never inline. */
  svg: boolean;
  name: string;
  onTooComplex: () => void;
  onDecodeFailed: () => void;
  onDimensions: (width: number, height: number) => void;
}): JSX.Element {
  const { t } = useTranslation();
  const [zoom, setZoom] = useState<'fit' | number>('fit');
  const [fitScale, setFitScale] = useState(1);
  const imgRef = useRef<HTMLImageElement>(null);
  const stageRef = useRef<HTMLDivElement>(null);

  const measure = useCallback(() => {
    const img = imgRef.current;
    if (!img || !img.naturalWidth) return;
    setFitScale(Math.min(1, img.clientWidth / img.naturalWidth, img.clientHeight / img.naturalHeight));
  }, []);

  useLayoutEffect(() => {
    const img = imgRef.current;
    if (!img || zoom !== 'fit') return;
    const observer = new ResizeObserver(measure);
    observer.observe(img);
    return () => observer.disconnect();
  }, [measure, zoom]);

  useEffect(() => {
    const img = imgRef.current;
    if (!img) return;
    if (stageRef.current) clearViewerRange(stageRef.current);
    // Sizing without inline style props (lint: react/forbid-dom-props).
    if (zoom === 'fit') {
      img.style.width = '';
      img.style.maxWidth = '100%';
      img.style.maxHeight = '100%';
    } else if (img.naturalWidth) {
      img.style.maxWidth = 'none';
      img.style.maxHeight = 'none';
      img.style.width = `${Math.round(img.naturalWidth * zoom)}px`;
    }
  }, [zoom]);

  const current = zoom === 'fit' ? fitScale : zoom;
  const zoomBy = (direction: 1 | -1) => {
    const next = direction > 0
      ? IMAGE_ZOOM_STEPS.find((step) => step > current + 0.01)
      : [...IMAGE_ZOOM_STEPS].reverse().find((step) => step < current - 0.01);
    if (next !== undefined) setZoom(next);
  };
  const tool = 'min-h-11 min-w-11 sm:min-h-0 sm:min-w-0';

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="border-border-subtle flex shrink-0 flex-wrap items-center gap-1 border-b px-4 py-2">
        <Button variant="ghost" size="icon" className={tool} aria-label={t(K('zoomOut'))} onClick={() => zoomBy(-1)}>
          <ZoomOut aria-hidden="true" />
        </Button>
        <span className="text-body-sm text-text-secondary px-1 tabular-nums">
          {t(K('zoomLevel'), { percent: Math.round(current * 100) })}
        </span>
        <Button variant="ghost" size="icon" className={tool} aria-label={t(K('zoomIn'))} onClick={() => zoomBy(1)}>
          <ZoomIn aria-hidden="true" />
        </Button>
        <Button
          variant={zoom === 'fit' ? 'secondary' : 'ghost'}
          size="sm"
          className={tool}
          aria-label={t(K('fit'))}
          aria-pressed={zoom === 'fit'}
          onClick={() => setZoom('fit')}
        >
          <Scan aria-hidden="true" />
          <span className="hidden sm:inline">{t(K('fit'))}</span>
        </Button>
        <Button
          variant={zoom === 1 ? 'secondary' : 'ghost'}
          size="sm"
          className={tool}
          aria-label={t(K('originalSize'))}
          aria-pressed={zoom === 1}
          onClick={() => setZoom(1)}
        >
          <span aria-hidden="true" className="font-mono text-xs">1:1</span>
          <span className="hidden sm:inline">{t(K('originalSize'))}</span>
        </Button>
      </div>
      <div
        ref={stageRef}
        role="region"
        aria-label={t(K('previewRegion'), { name })}
        tabIndex={0}
        className={`bg-surface-sunken focus-visible:ring-ring min-h-0 flex-1 overflow-auto p-4 focus-visible:ring-2 focus-visible:outline-none ${zoom === 'fit' ? 'flex items-center justify-center' : ''}`}
      >
        <img
          ref={imgRef}
          src={url}
          alt=""
          className={zoom === 'fit' ? 'max-h-full max-w-full object-contain' : 'block'}
          data-svg={svg ? '' : undefined}
          onLoad={(event) => {
            const img = event.currentTarget;
            // Rasters were admitted from their header before decode; this is a
            // backstop. SVG intrinsic size is a layout size, not decoded pixels.
            if (!svg && img.naturalWidth * img.naturalHeight > PREVIEW_BUDGETS.imagePixels) {
              onTooComplex();
              return;
            }
            if (!svg) onDimensions(img.naturalWidth, img.naturalHeight);
            measure();
          }}
          onError={onDecodeFailed}
        />
      </div>
    </div>
  );
}

/**
 * Native audio/video, paused until Play. A load failure (a content-security
 * policy refusal, a network/read error) is reported as the retryable preview
 * failure; only a real "can't play this type/encoding" result is the codec
 * state (V09), and a decode error is V10.
 */
function MediaPreview({
  url,
  video,
  mime,
  onFailure,
}: {
  url: string;
  video: boolean;
  mime: string;
  onFailure: (next: ViewState) => void;
}): JSX.Element {
  const policyBlocked = useRef(false);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => {
    const onViolation = (event: SecurityPolicyViolationEvent) => {
      const directive = event.effectiveDirective || event.violatedDirective;
      if (directive.startsWith('media-src') || event.blockedURI === 'blob' || event.blockedURI.startsWith('blob:')) {
        policyBlocked.current = true;
      }
    };
    document.addEventListener('securitypolicyviolation', onViolation);
    return () => {
      document.removeEventListener('securitypolicyviolation', onViolation);
      window.clearTimeout(timer.current);
    };
  }, []);
  const onError = (element: HTMLMediaElement) => {
    // The policy-violation event is queued separately; let it land first.
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      const code = element.error?.code;
      if (policyBlocked.current) onFailure({ kind: 'failed' });
      else if (code === MediaError.MEDIA_ERR_DECODE) onFailure({ kind: 'notice', notice: 'decode' });
      // SRC_NOT_SUPPORTED is the codec state only when the policy did not
      // refuse the load (a refusal is reported through the event above).
      else if (code === MediaError.MEDIA_ERR_SRC_NOT_SUPPORTED || element.canPlayType(mime) === '') {
        onFailure({ kind: 'notice', notice: 'codec' });
      }
      else onFailure({ kind: 'failed' });
    }, 0);
  };
  return video ? (
    <div className="bg-surface-sunken aspect-video w-full max-w-4xl">
      <video
        src={url}
        controls
        preload="metadata"
        playsInline
        className="size-full object-contain"
        onError={(event) => onError(event.currentTarget)}
      />
    </div>
  ) : (
    <audio src={url} controls preload="metadata" className="w-full max-w-xl" onError={(event) => onError(event.currentTarget)} />
  );
}

/**
 * Large audio/video from a transport address (P9). `preload="metadata"`: the
 * browser reads only bounded ranges, and a seek reads near its offset. Nothing
 * here calls play(): playback starts only from the user's Play, so seeking or
 * Try again while paused stays paused. A failed read shows the reason with
 * Try again, which reloads the element at the same position; the transport
 * returns to `ready` after the next successful read.
 */
function StreamMediaPreview({
  media,
  video,
  mime,
  onFailure,
  onRefused,
}: {
  media: AttachmentMedia;
  video: boolean;
  mime: string;
  onFailure: (next: ViewState) => void;
  /** A read was refused (sign-in, denied, missing): the parent ends the access generation. */
  onRefused: (reason: AccessFailure) => void;
}): JSX.Element {
  const { t } = useTranslation();
  const snapshot = useSyncExternalStore(media.subscribe, media.snapshot, media.snapshot);
  const refusal = snapshot.state === 'error' ? transportRefusal(snapshot.error) : null;
  useEffect(() => {
    if (refusal) onRefused(refusal);
    // onRefused is a fresh closure each render; only a new refusal matters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [refusal]);
  const element = useRef<HTMLVideoElement & HTMLAudioElement>(null);
  const [failed, setFailed] = useState<StreamReason | null>(null);
  const resumeAt = useRef<number | null>(null);
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  const onError = (target: HTMLMediaElement) => {
    // The transport's error state may land just after the element's event.
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      const read = media.snapshot();
      if (read.state === 'retired') return;
      if (read.state === 'error') {
        const refused = transportRefusal(read.error);
        if (refused) onRefused(refused);
        else setFailed(streamReasonOf(read.error));
        return;
      }
      const code = target.error?.code;
      if (code === MediaError.MEDIA_ERR_DECODE) onFailure({ kind: 'notice', notice: 'decode' });
      else if (code === MediaError.MEDIA_ERR_SRC_NOT_SUPPORTED || target.canPlayType(mime) === '') {
        onFailure({ kind: 'notice', notice: 'codec' });
      } else setFailed('connection');
    }, 0);
  };

  const tryAgain = () => {
    const el = element.current;
    if (!el) return;
    const at = el.currentTime;
    resumeAt.current = Number.isFinite(at) && at > 0 ? at : null;
    setFailed(null);
    // A fresh load starts paused; the position is restored once metadata is back.
    el.load();
  };

  const onLoadedMetadata = (target: HTMLMediaElement) => {
    const at = resumeAt.current;
    resumeAt.current = null;
    if (at !== null && Number.isFinite(target.duration) && at < target.duration) target.currentTime = at;
  };

  const reason = failed ?? (snapshot.state === 'error' ? streamReasonOf(snapshot.error) : null);
  const common = {
    ref: element,
    src: media.url,
    controls: true,
    preload: 'metadata' as const,
    onError: (event: React.SyntheticEvent<HTMLMediaElement>) => onError(event.currentTarget),
    onLoadedMetadata: (event: React.SyntheticEvent<HTMLMediaElement>) => onLoadedMetadata(event.currentTarget),
  };
  return (
    <>
      {video ? (
        <div className="bg-surface-sunken aspect-video w-full max-w-4xl">
          <video {...common} playsInline className="size-full object-contain" />
        </div>
      ) : (
        <audio {...common} className="w-full max-w-xl" />
      )}
      {reason && (
        <div role="alert" className="border-danger bg-danger-soft text-body-sm text-text-primary flex max-w-xl flex-wrap items-center gap-3 rounded-md border px-3 py-2">
          <TriangleAlert aria-hidden="true" className="text-danger size-4 shrink-0" />
          <p className="min-w-0 flex-1">
            <span className="font-semibold">{t(K('media.error'))}</span> {t(K(`stream.${reason}`))}
          </p>
          {streamReasonRetryable(reason) && (
            <Button variant="outline" size="sm" className="min-h-11 sm:min-h-0" onClick={tryAgain}>
              <RotateCcw aria-hidden="true" />
              {t(K('tryAgain'))}
            </Button>
          )}
        </div>
      )}
    </>
  );
}

/**
 * Status of a streamed Download (P9). Says "started" only at `started`;
 * `delivered` is a hand-over to the browser, never "Saved"; `retired` (the
 * user left) shows nothing.
 */
function TransferStatus({
  download,
  onRetry,
}: {
  download: AttachmentDownload;
  /** Absent while access is refused: Download is disabled, so no retry button. */
  onRetry?: () => void;
}): JSX.Element | null {
  const { t, locale } = useTranslation();
  const snap = useSyncExternalStore(download.subscribe, download.snapshot, download.snapshot);
  if (snap.error === 'retired') return null;
  const size = (n: number) => formatAttachmentSizeFor(locale, n) ?? formatCountFor(locale, n);
  let text: string;
  let live: string;
  let tone: 'muted' | 'bad' | 'warn' = 'muted';
  let action: 'cancel' | 'retry' | 'again' | null = null;
  switch (snap.state) {
    case 'preparing':
      text = live = t(K('transfer.preparing'));
      action = 'cancel';
      break;
    case 'started':
      live = t(K('transfer.startedLive'));
      text = snap.size !== null
        ? t(K('transfer.started'), { bytes: size(snap.bytes), size: size(snap.size) })
        : t(K('transfer.startedNoSize'), { bytes: size(snap.bytes) });
      action = 'cancel';
      break;
    case 'delivered':
      text = live = t(K('transfer.delivered'));
      break;
    case 'saved':
      text = live = t(K('transfer.saved'));
      break;
    case 'cancelled':
      text = live = t(K('transfer.cancelled'));
      break;
    case 'interrupted':
      text = live = t(K('transfer.interrupted'));
      tone = 'bad';
      action = 'again';
      break;
    case 'unknown':
      text = live = snap.size !== null
        ? t(K('transfer.unknown'), { size: formatCountFor(locale, snap.size) })
        : t(K('transfer.unknownNoSize'));
      tone = 'warn';
      action = 'again';
      break;
    case 'failed': {
      if (snap.error === 'save_dismissed') {
        text = live = t(K('transfer.cancelled'));
        break;
      }
      const reason = streamReasonOf(snap.error);
      text = live = t(K('transfer.failed'), { reason: t(K(`stream.${reason}`)) });
      tone = 'bad';
      action = streamReasonRetryable(reason) ? 'retry' : null;
      break;
    }
  }
  const color = tone === 'bad' ? 'text-danger' : tone === 'warn' ? 'text-attention-text' : 'text-text-secondary';
  return (
    <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1" data-transfer-state={snap.state}>
      <p className={`text-caption tabular-nums ${color}`}>{text}</p>
      {action === 'cancel' && (
        <Button variant="ghost" size="sm" className="min-h-11 sm:min-h-0" onClick={() => void download.cancel()}>
          <X aria-hidden="true" />
          {t(K('transfer.cancel'))}
        </Button>
      )}
      {onRetry && (action === 'retry' || action === 'again') && (
        <Button variant="outline" size="sm" className="min-h-11 sm:min-h-0" onClick={onRetry}>
          <RotateCcw aria-hidden="true" />
          {t(K(action === 'retry' ? 'tryAgain' : 'transfer.downloadAgain'))}
        </Button>
      )}
      <span className="sr-only" aria-live={tone === 'muted' ? 'polite' : 'assertive'} aria-atomic="true">{live}</span>
    </div>
  );
}

function SourceText({ text, lineCount, name }: { text: string; lineCount: number; name: string }): JSX.Element {
  const { t } = useTranslation();
  const gutter = useMemo(() => Array.from({ length: Math.max(1, lineCount) }, (_, i) => i + 1).join('\n'), [lineCount]);
  return (
    <div
      role="group"
      aria-label={t(K('wideContent'), { name })}
      tabIndex={0}
      className="focus-visible:ring-ring overflow-x-auto px-4 py-3 focus-visible:ring-2 focus-visible:outline-none sm:px-6"
    >
      <div className="attachment-viewer-source text-mono-sm font-mono leading-relaxed">
        <pre aria-hidden="true" className="text-text-muted text-right select-none">{gutter}</pre>
        <pre className="text-text-primary whitespace-pre">{text}</pre>
      </div>
    </div>
  );
}

export interface AttachmentViewerProps {
  /** The attachment to preview; `null` = closed. */
  attachment: ThreadAttachment | null;
  /** The org/thread the selection was opened under (never the current route's). */
  slug: string;
  threadId: string;
  /** Identity of the source (org/thread/native target); a change is a fresh viewer. */
  sourceKey?: string;
  onClose: () => void;
}

export function AttachmentViewer({ attachment, slug, threadId, sourceKey = '', onClose }: AttachmentViewerProps): JSX.Element {
  return (
    <Dialog open={attachment !== null} onOpenChange={(open) => { if (!open) onClose(); }}>
      {attachment && (
        <ViewerContent
          // A different attachment is a fresh viewer: state, fetch and URLs reset.
          key={`${sourceKey}|${attachment.thread_attachment_id ?? `artifact:${attachment.artifact_name}`}`}
          attachment={attachment}
          onClose={onClose}
          slug={slug}
          threadId={threadId}
        />
      )}
    </Dialog>
  );
}

// Measure inside the portal, after the title itself mounts.
function ViewerTitle({ title, titleRef }: {
  title: string;
  titleRef: React.RefObject<HTMLParagraphElement>;
}): JSX.Element {
  // MiddleTruncatedName normally keeps the whole suffix. If it leaves less
  // than one line-height for the first glyph and ellipsis, let the browser
  // ellipsize the entire name from the left instead. Measure the suffix in
  // either layout so that growing the title column restores the usual split.
  useLayoutEffect(() => {
    const column = titleRef.current;
    const suffix = column?.firstElementChild?.lastElementChild;
    if (!column || !suffix) return;
    const measure = () => {
      const room = column.getBoundingClientRect().width - suffix.getBoundingClientRect().width;
      column.toggleAttribute('data-compact-name', room < parseFloat(getComputedStyle(column).lineHeight));
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(column);
    document.fonts.addEventListener('loadingdone', measure);
    return () => {
      observer.disconnect();
      document.fonts.removeEventListener('loadingdone', measure);
    };
  }, [title, titleRef]);

  return (
    <p
      ref={titleRef}
      tabIndex={-1}
      data-area="title"
      className="text-body text-text-primary focus-visible:ring-ring flex min-w-0 rounded-sm font-semibold focus:outline-none focus-visible:ring-2"
      title={title}
    >
      <MiddleTruncatedName name={title} />
    </p>
  );
}

function ViewerContent({ attachment, slug, threadId, onClose }: {
  attachment: ThreadAttachment;
  slug: string;
  threadId: string;
  onClose: () => void;
}): JSX.Element {
  const { t, locale } = useTranslation();
  const family = useMemo(() => previewFamily(attachment.display_name, attachment.content_type), [attachment]);
  const html = family === 'html';
  const [state, setState] = useState<ViewState>({ kind: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const [download, setDownload] = useState<DownloadState>('idle');
  const [helpOpen, setHelpOpen] = useState(false);
  const [dimensions, setDimensions] = useState<{ width: number; height: number } | null>(null);
  // V01 "checking access": Download stays disabled until the preview request
  // grants access. Other formats also allow Download after a transient failure.
  const [accessKnown, setAccessKnown] = useState(false);
  const titleRef = useRef<HTMLParagraphElement>(null);
  const surfaceRef = useRef<HTMLDivElement>(null);
  const modeRef = useRef<HTMLButtonElement>(null);
  const htmlEmpty = state.kind === 'htmlUnavailable' && state.isolated && state.reason === 'empty';
  const canExpand = (html && state.kind === 'loading') || state.kind === 'html' || htmlEmpty
    || state.kind === 'image' || state.kind === 'media' || state.kind === 'stream'
    || state.kind === 'pdf' || state.kind === 'markdown' || state.kind === 'text';
  const display = useViewerFullscreen(surfaceRef, canExpand);
  const openerRef = useRef<Element | null>(typeof document === 'undefined' ? null : document.activeElement);
  const helpId = useId();
  const streamed = usesStreamTransport(attachment.size_bytes);
  const source = useMemo(() => sourceOf(slug, threadId, attachment), [slug, threadId, attachment]);
  const transferKey = transferKeyOf(slug, threadId, attachment);
  const transfer = useTransfer(transferKey);
  const transferSnap = useTransferSnapshot(transfer);
  const transferActive = transferSnap !== null && TRANSFER_ACTIVE.has(transferSnap.state);
  /** Identity from the media load, handed to Download so it is not read twice. */
  const identity = useRef<AttachmentIdentity | null>(null);
  const mounted = useRef(true);
  useLayoutEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; };
  }, []);
  // Access generation (see the module comment). `generation.current` is the
  // live one; `viewGeneration` is the generation whose result is on screen, so
  // renderer callbacks created for it are dropped once it has ended.
  const generation = useRef(0);
  const previewController = useRef<AbortController | null>(null);
  /** The live generation's registered media address, retired by a refusal. */
  const liveMedia = useRef<AttachmentMedia | null>(null);
  const [viewGeneration, setViewGeneration] = useState(0);

  /** Apply a preview/renderer outcome only if its generation is still live. */
  const settle = useCallback((gen: number, next: ViewState) => {
    if (!mounted.current || generation.current !== gen) return;
    setState(next);
  }, []);

  useEffect(() => {
    const gen = ++generation.current;
    const controller = new AbortController();
    previewController.current = controller;
    // URLs are made only while this generation is live and not aborted.
    const urls = urlSink(() => generation.current === gen && !controller.signal.aborted);
    setState({ kind: 'loading' });
    setViewGeneration(gen);
    setAccessKnown(false);
    setDimensions(null);
    const granted = () => { if (generation.current === gen) setAccessKnown(true); };
    let registered: AttachmentMedia | null = null;
    const load = streamed && (family === 'audio' || family === 'video')
      ? loadStream(
        source,
        attachment,
        family,
        controller.signal,
        () => { if (generation.current === gen) setState({ kind: 'preparing' }); },
        (found) => { identity.current = found; granted(); },
        (media) => {
          registered = media;
          if (generation.current === gen) liveMedia.current = media;
        },
      )
      : loadPreview(slug, threadId, attachment, family, controller.signal, urls, granted, prefersReducedMotion());
    load.then(
      (next) => {
        if (generation.current !== gen) return;
        if (next.kind === 'image' && next.width !== null && next.height !== null) {
          setDimensions({ width: next.width, height: next.height });
        }
        if (!html || next.kind !== 'failed') setAccessKnown(true);
        setState(next);
      },
      () => {
        if (generation.current !== gen || controller.signal.aborted) return;
        if (!html) setAccessKnown(true);
        setState({ kind: 'failed' });
      },
    );
    return () => {
      // Ends this generation: late completions are dropped by the check above.
      if (generation.current === gen) generation.current += 1;
      controller.abort();
      urls.revokeAll();
      // Unmount, source change or Retry: the media address stops answering.
      (registered as AttachmentMedia | null)?.retire();
      if (liveMedia.current === registered) liveMedia.current = null;
    };
  }, [slug, threadId, attachment, family, attempt, streamed, source, html]);

  const access = state.kind === 'access' ? state.reason : null;
  // Restore confirms retention only. The refused HTML attempt stays closed
  // until a fresh open checks access again.
  const restored = state.kind === 'access' && state.restored;
  const showMetadata = access !== 'signIn' && access !== 'denied';
  const checkingAccess = !accessKnown && (html || state.kind === 'loading' || state.kind === 'preparing');
  // Retry is a deliberate fresh access attempt. HTML refusals require reopening.
  const retry = () => {
    generation.current += 1;
    previewController.current?.abort();
    setDownload('idle');
    setAccessKnown(false);
    setState({ kind: 'loading' });
    titleRef.current?.focus({ preventScroll: true });
    setAttempt((n) => n + 1);
  };

  // Restore may be submitted before the file GET returns. Only replace
  // an expiry already received by this attempt when the grant completes.
  const onRestored = html ? () => {
    if (!mounted.current || generation.current !== viewGeneration) return;
    setState((current) => current.kind === 'access' && current.reason === 'expired'
      ? { ...current, restored: true }
      : current);
  } : access !== null ? retry : undefined;

  /** A returned access/lifecycle refusal ends the live generation and wins. */
  const refuseAccess = (reason: AccessFailure) => {
    generation.current += 1;
    previewController.current?.abort();
    // A registered media address stops answering at once (no further reads).
    liveMedia.current?.retire();
    liveMedia.current = null;
    setViewGeneration(generation.current);
    setDimensions(null);
    setDownload('idle');
    setState({ kind: 'access', reason });
    if (html) titleRef.current?.focus({ preventScroll: true });
  };

  const onDownload = () => {
    if (access !== null || checkingAccess) return;
    if (streamed) {
      // Large file: hand over from this click. The handle is page-owned, so
      // closing the viewer keeps the Download going.
      if (transferActive) return;
      // The org this viewer was opened under is not the active one: never start for it.
      if (transferOrg !== slug) return;
      const gen = generation.current;
      const known = identity.current;
      const handle = attachmentTransport().startDownload(source, {
        filename: attachment.display_name,
        ...(known ? { identity: known } : {}),
      });
      setTransfer(transferKey, handle);
      // Like the small-file branch: a refusal for the generation the Download
      // was launched in ends that generation (pending preview aborted, its
      // late body dropped, media retired) and shows the access state. One
      // superseded by Try again or a source change, or arriving after the
      // viewer closed, is dropped; the page-owned Download keeps its own state.
      void handle.done.then((final) => {
        const reason = final.state === 'failed' || final.state === 'interrupted' ? transportRefusal(final.error) : null;
        if (reason && mounted.current && generation.current === gen) refuseAccess(reason);
      });
      return;
    }
    if (download === 'starting') return;
    const gen = generation.current;
    setDownload('starting');
    const run = attachment.thread_attachment_id
      ? artifactsApi.downloadThreadAttachment(slug, threadId, attachment.thread_attachment_id, attachment.display_name)
      : artifactsApi.downloadArtifact(slug, attachment.artifact_name);
    run.then(
      () => { if (mounted.current && generation.current === gen) setDownload('started'); },
      (error: unknown) => {
        if (!mounted.current || generation.current !== gen) return;
        const reason = accessFailureOf(error);
        if (reason) refuseAccess(reason);
        else setDownload('failed');
      },
    );
  };

  // Initial focus is on the title. Radix can focus the surface itself when
  // Download becomes disabled. Neither is in the normal Tab sequence.
  const onSurfaceKeyDown = (event: React.KeyboardEvent<HTMLDivElement>) => {
    if (event.key !== 'Tab' || !event.shiftKey) return;
    const surface = event.currentTarget;
    if (event.target !== surface && event.target !== titleRef.current) return;
    const candidates = Array.from(surface.querySelectorAll<HTMLElement>(
      'a[href], button, input, select, textarea, audio[controls], video[controls], [tabindex]',
    )).filter((el) => el.tabIndex >= 0 && !el.hasAttribute('disabled') && el.getClientRects().length > 0);
    const last = candidates[candidates.length - 1];
    if (last) {
      event.preventDefault();
      // Don't let the dialog loop wrap again from the newly focused control.
      event.stopPropagation();
      last.focus();
    }
  };

  const htmlReasons = state.kind === 'htmlUnavailable' ? [
    ...(state.isolated ? [] : [t(K('htmlIsolation'))]),
    ...(state.reason === 'notText' ? [t(K('notTextTitle')), t(K('notTextDetail'))]
      : state.reason ? [t(K(state.reason))] : []),
  ] : [];

  // Live announcements: polite for progress/ready, assertive for actionable errors.
  let polite = '';
  let assertive = '';
  if (state.kind === 'loading') polite = t(K('loading'));
  else if (state.kind === 'preparing') polite = t(K('media.preparing'));
  else if (state.kind === 'stream') polite = t(K('mediaHint'));
  else if (state.kind === 'streamFailed') assertive = t(K(`stream.${state.reason}`));
  else if (state.kind === 'empty') polite = t(K('empty'));
  else if (state.kind === 'text' && state.partial) polite = t(K('partialTitle'));
  else if (state.kind === 'media') polite = t(K('mediaHint'));
  else if (state.kind === 'markdown' || state.kind === 'text' || state.kind === 'image' || state.kind === 'pdf') polite = t(K('ready'));
  else if (state.kind === 'html') polite = t(K(state.visible ? 'ready' : 'loading'));
  else if (htmlEmpty) polite = t(K('empty'));
  else if (state.kind === 'htmlUnavailable') assertive = htmlReasons.join(' ');
  else if (state.kind === 'failed') assertive = t(K(html ? 'htmlFailed' : 'failedTitle'));
  else if (restored) polite = t(K('htmlRestored'));
  else if (state.kind === 'access') assertive = t(K(access ?? 'missing'));
  else if (state.kind === 'notice') assertive = t(K(NOTICE_COPY[state.notice].title));
  if (download === 'starting') polite = t(K('dlStarting'));
  if (download === 'started') polite = t(K('dlStarted'));
  if (download === 'failed' && !access) assertive = t(K('dlFailed'));

  const typeLabel = attachment.content_type?.trim() || t(K('typeUnknown'));
  const measured = state.kind === 'htmlUnavailable' ? state.bytes : state.kind === 'html' ? state.attempt.bytes : null;
  const size = measured ?? attachment.size_bytes;
  const sizeLabel = typeof size === 'number' && size >= 0
    ? `${formatAttachmentSizeFor(locale, size)} · ${t(K('bytes'), { count: formatCountFor(locale, size) })}`
    : t(K('sizeUnknown'));
  const title = showMetadata ? attachment.display_name : t(K('genericTitle'));
  const pdfLabels: AttachmentPdfLabels = {
    prevPage: t(K('prevPage')),
    nextPage: t(K('nextPage')),
    pageOf: (page, total) => t(K('pageOf'), { page, total }),
    zoomIn: t(K('zoomIn')),
    zoomOut: t(K('zoomOut')),
    zoomLevel: (percent) => t(K('zoomLevel'), { percent }),
    fit: t(K('fit')),
    region: t(K('previewRegion'), { name: attachment.display_name }),
  };
  const touch = 'min-h-11 sm:min-h-0';
  // A rounded “1 MB” would conceal a small excess over the HTML limit.
  const excess = html && typeof size === 'number' ? size - PREVIEW_BUDGETS.textBytes : 0;
  const shortSize = excess > 0 && excess < 1024
    ? t(K('htmlExcess'), { count: formatCountFor(locale, excess) })
    : formatAttachmentSizeFor(locale, size);

  const retryPreview = (
    <Button variant="outline" className={touch} onClick={retry}>
      <RotateCcw aria-hidden="true" />
      {t(K('retryPreview'))}
    </Button>
  );

  const htmlStatus = (message: 'loading' | 'empty') => (
    <div className="attachment-html-state text-body text-text-primary m-auto px-5 py-7" aria-busy={message === 'loading'}>
      {t(K(message))}
    </div>
  );
  let body: React.ReactNode;
  switch (state.kind) {
    case 'loading':
      body = html ? htmlStatus('loading') : (
        <StatePanel icon={LoaderCircle} tone="neutral" title={t(K('loading'))} />
      );
      break;
    case 'access':
      body = restored
        ? <StatePanel icon={Info} tone="neutral" title={t(K('htmlRestored'))} />
        : <StatePanel icon={ACCESS_COPY[state.reason].icon} tone={ACCESS_COPY[state.reason].tone} title={t(K(state.reason))} />;
      break;
    case 'html': {
      const { attempt: file, visible } = state;
      body = (
        <>
          {!visible && htmlStatus('loading')}
          <AttachmentHtmlView
            attempt={file}
            title={t(K('previewRegion'), { name: attachment.display_name })}
            visible={visible}
            onEscape={(pressedAt) => display.onFrameEscape(pressedAt, onClose)}
            onResult={(isolated) => {
              if (file.signal.aborted || generation.current !== viewGeneration) return;
              if (visible && !isolated) titleRef.current?.focus({ preventScroll: true });
              settle(viewGeneration, isolated && file.text
                ? { ...state, visible: true }
                : { kind: 'htmlUnavailable', isolated, reason: file.reason, bytes: file.bytes });
            }}
          />
        </>
      );
      break;
    }
    case 'htmlUnavailable':
    case 'failed':
      body = htmlEmpty ? htmlStatus('empty') : html ? (
        <div className="attachment-html-state text-body text-text-primary m-auto flex max-w-lg items-start gap-3 px-5 py-7">
          <CircleAlert className="text-attention-text mt-px size-5 shrink-0" aria-hidden="true" />
          <div className="text-pretty">
            {state.kind === 'failed' ? (
              <>
                <p>{t(K('htmlFailed'))}</p>
                <Button className="mt-4 min-h-11" onClick={retry}>{t(K('htmlRetry'))}</Button>
              </>
            ) : htmlReasons.map((reason, index) => <p key={reason} className={index ? 'mt-2' : undefined}>{reason}</p>)}
          </div>
        </div>
      ) : (
        <StatePanel icon={TriangleAlert} tone="bad" title={t(K('failedTitle'))} detail={t(K('failedDetail'))}>
          {retryPreview}
        </StatePanel>
      );
      break;
    case 'notice': {
      const copy = NOTICE_COPY[state.notice];
      body = (
        <StatePanel icon={copy.icon} tone={copy.tone} title={t(K(copy.title))} detail={copy.detail ? t(K(copy.detail)) : undefined}>
          {copy.retry && retryPreview}
        </StatePanel>
      );
      break;
    }
    case 'empty':
      body = <StatePanel icon={Info} tone="neutral" title={t(K('empty'))} />;
      break;
    case 'markdown': {
      const text = state.text;
      body = (
        <div className="px-4 py-6 sm:px-8">
          <Markdown
            attachmentDocument
            body={text}
            highlight={state.highlight}
            maxNodes={PREVIEW_BUDGETS.markdownNodes}
            onBudgetExceeded={() => settle(viewGeneration, markdownAsText(text, 'markdownNodes'))}
            mermaidLoadingLabel={t('common.mermaidLoading')}
            remoteImageLabel={t(K('remoteImage'))}
            externalLinkLabel={t(K('externalLink'))}
          />
        </div>
      );
      break;
    }
    case 'text':
      body = (
        <>
          {state.partial && (
            <div className="bg-surface-overlay sticky top-0 z-10 px-4 pt-3 sm:px-6">
              <div className="border-info bg-info-soft text-body-sm text-text-primary flex gap-2 rounded-md border px-3 py-2">
                <Info aria-hidden="true" className="text-info mt-0.5 size-4 shrink-0" />
                <div>
                  <p className="font-semibold">{t(K('partialTitle'))}</p>
                  <p>{t(K('partialDetail'), { limit: t(K(`limit.${state.partial}`)) })}</p>
                </div>
              </div>
            </div>
          )}
          <SourceText text={state.text} lineCount={state.lineCount} name={attachment.display_name} />
        </>
      );
      break;
    case 'image':
      body = (
        <ImagePreview
          url={state.url}
          svg={state.svg}
          name={attachment.display_name}
          onTooComplex={() => settle(viewGeneration, { kind: 'notice', notice: 'tooComplex' })}
          onDecodeFailed={() => settle(viewGeneration, { kind: 'notice', notice: 'decode' })}
          onDimensions={(width, height) => { if (generation.current === viewGeneration) setDimensions({ width, height }); }}
        />
      );
      break;
    case 'pdf':
      body = (
        <Suspense fallback={<StatePanel icon={LoaderCircle} tone="neutral" title={t(K('loading'))} />}>
          <AttachmentPdfView
            data={state.data}
            labels={pdfLabels}
            onReady={() => undefined}
            onFailure={(failure: PdfFailure) => settle(viewGeneration, {
              kind: 'notice',
              notice: failure === 'password' ? 'passwordPdf' : failure === 'tooComplex' ? 'tooComplex' : 'decode',
            })}
          />
        </Suspense>
      );
      break;
    case 'preparing':
      body = <StatePanel icon={LoaderCircle} tone="neutral" title={t(K('media.preparing'))} />;
      break;
    case 'streamFailed':
      body = (
        <StatePanel icon={TriangleAlert} tone={state.reason === 'busy' ? 'warn' : 'neutral'} title={t(K('stream.unavailableTitle'))} detail={t(K(`stream.${state.reason}`))}>
          {streamReasonRetryable(state.reason) && (
            <Button variant="outline" className={touch} onClick={retry}>
              <RotateCcw aria-hidden="true" />
              {t(K('tryAgain'))}
            </Button>
          )}
        </StatePanel>
      );
      break;
    case 'stream':
      body = (
        <div className="flex flex-1 flex-col items-center justify-center gap-3 p-4 sm:p-6">
          <p className="text-body-sm text-text-secondary">{t(K('mediaHint'))}</p>
          <StreamMediaPreview
            media={state.media}
            video={state.video}
            mime={state.mime}
            onFailure={(next) => settle(viewGeneration, next)}
            onRefused={(reason) => { if (mounted.current && generation.current === viewGeneration) refuseAccess(reason); }}
          />
        </div>
      );
      break;
    case 'media':
      body = (
        <div className="flex flex-1 flex-col items-center justify-center gap-3 p-4 sm:p-6">
          <p className="text-body-sm text-text-secondary">{t(K('mediaHint'))}</p>
          <MediaPreview
            url={state.url}
            video={state.video}
            mime={state.mime}
            onFailure={(next) => settle(viewGeneration, next)}
          />
        </div>
      );
      break;
  }

  const dlReason = access && !html ? t(K(`dlUnavailable.${access}`)) : null;
  const reading = (html && !access) || state.kind === 'markdown' || state.kind === 'text';

  return (
    <DialogPortal>
      {/* Prevent the browser from blurring the focused control even when dismissal is blocked. */}
      <DialogOverlay onMouseDown={(event) => event.preventDefault()} />
      <DialogSurface
        ref={surfaceRef}
        aria-modal="true"
        data-window-full={display.windowMode || undefined}
        onEscapeKeyDown={display.onEscapeKeyDown}
        onKeyDownCapture={onSurfaceKeyDown}
        className="attachment-viewer bg-surface-overlay border-border-default shadow-pasture-lg overflow-hidden overscroll-contain sm:rounded-lg sm:border focus:outline-none"
        onOpenAutoFocus={(event) => {
          event.preventDefault();
          titleRef.current?.focus();
        }}
        onCloseAutoFocus={(event) => {
          const opener = openerRef.current;
          if (opener instanceof HTMLElement && opener.isConnected) {
            event.preventDefault();
            opener.focus({ preventScroll: true });
          }
        }}
        // The backdrop never dismisses (spec: no backdrop-click dismissal).
        onPointerDownOutside={(event) => event.preventDefault()}
        onInteractOutside={(event) => event.preventDefault()}
      >
        <DialogTitle className="sr-only">
          {showMetadata ? t(K('dialogName'), { name: attachment.display_name }) : t(K('genericTitle'))}
        </DialogTitle>
        <DialogDescription className="sr-only">
          {showMetadata ? `${typeLabel} · ${sizeLabel}` : ''}
          {html && !access && ` · ${t(K('htmlNotice'))}`}
        </DialogDescription>

        <header className="border-border-subtle shrink-0 border-b pt-3 pr-3 pb-2.5 pl-5">
          {/* THR-413 v2: two rows at every width. Row 1 = middle-truncated
              title + mode + Download + Close (Download and Close collapse to icons
              under 640 px). Row 2 = scope (private files only) · type · size
              · Details. DOM order equals focus order. */}
          <div className="attachment-viewer-header">
            <ViewerTitle title={title} titleRef={titleRef} />
            <div data-area="actions" className="flex items-center gap-1">
              {canExpand && (
                <Button
                  variant="outline"
                  ref={modeRef}
                  className="attachment-mode hover:bg-surface-hover min-h-11 min-w-11"
                  onClick={display.toggle}
                  data-expanded={display.expanded || undefined}
                >
                  {display.expanded ? <Minimize aria-hidden="true" /> : <Maximize aria-hidden="true" />}
                  <span>{t(K(display.expanded ? 'exitFullscreen' : 'fullscreen'))}</span>
                </Button>
              )}
              {!(html && access) && (
                <Button
                  variant="outline"
                  className="min-h-11 min-w-11"
                  onClick={onDownload}
                  disabled={access !== null || checkingAccess || transferActive}
                  loading={download === 'starting' || transferSnap?.state === 'preparing'}
                  aria-label={t(K('download'))}
                >
                  <Download aria-hidden="true" />
                  <span className="hidden sm:inline">{t(K('download'))}</span>
                </Button>
              )}
              <DialogClose asChild>
                <Button variant="ghost" className="min-h-11 min-w-11" aria-label={t(K('close'))}>
                  <X aria-hidden="true" />
                  <span className="hidden sm:inline">{t(K('close'))}</span>
                </Button>
              </DialogClose>
            </div>
            <div data-area="meta" className="text-caption text-text-secondary flex min-w-0 flex-wrap items-center gap-x-1.5">
              {showMetadata && (
                <>
                  {attachment.thread_attachment_id && (
                    <>
                      <span data-testid="attachment-viewer-private">{t('threads.attachment.scope.private')}</span>
                      <span aria-hidden="true">·</span>
                    </>
                  )}
                  <span>{attachmentTypeLabel(t, attachment.display_name)}</span>
                  {shortSize && (
                    <>
                      <span aria-hidden="true">·</span>
                      <span>{shortSize}</span>
                    </>
                  )}
                  {dimensions && (
                    <>
                      <span aria-hidden="true">·</span>
                      <span>{t(K('dimensions'), { width: formatCountFor(locale, dimensions.width), height: formatCountFor(locale, dimensions.height) })}</span>
                    </>
                  )}
                  <span aria-hidden="true">·</span>
                </>
              )}
              <button
                type="button"
                className="text-accent-text focus-visible:ring-ring inline-flex min-h-6 items-center gap-0.5 rounded-sm hover:underline focus-visible:ring-2 focus-visible:outline-none"
                aria-expanded={helpOpen}
                aria-controls={helpId}
                onClick={() => setHelpOpen((open) => !open)}
              >
                {t(K('details'))}
                <ChevronDown className={`h-3.5 w-3.5 transition-transform motion-reduce:transition-none ${helpOpen ? 'rotate-180' : ''}`} aria-hidden="true" />
              </button>
            </div>
          </div>
          {html && !access && (
            <div className="attachment-html-notice text-body-sm text-text-primary mt-1.5 mr-2 mb-0.5 flex items-start gap-2 sm:mt-2">
              <Info aria-hidden="true" className="text-accent-text mt-0.5 size-4 shrink-0" />
              <p>{t(K('htmlNotice'))}</p>
            </div>
          )}
          {dlReason && <p className="text-caption text-text-secondary mt-1">{dlReason}</p>}
          {/* Under a refusal only the incomplete-file guidance stays (delete and download again). */}
          {streamed && transfer && (!access || transferSnap?.state === 'interrupted') && (
            <TransferStatus download={transfer} onRetry={access || checkingAccess ? undefined : onDownload} />
          )}
          {!streamed && (download === 'started' || download === 'failed' || download === 'starting') && !access && (
            <p className={`text-caption mt-2 ${download === 'failed' ? 'text-danger' : 'text-text-secondary'}`}>
              {download === 'starting' ? t(K('dlStarting')) : download === 'started' ? t(K('dlStarted')) : t(K('dlFailed'))}
            </p>
          )}
        </header>

        {/* THR-417: retention notice for Shared Artifacts only. Hidden under
            sign-in/denied refusals like the rest of the file's metadata. */}
        {showMetadata && !attachment.thread_attachment_id && attachment.artifact_name && (
          <SharedArtifactLifecycle
            slug={slug}
            name={attachment.artifact_name}
            sourceGone={access === 'expired' || access === 'deleted'}
            onRestored={onRestored}
          />
        )}

        {helpOpen && (
          <section id={helpId} className="attachment-viewer-details border-border-subtle bg-surface-sunken shrink-0 overflow-auto border-b px-5 py-3">
            <h2 className="text-body-sm text-text-primary mb-2 font-semibold">{t(K('detailsTitle'))}</h2>
            {showMetadata && (
              <dl className="attachment-viewer-facts text-body-sm mb-3 grid gap-x-4 gap-y-1">
                <dt className="text-text-secondary">{t('threads.uploadQueue.details.fullName')}</dt>
                <dd className="text-text-primary wrap-anywhere">{attachment.display_name}</dd>
                <dt className="text-text-secondary">{t('threads.uploadQueue.details.size')}</dt>
                <dd className="text-text-primary">{sizeLabel}</dd>
                <dt className="text-text-secondary">{t('threads.uploadQueue.details.type')}</dt>
                <dd className="text-text-primary font-mono wrap-anywhere">{typeLabel}</dd>
                <dt className="text-text-secondary">{t(K('access'))}</dt>
                <dd className="text-text-primary">
                  {attachment.thread_attachment_id ? t('threads.attachment.scope.private') : t('threads.attachment.scope.shared')}
                </dd>
              </dl>
            )}
            <h3 className="text-body-sm text-text-primary mb-1 font-semibold">{t(K('formats'))}</h3>
            <p className="text-body-sm text-text-secondary">{t(K('formatsBody'))}</p>
          </section>
        )}
        {!helpOpen && <span id={helpId} hidden />}

        {/* The reading scroller itself is the focusable, named preview region
            for documents, so Tab reaches it and PageDown/arrows scroll it even
            when the document has no links (F6 / D8). */}
        <div
          className="focus-visible:ring-ring flex min-h-0 flex-1 flex-col overflow-auto focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-inset"
          role={reading ? 'region' : undefined}
          aria-label={reading ? t(K('previewRegion'), { name: attachment.display_name }) : undefined}
          tabIndex={reading ? 0 : undefined}
        >
          {body}
          {/* Tab from inside a frame never reaches the dialog's key handler.
              Catch forward traversal before the outer trap returns to the
              region. Reverse wrap from the first control goes to the region. */}
          {state.kind === 'html' && state.visible && (
            <span
              className="sr-only"
              tabIndex={0}
              onFocus={(event) => {
                const fromHeader = event.relatedTarget === modeRef.current || event.relatedTarget === titleRef.current;
                const target = fromHeader ? event.currentTarget.parentElement : modeRef.current;
                target?.focus({ preventScroll: true });
              }}
            />
          )}
        </div>

        <div className="sr-only" aria-live="polite" aria-atomic="true">{polite}</div>
        <div className="sr-only" aria-live="assertive" aria-atomic="true">{assertive}</div>
      </DialogSurface>
    </DialogPortal>
  );
}
