/**
 * THR-424 P8: Back from a task opened in the Subtasks list restores the scroll position and returns focus to
 * the link that was opened. Open run rows are restored separately (session storage, useTaskRunRows).
 * Display-only: session storage per task, no request or mutation.
 */
import { useEffect, useMemo, type MouseEvent, type RefObject } from 'react';
import { useNavigationType } from 'react-router-dom';

interface SavedReturn { top: number; href: string }
/** Any of these cancels a pending restore: the user has started using the page. */
const INTERACTIONS = ['pointerdown', 'keydown', 'wheel', 'touchstart'] as const;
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
    const root = scrollRef.current;
    if (!saved || !root) return undefined;
    // Restore once, when the list is ready: the opened link is rendered again and nothing above it is still
    // loading (run list, run histories). There is no time cutoff; the wait ends when the user interacts with
    // the page or navigates away (unmount), so a late restore never moves content the user is already using.
    let done = false;
    const stop = (): void => {
      done = true;
      observer.disconnect();
      for (const type of INTERACTIONS) window.removeEventListener(type, stop, true);
    };
    const attempt = (): void => {
      if (done) return;
      const list = root.querySelector('[data-subtasks]');
      const link = list ? [...list.querySelectorAll<HTMLAnchorElement>('a[href]')].find((a) => a.getAttribute('href') === saved.href) : undefined;
      if (!list || !link || list.querySelector('[data-run-state="loading"], [data-subtasks-loading]')) return;
      stop();
      root.scrollTop = saved.top;
      link.focus({ preventScroll: true });
    };
    const observer = new MutationObserver(attempt);
    observer.observe(root, { childList: true, subtree: true, attributes: true, attributeFilter: ['data-run-state', 'data-subtasks-loading', 'href'] });
    for (const type of INTERACTIONS) window.addEventListener(type, stop, true);
    attempt();
    return stop;
  }, [key, saved, scrollRef]);
  const onClickCapture = (event: MouseEvent<HTMLElement>): void => {
    const link = (event.target as Element).closest('a[href]');
    const root = scrollRef.current;
    if (!link || !root) return;
    try { sessionStorage.setItem(key, JSON.stringify({ top: root.scrollTop, href: link.getAttribute('href') ?? '' })); } catch { /* storage unavailable */ }
  };
  return { restoring: !!saved, onClickCapture };
}
