/**
 * Health reliability W2 trends (THR-408 handoff v1.1 hierarchy item 4, states
 * S05/S06/S10/S13): a real time axis over the requested window [since, until)
 * for bounded bucketed `/metrics/history`, with a shared keyboard/touch
 * inspector.
 *
 * Honesty fence (every mark is a field the bucketed API returns):
 *   - x is real elapsed time between the response's normalized `since` and
 *     `until`; ticks are local wall-clock times, so a DST change shows as
 *     uneven tick spacing, never a stretched axis.
 *   - y is the bucket's sampled maximum. The API reports peaks per bucket, not
 *     the instant inside it, so a peak's time is its bucket interval.
 *   - A bucket with no samples is a gap (hatched). A line never joins two
 *     buckets unless the API's minute-slot counts prove the collection gap
 *     between them is under 180s (see `joinBoundMs`), and never across a
 *     restart, a bucket missing two or more minute slots, or a bucket where
 *     the source value is missing from some samples (unconnected hollow points).
 *   - Explicit restart: the boot ID changed inside a bucket or between adjacent
 *     sampled buckets. Inferred restart: the boot ID changed across a gap, or
 *     only the daemon start time changed, so the moment is unknown. A boundary
 *     restart reads previous bucket's last boot → this bucket's last boot.
 *   - Markers are capped per kind; overflow says "more", never an exact total.
 *   - No percentage or rate anywhere (Founder THR-408 design5, permanent).
 */
import { useCallback, useEffect, useId, useMemo, useRef, useState, type KeyboardEvent, type PointerEvent, type RefObject } from 'react';
import type { BucketedMetricsHistory, HistoryWindow } from '@/hooks/metrics';
import { useTranslation } from '@/hooks/i18n';
import { formatCount } from '@/lib/format';
import { formatDateShapeFor } from '@/lib/i18n/format';
import type { Locale, MessageKey } from '@/lib/i18n';

type Bucket = BucketedMetricsHistory['buckets'][number];

/** Proposed marker cap per kind (handoff v1.1 "Bounded history"). */
export const MARKER_CAP = 200;
/** Missing minute slots that make a bucket partial (unconnected). */
const PARTIAL_MISSING_SLOTS = 2;
/** Collection gap above which a line must break (D3 history staleness, 180s). */
const MAX_JOIN_MS = 180_000;
/** The API counts valid samples per UTC minute slot (`cadence_seconds` 60). */
const SLOT_MS = 60_000;

export interface BucketView {
  index: number;
  since: number;
  until: number;
  samples: number;
  observed: number;
  expected: number;
  invalid: number;
  gap: boolean;
  /** Sampled, but at least PARTIAL_MISSING_SLOTS minute slots are missing. */
  partial: boolean;
  restart: 'explicit' | 'inferred' | null;
  /**
   * Explicit restart's "from" boot: the previous sampled bucket's last boot
   * for a boundary change, else this bucket's first boot; null when unknown.
   */
  restartFrom: string | null;
  /** Samples in this bucket carried no boot identity. */
  unknownEpochSamples: number;
  raw: Bucket;
}

/** Classify buckets; pure so it can be reasoned about apart from rendering. */
export function classifyBuckets(history: BucketedMetricsHistory): BucketView[] {
  let previousStart: string | null = null;
  return history.buckets.map((b, index) => {
    const previous = index > 0 ? history.buckets[index - 1]! : null;
    const r = b.restart;
    let restart: BucketView['restart'] = null;
    let restartFrom: string | null = null;
    if (r && !b.gap) {
      const adjacentKnown = !!previous && !previous.gap && !!previous.restart?.last_boot_id;
      if (r.changed_since_previous && adjacentKnown) restartFrom = previous.restart!.last_boot_id;
      else if (r.spans_restart) restartFrom = r.first_boot_id;
      if (r.spans_restart || (r.changed_since_previous && adjacentKnown)) restart = 'explicit';
      else if (r.changed_since_previous) restart = 'inferred';
      else if (
        r.earliest_daemon_started_at && r.latest_daemon_started_at &&
        (r.earliest_daemon_started_at !== r.latest_daemon_started_at ||
          (previousStart !== null && r.earliest_daemon_started_at !== previousStart))
      ) restart = 'inferred';
      if (r.latest_daemon_started_at) previousStart = r.latest_daemon_started_at;
    }
    return {
      index,
      since: Date.parse(b.since),
      until: Date.parse(b.until),
      samples: b.samples,
      observed: b.observed_slots,
      expected: b.expected_slots,
      invalid: b.invalid_samples,
      gap: b.gap || b.samples === 0,
      partial: !b.gap && b.samples > 0 && b.expected_slots - b.observed_slots >= PARTIAL_MISSING_SLOTS,
      restart,
      restartFrom,
      unknownEpochSamples: r?.unknown_samples ?? 0,
      raw: b,
    };
  });
}

/**
 * Upper bound (exclusive) on the collection gap between the last valid sample
 * in `a` and the first in `b`, with `emptyMs` of empty buckets between them,
 * from slot counts alone (the API exposes no in-bucket sample times). With O
 * of E minute slots observed, the last observed slot is at least the O-th, so
 * the last sample is no earlier than slot O-1's start; symmetrically the first
 * sample is before the end of slot E-O. A bucket with no observed slots gives
 * no bound and spans its whole width.
 */
function joinBoundMs(a: BucketView, emptyMs: number, b: BucketView): number {
  const firstSlot = (v: BucketView): number => Math.floor(v.since / SLOT_MS) * SLOT_MS;
  const tail = a.observed > 0 ? a.until - Math.max(a.since, firstSlot(a) + (a.observed - 1) * SLOT_MS) : a.until - a.since;
  const head = b.observed > 0 ? Math.min(b.until, firstSlot(b) + (b.expected - b.observed + 1) * SLOT_MS) - b.since : b.until - b.since;
  return tail + emptyMs + head;
}

/* ------------------------------------------------------------------ */
/*  Series shown as charts                                              */
/* ------------------------------------------------------------------ */

interface ChartDef {
  series: string;
  label: MessageKey;
  definition: MessageKey;
}

const CHARTS: ChartDef[] = [
  { series: 'tasks', label: 'health.metric.tasks', definition: 'health.trends.def.tasks' },
  { series: 'executor_sessions', label: 'health.metric.sessions', definition: 'health.trends.def.sessions' },
  { series: 'host_queue', label: 'health.work.queue', definition: 'health.trends.def.hostQueue' },
  { series: 'run_step_queue', label: 'health.metric.queue', definition: 'health.trends.def.runStepQueue' },
  { series: 'jobs', label: 'health.metric.jobs', definition: 'health.trends.def.jobs' },
  { series: 'launch_failed_before_start', label: 'health.trends.series.failedBeforeStart', definition: 'health.trends.def.failedBeforeStart' },
];

interface SeriesPoint {
  value: number | null;
  samples: number;
  /** Bucket sampled, but this source value is missing from some samples. */
  sourcePartial: boolean;
}

function seriesPoints(history: BucketedMetricsHistory, views: BucketView[], name: string): SeriesPoint[] {
  const s = history.series[name];
  return views.map((v) => {
    const value = s?.max[v.index] ?? null;
    const samples = s?.samples[v.index] ?? 0;
    const present = !v.gap && samples > 0 && value != null && Number.isFinite(value);
    return { value: present ? value : null, samples, sourcePartial: present && samples < v.samples };
  });
}

function peakOf(points: SeriesPoint[]): { index: number; value: number } | null {
  let best: { index: number; value: number } | null = null;
  points.forEach((p, index) => {
    if (p.value != null && (best === null || p.value > best.value)) best = { index, value: p.value };
  });
  return best;
}

/* ------------------------------------------------------------------ */
/*  Time helpers (browser timezone; DST-aware via local Date arithmetic) */
/* ------------------------------------------------------------------ */

/** `UTC−04:00` for the browser's offset at `t` (machine-style, locale-free). */
export function utcOffsetLabel(t: number): string {
  const minutes = -new Date(t).getTimezoneOffset();
  const sign = minutes < 0 ? '−' : '+';
  const abs = Math.abs(minutes);
  return `UTC${sign}${String(Math.floor(abs / 60)).padStart(2, '0')}:${String(abs % 60).padStart(2, '0')}`;
}

/** First instant in [since, until) whose UTC offset differs from `since`'s, to the minute. */
export function clockChange(since: number, until: number): number | null {
  const offset = (t: number): number => new Date(t).getTimezoneOffset();
  if (offset(since) === offset(until - 1)) return null;
  let lo = since;
  let hi = until - 1;
  while (hi - lo > 60_000) {
    const mid = lo + Math.floor((hi - lo) / 2);
    if (offset(mid) === offset(since)) lo = mid;
    else hi = mid;
  }
  return hi;
}

/** Local wall-clock ticks: 10 min (1h), 3 h (24h), local midnight (7d). */
export function localTicks(since: number, until: number, range: HistoryWindow): number[] {
  const ticks: number[] = [];
  const d = new Date(since);
  if (range === '1h') {
    d.setSeconds(0, 0);
    while (d.getTime() < since || d.getMinutes() % 10 !== 0) d.setMinutes(d.getMinutes() + 1);
    for (; d.getTime() < until; d.setMinutes(d.getMinutes() + 10)) ticks.push(d.getTime());
  } else if (range === '24h') {
    d.setMinutes(0, 0, 0);
    while (d.getTime() < since || d.getHours() % 3 !== 0) d.setHours(d.getHours() + 1);
    while (d.getTime() < until) {
      ticks.push(d.getTime());
      const next = new Date(d);
      next.setHours(d.getHours() + 3);
      // Spring-forward can land on a non-multiple hour; realign forward.
      while (next.getHours() % 3 !== 0) next.setHours(next.getHours() + 1);
      d.setTime(next.getTime());
    }
  } else {
    d.setHours(0, 0, 0, 0);
    if (d.getTime() < since) d.setDate(d.getDate() + 1);
    for (; d.getTime() < until; d.setDate(d.getDate() + 1)) {
      d.setHours(0, 0, 0, 0);
      ticks.push(d.getTime());
    }
  }
  return ticks;
}

function tickLabel(t: number, range: HistoryWindow, locale: Locale): string {
  return formatDateShapeFor(locale, t, range === '7d' ? 'monthDay' : 'clock24');
}

/** Interval in local time; with `withOffset` (a window containing a clock change) each end carries its UTC offset, so a repeated hour stays unambiguous. */
function intervalLabel(v: Pick<BucketView, 'since' | 'until'>, locale: Locale, withOffset = false): string {
  const end = (t: number): string => `${formatDateShapeFor(locale, t, 'monthDayClock24')}${withOffset ? ` (${utcOffsetLabel(t)})` : ''}`;
  return `${end(v.since)} – ${end(v.until)}`;
}

function useElementWidth(): [RefObject<HTMLDivElement>, number] {
  const ref = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    setWidth(Math.floor(el.getBoundingClientRect().width));
    const observer = new ResizeObserver((entries) => {
      const entry = entries[0];
      if (entry) setWidth(Math.floor(entry.contentRect.width));
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return [ref, width];
}

/** Next/previous bucket carrying a gap, restart, invalid or partial marker. */
function isMarked(v: BucketView): boolean {
  return v.gap || v.restart !== null || v.invalid > 0 || v.partial;
}

function stepToMarker(views: BucketView[], from: number, direction: 1 | -1): number {
  const n = views.length;
  let i = from + direction;
  // Leave the current gap run first, then land on the START of any gap run.
  if (views[from]?.gap) while (i >= 0 && i < n && views[i]!.gap) i += direction;
  for (; i >= 0 && i < n; i += direction) {
    if (!isMarked(views[i]!)) continue;
    if (views[i]!.gap && direction === -1) while (i > 0 && views[i - 1]!.gap) i -= 1;
    return i;
  }
  return from;
}

/* ------------------------------------------------------------------ */
/*  One chart                                                           */
/* ------------------------------------------------------------------ */

const PLOT_H = 88;
const LANE_H = 16;
const AXIS_H = 18;
const LEFT = 32;
const RIGHT = 8;
const TOP = 6;

interface ChartProps {
  def: ChartDef;
  history: BucketedMetricsHistory;
  views: BucketView[];
  range: HistoryWindow;
  selected: number | null;
  onSelect: (index: number, origin: 'keyboard' | 'pointer' | 'button') => void;
}

function TimeAxisChart({ def, history, views, range, selected, onSelect }: ChartProps): JSX.Element {
  const { t, locale } = useTranslation();
  const [ref, width] = useElementWidth();
  const uid = useId().replace(/[^a-zA-Z0-9_-]/g, '');
  const points = useMemo(() => seriesPoints(history, views, def.series), [history, views, def.series]);
  const peak = peakOf(points);
  const since = Date.parse(history.since);
  const until = Date.parse(history.until);
  const span = Math.max(1, until - since);
  const plotW = Math.max(40, width - LEFT - RIGHT);
  const x = (time: number): number => LEFT + ((time - since) / span) * plotW;
  const yMax = Math.max(1, peak?.value ?? 0);
  const y = (value: number): number => TOP + PLOT_H - (value / yMax) * PLOT_H;
  const height = TOP + PLOT_H + LANE_H + AXIS_H;
  const laneY = TOP + PLOT_H + 4;

  // Connected segments: never across a restart, a partial or source-partial
  // bucket, or between buckets whose slot counts cannot prove the collection
  // gap between them is under 180s (joinBoundMs), empty buckets or not.
  const segments: string[] = [];
  let current: string[] = [];
  let emptyMs = 0;
  let previousSpans = false;
  let previous: BucketView | null = null;
  points.forEach((p, i) => {
    const v = views[i]!;
    if (v.gap) {
      emptyMs += v.until - v.since;
      return;
    }
    const solid = p.value != null && !v.partial && !p.sourcePartial;
    const hiddenGap = previous === null || joinBoundMs(previous, emptyMs, v) > MAX_JOIN_MS;
    const breakBefore = !solid || hiddenGap || v.restart !== null || previousSpans;
    if (breakBefore && current.length > 0) {
      segments.push(current.join(' '));
      current = [];
    }
    if (solid) current.push(`${x((v.since + v.until) / 2).toFixed(1)},${y(p.value!).toFixed(1)}`);
    emptyMs = 0;
    previous = v;
    previousSpans = v.raw.restart?.spans_restart ?? false;
  });
  if (current.length > 0) segments.push(current.join(' '));

  // Merge consecutive gap buckets into hatched runs.
  const gapRuns: Array<[number, number]> = [];
  views.forEach((v) => {
    if (!v.gap) return;
    const last = gapRuns[gapRuns.length - 1];
    if (last && last[1] === v.since) last[1] = v.until;
    else gapRuns.push([v.since, v.until]);
  });

  const restarts = views.filter((v) => v.restart !== null);
  const invalid = views.filter((v) => v.invalid > 0);
  const ticks = localTicks(since, until, range);
  const labelEvery = Math.max(1, Math.ceil((ticks.length * 44) / plotW));
  const change = clockChange(since, until);
  const sel = selected !== null ? views[selected] : undefined;
  const selPoint = selected !== null ? points[selected] : undefined;

  const valueText = sel
    ? [
        intervalLabel(sel, locale, change !== null),
        sel.gap ? t('health.trends.inspect.gap')
          : selPoint?.value != null ? t('health.trends.inspect.peakValue', { value: formatCount(selPoint.value) })
          : t('health.trends.inspect.noValue'),
        sel.restart === 'explicit' ? t('health.trends.marker.restartExplicit')
          : sel.restart === 'inferred' ? t('health.trends.marker.restartInferred') : null,
        sel.invalid > 0 ? t('health.trends.marker.invalid') : null,
        sel.partial ? t('health.trends.marker.partial') : null,
      ].filter(Boolean).join(' · ')
    : t('health.trends.inspect.none');

  const onKeyDown = (event: KeyboardEvent<HTMLDivElement>): void => {
    const last = views.length - 1;
    const from = selected ?? last;
    let next: number | null = null;
    if (event.key === 'ArrowLeft') next = selected === null ? last : Math.max(0, from - 1);
    else if (event.key === 'ArrowRight') next = selected === null ? last : Math.min(last, from + 1);
    else if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = last;
    else if (event.key === 'PageUp') next = stepToMarker(views, from, -1);
    else if (event.key === 'PageDown') next = stepToMarker(views, from, 1);
    if (next === null) return;
    event.preventDefault();
    onSelect(next, 'keyboard');
  };

  const onPointerDown = (event: PointerEvent<HTMLDivElement>): void => {
    const rect = event.currentTarget.getBoundingClientRect();
    const time = since + ((event.clientX - rect.left - LEFT) / plotW) * span;
    const index = views.findIndex((v) => time >= v.since && time < v.until);
    if (index >= 0) onSelect(index, 'pointer');
  };

  return (
    <figure className="bg-surface-raised border-border-default shadow-pasture-sm min-w-0 rounded-lg border p-4">
      <figcaption className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-1">
        <span className="text-text-primary text-body-sm font-semibold">{t(def.label)}</span>
        {peak ? (
          <button
            type="button"
            className="text-accent-text text-caption underline-offset-2 hover:underline focus-visible:underline"
            onClick={() => onSelect(peak.index, 'button')}
          >
            {t('health.trends.peakAt', { value: formatCount(peak.value), interval: intervalLabel(views[peak.index]!, locale, change !== null) })}
          </button>
        ) : (
          <span className="text-text-muted text-caption">{t('health.trends.noValues')}</span>
        )}
      </figcaption>
      <div
        ref={ref}
        role="slider"
        tabIndex={0}
        aria-label={t('health.trends.chartLabel', { series: t(def.label) })}
        aria-valuemin={0}
        aria-valuemax={Math.max(0, views.length - 1)}
        aria-valuenow={selected ?? views.length - 1}
        aria-valuetext={valueText}
        aria-describedby="health-trends-help"
        onKeyDown={onKeyDown}
        onPointerDown={onPointerDown}
        className="focus-visible:ring-accent-ring mt-2 cursor-crosshair touch-manipulation rounded-sm outline-none focus-visible:ring-2"
      >
        {width > 0 && (
          <svg width={width} height={height} aria-hidden="true" className="block">
            <defs>
              <pattern id={`hatch-${uid}`} width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
                <line x1="0" y1="0" x2="0" y2="6" strokeWidth="2" className="stroke-border-strong" />
              </pattern>
            </defs>
            {/* Plot frame and y extent (0 and the window's sampled peak). */}
            <line x1={LEFT} x2={LEFT + plotW} y1={TOP + PLOT_H} y2={TOP + PLOT_H} className="stroke-border-default" />
            <line x1={LEFT} x2={LEFT + plotW} y1={TOP} y2={TOP} strokeDasharray="2 3" className="stroke-border-subtle" />
            <text x={LEFT - 4} y={TOP + 4} textAnchor="end" className="fill-text-muted text-2xs tabular-nums">{formatCount(yMax)}</text>
            <text x={LEFT - 4} y={TOP + PLOT_H} textAnchor="end" className="fill-text-muted text-2xs tabular-nums">0</text>
            {gapRuns.map(([a, b]) => (
              <rect key={a} x={x(a)} y={TOP} width={Math.max(1, x(b) - x(a))} height={PLOT_H} fill={`url(#hatch-${uid})`} className="opacity-60" />
            ))}
            {sel && (
              <rect x={x(sel.since)} y={TOP} width={Math.max(2, x(sel.until) - x(sel.since))} height={PLOT_H + LANE_H} className="fill-accent-soft opacity-70" />
            )}
            {sel && (
              <line x1={x((sel.since + sel.until) / 2)} x2={x((sel.since + sel.until) / 2)} y1={TOP} y2={TOP + PLOT_H + LANE_H} strokeWidth={1.5} strokeDasharray="4 2" className="stroke-text-secondary" />
            )}
            {change !== null && (
              <line x1={x(change)} x2={x(change)} y1={TOP} y2={TOP + PLOT_H + LANE_H} strokeDasharray="1 2" className="stroke-text-muted" />
            )}
            {segments.map((pts) => (
              <polyline key={pts} points={pts} fill="none" strokeWidth={1.5} className="stroke-accent-default" />
            ))}
            {points.map((p, i) => {
              if (p.value == null) return null;
              const v = views[i]!;
              const hollow = v.partial || p.sourcePartial;
              return (
                <circle
                  key={v.since}
                  cx={x((v.since + v.until) / 2)}
                  cy={y(p.value)}
                  r={hollow ? 2.5 : 1.75}
                  strokeWidth={hollow ? 1.25 : 0}
                  className={hollow ? 'fill-surface-raised stroke-accent-default' : 'fill-accent-default'}
                />
              );
            })}
            {sel && selPoint?.value != null && (
              <circle cx={x((sel.since + sel.until) / 2)} cy={y(selPoint.value)} r={4.5} strokeWidth={2} className="fill-surface-raised stroke-text-primary" />
            )}
            {/* Event lane: ▼ explicit restart, ▽ inferred restart, ✕ invalid samples. */}
            {restarts.slice(0, MARKER_CAP).map((v) => {
              const cx = x(v.raw.restart?.spans_restart ? (v.since + v.until) / 2 : v.since);
              return (
                <path
                  key={`r${v.since}`}
                  d={`M${cx - 4},${laneY} L${cx + 4},${laneY} L${cx},${laneY + 7} Z`}
                  strokeWidth={1.25}
                  className={v.restart === 'explicit' ? 'fill-text-primary stroke-text-primary' : 'fill-surface-raised stroke-text-primary'}
                />
              );
            })}
            {invalid.slice(0, MARKER_CAP).map((v) => {
              const cx = x((v.since + v.until) / 2);
              return (
                <path key={`i${v.since}`} d={`M${cx - 3},${laneY + 1} L${cx + 3},${laneY + 7} M${cx + 3},${laneY + 1} L${cx - 3},${laneY + 7}`} strokeWidth={1.5} className="stroke-feedback-danger" />
              );
            })}
            {ticks.map((tick, i) => (
              <g key={tick}>
                <line x1={x(tick)} x2={x(tick)} y1={TOP + PLOT_H} y2={TOP + PLOT_H + 3} className="stroke-border-strong" />
                {i % labelEvery === 0 && (
                  <text x={x(tick)} y={height - 4} textAnchor="middle" className="fill-text-muted text-2xs tabular-nums">
                    {tickLabel(tick, range, locale)}
                  </text>
                )}
              </g>
            ))}
          </svg>
        )}
      </div>
      {(restarts.length > MARKER_CAP || invalid.length > MARKER_CAP) && (
        <p className="text-text-muted text-caption mt-1">{t('health.trends.markersMore')}</p>
      )}
    </figure>
  );
}

/* ------------------------------------------------------------------ */
/*  Inspector                                                           */
/* ------------------------------------------------------------------ */

function shortBoot(id: string | null): string {
  return id ? id.slice(0, 8) : '—';
}

function Inspector({
  history,
  views,
  selected,
  onSelect,
}: {
  history: BucketedMetricsHistory;
  views: BucketView[];
  selected: number | null;
  onSelect: (index: number, origin: 'button') => void;
}): JSX.Element {
  const { t, locale } = useTranslation();
  const v = selected !== null ? views[selected] : undefined;
  const r = v?.raw.restart;
  const last = views.length - 1;
  const from = selected ?? last;
  const time = (iso: string): string => formatDateShapeFor(locale, new Date(iso), 'dateTime');

  return (
    <section aria-labelledby="health-inspector-title" className="bg-surface-raised border-border-default shadow-pasture-sm mt-4 min-w-0 rounded-lg border p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="health-inspector-title" className="text-text-primary text-body-sm font-semibold">
          {v ? t('health.trends.inspect.title', { interval: intervalLabel(v, locale), offset: utcOffsetLabel(v.since) }) : t('health.trends.inspect.titleNone')}
        </h3>
        <div className="flex flex-wrap gap-2" role="group" aria-label={t('health.trends.inspect.nav')}>
          {([
            ['health.trends.inspect.prevMarker', () => stepToMarker(views, from, -1)],
            ['health.trends.inspect.earlier', () => (selected === null ? last : Math.max(0, from - 1))],
            ['health.trends.inspect.later', () => (selected === null ? last : Math.min(last, from + 1))],
            ['health.trends.inspect.nextMarker', () => stepToMarker(views, from, 1)],
          ] as const).map(([key, target]) => (
            <button
              key={key}
              type="button"
              onClick={() => onSelect(target(), 'button')}
              className="border-border-default text-text-primary hover:bg-surface-hover focus-visible:ring-accent-ring text-caption min-h-8 rounded-md border px-2.5 py-1 outline-none focus-visible:ring-2"
            >
              {t(key)}
            </button>
          ))}
        </div>
      </div>

      {!v ? (
        <p className="text-text-secondary text-body-sm mt-2">{t('health.trends.inspect.hint')}</p>
      ) : (
        <div className="mt-3 grid grid-cols-1 gap-4 lg:grid-cols-2">
          <dl className="text-body-sm space-y-2">
            <div>
              <dt className="text-text-secondary text-label">{t('health.trends.inspect.coverage')}</dt>
              <dd className="text-text-primary break-words">
                {v.gap ? (
                  <><span aria-hidden="true">▨ </span>{t('health.trends.inspect.gapDetail', { expected: formatCount(v.expected) })}</>
                ) : (
                  t('health.trends.inspect.samples', { samples: formatCount(v.samples), observed: formatCount(v.observed), expected: formatCount(v.expected) })
                )}
                {v.partial && <span className="text-text-muted block"><span aria-hidden="true">○ </span>{t('health.trends.inspect.partial')}</span>}
                {v.invalid > 0 && (
                  <span className="text-text-muted block"><span aria-hidden="true">✕ </span>{t('health.trends.inspect.invalid', { count: v.invalid })}</span>
                )}
              </dd>
            </div>
            <div>
              <dt className="text-text-secondary text-label">{t('health.trends.inspect.restart')}</dt>
              <dd className="text-text-primary break-words">
                {v.restart === 'explicit' ? (
                  <><span aria-hidden="true">▼ </span>{v.restartFrom
                    ? t('health.trends.inspect.restartExplicit', { from: shortBoot(v.restartFrom), to: shortBoot(r?.last_boot_id ?? null), count: r?.epoch_count ?? 0 })
                    : t('health.trends.inspect.restartExplicitNoPair', { to: shortBoot(r?.last_boot_id ?? null), count: r?.epoch_count ?? 0 })}</>
                ) : v.restart === 'inferred' ? (
                  <><span aria-hidden="true">▽ </span>{t('health.trends.inspect.restartInferred')}</>
                ) : v.gap ? (
                  t('health.trends.inspect.restartGap')
                ) : (
                  t('health.trends.inspect.restartNone')
                )}
                {r?.latest_daemon_started_at && (
                  <span className="text-text-muted block">{t('health.trends.inspect.started', { time: time(r.latest_daemon_started_at) })}</span>
                )}
                {v.unknownEpochSamples > 0 && (
                  <span className="text-text-muted block">{t('health.trends.inspect.unknownEpoch', { count: v.unknownEpochSamples })}</span>
                )}
              </dd>
            </div>
          </dl>
          <div className="min-w-0 overflow-x-auto" role="region" aria-label={t('health.trends.inspect.values')} tabIndex={0}>
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="bg-surface-sunken text-text-muted border-border-default text-2xs border-b tracking-wider uppercase">
                  <th className="px-3 py-2 font-semibold">{t('health.trends.inspect.series')}</th>
                  <th className="px-3 py-2 text-right font-semibold">{t('health.trends.inspect.peak')}</th>
                  <th className="px-3 py-2 text-right font-semibold">{t('health.trends.inspect.mean')}</th>
                  <th className="px-3 py-2 text-right font-semibold">{t('health.trends.inspect.sourceSamples')}</th>
                </tr>
              </thead>
              <tbody>
                {CHARTS.map((def) => {
                  const s = history.series[def.series];
                  const max = s?.max[v.index];
                  const mean = s?.mean[v.index];
                  const n = s?.samples[v.index] ?? 0;
                  const none = v.gap || n === 0 || max == null;
                  return (
                    <tr key={def.series} className="border-border-default border-b last:border-0">
                      <td className="text-text-primary px-3 py-2">{t(def.label)}</td>
                      <td className="text-text-primary px-3 py-2 text-right tabular-nums">{none ? t('health.inv.unknown') : formatCount(max)}</td>
                      <td className="text-text-muted px-3 py-2 text-right tabular-nums">
                        {none || mean == null ? '—' : new Intl.NumberFormat(locale, { maximumFractionDigits: 1 }).format(mean)}
                      </td>
                      <td className="text-text-muted px-3 py-2 text-right tabular-nums">
                        {t('health.trends.inspect.sourceOf', { present: formatCount(n), samples: formatCount(v.samples) })}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <details className="mt-3">
        <summary className="text-text-secondary text-body-sm cursor-pointer font-medium">{t('health.trends.def.title')}</summary>
        <ul className="text-text-secondary text-caption mt-2 space-y-1 break-words">
          {CHARTS.map((def) => (
            <li key={def.series}>
              <span className="text-text-primary font-medium">{t(def.label)}</span>{' '}
              <span className="font-mono">({def.series})</span> — {t(def.definition)}
            </li>
          ))}
          <li>{t('health.trends.def.coverage', { basis: history.coverage.basis, cadence: history.coverage.cadence_seconds })}</li>
        </ul>
      </details>
    </section>
  );
}

/* ------------------------------------------------------------------ */
/*  Section                                                             */
/* ------------------------------------------------------------------ */

export interface TrendsSectionProps {
  history: BucketedMetricsHistory | undefined;
  loading: boolean;
  error: boolean;
  range: HistoryWindow;
  windowLabel: string;
  /** Inspected time, owned by the page so back/close can restore it (W3). */
  selectedAt: number | null;
  onSelectedAtChange: (at: number | null) => void;
}

export function TrendsSection({ history, loading, error, range, windowLabel, selectedAt, onSelectedAtChange: setSelectedAt }: TrendsSectionProps): JSX.Element {
  const { t, locale } = useTranslation();
  const views = useMemo(() => (history ? classifyBuckets(history) : []), [history]);
  // Selection is a TIME, not an index: each 60s refresh rolls the window and
  // re-buckets, and a window change re-buckets entirely. Resolving the time
  // against the current buckets keeps the inspected moment stable.
  const [announce, setAnnounce] = useState('');

  const selected = useMemo(() => {
    if (selectedAt === null || views.length === 0) return null;
    const first = views[0]!;
    const last = views[views.length - 1]!;
    if (selectedAt < first.since || selectedAt >= last.until) return null;
    const index = views.findIndex((v) => selectedAt >= v.since && selectedAt < v.until);
    return index >= 0 ? index : null;
  }, [selectedAt, views]);

  const onSelect = useCallback((index: number, origin: 'keyboard' | 'pointer' | 'button') => {
    const v = views[index];
    if (!v) return;
    setSelectedAt((v.since + v.until) / 2);
    // Announce only user-driven moves; refreshes never announce numbers.
    if (origin !== 'pointer') setAnnounce(intervalLabel(v, locale));
  }, [views, locale, setSelectedAt]);

  const sampleCount = history?.coverage.samples ?? 0;
  const since = history ? Date.parse(history.since) : null;
  const until = history ? Date.parse(history.until) : null;
  const change = since !== null && until !== null ? clockChange(since, until) : null;
  const restartTotal = views.filter((v) => v.restart !== null).length;
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;

  return (
    <section aria-labelledby="health-trends-title" className="mb-8">
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <h2 id="health-trends-title" className="text-text-secondary text-body-sm font-semibold">
          {t('health.trends.title', { window: windowLabel })}
        </h2>
        {history && !error && (
          <span className="text-text-muted text-2xs tabular-nums">{t('health.trends.snapshots', { count: sampleCount })}</span>
        )}
      </div>
      <p id="health-trends-help" className="text-text-muted text-caption mb-1">{t('health.trends.help')}</p>
      {history && (
        <p className="text-text-muted text-caption mb-1">
          {t('health.trends.axis', { since: formatDateShapeFor(locale, since!, 'dateTime'), until: formatDateShapeFor(locale, until!, 'dateTime'), zone, offset: utcOffsetLabel(since!) })}
          {change !== null && (
            <span className="block">{t('health.trends.clockChange', { time: formatDateShapeFor(locale, change, 'dateTime'), from: utcOffsetLabel(change - 60_000), to: utcOffsetLabel(change) })}</span>
          )}
        </p>
      )}
      {history && sampleCount > 0 && (
        <p className="text-text-muted text-caption mb-3">
          <span aria-hidden="true">●</span> {t('health.trends.legend.full')} · <span aria-hidden="true">○</span> {t('health.trends.legend.partial')} ·{' '}
          <span aria-hidden="true">▨</span> {t('health.trends.legend.gap')} · <span aria-hidden="true">▼</span> {t('health.trends.legend.restartExplicit')} ·{' '}
          <span aria-hidden="true">▽</span> {t('health.trends.legend.restartInferred')} · <span aria-hidden="true">✕</span> {t('health.trends.legend.invalid')}
          {restartTotal > MARKER_CAP && <span className="block">{t('health.trends.markersMore')}</span>}
        </p>
      )}
      <p className="sr-only" aria-live="polite">{announce}</p>

      {error && !history ? (
        <div className="bg-surface-raised border-border-default shadow-pasture-sm rounded-lg border p-8">
          <p className="text-feedback-danger text-sm">{t('health.trends.error')}</p>
        </div>
      ) : loading || !history ? (
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2" aria-busy="true">
          {[1, 2].map((i) => (
            <div key={i} className="bg-surface-raised border-border-default shadow-pasture-sm rounded-lg border p-4">
              <p className="text-text-muted text-caption">{t('health.context.windowPending', { window: windowLabel })}</p>
              <div className="bg-surface-sunken mt-3 h-24 w-full animate-pulse rounded-sm" />
            </div>
          ))}
        </div>
      ) : history.coverage.status === 'unavailable' ? (
        <div className="bg-surface-raised border-border-default shadow-pasture-sm rounded-lg border p-8">
          <p className="text-text-muted text-sm">{t('health.coverage.unavailable')}</p>
        </div>
      ) : sampleCount === 0 ? (
        <div className="bg-surface-raised border-border-default shadow-pasture-sm rounded-lg border p-8">
          <p className="text-text-muted text-sm">{t('health.trends.empty')}</p>
        </div>
      ) : (
        <>
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
            {CHARTS.map((def) => (
              <TimeAxisChart key={def.series} def={def} history={history} views={views} range={range} selected={selected} onSelect={onSelect} />
            ))}
          </div>
          <Inspector history={history} views={views} selected={selected} onSelect={onSelect} />
        </>
      )}
    </section>
  );
}
