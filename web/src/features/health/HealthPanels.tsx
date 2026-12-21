/**
 * Health reliability panels (THR-408 seq58): context and Work now with cleanup.
 *
 * Honesty fence: every value is a field `/metrics` or bucketed
 * `/metrics/history` actually returns (web/src/lib/api/metrics.ts). Unknown
 * stays unknown (never zero), loading never renders a number, and ages derive
 * from SOURCE clocks — a successful browser request renews nothing.
 */
import type { ReactNode } from 'react';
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
import { useTranslation } from '@/hooks/i18n';
import { formatCount } from '@/lib/format';
import { formatDateShapeFor } from '@/lib/i18n/format';
import type { Locale, MessageKey, MessageParams } from '@/lib/i18n';
import { cn } from '@/lib/utils';
import { classifyBuckets } from './HealthTrends';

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
  'tasks', 'jobs', 'executor_sessions', 'run_step_queue',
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
  const restartBuckets = h ? classifyBuckets(h).filter((b) => b.restart !== null).length : 0;
  const unknownEpochSamples = coverage?.restart_evidence_unavailable ?? (h ? h.buckets.reduce((n, b) => n + (b.restart?.unknown_samples ?? 0), 0) : 0);
  const restartPending = coverage?.restart_evidence_pending ?? coverage?.legacy_rows_pending ?? 0;
  const restartIncomplete = restartPending > 0 || unknownEpochSamples > 0 || coverage?.status === 'unavailable' || coverage?.status === 'empty';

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
              {coverage!.status === 'partial' && coverage!.legacy_rows_pending > 0 && (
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
              {restartBuckets > 0 ? t('health.coverage.restarts', { count: restartBuckets })
                : restartIncomplete ? t('health.coverage.restartIncomplete') : t('health.coverage.noRestarts')}
              {restartPending > 0 && <span className="block">{t('health.coverage.restartPending', { count: restartPending })}</span>}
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

/**
 * Warnings derived from the live snapshot alone (transport, legacy shape,
 * stale/unavailable sources, collector, unknown jobs). Shared by the panel's
 * warnings list and the top-right System health attention dot, so both use
 * one definition of "stale or needs attention".
 */
const SCOPE_LABEL = {
  host: 'health.scope.host', org: 'health.scope.org', agent: 'health.scope.agent', session: 'health.scope.session',
} as const;

export function liveWarnings(live: MetricsQuery<MetricsSnapshot>, clock: LiveClock, t: Translate): string[] {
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
    const blocks = snapshot.host_sessions?.residue.scope_blocks;
    if (!blocks?.unavailable && blocks?.by_kind) {
      for (const kind of ['host', 'org', 'agent', 'session'] as const) {
        if (blocks.by_kind[kind] > 0) items.push(t('health.scope.warning', {
          scope: t(SCOPE_LABEL[kind]), count: fmtInt(blocks.by_kind[kind]),
        }));
      }
    }
    const jl = snapshot.jobs_liveness;
    if (jl?.counts && jl.population && jl.counts.unknown > 0) {
      items.push(t('health.warn.jobs', { unknown: fmtInt(jl.counts.unknown), total: fmtInt(jl.population) }));
    }
  }
  return items;
}

export function HealthWarnings({ live, history, clock }: { live: MetricsQuery<MetricsSnapshot>; history: MetricsQuery<BucketedMetricsHistory>; clock: LiveClock }): JSX.Element | null {
  const { t } = useTranslation();
  const items = liveWarnings(live, clock, t);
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

type Recovery = NonNullable<NonNullable<MetricsSnapshot['host_sessions']>['residue']['cleanup_recovery']>;

const DISCOVERY_KEYS: Record<NonNullable<Recovery['discovery_reason']>, MessageKey> = {
  home_mode: 'health.cleanup.home_mode',
  home_owner: 'health.cleanup.home_owner',
  spool_mode: 'health.cleanup.spool_mode',
  spool_owner: 'health.cleanup.spool_owner',
  directory_unsafe: 'health.cleanup.directory_unsafe',
  directory_unavailable: 'health.cleanup.directory_unavailable',
  foreign_record: 'health.cleanup.foreign_record',
  invalid_record: 'health.cleanup.invalid_record',
  unknown_entry: 'health.cleanup.unknown_entry',
  read_unavailable: 'health.cleanup.read_unavailable',
  persistent_pending: 'health.cleanup.persistent_pending',
};

/** Never use a wire value as a translation key or as fallback text. */
export function CleanupSummary({ recovery, stale }: { recovery: Recovery; stale: boolean }): JSX.Element {
  const { t } = useTranslation();
  const code = recovery.discovery_reason;
  const detail = typeof code === 'string' && Object.hasOwn(DISCOVERY_KEYS, code) && recovery.state !== 'idle'
    ? DISCOVERY_KEYS[code] : null;
  const stopped = recovery.state === 'unavailable';
  const primary = stale ? 'health.cleanup.stale'
    : stopped ? (detail ? 'health.cleanup.paused' : 'health.cleanup.unavailable')
    : recovery.reason === 'unrelated_block' ? 'health.cleanup.unrelated'
    : recovery.state === 'publishing_evidence' ? 'health.cleanup.publication'
    : recovery.reason === 'survivors_present' ? 'health.cleanup.survivors'
    : detail ? 'health.cleanup.impact' : 'health.cleanup.checking';
  return (
    <>
      <p>{t(primary)}</p>
      {detail && !stale && !stopped && primary !== 'health.cleanup.impact' && <p className="mt-2">{t('health.cleanup.impact')}</p>}
      {detail && <p className="mt-2">{t('health.cleanup.lastIssue', { problem: t(detail) })}</p>}
      {recovery.host_cause === 'inotify_watch_pressure' && (
        <p className="mt-2">{t(stale || stopped ? 'health.cleanup.pressureSeen' : 'health.cleanup.inotify')}</p>
      )}
    </>
  );
}

export function WorkNowPanel({ snapshot, loading, clock, cleanupStale }: { cleanupStale: boolean; snapshot: MetricsSnapshot | undefined; loading: boolean; clock: LiveClock }): JSX.Element {
  const { t, locale } = useTranslation();
  const pending = loading || !snapshot;
  const num = (n: number | null | undefined): string => (pending ? t('health.inv.loading') : n == null ? t('health.inv.unknown') : fmtInt(n));
  const host = snapshot?.host_sessions;
  const admission = host?.wired && sourceRead(snapshot, 'host_admission') ? host.admission : undefined;
  const noAdmission = host?.wired ? t('health.host.unavailable') : t('health.work.unwired');
  const residue = host?.residue;
  const recovery = residue?.cleanup_recovery;
  const residueRead = !!host?.wired && !!residue && sourceRead(snapshot, 'host_residue');
  const residueAt = snapshot?.sources?.host_residue?.observed_at;
  const residueAge = liveAge(residueAt, clock);
  const cleanupValue = loading ? t('health.inv.loading')
    : !residueRead ? t('health.cleanup.unknown')
    : cleanupStale ? t('health.cleanup.stale')
    : residue.admission_blocked ? t('health.inv.cleanupBlocked')
    : recovery?.reason === 'clear' && recovery.state === 'idle' && recovery.cause_count === 0
      ? t('health.inv.cleanupClear') : t('health.cleanup.unknown');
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
                  ? <>{t('health.work.headReason')} {admission.head_stall_reason === 'capacity_full'
                    ? t('health.work.capacityFull') : <span className="font-mono">{admission.head_stall_reason}</span>}</>
                  : t('health.work.headNone')}
              </span>
            </>
          )}
        </Row>
        <Row label={t('health.metric.sessions')}>{num(snapshot?.executor_sessions_active)}</Row>
        <Row label={t('health.metric.queue')}>{num(snapshot?.run_step_queue_depth)}</Row>
      </dl>

      <h3 className="text-text-secondary text-label mt-5 flex flex-wrap items-center gap-2">
        {t('health.work.cleanup')} {snapshot && <FreshnessTag value={freshnessOf('host_residue')} />}
      </h3>
      <p className="text-text-secondary text-caption mt-1"><Observed at={residueAt} age={residueAge} /></p>
      <dl className="mt-2">
        <Row label={t('health.inv.cleanup')}>
          {residueRead && residue.admission_blocked && recovery
            ? <CleanupSummary recovery={recovery} stale={cleanupStale} />
            : cleanupValue}
          {residueRead && residue ? (
            <>
              <span className="text-text-muted block">{t('health.cleanup.counts', {
                outstanding: recovery?.outstanding_count == null ? '—' : fmtInt(recovery.outstanding_count),
                causes: recovery?.cause_count == null ? '—' : fmtInt(recovery.cause_count),
                survivors: fmtInt(residue.survivors_count),
              })}</span>
              {residue.block_reason && <span className="text-text-muted block font-mono">{residue.block_reason}</span>}
              {residue.scope_blocks && (
                <div className="mt-2 space-y-1 break-words">
                  <p>{t('health.scope.title')}</p>
                  {residue.scope_blocks.unavailable || !residue.scope_blocks.by_kind ? <p>{t('health.scope.unavailable')}</p> : (
                    <p>{(['host', 'org', 'agent', 'session'] as const).map((kind) =>
                      `${t(SCOPE_LABEL[kind])}: ${fmtInt(residue.scope_blocks!.by_kind![kind])}`).join(' · ')}</p>
                  )}
                  {residue.scope_blocks.details?.map((block) => (
                    <p key={`${block.cause_id}:${block.generation}`} className="text-text-secondary">
                      {t(SCOPE_LABEL[block.kind])}{block.org && ` · ${block.org}`}{block.agent_id && ` / ${block.agent_id}`}{block.logical_id && ` / ${block.logical_id}`}
                      {' · '}<span className="font-mono">{block.cause}</span>
                      {' · '}{t('health.scope.queued', { count: fmtInt(block.affected_queued_count), age: fmtAge(block.oldest_affected_seconds, t) })}
                    </p>
                  ))}
                  {residue.scope_blocks.truncated && <p>{t('health.scope.truncated')}</p>}
                </div>
              )}
            </>
          ) : !pending && <span className="text-text-muted block">{noAdmission}</span>}
        </Row>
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
