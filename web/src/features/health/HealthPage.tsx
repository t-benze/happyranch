/**
 * HealthPage — Runtime Health cockpit (THR-061 Slice 10 / #302).
 *
 * Renders the daemon-global operational metrics from two routes:
 *   - GET /api/v1/metrics          (live snapshot + pull-gauges, 15s)
 *   - GET /api/v1/metrics/history  (bounded bucketed history, 60s)
 *
 * THR-408 hierarchy: context band → warnings → investigation (first in
 * reading order) beside work now (W1) → time-axis trends with inspector →
 * supporting diagnostics (W2: HealthTrends.tsx, HealthDiagnostics.tsx); W3
 * evidence drawers, destination limits and back/close return state live in
 * HealthEvidence.tsx.
 * No launch-failure rate or percentage widget exists (Founder design5).
 *
 * Honesty fence: every value below is a field the routes actually return
 * (see runtime/daemon/routes/metrics.py + metrics_store.py). No invented
 * metric, badge, dollar, or status. Latencies are seconds server-side and
 * are rendered as humanized durations (ms below 1 s, else seconds; THR-376 r2
 * H3) with the exact ms kept in a title. Pasture tokens only — zero raw hex.
 */
import { useMemo, useState, useCallback, useEffect, useRef } from 'react';
import { useLocation, useSearchParams } from 'react-router-dom';
import {
  CURRENT_REFRESH_MS,
  HISTORY_WINDOWS,
  useMetrics,
  useMetricsHistory,
  useNow,
  type HistoryWindow,
  type MetricsSnapshot,
  type HttpRouteStats,
} from '@/hooks/metrics';
import { PageTitle } from '@/design-system/patterns/PageTitle';
import { StatusBadge } from '@/design-system/patterns/StatusBadge';
import { TopbarStatus } from '@/design-system/layouts/AppShell/TopbarSlots';
import { SegmentedControl } from '@/design-system/primitives/SegmentedControl';
import { formatCount } from '@/lib/format';
import { cn } from '@/lib/utils';
import { useTranslation } from '@/hooks/i18n';
import { useOrgSlugOptional } from '@/lib/orgSlug';
import type { Locale, MessageKey, MessageParams } from '@/lib/i18n';
import { formatDateShapeFor } from '@/lib/i18n/format';
import { ContextBand, HealthWarnings, InvestigationPanel, WorkNowPanel, type LiveClock } from './HealthPanels';
import { TrendsSection } from './HealthTrends';
import { HTTP_RING_SIZE, LateLoopsCard, ReceiptsCard, RunStepBackendCard } from './HealthDiagnostics';
import {
  EvidenceDrawer,
  focusReturnTarget,
  isEvidenceKind,
  saveReturn,
  startView,
  readReturn,
  clearReturn,
  type EvidenceKind,
  type EvidenceView,
} from './HealthEvidence';

/** Mirrors `useMetrics()` refetchInterval in src/hooks/metrics.ts. */
const METRICS_POLL_SECONDS = CURRENT_REFRESH_MS / 1000;

function CleanupNotice({ host, unavailable }: { host: MetricsSnapshot['host_sessions']; unavailable: boolean }): JSX.Element | null {
  const { t, locale } = useTranslation();
  const recovery = host?.residue.cleanup_recovery;
  // An older daemon supplies no recovery claim. Clear states need no notice.
  if (!host || !recovery || !host.residue.admission_blocked) return null;
  const stopped = unavailable || recovery.state === 'unavailable';
  const key = stopped ? 'health.cleanup.unavailable'
    : recovery.reason === 'unrelated_block' ? 'health.cleanup.unrelated'
    : recovery.state === 'publishing_evidence' ? 'health.cleanup.publication'
    : recovery.reason === 'survivors_present' ? 'health.cleanup.survivors'
    : 'health.cleanup.checking';
  const time = (value: string): string => formatDateShapeFor(locale, new Date(value), 'dateTime');
  return (
    <aside aria-label={t('health.cleanup.title')} className="border-border-default bg-surface-raised text-text-primary mb-8 min-w-0 rounded-lg border p-4 text-sm break-words">
      <p>{t(key)}</p>
      {!stopped && recovery.host_cause === 'inotify_watch_pressure' && <p className="mt-2">{t('health.cleanup.inotify')}</p>}
      <p className="text-text-secondary mt-2">{t('health.cleanup.counts', {
        outstanding: recovery.outstanding_count === null ? '—' : fmtInt(recovery.outstanding_count, locale),
        causes: recovery.cause_count === null ? '—' : fmtInt(recovery.cause_count, locale),
        survivors: fmtInt(host.residue.survivors_count, locale),
      })}</p>
      {recovery.last_checked_at && <p className="mt-1">{t('health.cleanup.last', { time: time(recovery.last_checked_at) })}</p>}
      {!stopped && recovery.next_check_at && <p className="mt-1">{t('health.cleanup.next', { time: time(recovery.next_check_at) })}</p>}
    </aside>
  );
}

type Translate = (key: MessageKey, params?: MessageParams) => string;

/* ------------------------------------------------------------------ */
/*  History window (drives the /metrics/history `since` bound)          */
/* ------------------------------------------------------------------ */

const WINDOWS = [
  { label: 'health.window.1h', token: '1h' },
  { label: 'health.window.24h', token: '24h' },
  { label: 'health.window.7d', token: '7d' },
] as const satisfies readonly { label: MessageKey; token: HistoryWindow }[];

const STORAGE_KEY = 'hr-health-window';

function loadWindowIdx(): number {
  try {
    const v = localStorage.getItem(STORAGE_KEY);
    if (v != null) {
      const n = parseInt(v, 10);
      if (n >= 0 && n < WINDOWS.length) return n;
    }
  } catch {
    /* storage unavailable */
  }
  return 1; // default 24h
}

function saveWindowIdx(idx: number): void {
  try {
    localStorage.setItem(STORAGE_KEY, String(idx));
  } catch {
    /* storage unavailable */
  }
}

/* ------------------------------------------------------------------ */
/*  Format helpers — honest renderers, never a guessed value           */
/* ------------------------------------------------------------------ */

/** Human uptime from seconds, e.g. "2d 3h", "3h 14m", "5m 12s", "42s". */
export function fmtUptime(seconds: number, t: Translate): string {
  const s = Math.max(0, Math.floor(seconds));
  const d = Math.floor(s / 86_400);
  const h = Math.floor((s % 86_400) / 3600);
  const m = Math.floor((s % 3600) / 60);
  const sec = s % 60;
  if (d > 0) return t('health.uptime.days', { days: d, hours: h });
  if (h > 0) return t('health.uptime.hours', { hours: h, minutes: m });
  if (m > 0) return t('health.uptime.minutes', { minutes: m, seconds: sec });
  return t('health.uptime.seconds', { seconds: sec });
}

/**
 * Latency seconds → humanized, locale-aware duration (THR-376 r2 H3).
 * Below 1 s it stays in ms (≥100 ms whole, else one decimal); from 1 s up it
 * reads in seconds with one decimal, e.g. "72.0 s" instead of "72031 ms".
 * Null (zero samples) → em dash.
 */
export function fmtMs(latencySeconds: number | null | undefined, t: Translate, locale: Locale): string {
  if (latencySeconds == null) return '—';
  const ms = latencySeconds * 1000;
  if (ms >= 1000) {
    const value = new Intl.NumberFormat(locale, { minimumFractionDigits: 1, maximumFractionDigits: 1 }).format(ms / 1000);
    return t('health.duration.seconds', { value });
  }
  const digits = ms >= 100 ? 0 : 1;
  const value = new Intl.NumberFormat(locale, { minimumFractionDigits: digits, maximumFractionDigits: digits }).format(ms);
  return t('health.duration.ms', { value });
}

/** Exact milliseconds for the duration cell's title (THR-376 r2 H3). */
export function fmtExactMs(latencySeconds: number | null | undefined, t: Translate, locale: Locale): string | undefined {
  if (latencySeconds == null) return undefined;
  const value = new Intl.NumberFormat(locale, { maximumFractionDigits: 3 }).format(latencySeconds * 1000);
  return t('health.duration.ms', { value });
}

/** Split a daemon route label "METHOD /path" (runtime/daemon/metrics.py
 *  route_template_label) into its method and route (THR-376 r2 H1). A label
 *  without a leading upper-case method renders as a bare route. */
function splitRoute(label: string): { method: string | null; path: string } {
  const m = /^([A-Z]+) (.+)$/.exec(label);
  return m ? { method: m[1]!, path: m[2]! } : { method: null, path: label };
}

// The local `fmtInt` (raw toLocaleString) was folded into the canonical
// `formatCount` (@/lib/format) — THR-099 number-overflow consolidation. Health
// counts are exact small bounded integers, so formatCount keeps them precise
// and grouped (never compacted).
const fmtInt = formatCount;

const AGGREGATE_KEY = '__all__';

/* ------------------------------------------------------------------ */
/*  HTTP latency table                                                 */
/* ------------------------------------------------------------------ */

interface HttpRow extends HttpRouteStats {
  route: string;
  isAggregate: boolean;
}

function HttpCard({
  http,
  loading,
}: {
  http: Record<string, HttpRouteStats> | undefined;
  loading: boolean;
}): JSX.Element {
  const { t, locale } = useTranslation();
  const rows: HttpRow[] = useMemo(() => {
    if (!http) return [];
    const entries = Object.entries(http).map(
      ([route, h]): HttpRow => ({
        route,
        isAggregate: route === AGGREGATE_KEY,
        ...h,
      }),
    );
    // Aggregate bucket first, then per-route by sample count desc.
    return entries.sort((a, b) => {
      if (a.isAggregate !== b.isAggregate) return a.isAggregate ? -1 : 1;
      return b.count - a.count || a.route.localeCompare(b.route);
    });
  }, [http]);

  return (
    <section className="bg-surface-raised border-border-default shadow-pasture-sm rounded-lg border p-4">
      <h3 className="text-text-primary text-body-sm font-semibold">
        {t('health.http.title')}
      </h3>
      <p className="text-text-secondary text-caption mt-1 mb-3">{t('health.diag.http.window', { count: formatCount(HTTP_RING_SIZE) })}</p>
      {loading ? (
        <div className="animate-pulse space-y-2">
          {[1, 2, 3, 4].map((i) => (
            <div key={i} className="bg-surface-raised h-8 rounded-sm" />
          ))}
        </div>
      ) : rows.length === 0 ? (
        <p className="text-text-muted text-sm">{t('health.http.empty')}</p>
      ) : (
        <div className="overflow-x-auto" role="region" aria-label={t('health.http.scroll')} tabIndex={0}>
          <table className="w-full text-left font-mono text-xs">
            <thead>
              {/* THR-376 r2 H3: 10px uppercase head band on surface-2 (sunken). */}
              <tr className="bg-surface-sunken text-text-muted border-border-default text-2xs border-b font-sans tracking-wider uppercase">
                <th className="px-3 py-2 font-semibold">{t('health.http.column.route')}</th>
                <th className="py-2 pr-3 text-right font-semibold">{t('health.http.column.count')}</th>
                <th className="py-2 pr-3 text-right font-semibold">{t('health.http.column.p50')}</th>
                <th className="py-2 pr-3 text-right font-semibold">{t('health.http.column.p95')}</th>
                <th className="py-2 pr-3 text-right font-semibold">{t('health.http.column.max')}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => {
                const route = splitRoute(r.route);
                return (
                <tr
                  key={r.route}
                  className={cn(
                    'border-border-default border-b last:border-0',
                    r.isAggregate && 'bg-surface-raised/40',
                  )}
                >
                  <td className="px-3 py-2">
                    {r.isAggregate ? (
                      <span className="text-text-primary font-medium">{t('health.http.allRoutes')}</span>
                    ) : (
                      /* THR-376 r2 H1: info-soft method badge + full mono
                         route that wraps instead of truncating (onto its own line under
                         the badge when the column is narrow). */
                      <span className="flex min-w-0 flex-wrap items-start gap-x-2 gap-y-1">
                        {route.method && <StatusBadge tone="info" label={route.method} />}
                        <span className="text-text-primary min-w-16 flex-1 wrap-anywhere" title={r.route}>
                          {route.path}
                        </span>
                      </span>
                    )}
                  </td>
                  <td className="text-text-muted py-2 pr-3 text-right tabular-nums">{fmtInt(r.count)}</td>
                  <td className="text-text-primary py-2 pr-3 text-right whitespace-nowrap tabular-nums" title={fmtExactMs(r.p50, t, locale)}>
                    {fmtMs(r.p50, t, locale)}
                  </td>
                  <td className="text-text-primary py-2 pr-3 text-right whitespace-nowrap tabular-nums" title={fmtExactMs(r.p95, t, locale)}>
                    {fmtMs(r.p95, t, locale)}
                  </td>
                  <td className="text-text-muted py-2 pr-3 text-right whitespace-nowrap tabular-nums" title={fmtExactMs(r.max, t, locale)}>
                    {fmtMs(r.max, t, locale)}
                  </td>
                </tr>
              );
              })}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

/* ------------------------------------------------------------------ */
/*  Window toggle (SegmentedControl, THR-376 PR8)                      */
/* ------------------------------------------------------------------ */

function WindowToggle({
  winIdx,
  onChange,
}: {
  winIdx: number;
  onChange: (i: number) => void;
}): JSX.Element {
  const { t } = useTranslation();
  return (
    <SegmentedControl
      aria-label={t('health.window.group')}
      value={String(winIdx)}
      onValueChange={(v) => onChange(Number(v))}
      options={WINDOWS.map((w, i) => ({ value: String(i), label: t(w.label) }))}
    />
  );
}

/* ------------------------------------------------------------------ */
/*  Main page                                                          */
/* ------------------------------------------------------------------ */

/** URL keys for the open evidence list (S15 back restores them). */
const EV_PARAM = 'evidence';
const EV_ORG_PARAM = 'evidenceOrg';
const EV_SCOPE_PARAM = 'evidenceScope';

export function HealthPage(): JSX.Element {
  const { t, locale } = useTranslation();
  const org = useOrgSlugOptional();
  const location = useLocation();
  const [searchParams, setSearchParams] = useSearchParams();
  const [winIdx, setWinIdx] = useState<number>(loadWindowIdx);
  const win = WINDOWS[winIdx]!;
  const windowMs = HISTORY_WINDOWS[win.token].ms;

  // W3 (S15): a one-shot snapshot written just before a canonical link left
  // Health. Back to the same URL restores list page/cursors, inspector time,
  // scroll and focus; any other entry starts from the URL state alone.
  const [initial] = useState(() => {
    const restored = readReturn(location.pathname + location.search);
    if (restored) return restored;
    const kind = searchParams.get(EV_PARAM);
    if (!isEvidenceKind(kind)) return null;
    const scope = searchParams.get(EV_SCOPE_PARAM) === 'window' ? 'window' : 'all';
    return { view: startView(kind, searchParams.get(EV_ORG_PARAM) ?? org, scope, windowMs), selectedAt: null, pageScroll: null, listScroll: 0, focus: null };
  });
  const [view, setView] = useState<EvidenceView | null>(initial?.view && (initial.view.kind === 'receipts' || initial.view.org) ? initial.view : null);
  const [selectedAt, setSelectedAt] = useState<number | null>(initial?.selectedAt ?? null);
  const [listRestore, setListRestore] = useState(view && initial && 'href' in initial ? { listScroll: initial.listScroll, focus: initial.focus } : null);
  const pageRestore = useRef(initial && 'href' in initial ? { scroll: initial.pageScroll, focus: view ? null : initial.focus } : null);
  // Close returns to the control that originally opened the drawer; a direct
  // URL entry (no snapshot) has no opener, so it uses the kind's tile button.
  const [returnFocusId, setReturnFocusId] = useState<string | null>(
    !view ? null : initial && 'href' in initial && initial.opener ? initial.opener : `health-ev-trigger-${view.kind}`,
  );
  const scrollerRef = useRef<HTMLDivElement>(null);
  useEffect(() => clearReturn(), []);

  const liveQ = useMetrics();
  const historyQ = useMetricsHistory(win.token);
  const now = useNow();

  const onChangeWindow = useCallback((i: number) => {
    setWinIdx(i);
    saveWindowIdx(i);
  }, []);

  const snapshot = liveQ.data;
  const loading = liveQ.isLoading;

  // Keep the open list's kind/org/scope in the URL (replace, no new entry) so
  // the history entry a canonical link leaves from carries it.
  useEffect(() => {
    const next = new URLSearchParams(searchParams);
    next.delete(EV_PARAM); next.delete(EV_ORG_PARAM); next.delete(EV_SCOPE_PARAM);
    if (view) {
      next.set(EV_PARAM, view.kind);
      if (view.org) next.set(EV_ORG_PARAM, view.org);
      if (view.scope === 'window') next.set(EV_SCOPE_PARAM, 'window');
    }
    if (next.toString() !== searchParams.toString()) setSearchParams(next, { replace: true });
  }, [view, searchParams, setSearchParams]);

  // Page scroll/focus restore once the cached data has rendered again.
  useEffect(() => {
    const pending = pageRestore.current;
    if (!pending || !snapshot || !historyQ.data) return;
    pageRestore.current = null;
    const frame = requestAnimationFrame(() => {
      if (scrollerRef.current && pending.scroll !== null) scrollerRef.current.scrollTop = pending.scroll;
      if (scrollerRef.current) focusReturnTarget(scrollerRef.current, pending.focus);
    });
    return () => cancelAnimationFrame(frame);
  }, [snapshot, historyQ.data]);

  const openEvidence = useCallback((kind: EvidenceKind, triggerId: string) => {
    if (kind !== 'receipts' && !org) return;
    setReturnFocusId(triggerId);
    setListRestore(null);
    setView(startView(kind, org, 'all', windowMs));
  }, [org, windowMs]);

  const leave = useCallback((focusId: string, listScroll = 0) => {
    saveReturn({
      href: location.pathname + location.search,
      view,
      selectedAt,
      pageScroll: scrollerRef.current?.scrollTop ?? 0,
      listScroll,
      focus: focusId,
      opener: view ? returnFocusId : null,
    });
  }, [location.pathname, location.search, view, selectedAt, returnFocusId]);
  const onRestored = useCallback(() => setListRestore(null), []);
  const clock: LiveClock = { asOf: snapshot?.as_of, receivedAt: liveQ.dataUpdatedAt, now };
  const windowLabel = t(win.label);
  const duration = (seconds: number | null | undefined): string => fmtMs(seconds, t, locale);

  return (
    <div ref={scrollerRef} className="bg-surface-canvas h-full overflow-y-auto">
      {/* THR-376 r2 A2: AppBar page-status chip. Shown only while the live
          snapshot is loaded and not failing. It describes browser polling
          only; source evidence freshness lives in the context band. */}
      {snapshot && !liveQ.isError && (
        <TopbarStatus>
          <StatusBadge tone="positive" dot label={t('health.topbar.live', { seconds: METRICS_POLL_SECONDS })} />
        </TopbarStatus>
      )}
      {/* a-health hl-wrap: 1120 centered cap (THR-099 Slice 7). */}
      <div className="max-w-content-wide mx-auto min-w-0 p-4 sm:p-8">
        <header className="mb-6">
          <PageTitle title={t('health.title')} lede={t('health.meta')} />
        </header>

        {liveQ.isError && (
          <div className="border-feedback-danger/30 bg-feedback-danger/5 mb-6 rounded-lg border p-4">
            <p className="text-feedback-danger text-sm">{t('health.liveError')}</p>
          </div>
        )}

        {/* 1. Context, then partial/unknown/stale warnings before content. */}
        <ContextBand
          live={liveQ}
          history={historyQ}
          windowLabel={windowLabel}
          clock={clock}
          uptime={snapshot ? fmtUptime(snapshot.uptime_seconds, t) : null}
          windowControl={<WindowToggle winIdx={winIdx} onChange={onChangeWindow} />}
        />
        <HealthWarnings live={liveQ} history={historyQ} clock={clock} />
        <CleanupNotice host={snapshot?.host_sessions} unavailable={liveQ.isError} />

        {/* 2. Investigation first in reading order; 3. work now beside it at
            desktop, one column on phone (Founder THR-408 design8). */}
        <div className="mb-8 grid grid-cols-1 gap-4 lg:grid-cols-2">
          <InvestigationPanel
            snapshot={snapshot}
            loading={loading}
            clock={clock}
            org={org}
            onOpenEvidence={openEvidence}
            onLeave={leave}
          />
          <WorkNowPanel snapshot={snapshot} loading={loading} clock={clock} />
        </div>

        {/* 4. Trends on a real time axis, then 5. supporting diagnostics. */}
        <TrendsSection
          history={historyQ.data}
          loading={historyQ.isLoading}
          error={historyQ.isError}
          range={win.token}
          windowLabel={windowLabel}
          selectedAt={selectedAt}
          onSelectedAtChange={setSelectedAt}
        />

        <h2 className="text-text-secondary text-body-sm mb-1 font-semibold">{t('health.diagnostics.title')}</h2>
        <p className="text-text-muted text-caption mb-3">{t('health.diag.meta')}</p>
        <div className="mb-8 grid grid-cols-1 gap-4 lg:grid-cols-2">
          <LateLoopsCard snapshot={snapshot} loading={loading} clock={clock} duration={duration} />
          <RunStepBackendCard snapshot={snapshot} loading={loading} clock={clock} duration={duration} />
          <ReceiptsCard snapshot={snapshot} loading={loading} clock={clock} duration={duration} onOpen={(id) => openEvidence('receipts', id)} />
          <HttpCard http={snapshot?.http} loading={loading} />
        </div>
      </div>
      <EvidenceDrawer
        view={view}
        snapshot={snapshot}
        windowLabel={windowLabel}
        windowMs={windowMs}
        onChange={setView}
        onClose={() => { setView(null); setListRestore(null); }}
        onLeave={leave}
        restore={listRestore}
        onRestored={onRestored}
        returnFocusId={returnFocusId}
        duration={duration}
      />
    </div>
  );
}
