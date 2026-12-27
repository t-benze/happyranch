/**
 * Paged, zoomable PDF preview for the thread attachment viewer (THR-413).
 *
 * Lazy-loaded (React.lazy) so pdfjs-dist never enters the main bundle. The
 * pdf.js worker is the bundled `pdf.worker.min.mjs` asset served from the
 * app's own origin — no CDN or remote load. Documents are opened from bytes
 * already fetched through the authenticated attachment route; pdf.js fetches
 * nothing itself (no range/stream/auto-fetch, no cMap/font/wasm URLs). The
 * loading task's destroy() on unmount tears down the document and worker.
 * Only the current page is rendered, to a canvas: no text/annotation layer,
 * so links and scripts inside the PDF are inert.
 */
import { useEffect, useRef, useState } from 'react';
import { ChevronLeft, ChevronRight, Scan, ZoomIn, ZoomOut } from 'lucide-react';
import { GlobalWorkerOptions, getDocument, PasswordException, type PDFDocumentProxy, type RenderTask } from 'pdfjs-dist';
import workerUrl from 'pdfjs-dist/build/pdf.worker.min.mjs?url';
import { Button } from '@/design-system/primitives/Button';
import { PREVIEW_BUDGETS } from '@/lib/attachmentPreview';
import { clearViewerRange } from './useViewerFullscreen';

GlobalWorkerOptions.workerSrc = workerUrl;

export type PdfFailure = 'password' | 'decode' | 'tooComplex';

export interface AttachmentPdfLabels {
  prevPage: string;
  nextPage: string;
  pageOf: (page: number, total: number) => string;
  zoomIn: string;
  zoomOut: string;
  zoomLevel: (percent: number) => string;
  fit: string;
  region: string;
}

const ZOOM_STEPS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3];

export default function AttachmentPdfView({
  data,
  labels,
  onFailure,
  onReady,
}: {
  data: Uint8Array;
  labels: AttachmentPdfLabels;
  onFailure: (failure: PdfFailure) => void;
  onReady: () => void;
}): JSX.Element {
  const [doc, setDoc] = useState<PDFDocumentProxy | null>(null);
  const [page, setPage] = useState(1);
  // 'fit' = fit the page width to the stage; a number = CSS-pixel scale.
  const [zoom, setZoom] = useState<'fit' | number>('fit');
  const [shownScale, setShownScale] = useState(1);
  const stageRef = useRef<HTMLDivElement>(null);
  const [fitWidth, setFitWidth] = useState(0);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const failureRef = useRef(onFailure);
  failureRef.current = onFailure;
  const readyRef = useRef(onReady);
  readyRef.current = onReady;

  useEffect(() => {
    let cancelled = false;
    const task = getDocument({
      // pdf.js transfers (detaches) the buffer it is given; keep ours intact.
      data: data.slice(),
      disableAutoFetch: true,
      disableStream: true,
      disableRange: true,
      enableXfa: false,
      useSystemFonts: false,
      stopAtErrors: false,
      useWasm: false,
    });
    task.promise.then(
      (loaded) => {
        if (cancelled) return;
        setDoc(loaded);
        readyRef.current();
      },
      (error: unknown) => {
        if (cancelled) return;
        failureRef.current(error instanceof PasswordException ? 'password' : 'decode');
      },
    );
    return () => {
      cancelled = true;
      void task.destroy();
    };
  }, [data]);

  useEffect(() => {
    const stage = stageRef.current;
    if (!stage || zoom !== 'fit') return;
    const observer = new ResizeObserver(([entry]) => setFitWidth(entry.contentRect.width));
    observer.observe(stage);
    return () => observer.disconnect();
  }, [zoom]);

  useEffect(() => {
    if (!doc) return undefined;
    let cancelled = false;
    let renderTask: RenderTask | null = null;
    void (async () => {
      try {
        const pdfPage = await doc.getPage(page);
        if (cancelled) return;
        const base = pdfPage.getViewport({ scale: 1 });
        const stageWidth = Math.max(160, fitWidth || (stageRef.current?.clientWidth ?? base.width) - 32);
        let scale = zoom === 'fit' ? stageWidth / base.width : zoom;
        const ratio = window.devicePixelRatio || 1;
        // At most 16,000,000 rendered pixels per page (spec budget).
        const pixels = base.width * base.height * scale * scale * ratio * ratio;
        if (pixels > PREVIEW_BUDGETS.pdfPagePixels) {
          scale *= Math.sqrt(PREVIEW_BUDGETS.pdfPagePixels / pixels);
        }
        const viewport = pdfPage.getViewport({ scale: scale * ratio });
        const canvas = canvasRef.current;
        if (!canvas) return;
        canvas.width = Math.floor(viewport.width);
        canvas.height = Math.floor(viewport.height);
        canvas.style.width = `${Math.floor(viewport.width / ratio)}px`;
        canvas.style.height = `${Math.floor(viewport.height / ratio)}px`;
        setShownScale(scale);
        renderTask = pdfPage.render({ canvas, viewport });
        await renderTask.promise;
      } catch (error) {
        if (cancelled) return;
        if ((error as { name?: string } | null)?.name === 'RenderingCancelledException') return;
        failureRef.current('decode');
      }
    })();
    return () => {
      cancelled = true;
      renderTask?.cancel();
    };
  }, [doc, page, zoom, fitWidth]);

  // A deliberate change of page or zoom establishes new scroll bounds.
  useEffect(() => {
    if (stageRef.current) clearViewerRange(stageRef.current);
  }, [page, zoom]);

  const total = doc?.numPages ?? 0;
  const percent = Math.round(shownScale * 100);
  const zoomBy = (direction: 1 | -1) => {
    const current = zoom === 'fit' ? shownScale : zoom;
    const next = direction > 0
      ? ZOOM_STEPS.find((step) => step > current + 0.01)
      : [...ZOOM_STEPS].reverse().find((step) => step < current - 0.01);
    if (next !== undefined) setZoom(next);
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="border-border-subtle flex shrink-0 flex-wrap items-center gap-1 border-b px-4 py-2">
        <Button
          variant="ghost"
          size="icon"
          className="min-h-11 min-w-11 sm:min-h-0 sm:min-w-0"
          aria-label={labels.prevPage}
          disabled={page <= 1}
          onClick={() => setPage((p) => Math.max(1, p - 1))}
        >
          <ChevronLeft aria-hidden="true" />
        </Button>
        <span className="text-body-sm text-text-primary px-1 tabular-nums">{total ? labels.pageOf(page, total) : ''}</span>
        <Button
          variant="ghost"
          size="icon"
          className="min-h-11 min-w-11 sm:min-h-0 sm:min-w-0"
          aria-label={labels.nextPage}
          disabled={!total || page >= total}
          onClick={() => setPage((p) => Math.min(total, p + 1))}
        >
          <ChevronRight aria-hidden="true" />
        </Button>
        <span aria-hidden="true" className="bg-border-subtle mx-2 h-5 w-px" />
        <Button
          variant="ghost"
          size="icon"
          className="min-h-11 min-w-11 sm:min-h-0 sm:min-w-0"
          aria-label={labels.zoomOut}
          onClick={() => zoomBy(-1)}
        >
          <ZoomOut aria-hidden="true" />
        </Button>
        <span className="text-body-sm text-text-secondary px-1 tabular-nums">{labels.zoomLevel(percent)}</span>
        <Button
          variant="ghost"
          size="icon"
          className="min-h-11 min-w-11 sm:min-h-0 sm:min-w-0"
          aria-label={labels.zoomIn}
          onClick={() => zoomBy(1)}
        >
          <ZoomIn aria-hidden="true" />
        </Button>
        <Button
          variant={zoom === 'fit' ? 'secondary' : 'ghost'}
          size="sm"
          className="min-h-11 min-w-11 sm:min-h-0 sm:min-w-0"
          aria-label={labels.fit}
          aria-pressed={zoom === 'fit'}
          onClick={() => setZoom('fit')}
        >
          <Scan aria-hidden="true" />
          <span className="hidden sm:inline">{labels.fit}</span>
        </Button>
      </div>
      <div
        ref={stageRef}
        role="region"
        aria-label={labels.region}
        tabIndex={0}
        className="bg-surface-sunken focus-visible:ring-ring min-h-0 flex-1 overflow-auto p-4 focus-visible:ring-2 focus-visible:outline-none"
      >
        <canvas ref={canvasRef} className="bg-surface-raised shadow-pasture-sm mx-auto block" />
      </div>
    </div>
  );
}
