/**
 * THR-424 P8: Back from a task opened in the Subtasks list restores the scroll position and returns focus to
 * the link that was opened. Open run rows are restored separately (session storage, useTaskRunRows).
 * Display-only: session storage per task, no request or mutation.
 */
import { useEffect, useMemo, type MouseEvent, type RefObject } from 'react';
import { useNavigationType } from 'react-router-dom';

interface SavedReturn { top: number; href: string }
const returnKey = (scope: string) => `happyranch.taskSubtasks.return.${scope}`;
function readReturn(key: string): SavedReturn | null {
  try {
    const value: unknown = JSON.parse(sessionStorage.getItem(key) ?? 'null');
    if (!value || typeof value !== 'object') return null;
    const { top, href } = value as Record<string, unknown>;
    return typeof top === 'number' && typeof href === 'string' ? { top, href } : null;
  } catch { return null; }
}

/** `restoring` is true while a Back navigation restores this list (a run deep link then does not scroll). */
export function useSubtaskReturn(scope: string, scrollRef: RefObject<HTMLDivElement>): {
  restoring: boolean;
  onClickCapture: (event: MouseEvent<HTMLElement>) => void;
} {
  const navigation = useNavigationType();
  const key = returnKey(scope);
  const saved = useMemo(() => navigation === 'POP' ? readReturn(key) : null, [key, navigation]);
  useEffect(() => {
    try { sessionStorage.removeItem(key); } catch { /* storage unavailable */ }
    if (!saved) return undefined;
    const started = Date.now();
    // Wait until the opened link is rendered again and the run rows above it have loaded, then restore once.
    const timer = window.setInterval(() => {
      const root = scrollRef.current;
      const list = root?.querySelector('[data-subtasks]');
      const link = list ? [...list.querySelectorAll<HTMLAnchorElement>('a[href]')].find((a) => a.getAttribute('href') === saved.href) : undefined;
      const settled = !!link && !list?.querySelector('[data-run-state="loading"]');
      if (root && link && (settled || Date.now() - started > 8000)) {
        root.scrollTop = saved.top;
        link.focus({ preventScroll: true });
        window.clearInterval(timer);
      } else if (Date.now() - started > 8000) window.clearInterval(timer);
    }, 100);
    return () => window.clearInterval(timer);
  }, [key, saved, scrollRef]);
  const onClickCapture = (event: MouseEvent<HTMLElement>): void => {
    const link = (event.target as Element).closest('a[href]');
    const root = scrollRef.current;
    if (!link || !root) return;
    try { sessionStorage.setItem(key, JSON.stringify({ top: root.scrollTop, href: link.getAttribute('href') ?? '' })); } catch { /* storage unavailable */ }
  };
  return { restoring: !!saved, onClickCapture };
}
