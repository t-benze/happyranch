/** Retained session receipt drawer: 50/page, source clocks and bounded cursors. */
import { useEffect, useRef, type ReactNode, type RefObject } from 'react';
import {
  evidenceErrorStatus,
  useReceiptEvidencePage,
  type HealthEvidencePage,
  type HostSessionReceiptSummary,
  type MetricsQuery,
  type MetricsSnapshot,
} from '@/hooks/metrics';
import { useTranslation } from '@/hooks/i18n';
import { Button } from '@/design-system/primitives/Button';
import { Drawer, DrawerClose, DrawerContent, DrawerDescription, DrawerTitle } from '@/design-system/primitives/Drawer';
import { formatCount } from '@/lib/format';
import type { MessageKey } from '@/lib/i18n';
import { cn } from '@/lib/utils';
import { fmtAge, fmtTime } from './HealthPanels';

/* ------------------------------------------------------------------ */
/*  View state (URL + one-shot return snapshot)                         */
/* ------------------------------------------------------------------ */

export type EvidenceKind = 'receipts';

/** One open evidence list. `cursors[i]` reads page i (page 0 = no cursor). */
export interface EvidenceView {
  kind: EvidenceKind;
  cursors: (string | null)[];
  page: number;
  /** Read generation: a restart is a fresh first-page read, never a cache hit. */
  epoch: number;
}

export function startView(): EvidenceView {
  return { kind: 'receipts', cursors: [null], page: 0, epoch: Date.now() };
}

export function isEvidenceKind(value: string | null): value is EvidenceKind {
  return value === 'receipts';
}

/** Back/close restore record, written just before leaving Health. */
export interface ReturnSnapshot {
  href: string;
  view: EvidenceView | null;
  selectedAt: number | null;
  pageScroll: number;
  listScroll: number;
  focus: string | null;
  /** The control that originally opened the drawer; Close returns here. */
  opener?: string | null;
}

const RETURN_KEY = 'hr-health-return';

export function saveReturn(snapshot: ReturnSnapshot): void {
  try {
    sessionStorage.setItem(RETURN_KEY, JSON.stringify(snapshot));
  } catch {
    /* storage unavailable: return falls back to the URL state */
  }
}

/** Read the snapshot when it belongs to `href` (pure: safe to call twice). */
export function readReturn(href: string): ReturnSnapshot | null {
  try {
    const raw = sessionStorage.getItem(RETURN_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as ReturnSnapshot;
    if (parsed.href !== href) return null;
    // Older bundles stored launch drawer kinds. Restore plain Health for them.
    if (parsed.view && !isEvidenceKind(parsed.view.kind)) return null;
    return parsed;
  } catch {
    return null;
  }
}

/** Consume the snapshot after mount, so it restores one return only. */
export function clearReturn(): void {
  try {
    sessionStorage.removeItem(RETURN_KEY);
  } catch {
    /* storage unavailable */
  }
}

/** Focus the element tagged `data-return-id`, if it exists. */
export function focusReturnTarget(root: ParentNode, id: string | null): boolean {
  if (!id) return false;
  const el = root.querySelector<HTMLElement>(`[data-return-id="${CSS.escape(id)}"]`);
  if (!el) return false;
  el.focus({ preventScroll: false });
  return true;
}

/* ------------------------------------------------------------------ */
/*  Copy tables                                                         */
/* ------------------------------------------------------------------ */

export type EvidenceLimit = 'health_read_denied' | 'denied' | 'missing' | 'expired' | 'unavailable';

/** 401 → Health read denied; 403 → org denied; 404 → org missing; 409 → expired. */
export function classifyLimit(error: unknown): EvidenceLimit {
  const status = evidenceErrorStatus(error);
  if (status === 401) return 'health_read_denied';
  if (status === 403) return 'denied';
  if (status === 404) return 'missing';
  if (status === 409) return 'expired';
  return 'unavailable';
}

const LIMIT_MARK: Record<EvidenceLimit, string> = {
  health_read_denied: '⊘', denied: '⊘', missing: '○', expired: '↺', unavailable: '✕',
};

/* ------------------------------------------------------------------ */
/*  Shared pieces                                                       */
/* ------------------------------------------------------------------ */

function Field({ label, children, mono }: { label: string; children: ReactNode; mono?: boolean }): JSX.Element {
  return (
    <div className="min-w-0">
      <dt className="text-text-secondary text-label">{label}</dt>
      <dd className={cn('text-text-primary text-body-sm mt-0.5 break-words', mono && 'font-mono wrap-anywhere')}>{children}</dd>
    </div>
  );
}

interface KnownFact {
  count: number | null;
  /** The source clock of the observation that produced `count`. */
  observedAt: string | null;
  /** True when the source has no complete current reading and `count` is the last
   *  successful observation, shown with its original (never renewed) time. */
  retained: boolean;
}

/** One successful observation of the daemon-global counts. */
interface Observation<T> {
  value: T;
  observedAt: string | null;
}

interface LastKnown {
  receipts: Observation<number> | null;
}

function useLastKnown(snapshot: MetricsSnapshot | undefined): LastKnown {
  const last = useRef<LastKnown>({ receipts: null });
  const receipts = snapshot?.host_sessions?.receipts;
  if (receipts) last.current = { receipts: { value: receipts.published_total, observedAt: receipts.observed_at ?? null } };
  return last.current;
}

/** The current count when it is a complete observation; otherwise the last
 *  successful one (labelled retained); otherwise what the snapshot has. */
function pickKnown(current: { count: number | null; observedAt: string | null; complete: boolean }, last: Observation<number> | null): KnownFact {
  if (current.complete) return { count: current.count, observedAt: current.observedAt, retained: false };
  if (last) return { count: last.value, observedAt: last.observedAt, retained: true };
  return { count: current.count, observedAt: current.observedAt, retained: false };
}

/** "Last observed <time> · <age> ago", or never observed. */
function KnownTime({ known }: { known: KnownFact }): JSX.Element {
  const { t, locale } = useTranslation();
  if (!known.observedAt) return <>{t('health.observed.never')}</>;
  const age = Math.max(0, (Date.now() - Date.parse(known.observedAt)) / 1000);
  return (
    <span data-known-at={known.observedAt}>
      {t('health.ev.knownAt', { time: fmtTime(known.observedAt, locale) })}
      {' · '}
      {t('health.diag.ago', { age: fmtAge(age, t) })}
    </span>
  );
}

function RetainedNote({ known }: { known: KnownFact }): JSX.Element | null {
  const { t } = useTranslation();
  if (!known.retained) return null;
  return <span className="block" data-known-retained="true">{t('health.ev.knownRetained')}</span>;
}

function LimitNotice({ limit, known, onRestart }: {
  limit: EvidenceLimit;
  known: KnownFact;
  onRestart: () => void;
}): JSX.Element {
  const { t } = useTranslation();
  const body: Record<EvidenceLimit, string> = {
    health_read_denied: t('health.ev.limit.healthReadDenied'),
    denied: t('health.ev.limit.denied'),
    missing: t('health.ev.limit.missing'),
    expired: t('health.ev.limit.expiredReceipts'),
    unavailable: t('health.ev.limit.unavailable'),
  };
  return (
    <div role="status" data-limit={limit} data-page-dest tabIndex={-1} className="border-attention bg-attention-soft rounded-md border p-3 outline-none">
      <p className="text-text-primary text-body-sm font-semibold">
        <span aria-hidden="true">{LIMIT_MARK[limit]} </span>
        {t(`health.ev.limitTitle.${limit}` as MessageKey)}
      </p>
      <p className="text-text-primary text-body-sm mt-1">{body[limit]}</p>
      <p className="text-text-secondary text-caption mt-2">
        {known.count === null
          ? t('health.ev.knownUnknown')
          : t('health.ev.rc.known', { count: formatCount(known.count) })}
        {' · '}
        <KnownTime known={known} />
        <RetainedNote known={known} />
      </p>
      {(limit === 'expired' || limit === 'unavailable') && (
        <Button type="button" size="sm" variant="secondary" className="mt-3" onClick={onRestart}>{t('health.ev.restart')}</Button>
      )}
    </div>
  );
}

function PageFooter({ page, data, onPrev, onNext, onRestart }: {
  page: number;
  data: HealthEvidencePage<unknown> | undefined;
  onPrev: () => void;
  onNext: () => void;
  onRestart: () => void;
}): JSX.Element {
  const { t } = useTranslation();
  const more = data?.more_results_available;
  return (
    <div className="border-border-default mt-4 border-t pt-3">
      <p className="text-text-secondary text-caption" data-testid="evidence-end">
        {more === true ? t('health.ev.more') : more === false ? t('health.ev.end') : t('health.ev.moreUnknown')}
      </p>
      <div className="mt-2 flex flex-wrap gap-2">
        {page > 0 && <Button type="button" size="sm" variant="secondary" onClick={onPrev}>{t('health.ev.prev')}</Button>}
        {more === true && data?.next_cursor && (
          <Button type="button" size="sm" onClick={onNext}>{t('health.ev.next')}</Button>
        )}
        <Button type="button" size="sm" variant="ghost" onClick={onRestart}>{t('health.ev.restart')}</Button>
      </div>
    </div>
  );
}

/* ------------------------------------------------------------------ */
/*  Receipt item                                                        */
/* ------------------------------------------------------------------ */

function ReceiptItem({ item, index, duration }: { item: HostSessionReceiptSummary; index: number; duration: (s: number | null | undefined) => string }): JSX.Element {
  const { t } = useTranslation();
  const measured = (value: number | null, provenance: string, unit: (v: number) => string): string =>
    value === null ? t('health.ev.rc.unmeasured', { provenance }) : t('health.ev.rc.measured', { value: unit(value), provenance });
  return (
    <li className="border-border-default min-w-0 rounded-md border p-3">
      <p className="text-text-primary text-body-sm font-semibold">{t('health.ev.rc.title', { n: index })}</p>
      <dl className="mt-2 grid grid-cols-1 gap-x-4 gap-y-2 sm:grid-cols-2">
        <Field label={t('health.ev.field.primary')}><span className="font-mono wrap-anywhere">{item.terminal_reason}</span></Field>
        <Field label={t('health.ev.field.cleanup')}>
          <span className="font-mono wrap-anywhere">{item.cleanup_status}</span>
          <span className="text-text-muted block">
            {duration(item.cleanup_duration_seconds)} · {item.quiescent ? t('health.ev.rc.quiescent') : t('health.ev.rc.notQuiescent')}
          </span>
        </Field>
        <Field label={t('health.ev.rc.backend')}><span className="font-mono wrap-anywhere">{item.backend}</span></Field>
        <Field label={t('health.ev.rc.wall')}>{duration(item.wall_time_seconds)}</Field>
        <Field label={t('health.ev.rc.memory')}>{measured(item.memory_peak_bytes, item.memory_peak_provenance, (v) => t('health.ev.rc.mib', { value: formatCount(Math.round(v / 1_048_576)) }))}</Field>
        <Field label={t('health.ev.rc.cpu')}>{measured(item.cpu_total_seconds, item.cpu_total_provenance, (v) => duration(v))}</Field>
        <Field label={t('health.ev.rc.processes')}>{measured(item.process_peak, item.process_peak_provenance, (v) => formatCount(v))}</Field>
        <Field label={t('health.ev.rc.gap')}>{duration(item.sample_gap_span_seconds)}</Field>
        <Field label={t('health.ev.rc.survivors')}>{formatCount(item.survivors_count)}</Field>
        <Field label={t('health.ev.rc.enforcement')}>
          {item.enforcement_events.length ? <span className="font-mono wrap-anywhere">{item.enforcement_events.join(', ')}</span> : t('health.ev.rc.noEnforcement')}
        </Field>
      </dl>
    </li>
  );
}

/* ------------------------------------------------------------------ */
/*  Drawer                                                              */
/* ------------------------------------------------------------------ */

export interface EvidenceDrawerProps {
  view: EvidenceView | null;
  snapshot: MetricsSnapshot | undefined;
  onChange: (view: EvidenceView) => void;
  onClose: () => void;
  /** A canonical link inside the drawer is about to navigate away. */
  onLeave: (focusId: string, listScroll: number) => void;
  /** One-shot restore of list scroll and focus after a back navigation. */
  restore: { listScroll: number; focus: string | null } | null;
  onRestored: () => void;
  /** Close moves focus here (the tile's evidence button). */
  returnFocusId: string | null;
  duration: (s: number | null | undefined) => string;
}

export function EvidenceDrawer(props: EvidenceDrawerProps): JSX.Element {
  const { view, onClose, returnFocusId } = props;
  const { t } = useTranslation();
  const lastKnown = useLastKnown(props.snapshot);
  return (
    <Drawer open={view !== null} onOpenChange={(open) => { if (!open) onClose(); }}>
      {view && (
        <DrawerContent
          className="flex max-w-screen flex-col"
          aria-describedby="health-evidence-desc"
          onOpenAutoFocus={(event) => { if (props.restore?.focus) event.preventDefault(); }}
          onCloseAutoFocus={(event) => {
            if (returnFocusId && focusReturnTarget(document, returnFocusId)) event.preventDefault();
          }}
        >
          <div className="border-border-default flex items-start justify-between gap-3 border-b p-4">
            <div className="min-w-0">
              <DrawerTitle className="text-text-primary text-h3">{t('health.ev.kind.receipts')}</DrawerTitle>
              <DrawerDescription id="health-evidence-desc" className="text-text-secondary text-caption mt-1">
                {t('health.ev.receiptsScope')}
              </DrawerDescription>
            </div>
            <DrawerClose asChild>
              <Button type="button" size="sm" variant="secondary">{t('health.ev.close')}</Button>
            </DrawerClose>
          </div>
          <ReceiptBody {...props} view={view} lastKnown={lastKnown} />
        </DrawerContent>
      )}
    </Drawer>
  );
}

function FieldMeanings(): JSX.Element {
  const { t } = useTranslation();
  const keys: [MessageKey, MessageKey][] = [
    ['health.ev.field.primary', 'health.ev.mean.rcPrimary'],
    ['health.ev.field.cleanup', 'health.ev.mean.rcCleanup'],
    ['health.ev.rc.memory', 'health.ev.mean.rcProvenance'],
    ['health.ev.rc.gap', 'health.ev.mean.rcGap'],
  ];
  return (
    <details className="mt-3">
      <summary className="text-text-secondary text-body-sm cursor-pointer font-medium">{t('health.ev.meanings')}</summary>
      <dl className="mt-2 space-y-2">
        {keys.map(([label, meaning]) => (
          <div key={label} className="min-w-0">
            <dt className="text-text-primary text-label">{t(label)}</dt>
            <dd className="text-text-secondary text-caption break-words">{t(meaning)}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}

/** Applies the one-shot back-navigation restore once the page has rendered. */
function useListRestore(
  listRef: RefObject<HTMLDivElement>,
  ready: boolean,
  restore: EvidenceDrawerProps['restore'],
  onRestored: () => void,
): void {
  useEffect(() => {
    if (!ready || !restore || !listRef.current) return;
    const el = listRef.current;
    const frame = requestAnimationFrame(() => {
      el.scrollTop = restore.listScroll;
      focusReturnTarget(el, restore.focus);
      onRestored();
    });
    return () => cancelAnimationFrame(frame);
  }, [ready, restore, onRestored, listRef]);
}

function PageHeading({ page, count, headingRef }: { page: number; count: number; headingRef: RefObject<HTMLHeadingElement> }): JSX.Element {
  const { t } = useTranslation();
  const first = page * 50 + 1;
  return (
    <h3 ref={headingRef} tabIndex={-1} className="text-text-secondary text-label mt-4 outline-none">
      {count === 0 ? t('health.ev.pageEmpty', { page: page + 1 }) : t('health.ev.page', { page: page + 1, first, last: first + count - 1 })}
    </h3>
  );
}

/**
 * Prev/next/restart. Focus moves to the destination page heading only once
 * that page has rendered (`settled`: its data or its limit state), so an
 * uncached or slow page cannot drop focus while it is loading. A destination
 * without a heading (limit or empty state) focuses that state instead.
 */
function usePaging(view: EvidenceView, onChange: (v: EvidenceView) => void, headingRef: RefObject<HTMLHeadingElement>, listRef: RefObject<HTMLDivElement>, settled: boolean) {
  const pending = useRef<string | null>(null);
  const target = `${view.epoch}:${view.page}:${view.cursors[view.page] ?? ''}`;
  useEffect(() => {
    if (pending.current !== target || !settled) return;
    pending.current = null;
    const frame = requestAnimationFrame(() => {
      const list = listRef.current;
      if (list) list.scrollTop = 0;
      (headingRef.current ?? list?.querySelector<HTMLElement>('[data-page-dest]'))?.focus();
    });
    return () => cancelAnimationFrame(frame);
  }, [target, settled, headingRef, listRef]);
  const move = (next: EvidenceView): void => {
    pending.current = `${next.epoch}:${next.page}:${next.cursors[next.page] ?? ''}`;
    onChange(next);
  };
  return {
    next: (cursor: string) => move({ ...view, cursors: [...view.cursors.slice(0, view.page + 1), cursor], page: view.page + 1 }),
    prev: () => move({ ...view, page: Math.max(0, view.page - 1) }),
    restart: () => move(startView()),
  };
}

function ReceiptBody({ view, snapshot, onChange, restore, onRestored, duration, lastKnown }: EvidenceDrawerProps & { view: EvidenceView; lastKnown: LastKnown }): JSX.Element {
  const { t, locale } = useTranslation();
  const listRef = useRef<HTMLDivElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const cursor = view.cursors[view.page] ?? null;
  const q: MetricsQuery<HealthEvidencePage<HostSessionReceiptSummary>> = useReceiptEvidencePage(cursor, view.epoch);
  const data = q.data;
  const paging = usePaging(view, onChange, headingRef, listRef, !!data || q.isError);
  useListRestore(listRef, !!data, restore, onRestored);
  const receipts = snapshot?.host_sessions?.receipts;
  const known = pickKnown(
    { count: receipts ? receipts.published_total : null, observedAt: receipts?.observed_at ?? null, complete: !!receipts },
    lastKnown.receipts,
  );

  let body: ReactNode;
  if (q.isError) body = <LimitNotice limit={classifyLimit(q.error)} known={known} onRestart={paging.restart} />;
  else if (!data) body = <p className="text-text-muted text-body-sm mt-4" aria-busy="true">{t('health.ev.loading')}</p>;
  else if (!data.source_available) body = <LimitNotice limit="unavailable" known={known} onRestart={paging.restart} />;
  else if (data.items.length === 0 && view.page === 0) {
    body = (
      <div role="status" data-empty="none" data-page-dest tabIndex={-1} className="border-border-default mt-4 rounded-md border p-3 outline-none">
        <p className="text-text-primary text-body-sm font-semibold"><span aria-hidden="true">○ </span>{t('health.ev.empty.noneTitle')}</p>
        <p className="text-text-primary text-body-sm mt-1">{t('health.ev.rc.empty')}</p>
      </div>
    );
  } else {
    body = (
      <>
        <PageHeading page={view.page} count={data.items.length} headingRef={headingRef} />
        <ol className="mt-2 space-y-3">
          {data.items.map((item, i) => <ReceiptItem key={`${view.page}-${i}`} item={item} index={view.page * 50 + i + 1} duration={duration} />)}
        </ol>
      </>
    );
  }
  return (
    <div ref={listRef} className="min-h-0 flex-1 overflow-y-auto p-4" data-testid="evidence-list">
      <p className="text-text-secondary text-caption">
        {known.count === null ? t('health.ev.knownUnknown') : t('health.ev.rc.known', { count: formatCount(known.count) })}
        {known.retained && <>{' · '}<KnownTime known={known} /></>}
        {' · '}
        {data?.observed_at ? t('health.ev.rc.published', { time: fmtTime(data.observed_at, locale) }) : t('health.observed.never')}
        <RetainedNote known={known} />
      </p>
      <FieldMeanings />
      {body}
      {data && !q.isError && data.source_available && (data.items.length > 0 || view.page > 0) && (
        <PageFooter page={view.page} data={data} onPrev={paging.prev} onNext={() => data.next_cursor && paging.next(data.next_cursor)} onRestart={paging.restart} />
      )}
    </div>
  );
}
