import { useCallback, useLayoutEffect, useRef, useState, type RefObject } from 'react';

type Mode = 'normal' | 'entering' | 'native' | 'window' | 'exiting';

export function clearViewerRange(node: HTMLElement) {
  delete node.dataset.viewerRange;
  node.style.removeProperty('--viewer-left');
  node.style.removeProperty('--viewer-top');
}

// Native fullscreen can resize the window more than once, even after the
// fullscreenchange event. Give the current offset room *before* layout can
// clamp it. Never write scrollTop/Left back over a subsequent user scroll.
export function useViewerScrollRange(active: boolean, scope?: string) {
  const held = useRef<{ width: number; height: number; nodes: HTMLElement[] }>();

  const clear = useCallback(() => {
    held.current?.nodes.forEach(clearViewerRange);
    held.current = undefined;
  }, []);

  useLayoutEffect(() => clear, [clear, scope]);
  useLayoutEffect(() => {
    if (active || !held.current) return;
    const { width, height } = held.current;
    const controller = new AbortController();
    const finish = () => {
      controller.abort();
      clear();
    };
    const release = () => {
      if (window.innerWidth <= width && window.innerHeight <= height) finish();
    };
    release();
    if (!held.current) return;
    // Esc and direct Close may precede the last window resize. If the
    // host returns to a different size, yield on the first new interaction.
    const options = { signal: controller.signal, capture: true };
    window.addEventListener('resize', release, options);
    window.addEventListener('pointerdown', finish, options);
    window.addEventListener('keydown', finish, options);
    window.addEventListener('wheel', finish, { ...options, passive: true });
    return () => controller.abort();
  }, [active, clear, scope]);

  return useCallback((elements: NodeListOf<HTMLElement>) => {
    clear();
    const nodes = Array.from(elements).filter(node => node.scrollTop || node.scrollLeft);
    if (!nodes.length) return;
    held.current = { width: window.innerWidth, height: window.innerHeight, nodes };
    for (const node of nodes) {
      node.style.setProperty('--viewer-left', `${node.scrollLeft}px`);
      node.style.setProperty('--viewer-top', `${node.scrollTop}px`);
      node.dataset.viewerRange = '';
    }
  }, [clear]);
}

/** The mounted DialogSurface owns both presentations. Never exit another element. */
export function useViewerFullscreen(surface: RefObject<HTMLDivElement>, available: boolean) {
  const [mode, setMode] = useState<Mode>('normal');
  const current = useRef<Mode>('normal');
  const changedAt = useRef(0);
  const request = useRef(0);
  const pending = useRef(false);
  const holdRange = useViewerScrollRange(mode !== 'normal');

  function change(next: Mode) {
    changedAt.current = performance.timeOrigin + performance.now();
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
    holdRange(owner.querySelectorAll<HTMLElement>('[role="region"], [role="group"]'));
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

  function onFrameEscape(pressedAt: number, close: () => void) {
    // Port delivery may trail a native exit or a new expansion. Only act
    // on a trusted, non-repeating keydown from this presentation.
    if (pressedAt < changedAt.current) return;
    if (current.current === 'normal') close();
    else leave();
  }

  return { onFrameEscape, expanded: mode !== 'normal', windowMode: mode === 'window', toggle, onEscapeKeyDown };
}
