import { useLayoutEffect, useRef } from 'react';

interface TranscriptState {
  slug?: string;
  threadId?: string;
  targetGeneration: string | null;
  viewerCurrent: boolean;
  localSendCount: number;
  count: number;
  inFlightKeys: readonly string[];
  rowCount: number;
  observeDraftMeasurements: (footer: Element, measured: () => void) => () => void;
}

type Anchor = 'top' | { row: Element; offset: number };

function firstVisible(rows: HTMLCollection, origin: number): Anchor {
  // Exclude the spacer. Search only when the reader moves, then measure
  // just the saved turn throughout a sidebar transition.
  let lo = 0;
  let hi = rows.length - 2;
  while (lo < hi) {
    const mid = (lo + hi) >>> 1;
    if (rows[mid].getBoundingClientRect().bottom <= origin) lo = mid + 1;
    else hi = mid;
  }
  const row = rows[lo];
  return { row, offset: row.getBoundingClientRect().top - origin };
}

/** Sole owner of the inner transcript. The properties rail and inbox scroll independently. */
export function useTranscriptPosition(state: TranscriptState) {
  const viewport = useRef<HTMLDivElement>(null);
  const content = useRef<HTMLDivElement>(null);
  const spacer = useRef<HTMLDivElement>(null);
  const owner = useRef<{
    current: () => boolean;
    update: (next: TranscriptState) => void;
    disconnect: () => void;
  }>();
  const { slug, threadId, targetGeneration, count } = state;
  const populated = count > 0;

  useLayoutEffect(() => () => {
    owner.current?.disconnect();
    owner.current = undefined;
  }, [slug, threadId, targetGeneration, populated]);

  // Check the actual ref bindings after each commit, even on same-ID returns.
  useLayoutEffect(() => {
    if (owner.current?.current()) {
      owner.current.update(state);
      return;
    }
    owner.current?.disconnect();
    owner.current = undefined;
    const pane = viewport.current;
    const inner = content.current;
    const tail = spacer.current;
    const list = tail?.parentElement;
    if (!populated || !pane || !inner || !tail || !list) return;

    const footer = pane.parentElement?.nextElementSibling;
    let live = true;
    const current = () => live && pane.isConnected && pane === viewport.current &&
      pane.parentElement?.nextElementSibling === footer &&
      inner === content.current && inner.parentElement === pane &&
      tail === spacer.current && list.parentElement === inner && list.lastElementChild === tail;

    let signals = state;
    let entry = true;
    let sent = false;
    let held = false;
    let frame: number | undefined;
    let expected = 0;
    let previousLayout = { end: 0, target: 0, width: 0, rowsHeight: 0, activityHeight: 0 };
    let activity = new Map<string, number>();
    let activityChanged = true;
    let anchor: Anchor | null = null;

    function cancelRelease() {
      if (frame !== undefined) cancelAnimationFrame(frame);
      frame = undefined;
    }

    function afterInput() {
      if (!current() || (!held && frame === undefined)) return;
      if (signals.viewerCurrent || pane?.hasAttribute('data-viewer-range')) return;
      cancelRelease();
      frame = requestAnimationFrame(() => {
        if (!current() || signals.viewerCurrent || pane?.hasAttribute('data-viewer-range')) {
          frame = undefined;
          return;
        }
        frame = requestAnimationFrame(() => {
          frame = undefined;
          reconcile();
        });
      });
    }

    const reconcile = (source?: Event | ResizeObserverEntry[] | MutationRecord[] | 'draft') => {
      if (!current()) return;
      if (signals.viewerCurrent || pane.hasAttribute('data-viewer-range')) {
        cancelRelease();
        held = true;
        return;
      }
      const top = Math.round(pane.scrollTop);
      const height = pane.clientHeight;
      const box = pane.getBoundingClientRect();
      const origin = box.top + pane.clientTop;
      const extra = tail.getBoundingClientRect().height;
      // The padded content includes receipts and activity. Neither the
      // spacer nor the viewer's out-of-flow corner is part of the real end.
      const paddedHeight = inner.getBoundingClientRect().height;
      const extent = paddedHeight - extra;
      const end = Math.max(0, Math.round(extent) - height);
      const clamped = top < expected && top === pane.scrollHeight - height;
      // Only the auto-grow measurement itself can explain a transient
      // clamp. The next pane movement counts even in the same frame.
      const draftClamp = source === 'draft' && top < expected;
      // Rounding up the spacer can expose a final pixel beyond the saved
      // target. Only count forward travel that the existing space covers
      // in full. Keep the physical top for clamps and input ordering.
      const position = extra > 0 && top > end && top > expected
        ? Math.min(top, Math.max(expected, Math.floor(paddedHeight) - height))
        : top;
      const moved = !entry && position !== expected && !clamped && !draftClamp;

      const deferred = held || frame !== undefined;
      if (entry || (sent && !deferred && !moved)) {
        anchor = null;
      } else if (moved) {
        // A follower can move partway through new content. Compare with
        // the last position observed, so even a short reversal pauses.
        // A downward wheel can stop at the rounded difference of the
        // fractional boxes, one pixel before the separately rounded end.
        // This borderless pane must have stable reach and no compensation.
        const reachedEdge = top > expected && end === previousLayout.end && !extra &&
          top === end - 1 && top === Math.round(extent - box.height);
        if (top === end || reachedEdge || (anchor === null && top > expected)) anchor = null;
        else anchor = position === 0 ? 'top' : firstVisible(list.children, origin - (top - position));
      } else if (anchor && anchor !== 'top' && anchor.row.parentElement !== list) {
        anchor = top === 0 ? 'top' : firstVisible(list.children, origin);
      }

      let target = end;
      if (anchor === 'top') target = 0;
      else if (anchor) {
        const rect = anchor.row.getBoundingClientRect();
        // Reveal the last line only on whole loss. Preserve the original
        // offset on the return trip, even when a sliver was visible.
        const offset = rect.height + anchor.offset <= 0 ? Math.min(0, 20 - rect.height) : anchor.offset;
        target = Math.max(0, Math.round(pane.scrollTop + rect.top - origin - offset));
      }
      // Measure the actual column, which can stay capped as the pane grows.
      const column = list.getBoundingClientRect();
      const last = list.children[signals.rowCount - 1];
      if (!last) return;
      const rowsHeight = last.getBoundingClientRect().bottom - column.top;
      const activityHeight = column.height - rowsHeight - extra;
      const resized = column.width !== previousLayout.width;
      let reflow = resized && rowsHeight < previousLayout.rowsHeight;
      // One caption can unwrap while a sibling starts, moves or disappears.
      // Compare only surviving replies. Reuse the measurements on scroll.
      if (resized || activityChanged || activityHeight !== previousLayout.activityHeight) {
        const heights = new Map<string, number>();
        for (const [i, key] of signals.inFlightKeys.entries()) {
          const row = list.children[signals.rowCount + i];
          if (!row || row === tail) return;
          const rowHeight = row.getBoundingClientRect().height;
          const before = activity.get(key);
          if (resized && before !== undefined && rowHeight < before) reflow = true;
          heights.set(key, rowHeight);
        }
        activity = heights;
        activityChanged = false;
      }
      // Auto-grow can temporarily clamp top below the settled end. Test
      // whether the real range contracted to or past the saved target,
      // even if a deferred release has already observed the displaced top.
      if (!moved && anchor && !extra && !reflow && target === previousLayout.target &&
          end < previousLayout.end && end <= target && target <= previousLayout.end) {
        anchor = null;
        target = end;
      }

      if (!current() || signals.viewerCurrent || pane.hasAttribute('data-viewer-range')) return;
      previousLayout = { end, target, width: column.width, rowsHeight, activityHeight };
      // Capture can clear the marker before the default scroll. Remember
      // each observation in order, but defer writes until input settles.
      if (deferred) {
        expected = top;
        if (moved) sent = false;
        if (held) afterInput();
        held = false;
        return;
      }

      const reach = target > end ? Math.ceil(target + height - extent) : 0;
      const size = reach ? `${reach}px` : '';
      if (tail.style.height !== size) tail.style.height = size;
      if (Math.round(pane.scrollTop) !== target) pane.scrollTop = target;
      expected = Math.round(pane.scrollTop);
      entry = false;
      sent = false;
    };

    // Account for pending movement before a native edit. Both native
    // and controlled edits report measurement before the next scroll.
    function beforeAutoGrow(event: Event) {
      if (event.target instanceof HTMLTextAreaElement) reconcile();
    }

    const stopDraft = footer && state.observeDraftMeasurements(footer, () => reconcile('draft'));
    const resize = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(reconcile);
    resize?.observe(pane);
    resize?.observe(inner);
    const range = new MutationObserver(reconcile);
    range.observe(pane, { attributes: true, attributeFilter: ['data-viewer-range'] });
    footer?.addEventListener('input', beforeAutoGrow);
    pane.addEventListener('scroll', reconcile);
    pane.addEventListener('wheel', afterInput, { passive: true });
    pane.addEventListener('keydown', afterInput);
    pane.addEventListener('pointerdown', afterInput);
    owner.current = {
      current,
      update(next) {
        const previous = signals;
        signals = next;
        if (next.localSendCount !== previous.localSendCount) sent = true;
        if (next.inFlightKeys.length !== previous.inFlightKeys.length ||
            next.inFlightKeys.some((key, i) => key !== previous.inFlightKeys[i])) activityChanged = true;
        if (sent || activityChanged || next.viewerCurrent !== previous.viewerCurrent ||
            next.count !== previous.count) reconcile();
      },
      disconnect() {
        live = false;
        cancelRelease();
        stopDraft?.();
        footer?.removeEventListener('input', beforeAutoGrow);
        resize?.disconnect();
        range.disconnect();
        pane.removeEventListener('scroll', reconcile);
        pane.removeEventListener('wheel', afterInput);
        pane.removeEventListener('keydown', afterInput);
        pane.removeEventListener('pointerdown', afterInput);
        tail.style.height = '';
      },
    };
    reconcile();
  });

  return { viewport, content, spacer };
}
