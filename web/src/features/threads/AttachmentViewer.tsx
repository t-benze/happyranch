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
 */
import { lazy, Suspense, useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  Ban,
  CircleHelp,
  Download,
  FileQuestion,
  FileX,
  Info,
  KeyRound,
  LoaderCircle,
  LogIn,
  RotateCcw,
  Scan,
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
  boundText,
  decodeText,
  fetchBudget,
  PREVIEW_BUDGETS,
  previewFamily,
  renderMimeType,
  type AccessFailure,
  type PartialLimit,
  type PreviewFamily,
} from '@/lib/attachmentPreview';
import { formatAttachmentSizeFor, formatCountFor, type MessageKey } from '@/lib/i18n';
import { useTranslation } from '@/hooks/i18n';
import type { AttachmentPdfLabels, PdfFailure } from './AttachmentPdfView';
import './attachmentViewer.css';

const AttachmentPdfView = lazy(() => import('./AttachmentPdfView'));

type Notice = 'unsupported' | 'tooLarge' | 'tooComplex' | 'codec' | 'decode' | 'notText' | 'passwordPdf';

type ViewState =
  | { kind: 'loading' }
  | { kind: 'access'; reason: AccessFailure }
  | { kind: 'failed' }
  | { kind: 'notice'; notice: Notice }
  | { kind: 'empty' }
  | { kind: 'markdown'; text: string }
  | { kind: 'text'; text: string; lineCount: number; partial: PartialLimit | null }
  | { kind: 'image'; url: string; svg: boolean }
  | { kind: 'pdf'; data: Uint8Array }
  | { kind: 'media'; url: string; video: boolean };

type DownloadState = 'idle' | 'starting' | 'started' | 'failed';

const K = (key: string) => `threads.attachmentViewer.${key}` as MessageKey;

function fetchBytes(
  slug: string,
  threadId: string,
  attachment: ThreadAttachment,
  maxBytes: number,
  signal: AbortSignal,
) {
  return attachment.thread_attachment_id
    ? artifactsApi.fetchThreadAttachmentBlob(slug, threadId, attachment.thread_attachment_id, { maxBytes, signal })
    : artifactsApi.fetchArtifactBlob(slug, attachment.artifact_name, { maxBytes, signal });
}

/** Resolve the preview for one attachment. Object URLs are pushed to `urls`. */
async function loadPreview(
  slug: string,
  threadId: string,
  attachment: ThreadAttachment,
  family: PreviewFamily,
  signal: AbortSignal,
  urls: string[],
): Promise<ViewState> {
  const budget = fetchBudget(family);
  const declared = attachment.size_bytes;
  // Unsupported, or known to exceed the budget: probe access with a zero-byte
  // read (the body is never consumed) so a denial still wins over the fallback.
  const knownOver = budget !== null && typeof declared === 'number' && declared > budget
    && family !== 'markdown' && family !== 'text' && family !== 'html';
  let fetched;
  try {
    fetched = await fetchBytes(slug, threadId, attachment, budget === null || knownOver ? 0 : budget, signal);
  } catch (error) {
    if (signal.aborted) throw error;
    const reason = accessFailureOf(error);
    return reason ? { kind: 'access', reason } : { kind: 'failed' };
  }
  if (budget === null) return { kind: 'notice', notice: 'unsupported' };
  if (knownOver) return { kind: 'notice', notice: 'tooLarge' };
  const { blob, truncated } = fetched;

  switch (family) {
    case 'markdown':
    case 'text':
    case 'html': {
      if (blob.size === 0 && !truncated) return { kind: 'empty' };
      const text = decodeText(new Uint8Array(await blob.arrayBuffer()), truncated);
      if (text === null) return { kind: 'notice', notice: 'notText' };
      if (text.length === 0 && !truncated) return { kind: 'empty' };
      if (family === 'markdown' && !truncated && blob.size <= PREVIEW_BUDGETS.markdownBytes) {
        return { kind: 'markdown', text };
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
      const url = URL.createObjectURL(new Blob([blob], { type: renderMimeType(attachment.display_name, attachment.content_type, family) }));
      urls.push(url);
      return { kind: 'image', url, svg: family === 'svg' };
    }
    case 'pdf': {
      if (truncated) return { kind: 'notice', notice: 'tooLarge' };
      if (blob.size === 0) return { kind: 'notice', notice: 'decode' };
      return { kind: 'pdf', data: new Uint8Array(await blob.arrayBuffer()) };
    }
    case 'audio':
    case 'video': {
      if (truncated) return { kind: 'notice', notice: 'tooLarge' };
      if (blob.size === 0) return { kind: 'notice', notice: 'decode' };
      const url = URL.createObjectURL(new Blob([blob], { type: renderMimeType(attachment.display_name, attachment.content_type, family) }));
      urls.push(url);
      return { kind: 'media', url, video: family === 'video' };
    }
    default:
      return { kind: 'notice', notice: 'unsupported' };
  }
}

const NOTICE_COPY: Record<Notice, { title: string; detail?: string; icon: LucideIcon; tone: 'neutral' | 'bad' | 'warn'; retry?: boolean }> = {
  unsupported: { title: 'unsupported', icon: FileQuestion, tone: 'neutral' },
  tooLarge: { title: 'tooLargeTitle', detail: 'tooLargeDetail', icon: FileX, tone: 'neutral' },
  tooComplex: { title: 'tooComplexTitle', detail: 'tooComplexDetail', icon: FileX, tone: 'neutral' },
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
  name,
  onTooComplex,
  onDecodeFailed,
  onDimensions,
}: {
  url: string;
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
    setFitScale(Math.min(1, img.clientWidth / img.naturalWidth));
  }, []);

  useEffect(() => {
    const img = imgRef.current;
    if (!img) return;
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
          className="min-h-11 sm:min-h-0"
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
          className="min-h-11 sm:min-h-0"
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
          onLoad={(event) => {
            const img = event.currentTarget;
            if (img.naturalWidth * img.naturalHeight > PREVIEW_BUDGETS.imagePixels) {
              onTooComplex();
              return;
            }
            onDimensions(img.naturalWidth, img.naturalHeight);
            measure();
          }}
          onError={onDecodeFailed}
        />
      </div>
    </div>
  );
}

function SourceText({ text, lineCount, name }: { text: string; lineCount: number; name: string }): JSX.Element {
  const { t } = useTranslation();
  const gutter = useMemo(() => Array.from({ length: Math.max(1, lineCount) }, (_, i) => i + 1).join('\n'), [lineCount]);
  return (
    <div
      role="region"
      aria-label={t(K('previewRegion'), { name })}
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
  slug: string;
  threadId: string;
  onClose: () => void;
}

export function AttachmentViewer({ attachment, slug, threadId, onClose }: AttachmentViewerProps): JSX.Element {
  return (
    <Dialog open={attachment !== null} onOpenChange={(open) => { if (!open) onClose(); }}>
      {attachment && (
        <ViewerContent
          // A different attachment is a fresh viewer: state, fetch and URLs reset.
          key={attachment.thread_attachment_id ?? `artifact:${attachment.artifact_name}`}
          attachment={attachment}
          slug={slug}
          threadId={threadId}
        />
      )}
    </Dialog>
  );
}

function ViewerContent({ attachment, slug, threadId }: { attachment: ThreadAttachment; slug: string; threadId: string }): JSX.Element {
  const { t, locale } = useTranslation();
  const family = useMemo(() => previewFamily(attachment.display_name, attachment.content_type), [attachment]);
  const [state, setState] = useState<ViewState>({ kind: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const [download, setDownload] = useState<DownloadState>('idle');
  const [helpOpen, setHelpOpen] = useState(false);
  const [dimensions, setDimensions] = useState<{ width: number; height: number } | null>(null);
  const titleRef = useRef<HTMLParagraphElement>(null);
  const openerRef = useRef<Element | null>(typeof document === 'undefined' ? null : document.activeElement);
  const helpId = useId();
  const mounted = useRef(true);
  useEffect(() => () => { mounted.current = false; }, []);

  useEffect(() => {
    const controller = new AbortController();
    const urls: string[] = [];
    let live = true;
    setState({ kind: 'loading' });
    setDimensions(null);
    loadPreview(slug, threadId, attachment, family, controller.signal, urls).then(
      (next) => { if (live) setState(next); },
      () => { if (live && !controller.signal.aborted) setState({ kind: 'failed' }); },
    );
    return () => {
      live = false;
      controller.abort();
      for (const url of urls) URL.revokeObjectURL(url);
    };
  }, [slug, threadId, attachment, family, attempt]);

  const access = state.kind === 'access' ? state.reason : null;
  const showMetadata = access !== 'signIn' && access !== 'denied';
  const retry = () => setAttempt((n) => n + 1);

  const onDownload = () => {
    if (download === 'starting') return;
    setDownload('starting');
    const run = attachment.thread_attachment_id
      ? artifactsApi.downloadThreadAttachment(slug, threadId, attachment.thread_attachment_id, attachment.display_name)
      : artifactsApi.downloadArtifact(slug, attachment.artifact_name);
    run.then(
      () => { if (mounted.current) setDownload('started'); },
      (error: unknown) => {
        if (!mounted.current) return;
        const reason = accessFailureOf(error);
        // A returned access/lifecycle result wins: it becomes the viewer state.
        if (reason) setState({ kind: 'access', reason });
        setDownload('failed');
      },
    );
  };

  // Live announcements: polite for progress/ready, assertive for actionable errors.
  let polite = '';
  let assertive = '';
  if (state.kind === 'loading') polite = t(K('loading'));
  else if (state.kind === 'empty') polite = t(K('empty'));
  else if (state.kind === 'text' && state.partial) polite = t(K('partialTitle'));
  else if (state.kind === 'media') polite = t(K('mediaHint'));
  else if (state.kind === 'markdown' || state.kind === 'text' || state.kind === 'image' || state.kind === 'pdf') polite = t(K('ready'));
  else if (state.kind === 'failed') assertive = t(K('failedTitle'));
  else if (state.kind === 'access') assertive = t(K(access ?? 'missing'));
  else if (state.kind === 'notice') assertive = t(K(NOTICE_COPY[state.notice].title));
  if (download === 'starting') polite = t(K('dlStarting'));
  if (download === 'started') polite = t(K('dlStarted'));
  if (download === 'failed' && !access) assertive = t(K('dlFailed'));

  const typeLabel = attachment.content_type?.trim() || t(K('typeUnknown'));
  const sizeLabel = typeof attachment.size_bytes === 'number' && attachment.size_bytes >= 0
    ? `${formatAttachmentSizeFor(locale, attachment.size_bytes)} · ${t(K('bytes'), { count: formatCountFor(locale, attachment.size_bytes) })}`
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

  const retryPreview = (
    <Button variant="outline" className={touch} onClick={retry}>
      <RotateCcw aria-hidden="true" />
      {t(K('retryPreview'))}
    </Button>
  );

  let body: React.ReactNode;
  switch (state.kind) {
    case 'loading':
      body = (
        <StatePanel icon={LoaderCircle} tone="neutral" title={t(K('loading'))} />
      );
      break;
    case 'access':
      body = <StatePanel icon={ACCESS_COPY[state.reason].icon} tone={ACCESS_COPY[state.reason].tone} title={t(K(state.reason))} />;
      break;
    case 'failed':
      body = (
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
    case 'markdown':
      body = (
        <div
          role="region"
          aria-label={t(K('previewRegion'), { name: attachment.display_name })}
          className="px-4 py-6 sm:px-8"
        >
          <Markdown
            attachmentDocument
            body={state.text}
            mermaidLoadingLabel={t('common.mermaidLoading')}
            remoteImageLabel={t(K('remoteImage'))}
            externalLinkLabel={t(K('externalLink'))}
          />
        </div>
      );
      break;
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
          name={attachment.display_name}
          onTooComplex={() => setState({ kind: 'notice', notice: 'tooComplex' })}
          onDecodeFailed={() => setState({ kind: 'notice', notice: 'decode' })}
          onDimensions={(width, height) => setDimensions({ width, height })}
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
            onFailure={(failure: PdfFailure) => setState({
              kind: 'notice',
              notice: failure === 'password' ? 'passwordPdf' : failure === 'tooComplex' ? 'tooComplex' : 'decode',
            })}
          />
        </Suspense>
      );
      break;
    case 'media':
      body = (
        <div className="flex flex-1 flex-col items-center justify-center gap-3 p-4 sm:p-6">
          <p className="text-body-sm text-text-secondary">{t(K('mediaHint'))}</p>
          {state.video ? (
            <div className="bg-surface-sunken aspect-video w-full max-w-4xl">
              <video
                src={state.url}
                controls
                preload="metadata"
                playsInline
                className="size-full object-contain"
                onError={() => setState({ kind: 'notice', notice: 'codec' })}
              />
            </div>
          ) : (
            <audio
              src={state.url}
              controls
              preload="metadata"
              className="w-full max-w-xl"
              onError={() => setState({ kind: 'notice', notice: 'codec' })}
            />
          )}
        </div>
      );
      break;
  }

  const dlReason = access ? t(K(`dlUnavailable.${access}`)) : null;

  return (
    <DialogPortal>
      <DialogOverlay />
      <DialogSurface
        aria-modal="true"
        className="attachment-viewer bg-surface-overlay border-border-default shadow-pasture-lg sm:rounded-lg sm:border focus:outline-none"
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
        <DialogDescription className="sr-only">{showMetadata ? `${typeLabel} · ${sizeLabel}` : ''}</DialogDescription>

        <header className="border-border-subtle shrink-0 border-b px-4 py-3 sm:px-6 sm:py-4">
          <div className="attachment-viewer-header">
            <p
              ref={titleRef}
              tabIndex={-1}
              data-area="title"
              className="text-body text-text-primary focus-visible:ring-ring wrap-anywhere rounded-sm font-semibold focus:outline-none focus-visible:ring-2 sm:line-clamp-3"
              title={title}
            >
              {title}
            </p>
            {showMetadata ? (
              <p data-area="meta" className="text-caption text-text-secondary flex flex-wrap items-baseline gap-x-1.5">
                <span className="font-mono">{typeLabel}</span>
                <span aria-hidden="true">·</span>
                <span>{sizeLabel}</span>
                {dimensions && (
                  <>
                    <span aria-hidden="true">·</span>
                    <span>{t(K('dimensions'), { width: formatCountFor(locale, dimensions.width), height: formatCountFor(locale, dimensions.height) })}</span>
                  </>
                )}
              </p>
            ) : (
              <span data-area="meta" />
            )}
            <div data-area="actions" className="flex flex-wrap items-center gap-2">
              <Button
                variant="outline"
                className={touch}
                onClick={onDownload}
                disabled={access !== null}
                loading={download === 'starting'}
              >
                <Download aria-hidden="true" />
                {t(K('download'))}
              </Button>
              {dlReason && <span className="text-caption text-text-secondary">{dlReason}</span>}
              <Button
                variant="ghost"
                className={touch}
                aria-expanded={helpOpen}
                aria-controls={helpId}
                onClick={() => setHelpOpen((open) => !open)}
              >
                <CircleHelp aria-hidden="true" />
                {t(K('formats'))}
              </Button>
            </div>
            <DialogClose asChild>
              <Button data-area="close" variant="ghost" className="min-h-11 min-w-11 sm:min-h-0 sm:min-w-0" aria-label={t(K('close'))}>
                <X aria-hidden="true" />
                <span className="hidden sm:inline">{t(K('close'))}</span>
              </Button>
            </DialogClose>
          </div>
          {(download === 'started' || download === 'failed' || download === 'starting') && !access && (
            <p className={`text-caption mt-2 ${download === 'failed' ? 'text-danger' : 'text-text-secondary'}`}>
              {download === 'starting' ? t(K('dlStarting')) : download === 'started' ? t(K('dlStarted')) : t(K('dlFailed'))}
            </p>
          )}
        </header>

        {helpOpen && (
          <section id={helpId} className="border-border-subtle bg-surface-sunken shrink-0 overflow-auto border-b px-4 py-3 sm:max-h-64 sm:px-6">
            <h2 className="text-body-sm text-text-primary mb-2 font-semibold">{t(K('formats'))}</h2>
            <dl className="text-body-sm grid gap-x-8 gap-y-2 sm:grid-cols-2">
              {(['documents', 'images', 'pdf', 'media', 'downloadOnly', 'large'] as const).map((group) => (
                <div key={group}>
                  <dt className="text-text-primary font-semibold">{t(K(`help.${group}.title`))}</dt>
                  <dd className="text-text-secondary">{t(K(`help.${group}.body`))}</dd>
                </div>
              ))}
            </dl>
          </section>
        )}
        {!helpOpen && <span id={helpId} hidden />}

        <div className="flex min-h-0 flex-1 flex-col overflow-auto">{body}</div>

        <div className="sr-only" aria-live="polite" aria-atomic="true">{polite}</div>
        <div className="sr-only" aria-live="assertive" aria-atomic="true">{assertive}</div>
      </DialogSurface>
    </DialogPortal>
  );
}
