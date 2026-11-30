/**
 * HealthPage — Runtime Health cockpit (THR-061 Slice 10 / #302).
 *
 * Renders the daemon-global operational metrics from two routes:
 *   - GET /api/v1/metrics          (live snapshot + pull-gauges, 15s)
 *   - GET /api/v1/metrics/history  (bounded bucketed history, 60s)
 *
 * THR-408 W1 hierarchy: context band → warnings → investigation (first in
 * reading order) beside work now → supporting diagnostics → interim trends.
 * No launch-failure rate or percentage widget exists (Founder design5).
 *
 * Honesty fence: every value below is a field the routes actually return
 * (see runtime/daemon/routes/metrics.py + metrics_store.py). No invented
 * metric, badge, dollar, or status. Latencies are seconds server-side and
 * are rendered as humanized durations (ms below 1 s, else seconds; THR-376 r2
 * H3) with the exact ms kept in a title. Pasture tokens only — zero raw hex.
 */
import { useMemo, useState, useCallback } from 'react';
import {
  CURRENT_REFRESH_MS,
  useMetrics,
  useMetricsHistory,
  useNow,
  type BucketedMetricsHistory,
  type HistoryWindow,
  type MetricsSnapshot,
  type LoopStats,
  type HttpRouteStats,
} from '@/hooks/metrics';
import { PageTitle } from '@/design-system/patterns/PageTitle';
import { StatusBadge } from '@/design-system/patterns/StatusBadge';
import { TopbarStatus } from '@/design-system/layouts/AppShell/TopbarSlots';
import { Sparkline } from '@/design-system/patterns/Sparkline';
import { SegmentedControl } from '@/design-system/primitives/SegmentedControl';
import { formatCount } from '@/lib/format';
import { cn } from '@/lib/utils';
import { useTranslation } from '@/hooks/i18n';
import { useOrgSlugOptional } from '@/lib/orgSlug';
import type { Locale, MessageKey, MessageParams } from '@/lib/i18n';
import { formatDateShapeFor } from '@/lib/i18n/format';
import { ContextBand, HealthWarnings, InvestigationPanel, WorkNowPanel, type LiveClock } from './HealthPanels';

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

/** Compact relative time from an ISO string, e.g. "12s ago", "3m ago". */
export function fmtRelTime(iso: string, t: Translate, now: number = Date.now()): string {
  const at = Date.parse(iso);
  if (Number.isNaN(at)) return iso;
  const deltaS = Math.max(0, Math.round((now - at) / 1000));
  if (deltaS < 60) return t('health.ago.seconds', { count: deltaS });
  const m = Math.floor(deltaS / 60);
  if (m < 60) return t('health.ago.minutes', { count: m });
  const h = Math.floor(m / 60);
  if (h < 24) return t('health.ago.hours', { count: h });
  return t('health.ago.days', { count: Math.floor(h / 24) });
}

const AGGREGATE_KEY = '__all__';

/* ------------------------------------------------------------------ */
/*  Loops table                                                        */
/* ------------------------------------------------------------------ */

interface LoopRow extends LoopStats {
  name: string;
}

function LoopsCard({
  loops,
  loading,
}: {
  loops: Record<string, LoopStats> | undefined;
  loading: boolean;
}): JSX.Element {
  const { t, locale } = useTranslation();
  const rows: LoopRow[] = useMemo(() => {
    if (!loops) return [];
    return Object.entries(loops)
      .map(([name, l]) => ({ name, ...l }))
      .sort((a, b) => a.name.localeCompare(b.name));
  }, [loops]);

  return (
    <section className="bg-surface-raised border-border-default shadow-pasture-sm rounded-lg border p-4">
      <h2 className="text-text-secondary text-body-sm mb-3 font-semibold">
        {t('health.loops.title')}
      </h2>
      {loading ? (
        <div className="animate-pulse space-y-2">
          {[1, 2, 3].map((i) => (
            <div key={i} className="bg-surface-raised h-8 rounded-sm" />
          ))}
        </div>
      ) : rows.length === 0 ? (
        <p className="text-text-muted text-sm">{t('health.loops.empty')}</p>
      ) : (
        <div className="overflow-x-auto" role="region" aria-label={t('health.loops.scroll')} tabIndex={0}>
          <table className="w-full text-left font-mono text-xs">
            <thead>
              {/* THR-376 r2 H3: 10px uppercase head band on surface-2 (sunken). */}
              <tr className="bg-surface-sunken text-text-muted border-border-default text-2xs border-b font-sans tracking-wider uppercase">
                <th className="px-3 py-2 font-semibold">{t('health.loops.column.loop')}</th>
                <th className="py-2 pr-3 text-right font-semibold">{t('health.loops.column.interval')}</th>
                <th className="py-2 pr-3 text-right font-semibold">{t('health.loops.column.lastDuration')}</th>
                <th className="py-2 pr-3 text-right font-semibold">{t('health.loops.column.lastTick')}</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.name} className="border-border-default border-b last:border-0">
                  <td className="text-text-primary px-3 py-2">{r.name}</td>
                  <td className="text-text-muted py-2 pr-3 text-right tabular-nums">
                    {t('health.loops.interval', { value: r.interval_seconds })}
                  </td>
                  <td
                    className="text-text-primary py-2 pr-3 text-right whitespace-nowrap tabular-nums"
                    title={fmtExactMs(r.last_duration_seconds, t, locale)}
                  >
                    {fmtMs(r.last_duration_seconds, t, locale)}
                  </td>
                  <td className="text-text-muted py-2 pr-3 text-right tabular-nums">
                    {fmtRelTime(r.last_tick_iso, t)}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}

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
      <h2 className="text-text-secondary text-body-sm mb-3 font-semibold">
        {t('health.http.title')}
      </h2>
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
/*  History trends — interim index-only Sparklines over bucket peaks    */
/*  (the time-axis trends chart is W2; the HTTP p95 history chart was   */
/*  removed by Founder THR-408 design7).                                */
/* ------------------------------------------------------------------ */

interface TrendDef {
  key: string;
  label: MessageKey;
  /** Fixed named series in bucketed /metrics/history. */
  series: string;
  variant: 'default' | 'green' | 'yellow' | 'red';
}

const TRENDS: TrendDef[] = [
  { key: 'queue', label: 'health.metric.queue', series: 'run_step_queue', variant: 'default' },
  { key: 'sessions', label: 'health.metric.sessions', series: 'executor_sessions', variant: 'green' },
  { key: 'tasks', label: 'health.metric.tasks', series: 'tasks', variant: 'default' },
  { key: 'jobs', label: 'health.metric.jobs', series: 'jobs', variant: 'yellow' },
];

/** Chronological bucket maxima. A null bucket (no samples) is a gap/unknown
 *  and is skipped — never zero-filled into a fake data point. */
function trendSeries(history: BucketedMetricsHistory | undefined, name: string): number[] {
  const max = history?.series[name]?.max ?? [];
  return max.filter((v): v is number => v != null && !Number.isNaN(v));
}

function TrendCard({
  def,
  series,
}: {
  def: TrendDef;
  series: number[];
}): JSX.Element {
  const { t } = useTranslation();
  const current = series.length > 0 ? series[series.length - 1]! : null;
  const peak = series.length > 0 ? Math.max(...series) : null;
  return (
    <div className="bg-surface-raised border-border-default shadow-pasture-sm rounded-lg border p-4">
      <div className="flex items-baseline justify-between gap-2">
        <p className="text-text-secondary text-task-meta font-medium">{t(def.label)}</p>
        <p className="text-text-muted text-2xs tabular-nums">
          {peak != null ? t('health.trends.peak', { value: fmtInt(peak) }) : ''}
        </p>
      </div>
      <p className="font-display text-h3 text-text-primary mt-2 font-medium tabular-nums">
        {current != null ? fmtInt(current) : '—'}
      </p>
      <div className="mt-3">
        {series.length >= 2 ? (
          <Sparkline data={series} width={220} height={40} variant={def.variant} />
        ) : (
          <p className="text-text-muted text-2xs">{t('health.trends.notEnough')}</p>
        )}
      </div>
    </div>
  );
}

function HistorySection({
  history,
  loading,
  error,
  windowLabel,
}: {
  history: BucketedMetricsHistory | undefined;
  loading: boolean;
  error: boolean;
  windowLabel: string;
}): JSX.Element {
  const { t } = useTranslation();
  const seriesByKey = useMemo(() => {
    const map: Record<string, number[]> = {};
    for (const def of TRENDS) map[def.key] = trendSeries(history, def.series);
    return map;
  }, [history]);

  const sampleCount = history?.coverage.samples ?? 0;

  return (
    <section>
      <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
        <h2 className="text-text-secondary text-body-sm font-semibold">
          {t('health.trends.title', { window: windowLabel })}
        </h2>
        {history && !error && (
          <span className="text-text-muted text-2xs tabular-nums">
            {t('health.trends.snapshots', { count: sampleCount })}
          </span>
        )}
      </div>
      {history && sampleCount > 0 && <p className="text-text-muted text-caption mb-3">{t('health.trends.caption')}</p>}
      {error && !history ? (
        <div className="bg-surface-raised border-border-default shadow-pasture-sm rounded-lg border p-8">
          <p className="text-feedback-danger text-sm">{t('health.trends.error')}</p>
        </div>
      ) : loading || !history ? (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4" aria-busy="true">
          {[1, 2, 3, 4].map((i) => (
            <div
              key={i}
              className="bg-surface-raised border-border-default shadow-pasture-sm rounded-lg border p-4"
            >
              <div className="animate-pulse space-y-3">
                <div className="bg-surface-sunken h-3 w-24 rounded-sm" />
                <div className="bg-surface-sunken h-12 w-16 rounded-sm" />
                <div className="bg-surface-sunken h-10 w-full rounded-sm" />
              </div>
            </div>
          ))}
        </div>
      ) : sampleCount === 0 ? (
        <div className="bg-surface-raised border-border-default shadow-pasture-sm rounded-lg border p-8">
          <p className="text-text-muted text-sm">{t('health.trends.empty')}</p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
          {TRENDS.map((def) => (
            <TrendCard key={def.key} def={def} series={seriesByKey[def.key] ?? []} />
          ))}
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

export function HealthPage(): JSX.Element {
  const { t } = useTranslation();
  const org = useOrgSlugOptional();
  const [winIdx, setWinIdx] = useState<number>(loadWindowIdx);
  const win = WINDOWS[winIdx]!;

  const liveQ = useMetrics();
  const historyQ = useMetricsHistory(win.token);
  const now = useNow();

  const onChangeWindow = useCallback((i: number) => {
    setWinIdx(i);
    saveWindowIdx(i);
  }, []);

  const snapshot = liveQ.data;
  const loading = liveQ.isLoading;
  const clock: LiveClock = { asOf: snapshot?.as_of, receivedAt: liveQ.dataUpdatedAt, now };
  const windowLabel = t(win.label);

  return (
    <div className="bg-surface-canvas h-full overflow-y-auto">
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
          <InvestigationPanel snapshot={snapshot} loading={loading} clock={clock} org={org} />
          <WorkNowPanel snapshot={snapshot} loading={loading} clock={clock} />
        </div>

        {/* Supporting diagnostics (unchanged tables; redesign is W3). */}
        <h2 className="text-text-secondary text-body-sm mb-3 font-semibold">{t('health.diagnostics.title')}</h2>
        <div className="mb-8 grid grid-cols-1 gap-4 lg:grid-cols-2">
          <LoopsCard loops={snapshot?.loops} loading={loading} />
          <HttpCard http={snapshot?.http} loading={loading} />
        </div>

        <HistorySection
          history={historyQ.data}
          loading={historyQ.isLoading}
          error={historyQ.isError}
          windowLabel={windowLabel}
        />
      </div>
    </div>
  );
}
