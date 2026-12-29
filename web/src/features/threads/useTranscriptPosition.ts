import { useLayoutEffect, useRef } from 'react';

/** The inner transcript reflows independently of the inbox and properties pane. */
export function useTranscriptPosition(scope: string, populated: boolean) {
  const viewport = useRef<HTMLDivElement>(null);
  const spacer = useRef<HTMLDivElement>(null);

  useLayoutEffect(() => {
    const pane = viewport.current;
    const tail = spacer.current;
    const rows = tail?.parentElement?.children;
    if (!pane || !tail || !rows || !populated) return;

    let width = pane.clientWidth;
    let height = pane.clientHeight;
    let expected = -1;
    let anchor: { row: Element; offset: number } | 'bottom' | null = null;

    const remember = (): void => {
      if (pane.scrollTop === expected) return;
      // Ignore the browser clamping the old offset before the resize callback.
      if (width !== pane.clientWidth || height !== pane.clientHeight) return;
      expected = pane.scrollTop;
      const remaining = pane.scrollHeight - height - expected;
      if (remaining >= tail.offsetHeight) tail.style.height = '';
      if (expected === 0 || remaining <= 1) {
        // A fitting transcript is already at the end, even before its first scroll.
        anchor = expected === 0 && remaining > 0 ? null : 'bottom';
        return;
      }
      const top = pane.getBoundingClientRect().top;
      // The loaded history may span many pages. Find the first visible turn
      // once per user scroll, then measure only that same node during motion.
      let lo = 0;
      let hi = rows.length - 1;
      while (lo < hi) {
        const mid = (lo + hi) >>> 1;
        if (rows[mid].getBoundingClientRect().bottom <= top) lo = mid + 1;
        else hi = mid;
      }
      const row = rows[lo];
      anchor = { row, offset: row.getBoundingClientRect().top - top };
    };

    const observer = new ResizeObserver(() => {
      if (width === pane.clientWidth && height === pane.clientHeight) return;
      width = pane.clientWidth;
      height = pane.clientHeight;
      if (pane.hasAttribute('data-viewer-range')) return;
      tail.style.height = '';
      if (anchor === 'bottom') {
        pane.scrollTop = pane.scrollHeight;
      } else if (anchor && pane.contains(anchor.row)) {
        const rect = anchor.row.getBoundingClientRect();
        // Only reveal the last line if reflow would hide the entire turn.
        // Keep the original offset for the return trip.
        const offset = rect.height + anchor.offset <= 0 ? Math.min(0, 20 - rect.height) : anchor.offset;
        const y = pane.scrollTop + rect.top - pane.getBoundingClientRect().top - offset;
        // A shorter transcript can otherwise clamp the last few turns.
        const extra = Math.ceil(y + height - pane.scrollHeight);
        if (extra > 0) tail.style.height = `${extra}px`;
        pane.scrollTop = y;
      }
      expected = pane.scrollTop;
    });
    remember();
    pane.addEventListener('scroll', remember);
    observer.observe(pane);
    return () => {
      pane.removeEventListener('scroll', remember);
      observer.disconnect();
      tail.style.height = '';
    };
  }, [scope, populated]);

  return { viewport, spacer };
}
