/**
 * Health reliability W2 supporting diagnostics (THR-408 handoff v1.1 hierarchy
 * item 5, state S14, AC-H10): late scheduler loops as their own supporting
 * issue, the last completed run-step duration, the backend probe, and the
 * process-local receipt breakdown. Each block states its own window.
 *
 * Honesty fence: `loop_health` is the daemon's duration-aware lateness view
 * (late after max(3×interval, 2×duration+interval, 45s)); this page re-derives
 * late/on-time from the SOURCE tick age so an idle view still expires, and
 * shows on-demand run-step work without an alarm. The daemon reports no
 * "disabled" state: a loop with no tick is shown as "no tick since daemon
 * start", never guessed as disabled or stopped. Lateness is never a launch
 * failure or a cause.
 */
import { CURRENT_STALE_AFTER_S, deriveFreshness, type LoopHealthEntry, type MetricsSnapshot } from '@/hooks/metrics';
import { useTranslation } from '@/hooks/i18n';
import { Button } from '@/design-system/primitives/Button';
import { formatCount } from '@/lib/format';
import type { MessageKey } from '@/lib/i18n';
import { FreshnessTag, Observed, PANEL, Row, fmtAge, fmtTime, liveAge, sourceRead, type LiveClock } from './HealthPanels';

/** runtime/daemon/metrics.py `_RING_SIZE` (per-route HTTP latency ring). */
export const HTTP_RING_SIZE = 1024;
/** Retained process-local receipt window (observability contract: 64). */
const RECEIPT_WINDOW_MAX = 64;
const RUN_STEP_LOOP = 'run_step_worker';

export type LoopKind = 'late' | 'onTime' | 'never' | 'noThreshold' | 'schedule' | 'onDemand';

/** Classify one expected loop from its entry and live source tick age. */
export function classifyLoop(entry: LoopHealthEntry, age: number | null): LoopKind {
  if (entry.status === 'not_periodic' || entry.interval_seconds === 0) return 'onDemand';
  if (entry.interval_seconds == null) return 'schedule';
  if (!entry.last_tick_iso) return 'never';
  if (entry.late_after_seconds == null || age === null) return 'noThreshold';
  return age > entry.late_after_seconds ? 'late' : 'onTime';
}

const LOOP_KIND: Record<LoopKind, { key: MessageKey; mark: string; tone: string }> = {
  late: { key: 'health.diag.loop.late', mark: '▲', tone: 'text-attention-text' },
  onTime: { key: 'health.diag.loop.onTime', mark: '●', tone: 'text-feedback-success' },
  never: { key: 'health.diag.loop.never', mark: '○', tone: 'text-text-secondary' },
  noThreshold: { key: 'health.diag.loop.noThreshold', mark: '?', tone: 'text-text-secondary' },
  schedule: { key: 'health.diag.loop.schedule', mark: '◇', tone: 'text-text-secondary' },
  onDemand: { key: 'health.diag.loop.onDemand', mark: '◇', tone: 'text-text-secondary' },
};

// Tone and size are joined with a template, not `cn`: tailwind-merge treats the
// custom `text-caption`/`text-body-sm` size tokens as colour conflicts and drops them.
const ORDER: LoopKind[] = ['late', 'never', 'noThreshold', 'onTime', 'schedule', 'onDemand'];

type Duration = (seconds: number | null | undefined) => string;

function Loading(): JSX.Element {
  const { t } = useTranslation();
  return <p className="text-text-primary text-body-sm mt-2">{t('health.inv.loading')}</p>;
}

/* ------------------------------------------------------------------ */
/*  Late scheduler loops — a separate supporting issue                  */
/* ------------------------------------------------------------------ */

export function LateLoopsCard({ snapshot, loading, clock, duration }: { snapshot: MetricsSnapshot | undefined; loading: boolean; clock: LiveClock; duration: Duration }): JSX.Element {
  const { t, locale } = useTranslation();
  const lh = snapshot?.loop_health;
  const src = snapshot?.sources?.loops;
  const freshness = deriveFreshness(src?.status, liveAge(src?.observed_at, clock), CURRENT_STALE_AFTER_S);
  // An older daemon without `loop_health` still reports raw `loops` ticks:
  // list them without a threshold rather than hiding them or guessing lateness.
  const entries: Array<[string, LoopHealthEntry]> = lh
    ? Object.entries(lh.expected)
    : Object.entries(snapshot?.loops ?? {}).map(([name, l]) => [name, {
        interval_seconds: l.interval_seconds, last_tick_iso: l.last_tick_iso, last_duration_seconds: l.last_duration_seconds,
        age_seconds: null, late_after_seconds: null, status: 'unknown',
      }]);
  const rows = entries.map(([name, entry]) => {
    const age = liveAge(entry.last_tick_iso, clock);
    return { name, entry, age, kind: lh ? classifyLoop(entry, age) : ('noThreshold' as const) };
  }).sort((a, b) => ORDER.indexOf(a.kind) - ORDER.indexOf(b.kind) || a.name.localeCompare(b.name));
  const late = rows.filter((r) => r.kind === 'late');
  const never = rows.filter((r) => r.kind === 'never');

  return (
    <section aria-labelledby="health-loops-title" className={PANEL}>
      <h3 id="health-loops-title" className="text-text-primary text-body-sm flex flex-wrap items-center gap-2 font-semibold">
        {t('health.diag.loops.title')} {snapshot?.sources && <FreshnessTag value={freshness} />}
      </h3>
      <p className="text-text-secondary text-caption mt-1">{t('health.diag.loops.meta')}</p>
      {loading || !snapshot ? (
        <Loading />
      ) : (
        <>
          {!lh ? (
            <p className="text-text-primary text-body-sm mt-2">{t('health.diag.loops.unknown')}</p>
          ) : (
            <>
              <p className={`text-body-sm mt-3 font-medium break-words ${late.length > 0 ? 'text-attention-text' : 'text-text-primary'}`}>
                <span aria-hidden="true">{late.length > 0 ? '▲ ' : '● '}</span>
                {late.length > 0
                  ? t('health.diag.loops.late', { count: late.length, names: late.map((r) => r.name).join(', ') })
                  : t('health.diag.loops.noneLate')}
              </p>
              {never.length > 0 && (
                <p className="text-text-secondary text-caption mt-1 break-words">
                  <span aria-hidden="true">○ </span>{t('health.diag.loops.never', { count: never.length, names: never.map((r) => r.name).join(', ') })}
                </p>
              )}
              <p className="text-text-muted text-caption mt-1">{t('health.diag.loops.disabledNote')}</p>
            </>
          )}
          <ul className="border-border-default divide-border-default mt-3 divide-y border-t">
            {rows.map(({ name, entry, age, kind }) => (
              <li key={name} className="min-w-0 py-2">
                <div className="flex flex-wrap items-baseline justify-between gap-x-3 gap-y-0.5">
                  <span className="text-text-primary font-mono text-xs wrap-anywhere">{name}</span>
                  <span className={`text-caption font-medium whitespace-nowrap ${LOOP_KIND[kind].tone}`}>
                    <span aria-hidden="true">{LOOP_KIND[kind].mark} </span>{t(LOOP_KIND[kind].key)}
                  </span>
                </div>
                <p className="text-text-muted text-caption mt-0.5 flex flex-wrap gap-x-3 tabular-nums">
                  <span title={entry.last_tick_iso ? fmtTime(entry.last_tick_iso, locale) : undefined}>
                    {t('health.loops.column.lastTick')} {entry.last_tick_iso && age !== null ? t('health.diag.ago', { age: fmtAge(age, t) }) : '—'}
                  </span>
                  <span>{t('health.diag.loops.column.lateAfter')} {entry.late_after_seconds == null ? '—' : fmtAge(entry.late_after_seconds, t)}</span>
                  <span>{t('health.loops.column.lastDuration')} {duration(entry.last_duration_seconds)}</span>
                  <span>{t('health.loops.column.interval')} {entry.interval_seconds == null ? '—' : t('health.loops.interval', { value: entry.interval_seconds })}</span>
                </p>
              </li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}

/* ------------------------------------------------------------------ */
/*  Run step + backend probe                                            */
/* ------------------------------------------------------------------ */

export function RunStepBackendCard({ snapshot, loading, clock, duration }: { snapshot: MetricsSnapshot | undefined; loading: boolean; clock: LiveClock; duration: Duration }): JSX.Element {
  const { t, locale } = useTranslation();
  const run = snapshot?.loop_health?.expected[RUN_STEP_LOOP];
  const runAge = liveAge(run?.last_tick_iso, clock);
  const host = snapshot?.host_sessions;
  const probeSrc = snapshot?.sources?.backend_probe;
  const probeAge = liveAge(probeSrc?.observed_at, clock);
  const probeRead = !!host?.wired && sourceRead(snapshot, 'backend_probe');
  const backend = host?.backend;
  const capabilities = backend ? Object.entries(backend.capabilities).sort(([a], [b]) => a.localeCompare(b)) : [];

  return (
    <section aria-labelledby="health-runstep-title" className={PANEL}>
      <h3 id="health-runstep-title" className="text-text-primary text-body-sm font-semibold">{t('health.diag.runStep.title')}</h3>
      {loading || !snapshot ? (
        <Loading />
      ) : (
        <dl className="mt-2 space-y-3">
          <Row label={t('health.diag.runStep.last')}>
            {!snapshot.loop_health ? t('health.diag.loops.unknown')
              : !run?.last_tick_iso || runAge === null ? t('health.diag.runStep.none')
              : t('health.diag.runStep.value', { duration: duration(run.last_duration_seconds), time: fmtTime(run.last_tick_iso, locale), age: fmtAge(runAge, t) })}
            <span className="text-text-muted block">{t('health.diag.runStep.note')}</span>
          </Row>
          <Row label={t('health.diag.probe.label')}>
            {!host ? t('health.inv.cleanupDetail')
              : !host.wired ? t('health.work.unwired')
              : !probeRead || !backend ? (
                <>{snapshot.sources && <FreshnessTag value={deriveFreshness(probeSrc?.status, probeAge, CURRENT_STALE_AFTER_S)} />} {t('health.diag.probe.unknown')}</>
              ) : (
                <>
                  <span className="font-mono">{backend.name ?? '—'}{backend.version ? ` ${backend.version}` : ''}</span>
                  {' · '}
                  <span aria-hidden="true">{backend.healthy ? '● ' : '▲ '}</span>
                  {backend.healthy ? t('health.diag.probe.healthy') : t('health.diag.probe.unhealthy')}
                  <span className="text-text-secondary block">
                    <FreshnessTag value={deriveFreshness(probeSrc?.status, probeAge, CURRENT_STALE_AFTER_S)} />{' '}
                    {t('health.diag.probe.probed')} <Observed at={probeSrc?.observed_at} age={probeAge} />
                  </span>
                  <span className="text-text-muted block">{t('health.diag.probe.note')}</span>
                </>
              )}
          </Row>
          {probeRead && capabilities.length > 0 && (
            <Row label={t('health.diag.probe.capabilities')}>
              <ul className="flex flex-wrap gap-x-3 gap-y-1">
                {capabilities.map(([name, level]) => (
                  <li key={name} className="font-mono text-xs">{name}: {level}</li>
                ))}
              </ul>
            </Row>
          )}
        </dl>
      )}
    </section>
  );
}

/* ------------------------------------------------------------------ */
/*  Process-local receipt breakdown                                     */
/* ------------------------------------------------------------------ */

function Breakdown({ label, counts }: { label: string; counts: Record<string, number> }): JSX.Element {
  const { t } = useTranslation();
  const entries = Object.entries(counts).sort(([a, x], [b, y]) => y - x || a.localeCompare(b));
  return (
    <Row label={label}>
      {entries.length === 0 ? t('health.diag.receipts.none') : (
        <ul className="flex flex-wrap gap-x-3 gap-y-1">
          {entries.map(([name, n]) => (
            <li key={name}><span className="font-mono text-xs">{name}</span> <span className="tabular-nums">{formatCount(n)}</span></li>
          ))}
        </ul>
      )}
    </Row>
  );
}

export function ReceiptsCard({ snapshot, loading, clock, duration, onOpen }: {
  snapshot: MetricsSnapshot | undefined;
  loading: boolean;
  clock: LiveClock;
  duration: Duration;
  /** W3: opens the paged receipt list (50/page over the retained window). */
  onOpen: (triggerId: string) => void;
}): JSX.Element {
  const { t, locale } = useTranslation();
  const host = snapshot?.host_sessions;
  const receipts = host?.wired && sourceRead(snapshot, 'host_receipts') ? host.receipts : undefined;
  const src = snapshot?.sources?.host_receipts;
  const age = liveAge(receipts?.observed_at ?? src?.observed_at, clock);

  return (
    <section aria-labelledby="health-receipts-title" className={PANEL}>
      <h3 id="health-receipts-title" className="text-text-primary text-body-sm flex flex-wrap items-center gap-2 font-semibold">
        {t('health.diag.receipts.title')}
        {snapshot?.sources && <FreshnessTag value={deriveFreshness(src?.status, liveAge(src?.observed_at, clock), CURRENT_STALE_AFTER_S)} />}
      </h3>
      {loading || !snapshot ? (
        <Loading />
      ) : !receipts ? (
        <p className="text-text-primary text-body-sm mt-2">{host?.wired === false ? t('health.work.unwired') : t('health.diag.receipts.unknown')}</p>
      ) : (
        <>
          <p className="text-text-secondary text-caption mt-1">
            {t('health.diag.receipts.window', { count: receipts.window_size, max: RECEIPT_WINDOW_MAX })}
          </p>
          <p className="text-text-muted text-caption mt-0.5">
            {t('health.diag.receipts.published', { count: formatCount(receipts.published_total) })}
            {receipts.observed_at && age !== null && <> · {t('health.diag.receipts.latest', { time: fmtTime(receipts.observed_at, locale), age: fmtAge(age, t) })}</>}
          </p>
          <dl className="mt-3 grid grid-cols-1 gap-3 sm:grid-cols-2">
            <Breakdown label={t('health.diag.receipts.byReason')} counts={receipts.by_terminal_reason} />
            <Breakdown label={t('health.diag.receipts.byCleanup')} counts={receipts.by_cleanup_status} />
            <Row label={t('health.diag.receipts.residue')}>
              {t('health.diag.receipts.residueValue', { quiescent: formatCount(receipts.quiescent_count), residue: formatCount(receipts.with_residue_count) })}
            </Row>
            <Row label={t('health.diag.receipts.cleanupDuration')}>
              {t('health.diag.receipts.cleanupValue', { last: duration(receipts.cleanup_duration_seconds.last), max: duration(receipts.cleanup_duration_seconds.max) })}
            </Row>
          </dl>
          {receipts.more_results_available && <p className="text-text-muted text-caption mt-2">{t('health.diag.receipts.more')}</p>}
          <p className="mt-2">
            <Button
              type="button"
              size="sm"
              variant="secondary"
              aria-haspopup="dialog"
              data-return-id="health-ev-trigger-receipts"
              onClick={() => onOpen('health-ev-trigger-receipts')}
            >
              {t('health.ev.openReceipts')}
            </Button>
          </p>
        </>
      )}
    </section>
  );
}
