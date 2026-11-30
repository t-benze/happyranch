/**
 * Health reliability W1 panels (THR-408): context band, investigation and
 * work-now. Handoff v1.1 "Information hierarchy" items 1–3.
 *
 * Honesty fence: every value is a field `/metrics` or bucketed
 * `/metrics/history` actually returns (web/src/lib/api/metrics.ts). Unknown
 * stays unknown (never zero), loading never renders a number, and ages derive
 * from SOURCE clocks — a successful browser request renews nothing. No
 * launch-failure rate, percentage or placeholder exists anywhere (Founder
 * THR-408 design5, permanent).
 */
import type { ReactNode } from 'react';
import { Link } from 'react-router-dom';
import {
  CURRENT_STALE_AFTER_S,
  HISTORY_STALE_AFTER_S,
  deriveFreshness,
  sourceAgeSeconds,
  type BucketedMetricsHistory,
  type Freshness,
  type MetricsQuery,
  type MetricsSnapshot,
  type MetricsSourceName,
  type TaskStateName,
} from '@/hooks/metrics';
import type { LaunchAttemptKind } from '@/hooks/metrics';
import { useTranslation } from '@/hooks/i18n';
import { Button } from '@/design-system/primitives/Button';
import { formatCount } from '@/lib/format';
import { formatDateShapeFor } from '@/lib/i18n/format';
import type { Locale, MessageKey, MessageParams } from '@/lib/i18n';
import { cn } from '@/lib/utils';

type Translate = (key: MessageKey, params?: MessageParams) => string;

/* ------------------------------------------------------------------ */
/*  Shared helpers                                                      */
/* ------------------------------------------------------------------ */

const fmtInt = formatCount;

export function fmtTime(iso: string, locale: Locale): string {
  return formatDateShapeFor(locale, new Date(iso), 'dateTime');
}

/** Compact age, e.g. "12s", "3m", "2h 5m", "4d 1h". */
export function fmtAge(seconds: number, t: Translate): string {
  const s = Math.max(0, Math.floor(seconds));
  if (s < 60) return t('health.age.seconds', { count: s });
  const m = Math.floor(s / 60);
  if (m < 60) return t('health.age.minutes', { count: m });
  const h = Math.floor(m / 60);
  if (h < 24) return t('health.age.hours', { hours: h, minutes: m % 60 });
  return t('health.age.days', { days: Math.floor(h / 24), hours: h % 24 });
}

const FRESHNESS_KEY: Record<Freshness, MessageKey> = {
  fresh: 'health.freshness.fresh',
  stale: 'health.freshness.stale',
  missing: 'health.freshness.missing',
  unavailable: 'health.freshness.unavailable',
  unknown: 'health.freshness.unknown',
};

/** Shape + text, never colour alone: ● fresh, ▲ stale, ○ missing, ✕ unavailable, ? unknown. */
const FRESHNESS_MARK: Record<Freshness, string> = {
  fresh: '●', stale: '▲', missing: '○', unavailable: '✕', unknown: '?',
};

const FRESHNESS_TONE: Record<Freshness, string> = {
  fresh: 'text-feedback-success',
  stale: 'text-attention-text',
  missing: 'text-text-muted',
  unavailable: 'text-feedback-danger',
  unknown: 'text-text-muted',
};

export function FreshnessTag({ value }: { value: Freshness }): JSX.Element {
  const { t } = useTranslation();
  return (
    <span className={cn('inline-flex items-center gap-1 font-medium whitespace-nowrap', FRESHNESS_TONE[value])}>
      <span aria-hidden="true">{FRESHNESS_MARK[value]}</span>
      {t(FRESHNESS_KEY[value])}
    </span>
  );
}

/** "Last observed {time} · {age} ago", or "Never observed". */
export function Observed({ at, age }: { at: string | null | undefined; age: number | null }): JSX.Element {
  const { t, locale } = useTranslation();
  if (!at || age === null) return <span>{t('health.observed.never')}</span>;
  return <span>{t('health.observed', { time: fmtTime(at, locale), age: fmtAge(age, t) })}</span>;
}

export const PANEL = 'bg-surface-raised border-border-default shadow-pasture-sm min-w-0 rounded-lg border p-4';

export function Row({ label, children }: { label: string; children: ReactNode }): JSX.Element {
  return (
    <div className="min-w-0">
      <dt className="text-text-secondary text-label">{label}</dt>
      <dd className="text-text-primary text-body-sm mt-0.5 break-words">{children}</dd>
    </div>
  );
}

/** Clock helper bound to one `/metrics` response. */
export interface LiveClock {
  asOf: string | undefined;
  receivedAt: number;
  now: number;
}

export function liveAge(at: string | null | undefined, clock: LiveClock): number | null {
  return sourceAgeSeconds(at, clock.asOf, clock.receivedAt, clock.now);
}

const SOURCE_ORDER: MetricsSourceName[] = [
  'tasks', 'jobs', 'executor_sessions', 'launch_attempts', 'run_step_queue',
  'host_admission', 'host_residue', 'host_receipts', 'backend_probe', 'loops', 'http',
];

export interface SourceView {
  name: MetricsSourceName;
  freshness: Freshness;
  observedAt: string | null;
  age: number | null;
}

/**
 * True only when the daemon reports a successful read of `name` (`fresh` or
 * `stale`). A wired supervisor whose health read failed still returns
 * fallback zero/false shapes; those are placeholders, not measurements, so an
 * `unavailable`/`missing` source — or an older daemon with no `sources` block —
 * renders Unknown.
 */
export function sourceRead(snapshot: MetricsSnapshot | undefined, name: MetricsSourceName): boolean {
  const status = snapshot?.sources?.[name]?.status;
  return status === 'fresh' || status === 'stale';
}

export function sourceViews(snapshot: MetricsSnapshot | undefined, clock: LiveClock): SourceView[] {
  return SOURCE_ORDER.map((name) => {
    const src = snapshot?.sources?.[name];
    const age = liveAge(src?.observed_at, clock);
    return { name, freshness: deriveFreshness(src?.status, age, CURRENT_STALE_AFTER_S), observedAt: src?.observed_at ?? null, age };
  });
}

/* ------------------------------------------------------------------ */
/*  1. Context band                                                     */
/* ------------------------------------------------------------------ */

export interface ContextBandProps {
  live: MetricsQuery<MetricsSnapshot>;
  history: MetricsQuery<BucketedMetricsHistory>;
  windowLabel: string;
  clock: LiveClock;
  windowControl: ReactNode;
  uptime: string | null;
}

export function ContextBand({ live, history, windowLabel, clock, windowControl, uptime }: ContextBandProps): JSX.Element {
  const { t, locale } = useTranslation();
  const snapshot = live.data;
  const zone = Intl.DateTimeFormat().resolvedOptions().timeZone;
  const sources = sourceViews(snapshot, clock);
  const tally = (f: Freshness): number => sources.filter((s) => s.freshness === f).length;
  const oldest = sources.filter((s) => s.age !== null).sort((a, b) => (b.age ?? 0) - (a.age ?? 0))[0];

  const persistence = snapshot?.persistence;
  const persistAge = liveAge(persistence?.last_success_at, clock);
  const persistFreshness = deriveFreshness(persistence?.status, persistAge, HISTORY_STALE_AFTER_S);

  const h = history.data;
  const coverage = h?.coverage;
  const historyAge = coverage?.latest_observed_at
    ? sourceAgeSeconds(coverage.latest_observed_at, null, 0, clock.now)
    : null;
  const restartBuckets = h ? h.buckets.filter((b) => b.restart && (b.restart.spans_restart || b.restart.changed_since_previous)).length : 0;
  const unknownEpochSamples = h ? h.buckets.reduce((n, b) => n + (b.restart?.unknown_samples ?? 0), 0) : 0;

  const transport = live.isError
    ? live.dataUpdatedAt > 0
      ? t('health.transport.failing', { time: fmtTime(new Date(live.dataUpdatedAt).toISOString(), locale) })
      : t('health.transport.failingNever')
    : live.dataUpdatedAt > 0
      ? t('health.transport.ok', { time: fmtTime(new Date(live.dataUpdatedAt).toISOString(), locale) })
      : t('health.transport.loading');

  return (
    <section aria-labelledby="health-context-title" className={cn(PANEL, 'mb-6')}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 id="health-context-title" className="text-text-primary text-h3">{t('health.context.scope')}</h2>
          <p className="text-text-secondary text-body-sm mt-1">{t('health.context.scopeNote')}</p>
        </div>
        {windowControl}
      </div>
      <dl className="mt-4 grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2 xl:grid-cols-3">
        <Row label={t('health.context.windowLabel', { window: windowLabel })}>
          {h
            ? t('health.context.window', { since: fmtTime(h.since, locale), until: fmtTime(h.until, locale) })
            : history.isError
              ? t('health.context.windowError', { window: windowLabel })
              : t('health.context.windowPending', { window: windowLabel })}
          <span className="text-text-muted block">{t('health.context.timezone', { zone })}</span>
        </Row>
        <Row label={t('health.transport.label')}>
          <span className="inline-flex items-center gap-1">
            <span aria-hidden="true">{live.isError ? '✕' : live.dataUpdatedAt > 0 ? '●' : '○'}</span>
            {transport}
          </span>
          <span className="text-text-muted block">{t('health.transport.note')}</span>
        </Row>
        <Row label={t('health.live.label')}>
          {!snapshot ? (
            t('health.inv.loading')
          ) : !snapshot.sources ? (
            <FreshnessTag value="unknown" />
          ) : (
            <>
              {t('health.live.summary', { fresh: tally('fresh'), stale: tally('stale'), missing: tally('missing'), unavailable: tally('unavailable') })}
              {oldest && (
                <span className="text-text-muted block">
                  {t('health.live.oldest', { source: oldest.name })} <Observed at={oldest.observedAt} age={oldest.age} />
                </span>
              )}
            </>
          )}
        </Row>
        <Row label={t('health.persist.label')}>
          {!snapshot ? (
            t('health.inv.loading')
          ) : !persistence ? (
            t('health.persist.unknown')
          ) : (
            <>
              <FreshnessTag value={persistFreshness} />{' '}
              {persistence.last_success_at && persistAge !== null
                ? t('health.persist.saved', { time: fmtTime(persistence.last_success_at, locale), age: fmtAge(persistAge, t) })
                : t('health.persist.never')}
              <span className="text-text-muted block">{t('health.persist.failures', { count: persistence.failures_total })}</span>
            </>
          )}
        </Row>
        <Row label={t('health.coverage.label')}>
          {!h ? (
            history.isError ? t('health.coverage.unavailable') : t('health.inv.loading')
          ) : coverage!.status === 'empty' ? (
            t('health.coverage.empty')
          ) : coverage!.status === 'unavailable' ? (
            t('health.coverage.unavailable')
          ) : (
            <>
              {t('health.coverage.slots', { observed: fmtInt(coverage!.observed_slots), expected: fmtInt(coverage!.expected_slots), missing: fmtInt(coverage!.missing_slots) })}
              {coverage!.latest_observed_at && historyAge !== null && (
                <span className="block">
                  <FreshnessTag value={historyAge > HISTORY_STALE_AFTER_S ? 'stale' : 'fresh'} />{' '}
                  {t('health.coverage.latest', { time: fmtTime(coverage!.latest_observed_at, locale), age: fmtAge(historyAge, t) })}
                </span>
              )}
              {coverage!.status === 'partial' && (
                <span className="text-text-muted block">{t('health.coverage.partial', { pending: fmtInt(coverage!.legacy_rows_pending) })}</span>
              )}
            </>
          )}
        </Row>
        <Row label={t('health.restart.label')}>
          {!snapshot ? (
            t('health.inv.loading')
          ) : snapshot.daemon_started_at && snapshot.boot_id ? (
            t('health.restart.started', { time: fmtTime(snapshot.daemon_started_at, locale), boot: snapshot.boot_id.slice(0, 8) })
          ) : (
            t('health.restart.unknown')
          )}
          {uptime && <span className="text-text-muted block">{t('health.metric.uptime')} {uptime}</span>}
          {h && (
            <span className="text-text-muted block">
              {restartBuckets > 0 ? t('health.coverage.restarts', { count: restartBuckets }) : t('health.coverage.noRestarts')}
              {unknownEpochSamples > 0 && <> · {t('health.coverage.restartsUnknown', { count: unknownEpochSamples })}</>}
            </span>
          )}
        </Row>
      </dl>
      {snapshot?.sources && (
        <details className="mt-4">
          <summary className="text-text-secondary text-body-sm cursor-pointer font-medium">{t('health.live.details')}</summary>
          <div
            className="mt-2 overflow-x-auto"
            role="region"
            aria-label={t('health.live.details')}
            tabIndex={0}
          >
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="bg-surface-sunken text-text-muted border-border-default text-2xs border-b tracking-wider uppercase">
                  <th className="px-3 py-2 font-semibold">{t('health.live.column.source')}</th>
                  <th className="px-3 py-2 font-semibold">{t('health.live.column.status')}</th>
                  <th className="px-3 py-2 font-semibold">{t('health.live.column.observed')}</th>
                </tr>
              </thead>
              <tbody>
                {sources.map((s) => (
                  <tr key={s.name} className="border-border-default border-b last:border-0">
                    <td className="text-text-primary px-3 py-2 font-mono">{s.name}</td>
                    <td className="px-3 py-2"><FreshnessTag value={s.freshness} /></td>
                    <td className="text-text-secondary px-3 py-2"><Observed at={s.observedAt} age={s.age} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      )}
    </section>
  );
}

/* ------------------------------------------------------------------ */
/*  Warnings — partial/unknown/stale before content                    */
/* ------------------------------------------------------------------ */

export function HealthWarnings({ live, history, clock }: { live: MetricsQuery<MetricsSnapshot>; history: MetricsQuery<BucketedMetricsHistory>; clock: LiveClock }): JSX.Element | null {
  const { t } = useTranslation();
  const snapshot = live.data;
  const items: string[] = [];
  if (live.isError) items.push(t('health.warn.transport'));
  if (snapshot) {
    if (!snapshot.sources || !snapshot.persistence) items.push(t('health.warn.legacy'));
    const bad = sourceViews(snapshot, clock).filter((s) => s.freshness === 'stale' || s.freshness === 'unavailable');
    if (snapshot.sources && bad.length > 0) items.push(t('health.warn.sources', { sources: bad.map((s) => s.name).join(', ') }));
    const p = snapshot.persistence;
    if (p) {
      const f = deriveFreshness(p.status, liveAge(p.last_success_at, clock), HISTORY_STALE_AFTER_S);
      if (f !== 'fresh') items.push(t('health.warn.collector', { status: t(FRESHNESS_KEY[f]) }));
    }
    if (snapshot.launch_attempts && !snapshot.launch_attempts.source_available) items.push(t('health.warn.launch'));
    const jl = snapshot.jobs_liveness;
    if (jl?.counts && jl.population && jl.counts.unknown > 0) {
      items.push(t('health.warn.jobs', { unknown: fmtInt(jl.counts.unknown), total: fmtInt(jl.population) }));
    }
  }
  if (history.data?.coverage.status === 'partial') items.push(t('health.warn.historyPartial'));
  if (history.isError) items.push(t('health.warn.history'));
  if (items.length === 0) return null;
  return (
    <section aria-labelledby="health-warnings-title" className="border-attention bg-attention-soft mb-6 min-w-0 rounded-lg border p-4">
      <h2 id="health-warnings-title" className="text-text-primary text-body-sm font-semibold">
        <span aria-hidden="true">▲ </span>{t('health.warnings.title')}
      </h2>
      <ul className="text-text-primary text-body-sm mt-2 list-disc space-y-1 pl-5 break-words">
        {items.map((item) => <li key={item}>{item}</li>)}
      </ul>
    </section>
  );
}

/* ------------------------------------------------------------------ */
/*  2. Investigation                                                    */
/* ------------------------------------------------------------------ */

interface TileProps {
  title: string;
  value: string;
  detail: ReactNode;
  link?: { to: string; label: string; returnId: string } | null;
  /** W3: opens the evidence drawer for this tile (explicit, keyboard reachable). */
  evidence?: { kind: LaunchAttemptKind; onOpen: (kind: LaunchAttemptKind, triggerId: string) => void } | null;
  onLeave?: (focusId: string) => void;
}

function Tile({ title, value, detail, link, evidence, onLeave }: TileProps): JSX.Element {
  const { t } = useTranslation();
  const triggerId = evidence ? `health-ev-trigger-${evidence.kind}` : null;
  return (
    <li className="border-border-default min-w-0 rounded-md border p-3">
      <p className="text-text-secondary text-label">{title}</p>
      <p className="font-display text-text-primary text-h2 mt-1 tabular-nums">{value}</p>
      <div className="text-text-muted text-caption mt-1 space-y-0.5 break-words">{detail}</div>
      {evidence && triggerId && (
        <p className="mt-2">
          <Button
            type="button"
            size="sm"
            variant="secondary"
            aria-haspopup="dialog"
            data-return-id={triggerId}
            onClick={() => evidence.onOpen(evidence.kind, triggerId)}
          >
            {t('health.ev.open')}
          </Button>
        </p>
      )}
      {link === undefined ? null : link ? (
        <p className="text-caption mt-2">
          <Link
            to={link.to}
            data-return-id={link.returnId}
            onClick={() => onLeave?.(link.returnId)}
            className="text-accent-text underline-offset-2 hover:underline focus-visible:underline"
          >
            {link.label}
          </Link>
          <span className="text-text-muted block">{t('health.inv.auditScope')}</span>
        </p>
      ) : (
        <p className="text-text-muted text-caption mt-2">{t('health.inv.noLink')}</p>
      )}
    </li>
  );
}

export function InvestigationPanel({ snapshot, loading, clock, org, onOpenEvidence, onLeave }: {
  snapshot: MetricsSnapshot | undefined;
  loading: boolean;
  clock: LiveClock;
  org: string | null;
  onOpenEvidence: (kind: LaunchAttemptKind, triggerId: string) => void;
  onLeave: (focusId: string) => void;
}): JSX.Element {
  const { t, locale } = useTranslation();
  const la = snapshot?.launch_attempts;
  const counts = la?.source_available ? la.counts : null;
  const launchAge = liveAge(snapshot?.sources?.launch_attempts?.observed_at ?? la?.observed_at, clock);
  const launchFreshness = deriveFreshness(snapshot?.sources?.launch_attempts?.status ?? (la ? (la.source_available ? 'fresh' : 'unavailable') : null), launchAge, CURRENT_STALE_AFTER_S);
  const value = (n: number | undefined | null): string => (loading || !snapshot ? t('health.inv.loading') : n == null ? t('health.inv.unknown') : fmtInt(n));
  const audit = (action: string): { to: string; label: string; returnId: string } | null =>
    org ? { to: `/orgs/${encodeURIComponent(org)}/audit?action=${action}&since=all`, label: t('health.inv.audit', { org }), returnId: `health-audit-${action}` } : null;
  const evidence = (kind: LaunchAttemptKind): TileProps['evidence'] => (org ? { kind, onOpen: onOpenEvidence } : null);

  const residue = snapshot?.host_sessions?.residue;
  const recovery = residue?.cleanup_recovery;
  const residueRead = !!snapshot?.host_sessions?.wired && !!residue && sourceRead(snapshot, 'host_residue');
  const cleanupValue = loading || !snapshot ? t('health.inv.loading')
    : !residueRead ? t('health.inv.unknown')
    : residue.admission_blocked ? t('health.inv.cleanupBlocked') : t('health.inv.cleanupClear');
  const notMeasuredAge = la?.not_measured_observed_at ? liveAge(la.not_measured_observed_at, clock) : null;

  return (
    <section aria-labelledby="health-investigation-title" className={PANEL}>
      <h2 id="health-investigation-title" className="text-text-primary text-h3">{t('health.inv.title')}</h2>
      <p className="text-text-secondary text-caption mt-1">{t('health.inv.meta')}</p>
      {snapshot && (
        <p className="text-text-secondary text-caption mt-1">
          <FreshnessTag value={launchFreshness} />{' '}
          <Observed at={snapshot.sources?.launch_attempts?.observed_at ?? la?.observed_at} age={launchAge} />
        </p>
      )}
      <ul className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Tile
          title={t('health.inv.failedBeforeStart')}
          value={value(counts?.failed_before_start)}
          detail={t('health.inv.failedBeforeStartDetail')}
          evidence={evidence('failed_before_start')}
        />
        <Tile
          title={t('health.inv.failureAfterStart')}
          value={value(counts?.failure_after_start)}
          detail={t('health.inv.failureAfterStartDetail')}
          evidence={evidence('post_start_failure_evidence')}
        />
        <Tile
          title={t('health.inv.refusals')}
          value={loading || !snapshot ? t('health.inv.loading') : t('health.inv.notCounted')}
          detail={t('health.inv.refusalsDetail')}
          link={audit('task_native_launch_boundary')}
          onLeave={onLeave}
        />
        <Tile
          title={t('health.inv.unresolved')}
          value={value(counts?.unresolved)}
          detail={t('health.inv.unresolvedDetail')}
          evidence={evidence('unresolved')}
        />
        <Tile
          title={t('health.inv.cleanup')}
          value={cleanupValue}
          detail={residueRead && residue ? (
            <>
              <span className="block">{t('health.cleanup.counts', {
                outstanding: recovery?.outstanding_count == null ? '—' : fmtInt(recovery.outstanding_count),
                causes: recovery?.cause_count == null ? '—' : fmtInt(recovery.cause_count),
                survivors: fmtInt(residue.survivors_count),
              })}</span>
              {residue.block_reason && <span className="block font-mono">{residue.block_reason}</span>}
            </>
          ) : snapshot?.host_sessions?.wired ? t('health.host.unavailable') : t('health.inv.cleanupDetail')}
          link={null}
        />
        <Tile
          title={t('health.inv.coverage')}
          value={loading || !snapshot ? t('health.inv.loading') : la ? t('health.inv.notMeasured', { count: fmtInt(la.not_measured) }) : t('health.inv.unknown')}
          detail={
            <>
              <span className="block">{t('health.inv.coverageDetail')}</span>
              {la?.not_measured_observed_at && notMeasuredAge !== null && (
                <span className="block">{t('health.inv.counterObserved', { time: fmtTime(la.not_measured_observed_at, locale), age: fmtAge(notMeasuredAge, t) })}</span>
              )}
              {counts && <span className="block">{t('health.inv.recorded', { eligible: fmtInt(counts.eligible), started: fmtInt(counts.started) })}</span>}
            </>
          }
          evidence={evidence('recent_attempts')}
        />
      </ul>
    </section>
  );
}

/* ------------------------------------------------------------------ */
/*  3. Work now                                                         */
/* ------------------------------------------------------------------ */

const TASK_STATES: { name: TaskStateName; key: MessageKey }[] = [
  { name: 'executing', key: 'health.work.state.executing' },
  { name: 'queued_eligible', key: 'health.work.state.queued_eligible' },
  { name: 'waiting_on_jobs', key: 'health.work.state.waiting_on_jobs' },
  { name: 'human_waiting', key: 'health.work.state.human_waiting' },
  { name: 'parked_delegated', key: 'health.work.state.parked_delegated' },
  { name: 'waiting_control', key: 'health.work.state.waiting_control' },
  { name: 'internal_carrier', key: 'health.work.state.internal_carrier' },
  { name: 'unknown', key: 'health.work.state.unknown' },
];

export function WorkNowPanel({ snapshot, loading, clock }: { snapshot: MetricsSnapshot | undefined; loading: boolean; clock: LiveClock }): JSX.Element {
  const { t, locale } = useTranslation();
  const pending = loading || !snapshot;
  const num = (n: number | null | undefined): string => (pending ? t('health.inv.loading') : n == null ? t('health.inv.unknown') : fmtInt(n));
  const host = snapshot?.host_sessions;
  const admission = host?.wired && sourceRead(snapshot, 'host_admission') ? host.admission : undefined;
  const noAdmission = host?.wired ? t('health.host.unavailable') : t('health.work.unwired');
  const sources = sourceViews(snapshot, clock);
  const freshnessOf = (name: MetricsSourceName): Freshness => sources.find((s) => s.name === name)!.freshness;

  const tasks = snapshot?.tasks;
  const jl = snapshot?.jobs_liveness;
  const jobsAge = jl?.observed_at ? sourceAgeSeconds(jl.observed_at, snapshot?.as_of, clock.receivedAt, clock.now) : null;
  const jobsAged = jobsAge !== null && jl ? jobsAge > jl.stale_after_seconds : false;

  return (
    <section aria-labelledby="health-work-title" className={PANEL}>
      <h2 id="health-work-title" className="text-text-primary text-h3">{t('health.work.title')}</h2>
      <p className="text-text-secondary text-caption mt-1">{t('health.work.meta')}</p>

      <h3 className="text-text-secondary text-label mt-4 flex flex-wrap items-center gap-2">
        {t('health.work.capacity')} {snapshot?.sources && <FreshnessTag value={freshnessOf('host_admission')} />}
      </h3>
      <dl className="mt-2 grid grid-cols-1 gap-3 sm:grid-cols-2">
        <Row label={t('health.work.leases')}>
          {pending ? t('health.inv.loading')
            : !admission ? noAdmission
            : admission.cap == null ? t('health.work.leasesNoCap', { active: fmtInt(admission.active) })
            : t('health.work.leasesValue', { active: fmtInt(admission.active), cap: fmtInt(admission.cap) })}
          {admission?.shutdown && <span className="text-text-muted block">{t('health.work.shutdown')}</span>}
        </Row>
        <Row label={t('health.work.queue')}>
          {pending ? t('health.inv.loading') : !admission ? noAdmission : fmtInt(admission.queue_depth)}
          {admission && admission.queue_depth > 0 && (
            <>
              <span className="text-text-muted block">{t('health.work.oldestWait', { age: fmtAge(admission.oldest_wait_seconds, t) })}</span>
              <span className="text-text-muted block">
                {admission.head_stall_reason
                  ? <>{t('health.work.headReason')} <span className="font-mono">{admission.head_stall_reason}</span></>
                  : t('health.work.headNone')}
              </span>
            </>
          )}
        </Row>
        <Row label={t('health.metric.sessions')}>{num(snapshot?.executor_sessions_active)}</Row>
        <Row label={t('health.metric.queue')}>{num(snapshot?.run_step_queue_depth)}</Row>
      </dl>

      <h3 className="text-text-secondary text-label mt-5 flex flex-wrap items-center gap-2">
        {t('health.work.tasks')} {snapshot?.sources && <FreshnessTag value={freshnessOf('tasks')} />}
      </h3>
      {pending ? (
        <p className="text-text-primary text-body-sm mt-2">{t('health.inv.loading')}</p>
      ) : tasks?.pending_and_in_flight == null ? (
        <p className="text-text-primary text-body-sm mt-2">{t('health.work.tasksUnknown')}</p>
      ) : (
        <>
          <p className="text-text-primary text-body-sm mt-2">{t('health.work.tasksTotal', { count: tasks.pending_and_in_flight })}</p>
          {tasks.states ? (
            <dl className="mt-2 grid grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-4">
              {TASK_STATES.map((s) => (
                <Row key={s.name} label={t(s.key)}><span className="tabular-nums">{fmtInt(tasks.states![s.name])}</span></Row>
              ))}
            </dl>
          ) : (
            <p className="text-text-muted text-caption mt-1">{t('health.work.statesUnknown')}</p>
          )}
          {tasks.conflicting != null && tasks.conflicting > 0 && (
            <p className="text-text-muted text-caption mt-1">{t('health.work.conflicting', { count: fmtInt(tasks.conflicting) })}</p>
          )}
          {tasks.reconciliation_delta != null && tasks.reconciliation_delta !== 0 && (
            <p className="text-text-muted text-caption mt-1">{t('health.work.delta', { count: fmtInt(tasks.reconciliation_delta) })}</p>
          )}
        </>
      )}

      <h3 className="text-text-secondary text-label mt-5 flex flex-wrap items-center gap-2">
        {t('health.work.jobs')} {snapshot?.sources && <FreshnessTag value={freshnessOf('jobs')} />}
      </h3>
      <dl className="mt-2 grid grid-cols-1 gap-3 sm:grid-cols-3">
        <Row label={t('health.work.jobsRecorded')}>{num(snapshot?.jobs_in_flight)}</Row>
        <Row label={t('health.work.jobsLive')}>
          {pending ? t('health.inv.loading') : !jl?.counts || jobsAged ? t('health.inv.unknown') : fmtInt(jl.counts.live)}
        </Row>
        <Row label={t('health.work.jobsUnknown')}>
          {pending ? t('health.inv.loading') : !jl?.counts ? t('health.inv.unknown') : fmtInt(jobsAged ? (jl.population ?? 0) : jl.counts.unknown)}
        </Row>
      </dl>
      {jl && !pending && (
        <div className="text-text-muted text-caption mt-2 space-y-0.5 break-words">
          <p>
            {t('health.work.jobsObservation')}{' '}
            {jl.observed_at && jobsAge !== null
              ? t('health.observed', { time: fmtTime(jl.observed_at, locale), age: fmtAge(jobsAge, t) })
              : t('health.observed.never')}
          </p>
          {jobsAged && <p>{t('health.work.jobsAged', { seconds: jl.stale_after_seconds })}</p>}
          {jl.coverage && <p>{t('health.work.jobsCoverage', { observed: fmtInt(jl.coverage.observed), unobserved: fmtInt(jl.coverage.unobserved) })}</p>}
          {Object.keys(jl.unknown_reasons).length > 0 && (
            <p>{t('health.work.jobsReasons')} <span className="font-mono">{Object.entries(jl.unknown_reasons).map(([k, v]) => `${k} ${v}`).join(', ')}</span></p>
          )}
          <p>{t('health.work.jobsMethod')} <span className="font-mono">{jl.method} · {jl.platform}</span></p>
        </div>
      )}
    </section>
  );
}
