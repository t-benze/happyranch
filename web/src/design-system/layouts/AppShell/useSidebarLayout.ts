import { useLayoutEffect, useRef, useState } from 'react';

const preference = 'happyranch.sidebar';
const desktop = '(min-width: 768px)';
const duration = 180;

function initiallyExpanded(): boolean {
  try {
    return localStorage.getItem(preference) !== 'collapsed';
  } catch {
    return true;
  }
}

export function useSidebarLayout() {
  const rail = useRef<HTMLElement>(null);
  const switcher = useRef<HTMLButtonElement>(null);
  const toggle = useRef<HTMLButtonElement>(null);
  const [wide, setWide] = useState(() => matchMedia(desktop).matches);
  const [expanded, setExpanded] = useState(initiallyExpanded);
  const intent = useRef(expanded);
  const phase = useRef(Number(expanded));
  const frame = useRef(0);

  // Animate only the rail. Its flex sibling and the routed tree stay mounted.
  // Reversals retrace the same easing curve from the last painted phase.
  function paint(position: number): void {
    phase.current = position;
    const extent = (1 - Math.cos(Math.PI * position)) / 2;
    const style = rail.current!.style;
    style.width = `calc(var(--spacing-rail-narrow) + (var(--spacing-rail) - var(--spacing-rail-narrow)) * ${extent})`;
    // Over the 188px travel, fade rows across the last 100px and the
    // wider wordmark + chevron across the last 68px (Draft 3).
    style.setProperty('--sidebar-label', String(Math.max(0, 1 - (1 - extent) * 188 / 100)));
    style.setProperty('--sidebar-brand', String(Math.max(0, 1 - (1 - extent) * 188 / 68)));
  }

  useLayoutEffect(() => {
    const media = matchMedia(desktop);
    const motion = matchMedia('(prefers-reduced-motion: reduce)');
    function settle(): void {
      cancelAnimationFrame(frame.current);
      if (!media.matches && document.activeElement === toggle.current) {
        switcher.current?.focus({ preventScroll: true });
      }
      setWide(media.matches);
      paint(Number(media.matches && intent.current));
    }
    settle();
    window.addEventListener('resize', settle);
    motion.addEventListener('change', settle);
    return () => {
      cancelAnimationFrame(frame.current);
      window.removeEventListener('resize', settle);
      motion.removeEventListener('change', settle);
    };
  }, []);

  function flip(): void {
    if (!matchMedia(desktop).matches) return;
    const next = !intent.current;
    intent.current = next;
    setExpanded(next);
    try {
      localStorage.setItem(preference, next ? 'expanded' : 'collapsed');
    } catch {
      // The in-memory choice still applies across route and width changes.
    }
    cancelAnimationFrame(frame.current);
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) {
      paint(Number(next));
      return;
    }
    const start = performance.now();
    const from = phase.current;
    function step(now: number): void {
      const elapsed = Math.max(0, now - start) / duration;
      const position = Math.min(1, Math.max(0, from + (next ? elapsed : -elapsed)));
      paint(position);
      if (position !== Number(next)) frame.current = requestAnimationFrame(step);
    }
    frame.current = requestAnimationFrame(step);
  }

  return { rail, switcher, toggle, wide, expanded, flip };
}
