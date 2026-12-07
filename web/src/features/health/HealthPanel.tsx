/**
 * HealthPanel — Runtime Health as a near-full-screen panel (THR-408
 * seq65/seq68). Routing contract: ./healthPanelRoute.ts.
 *
 * Desktop (md and up): a large dialog inset 24px from the viewport, the
 * underlying page dimmed behind it. Phone widths: full screen. The Health
 * view scrolls inside the panel. Radix provides the focus trap, inert
 * background and Esc; Esc, the close control and an overlay click all close
 * through `close()`, which pops back to the saved background (or replaces a
 * direct-load Health entry with the org Home). Focus then returns to the
 * top-right "System health" button. Following an ordinary link out of the
 * panel (e.g. to a task or job in any org) navigates there and the panel
 * unmounts with the Health URL.
 *
 * The panel owns the header (title, scope line, live chip, close control),
 * so it stays labelled and closable even if the Health view below fails to
 * render; that view sits in its own localized error boundary because the
 * panel renders outside the shell's routed-content boundary.
 */
import { useCallback, useRef } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { ErrorBoundary } from '@/design-system/layouts/AppShell/ErrorBoundary';
import { StatusBadge } from '@/design-system/patterns/StatusBadge';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '@/design-system/primitives/Dialog';
import { CURRENT_REFRESH_MS, useMetrics } from '@/hooks/metrics';
import { useTranslation } from '@/hooks/i18n';
import { HealthPage } from './HealthPage';
import { resolveHealthBackground, SYSTEM_HEALTH_BUTTON_ID } from './healthPanelRoute';

export function HealthPanel(): JSX.Element {
  const { t } = useTranslation();
  const location = useLocation();
  const navigate = useNavigate();
  // Set when an in-panel link leaves Health: focus then goes to Main (the
  // new page), not back to the top-right button.
  const leftByLink = useRef(false);
  const titleRef = useRef<HTMLHeadingElement>(null);
  // Passive reader of the Health view's 15s /metrics poll (no timer of its
  // own): the chip describes browser polling only, as it did in the AppBar.
  const live = useMetrics({ poll: false });

  const close = useCallback(() => {
    const resolved = resolveHealthBackground(location);
    if (!resolved || resolved.direct) {
      navigate(resolved?.background.pathname ?? '/', { replace: true });
    } else {
      navigate(-1);
    }
  }, [location, navigate]);

  return (
    <Dialog open onOpenChange={(open) => { if (!open) close(); }}>
      <DialogContent
        data-health-panel=""
        // Radix traps focus and hides the page but does not set this state.
        aria-modal="true"
        closeLabel={t('health.panel.close')}
        onOpenAutoFocus={(event) => {
          // Start on the panel heading so the scope line and status read first.
          event.preventDefault();
          titleRef.current?.focus();
        }}
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          const target = leftByLink.current
            ? document.querySelector<HTMLElement>('main')
            : document.getElementById(SYSTEM_HEALTH_BUTTON_ID);
          leftByLink.current = false;
          // The top bar re-renders with the closed route first; focus after it.
          requestAnimationFrame(() => target?.focus());
        }}
        onClickCapture={(event) => {
          const link = event.target instanceof Element ? event.target.closest('a[href]') : null;
          if (link instanceof HTMLAnchorElement && !link.target && !link.hasAttribute('download')) leftByLink.current = true;
        }}
        className={
          // Phone widths: the whole viewport. md and wider: near full screen.
          'bg-surface-canvas inset-0 top-0 left-0 flex h-dvh max-h-dvh w-full max-w-none translate-x-0 translate-y-0 flex-col gap-0 overflow-hidden rounded-none p-0 ' +
          'md:top-6 md:right-6 md:bottom-6 md:left-6 md:h-auto md:max-h-none md:w-auto md:rounded-lg ' +
          '[&>button:last-child]:top-3.5 [&>button:last-child]:right-3.5 [&>button:last-child]:p-1.5 [&>button:last-child]:opacity-100'
        }
      >
        {/* Right padding clears the close control. */}
        <header className="max-w-content-wide mx-auto flex w-full min-w-0 shrink-0 flex-col items-start gap-2 px-4 pt-4 pr-12 pb-4 sm:flex-row sm:items-center sm:gap-3 sm:px-8 sm:pt-8 sm:pr-14 sm:pb-6">
          <div className="min-w-0 flex-1">
            {/* The Pasture page-title type sits on an inner span: cn() in the
                primitive would drop `text-page-title` (read as a colour). */}
            <DialogTitle ref={titleRef} data-health-panel-title="" tabIndex={-1} className="outline-none">
              <span className="font-display text-page-title text-text-primary block">{t('health.title')}</span>
            </DialogTitle>
            <DialogDescription data-health-panel-scope="" className="text-body text-text-secondary mt-1">
              {t('health.panel.scope')}
            </DialogDescription>
          </div>
          {live.data && !live.isError && (
            <StatusBadge tone="positive" dot label={t('health.topbar.live', { seconds: CURRENT_REFRESH_MS / 1000 })} />
          )}
        </header>
        <ErrorBoundary resetKey={location.pathname} copy={{ title: t('shell.error.title'), body: t('shell.error.body'), retry: t('shell.error.retry') }}>
          <HealthPage />
        </ErrorBoundary>
      </DialogContent>
    </Dialog>
  );
}
