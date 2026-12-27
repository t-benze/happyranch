import { useCallback, useLayoutEffect, useRef, useState, type RefObject } from 'react';

type Mode = 'normal' | 'entering' | 'native' | 'window' | 'exiting';

/** The mounted DialogSurface owns both presentations. Never exit another element. */
export function useViewerFullscreen(surface: RefObject<HTMLDivElement>, available: boolean) {
  const [mode, setMode] = useState<Mode>('normal');
  const current = useRef<Mode>('normal');
  const request = useRef(0);
  const pending = useRef(false);
  const positions = useRef<{ node: HTMLElement; top: number; left: number }[]>([]);

  // When the stage grows, the browser clamps offsets near the old end.
  // Keep just enough trailing space to retain the reader's current line.
  useLayoutEffect(() => {
    if (mode !== 'window' && mode !== 'native' && mode !== 'normal') return;
    for (const { node, top, left } of positions.current) {
      if (!node.isConnected) continue;
      if (mode === 'normal') {
        const { scrollTop, scrollLeft } = node;
        node.style.removeProperty('padding-bottom');
        node.style.removeProperty('padding-right');
        node.scrollTo(scrollLeft, scrollTop);
        continue;
      }
      const dy = top + node.clientHeight - node.scrollHeight;
      const dx = left + node.clientWidth - node.scrollWidth;
      const css = getComputedStyle(node);
      if (top && dy > 0) node.style.paddingBottom = `${parseFloat(css.paddingBottom) + dy}px`;
      if (left && dx > 0) node.style.paddingRight = `${parseFloat(css.paddingRight) + dx}px`;
      node.scrollTo(left, top);
    }
    if (mode === 'normal') positions.current = [];
  }, [mode]);

  function change(next: Mode) {
    current.current = next;
    setMode(next);
  }

  const leave = useCallback(() => {
    ++request.current;
    const owner = surface.current;
    if (!owner || document.fullscreenElement !== owner) {
      change('normal');
      return;
    }
    if (current.current === 'exiting') return;
    change('exiting');
    void document.exitFullscreen().catch(() => {
      if (document.fullscreenElement === owner && owner.isConnected) change('native');
    });
  }, [surface]);

  useLayoutEffect(() => {
    const mountedSurface = surface.current;
    function sync() {
      const owner = surface.current;
      if (owner && document.fullscreenElement === owner) {
        if (current.current === 'entering') change('native');
        else if (current.current === 'normal') leave();
      } else if (current.current === 'native' || current.current === 'exiting') {
        change('normal');
      }
    }
    document.addEventListener('fullscreenchange', sync);
    return () => {
      document.removeEventListener('fullscreenchange', sync);
      if (mountedSurface && document.fullscreenElement === mountedSurface) {
        void document.exitFullscreen().catch(() => {});
      }
    };
  }, [surface, leave]);

  useLayoutEffect(() => {
    if (!available && current.current !== 'normal') leave();
  }, [available, leave]);

  function toggle() {
    const owner = surface.current;
    if (!owner || !available) return;
    if (current.current !== 'normal') return leave();
    if (pending.current) return;
    positions.current = Array.from(owner.querySelectorAll<HTMLElement>('[role="region"], [role="group"]'))
      .filter(node => node.scrollLeft || node.scrollTop)
      .map(node => ({ node, top: node.scrollTop, left: node.scrollLeft }));
    if (!owner.requestFullscreen || !document.fullscreenEnabled) return change('window');
    const id = ++request.current;
    pending.current = true;
    change('entering');
    const fallback = () => {
      pending.current = false;
      if (request.current === id && owner.isConnected && current.current === 'entering') change('window');
    };
    try {
      void owner.requestFullscreen().then(() => {
        pending.current = false;
        if (request.current !== id || !owner.isConnected) {
          if (document.fullscreenElement === owner && current.current === 'normal') leave();
          return;
        }
        if (current.current === 'entering') {
          change(document.fullscreenElement === owner ? 'native' : 'normal');
        }
      }, fallback);
    } catch {
      fallback();
    }
  }

  function onEscapeKeyDown(event: KeyboardEvent) {
    if (current.current === 'normal' && !event.repeat && event.isTrusted) return;
    event.preventDefault();
    if (event.isTrusted && !event.repeat) leave();
  }

  function exitExpanded() {
    if (current.current !== 'normal') leave();
  }

  return { exitExpanded, expanded: mode !== 'normal', windowMode: mode === 'window', toggle, onEscapeKeyDown };
}
