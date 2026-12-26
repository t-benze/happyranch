/**
 * THR-424 P8: Back from a task opened in the Subtasks list restores the scroll position and returns focus to
 * the link that was opened. Open run rows are restored separately (session storage, useTaskRunRows).
 * Display-only: session storage per task, no request or mutation.
 */
import { useCallback, useEffect, useMemo, useRef, useState, type MouseEvent } from 'react';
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

/** `restoring` is true while a Back navigation restores this list (a run deep link then does not scroll).
 * `scrollRef` is a callback ref for the page's real scroll surface: on a cold Back the page first renders a
 * skeleton without it, so the restore binds to the element when it actually mounts. */
export function useSubtaskReturn(scope: string): {
  restoring: boolean;
  scrollRef: (element: HTMLDivElement | null) => void;
  onClickCapture: (event: MouseEvent<HTMLElement>) => void;
} {
  const navigation = useNavigationType();
  const key = returnKey(scope);
  const saved = useMemo(() => navigation === 'POP' ? readReturn(key) : null, [key, navigation]);
  const [root, setRoot] = useState<HTMLDivElement | null>(null);
  const rootRef = useRef<HTMLDivElement | null>(null);
  const scrollRef = useCallback((element: HTMLDivElement | null) => { rootRef.current = element; setRoot(element); }, []);
  // Set from the POP onward, before the scroll surface exists: input or navigation away (unmount) ends the wait.
  const cancelled = useRef(false);
  useEffect(() => {
    try { sessionStorage.removeItem(key); } catch { /* storage unavailable */ }
    cancelled.current = false;
    if (!saved) return undefined;
    const cancel = (): void => {
      cancelled.current = true;
      for (const type of INTERACTIONS) window.removeEventListener(type, cancel, true);
    };
    for (const type of INTERACTIONS) window.addEventListener(type, cancel, true);
    return cancel;
  }, [key, saved]);
  useEffect(() => {
    if (!saved || !root || cancelled.current) return undefined;
    // Restore once, when the list is ready: the opened link is rendered again and nothing in it is still
    // loading (ordinary rows from recall, run list, run histories). There is no time cutoff; the wait ends when the user interacts with
    // the page or navigates away (unmount), so a late restore never moves content the user is already using.
    let done = false;
    const stop = (): void => {
      done = true;
      observer.disconnect();
      for (const type of INTERACTIONS) window.removeEventListener(type, stop, true);
    };
    const attempt = (): void => {
      if (done) return;
      if (cancelled.current) { stop(); return; }
      const list = root.querySelector('[data-subtasks]');
      const link = list ? [...list.querySelectorAll<HTMLAnchorElement>('a[href]')].find((a) => a.getAttribute('href') === saved.href) : undefined;
      // `data-subtasks-loading` on the list itself marks rows that are still pending (recall, classification).
      if (!list || list.matches('[data-subtasks-loading]') || list.querySelector('[data-run-state="loading"], [data-subtasks-loading]')) return;
      stop();
      cancelled.current = true; // restored: never restore again for this Back
      // A refused or removed visit may be replaced by a plain native link.
      // Settle without moving focus, even if a subsequent Retry succeeds.
      if (!link || link.closest('[data-run-state="unavailable"], [data-runs-note]')) return;
      root.scrollTop = saved.top;
      link.focus({ preventScroll: true });
    };
    const observer = new MutationObserver(attempt);
    observer.observe(root, { childList: true, subtree: true, attributes: true, attributeFilter: ['data-run-state', 'data-subtasks-loading', 'href'] });
    for (const type of INTERACTIONS) window.addEventListener(type, stop, true);
    attempt();
    return stop;
  }, [saved, root]);
  const onClickCapture = (event: MouseEvent<HTMLElement>): void => {
    const link = (event.target as Element).closest('a[href]');
    const element = rootRef.current;
    if (!link || !element) return;
    try { sessionStorage.setItem(key, JSON.stringify({ top: element.scrollTop, href: link.getAttribute('href') ?? '' })); } catch { /* storage unavailable */ }
  };
  return { restoring: !!saved, scrollRef, onClickCapture };
}
