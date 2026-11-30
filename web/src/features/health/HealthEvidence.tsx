/**
 * Health reliability W3 (THR-408): bounded evidence drawers (S02/S03/S09/S16),
 * destination limits (S11) and multi-org return state (S15).
 *
 * Launch evidence reads `/metrics/launch-attempts` for ONE source org at a
 * time, 50 items per page. The org, kind and `since` of a list stay fixed for
 * every cursor; a 409 means the pinned retained source moved, so the list is
 * restarted from its first page rather than shown as empty. There is no
 * exact total anywhere — only "more results available" or an explicit end of
 * the retained list. Counts on the Investigation tiles stay daemon-global.
 *
 * Honesty fence: every row is a field the route returns. No cause, outcome
 * time or receipt is invented; primary outcome and cleanup stay separate;
 * links are the route's own `/orgs/<actual org>/…` paths, never the current
 * org's URL relabelled. No rate or percentage exists (Founder design5).
 */
import { useEffect, useRef, type ReactNode, type RefObject } from 'react';
import { Link } from 'react-router-dom';
import {
  evidenceErrorStatus,
  useLaunchEvidencePage,
  useReceiptEvidencePage,
  type HealthEvidencePage,
  type HostSessionReceiptSummary,
  type LaunchAttemptEvidence,
  type LaunchAttemptKind,
  type MetricsQuery,
  type MetricsSnapshot,
} from '@/hooks/metrics';
import { useOrgsList } from '@/hooks/orgs';
import { useTranslation } from '@/hooks/i18n';
import { Button } from '@/design-system/primitives/Button';
import { Drawer, DrawerClose, DrawerContent, DrawerDescription, DrawerTitle } from '@/design-system/primitives/Drawer';
import { SegmentedControl } from '@/design-system/primitives/SegmentedControl';
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/design-system/primitives/Select';
import { formatCount } from '@/lib/format';
import type { MessageKey } from '@/lib/i18n';
import { cn } from '@/lib/utils';
import { fmtAge, fmtTime } from './HealthPanels';

/* ------------------------------------------------------------------ */
/*  View state (URL + one-shot return snapshot)                         */
/* ------------------------------------------------------------------ */

export type EvidenceKind = LaunchAttemptKind | 'receipts';
export const LAUNCH_KINDS: LaunchAttemptKind[] = ['failed_before_start', 'post_start_failure_evidence', 'unresolved', 'recent_attempts'];

/** One open evidence list. `cursors[i]` reads page i (page 0 = no cursor). */
export interface EvidenceView {
  kind: EvidenceKind;
  /** Source org of a launch list; null for receipts. */
  org: string | null;
  scope: 'all' | 'window';
  /** Pinned when the list starts; unchanged across its cursors. */
  since: string | null;
  cursors: (string | null)[];
  page: number;
  /** Read generation: a restart is a fresh first-page read, never a cache hit. */
  epoch: number;
}

export function startView(kind: EvidenceKind, org: string | null, scope: 'all' | 'window', windowMs: number): EvidenceView {
  return {
    kind,
    org: kind === 'receipts' ? null : org,
    scope: kind === 'receipts' ? 'all' : scope,
    since: kind !== 'receipts' && scope === 'window' ? new Date(Date.now() - windowMs).toISOString() : null,
    cursors: [null],
    page: 0,
    epoch: Date.now(),
  };
}

export function isEvidenceKind(value: string | null): value is EvidenceKind {
  return value === 'receipts' || LAUNCH_KINDS.includes(value as LaunchAttemptKind);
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
    return parsed.href === href ? parsed : null;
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

const KIND_TITLE: Record<EvidenceKind, MessageKey> = {
  failed_before_start: 'health.ev.kind.failed_before_start',
  post_start_failure_evidence: 'health.ev.kind.post_start_failure_evidence',
  unresolved: 'health.ev.kind.unresolved',
  recent_attempts: 'health.ev.kind.recent_attempts',
  receipts: 'health.ev.kind.receipts',
};

/** Daemon-global tile count for the kind (`eligible` = all recorded). */
const KIND_COUNT: Record<LaunchAttemptKind, 'failed_before_start' | 'failure_after_start' | 'unresolved' | 'eligible'> = {
  failed_before_start: 'failed_before_start',
  post_start_failure_evidence: 'failure_after_start',
  unresolved: 'unresolved',
  recent_attempts: 'eligible',
};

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

/** Only the route's own path into the list's actual source org is linked. */
export function ownedLink(path: string | undefined, org: string): string | null {
  if (!path) return null;
  const prefix = `/orgs/${encodeURIComponent(org)}/`;
  return path.startsWith(prefix) ? path : null;
}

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

/**
 * Last successful observations of the tile counts, kept while Health is
 * mounted (S11/AC-H11). A launch observation counts only when the source is
 * available with counts AND a source clock; a later unavailable snapshot
 * (source_available:false, null counts or null clocks) never replaces it and
 * never renews its time.
 */
interface LastKnown {
  launch: Observation<NonNullable<NonNullable<MetricsSnapshot['launch_attempts']>['counts']>> | null;
  receipts: Observation<number> | null;
}

function useLastKnown(snapshot: MetricsSnapshot | undefined): LastKnown {
  const last = useRef<LastKnown>({ launch: null, receipts: null });
  const la = snapshot?.launch_attempts;
  const launchAt = snapshot?.sources?.launch_attempts?.observed_at ?? la?.observed_at ?? null;
  if (la?.source_available && la.counts && launchAt) last.current = { ...last.current, launch: { value: la.counts, observedAt: launchAt } };
  const receipts = snapshot?.host_sessions?.receipts;
  if (receipts) last.current = { ...last.current, receipts: { value: receipts.published_total, observedAt: receipts.observed_at ?? null } };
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

function LimitNotice({ limit, known, org, onRestart, receipts }: {
  limit: EvidenceLimit;
  known: KnownFact;
  org: string | null;
  onRestart: () => void;
  receipts: boolean;
}): JSX.Element {
  const { t } = useTranslation();
  const body: Record<EvidenceLimit, string> = {
    health_read_denied: t('health.ev.limit.healthReadDenied'),
    denied: t('health.ev.limit.denied', { org: org ?? '—' }),
    missing: t('health.ev.limit.missing', { org: org ?? '—' }),
    expired: receipts ? t('health.ev.limit.expiredReceipts') : t('health.ev.limit.expired'),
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
          : t('health.ev.known', { count: formatCount(known.count) })}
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
/*  Launch evidence item                                                */
/* ------------------------------------------------------------------ */

function AttemptItem({ item, kind, org, onLeave }: {
  item: LaunchAttemptEvidence;
  kind: LaunchAttemptKind;
  org: string;
  onLeave: (focusId: string) => void;
}): JSX.Element {
  const { t, locale } = useTranslation();
  const post = kind === 'post_start_failure_evidence' && item.evidence;
  const failed = item.state === 'failed_before_start';
  const mark = post ? '▲' : failed ? '✕' : '?';
  const stateLabel = post ? t('health.ev.state.postStart') : failed ? t('health.ev.state.failed') : t('health.ev.state.unresolved');
  const stage = post ? t('health.ev.stage.postStart')
    : failed ? t('health.ev.stage.failed')
    : item.started_at ? t('health.ev.stage.started') : t('health.ev.stage.unknown');
  const primary = post && item.evidence
    ? t('health.ev.outcome.postStart', { time: fmtTime(item.evidence.observed_at, locale) })
    : failed ? t('health.ev.outcome.failed') : t('health.ev.outcome.none');
  const links: { key: string; to: string; label: string }[] = [];
  const task = ownedLink(item.links.task, org);
  const thread = ownedLink(item.links.thread, org);
  const audit = ownedLink(item.links.audit, org);
  if (task) links.push({ key: 'task', to: task, label: t('health.ev.link.task', { id: item.scope_id, org }) });
  if (thread && item.logical_id) links.push({ key: 'thread', to: thread, label: t('health.ev.link.thread', { id: item.logical_id, org }) });
  if (audit) links.push({ key: 'audit', to: audit, label: t('health.ev.link.audit', { id: item.scope_id, org }) });

  return (
    <li className="border-border-default min-w-0 rounded-md border p-3" data-attempt={item.attempt_id}>
      <p className="text-text-primary text-body-sm font-semibold">
        <span aria-hidden="true">{mark} </span>{stateLabel}
      </p>
      <dl className="mt-2 grid grid-cols-1 gap-x-4 gap-y-2 sm:grid-cols-2">
        <Field label={t('health.ev.field.scope')}>
          <span className="font-mono wrap-anywhere">{item.invocation_kind ?? t('health.inv.unknown')} · {item.scope_id}</span>
          <span className="text-text-muted block">{t('health.ev.org', { org })}</span>
        </Field>
        <Field label={t('health.ev.field.attempt')} mono>{item.attempt_id}</Field>
        <Field label={t('health.ev.field.producer')}>
          <span className="font-mono wrap-anywhere">{item.agent}</span>
          {item.session_id && <span className="text-text-muted block font-mono wrap-anywhere">{t('health.ev.session', { id: item.session_id })}</span>}
          {item.retry_ordinal != null && <span className="text-text-muted block">{t('health.ev.retry', { n: item.retry_ordinal })}</span>}
        </Field>
        <Field label={t('health.ev.field.occurred')}>{fmtTime(item.first_observed_at, locale)}</Field>
        <Field label={t('health.ev.field.started')}>{item.started_at ? fmtTime(item.started_at, locale) : t('health.ev.noStart')}</Field>
        <Field label={t('health.ev.field.outcomeTime')}>
          {post && item.evidence ? fmtTime(item.evidence.observed_at, locale) : t('health.ev.outcomeTimeNone')}
        </Field>
        <Field label={t('health.ev.field.stage')}>{stage}</Field>
        <Field label={t('health.ev.field.reason')}>
          {item.terminal_reason ? <span className="font-mono wrap-anywhere">{item.terminal_reason}</span> : t('health.ev.noReason')}
        </Field>
        <Field label={t('health.ev.field.primary')}>{primary}</Field>
        <Field label={t('health.ev.field.cleanup')}>{t('health.ev.cleanupSeparate')}</Field>
        <Field label={t('health.ev.field.coverage')}>
          {t('health.ev.coverage', { id: item.audit_id })}
          {post && item.evidence && <span className="block">{t('health.ev.coverageResult', { id: item.evidence.row_id })}</span>}
        </Field>
        <Field label={t('health.ev.field.receipt')}>{failed ? t('health.ev.receiptNone') : t('health.ev.receiptUnlinked')}</Field>
      </dl>
      <div className="mt-3">
        <p className="text-text-secondary text-label">{t('health.ev.field.links')}</p>
        <ul className="text-body-sm mt-1 space-y-1">
          {links.map((link) => {
            const id = `ev-${item.audit_id}-${link.key}`;
            return (
              <li key={link.key} className="min-w-0 break-words">
                <Link
                  to={link.to}
                  data-return-id={id}
                  onClick={() => onLeave(id)}
                  className="text-accent-text underline-offset-2 hover:underline focus-visible:underline"
                >
                  {link.label}
                </Link>
              </li>
            );
          })}
        </ul>
        {!task && !thread && <p className="text-text-muted text-caption mt-1">{t('health.ev.unattributed')}</p>}
      </div>
    </li>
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
  windowLabel: string;
  windowMs: number;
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
              <DrawerTitle className="text-text-primary text-h3">{t(KIND_TITLE[view.kind])}</DrawerTitle>
              <DrawerDescription id="health-evidence-desc" className="text-text-secondary text-caption mt-1">
                {view.kind === 'receipts' ? t('health.ev.receiptsScope') : t('health.ev.scopeNote')}
              </DrawerDescription>
            </div>
            <DrawerClose asChild>
              <Button type="button" size="sm" variant="secondary">{t('health.ev.close')}</Button>
            </DrawerClose>
          </div>
          {view.kind === 'receipts'
            ? <ReceiptBody {...props} view={view} lastKnown={lastKnown} />
            : <LaunchBody {...props} view={view as EvidenceView & { kind: LaunchAttemptKind; org: string }} lastKnown={lastKnown} />}
        </DrawerContent>
      )}
    </Drawer>
  );
}

function FieldMeanings({ receipts }: { receipts: boolean }): JSX.Element {
  const { t } = useTranslation();
  const keys: [MessageKey, MessageKey][] = receipts
    ? [
      ['health.ev.field.primary', 'health.ev.mean.rcPrimary'],
      ['health.ev.field.cleanup', 'health.ev.mean.rcCleanup'],
      ['health.ev.rc.memory', 'health.ev.mean.rcProvenance'],
      ['health.ev.rc.gap', 'health.ev.mean.rcGap'],
    ]
    : [
      ['health.ev.field.scope', 'health.ev.mean.scope'],
      ['health.ev.field.attempt', 'health.ev.mean.attempt'],
      ['health.ev.field.producer', 'health.ev.mean.producer'],
      ['health.ev.field.occurred', 'health.ev.mean.occurred'],
      ['health.ev.field.started', 'health.ev.mean.started'],
      ['health.ev.field.outcomeTime', 'health.ev.mean.outcomeTime'],
      ['health.ev.field.stage', 'health.ev.mean.stage'],
      ['health.ev.field.primary', 'health.ev.mean.primary'],
      ['health.ev.field.cleanup', 'health.ev.mean.cleanup'],
      ['health.ev.field.coverage', 'health.ev.mean.coverage'],
      ['health.ev.field.receipt', 'health.ev.mean.receipt'],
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
function usePaging(view: EvidenceView, onChange: (v: EvidenceView) => void, headingRef: RefObject<HTMLHeadingElement>, listRef: RefObject<HTMLDivElement>, windowMs: number, settled: boolean) {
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
    restart: () => move(startView(view.kind, view.org, view.scope, windowMs)),
  };
}

function LaunchBody({ view, snapshot, windowLabel, windowMs, onChange, onLeave, restore, onRestored, lastKnown }: EvidenceDrawerProps & { view: EvidenceView & { kind: LaunchAttemptKind; org: string }; lastKnown: LastKnown }): JSX.Element {
  const { t, locale } = useTranslation();
  const listRef = useRef<HTMLDivElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const orgs = useOrgsList();
  const cursor = view.cursors[view.page] ?? null;
  const q = useLaunchEvidencePage({ org: view.org, kind: view.kind, since: view.since, cursor, epoch: view.epoch });
  const data = q.data;
  const firstEmpty = view.page === 0 && data?.source_available === true && data.items.length === 0;
  const wantsUnresolved = firstEmpty && data.observed_at !== null && (view.kind === 'failed_before_start' || view.kind === 'post_start_failure_evidence');
  const unresolvedQ = useLaunchEvidencePage(wantsUnresolved ? { org: view.org, kind: 'unresolved', since: view.since, cursor: null, epoch: view.epoch } : null);
  const paging = usePaging(view, onChange, headingRef, listRef, windowMs, !!data || q.isError);
  useListRestore(listRef, !!data, restore, onRestored);

  const la = snapshot?.launch_attempts;
  const laCount = la?.source_available && la.counts ? la.counts[KIND_COUNT[view.kind]] : null;
  const laAt = snapshot?.sources?.launch_attempts?.observed_at ?? la?.observed_at ?? null;
  const known = pickKnown(
    { count: laCount, observedAt: laAt, complete: laCount !== null && laAt !== null },
    lastKnown.launch ? { value: lastKnown.launch.value[KIND_COUNT[view.kind]], observedAt: lastKnown.launch.observedAt } : null,
  );
  // F2: an auxiliary unresolved read that answers source_available:false is
  // unknown, exactly like a failed read — never "none within coverage".
  const unresolvedState: 'checking' | 'unknown' | 'found' | 'none' = unresolvedQ.isError || (unresolvedQ.data && !unresolvedQ.data.source_available)
    ? 'unknown'
    : !unresolvedQ.data ? 'checking' : unresolvedQ.data.items.length ? 'found' : 'none';
  const loaded = orgs.data?.orgs.map((o) => o.slug) ?? [];
  const orgOptions = Array.from(new Set([view.org, ...loaded]));
  const notLoaded = orgs.data && !loaded.includes(view.org);

  let body: ReactNode;
  if (q.isError) {
    body = <LimitNotice limit={classifyLimit(q.error)} known={known} org={view.org} onRestart={paging.restart} receipts={false} />;
  } else if (!data) {
    body = <p className="text-text-muted text-body-sm mt-4" aria-busy="true">{t('health.ev.loading')}</p>;
  } else if (!data.source_available) {
    body = <LimitNotice limit="unavailable" known={known} org={view.org} onRestart={paging.restart} receipts={false} />;
  } else if (data.items.length === 0 && view.page === 0) {
    const empty = data.observed_at === null ? 'none'
      : !wantsUnresolved ? 'covered'
        : unresolvedState === 'found' ? 'unresolved'
          : unresolvedState === 'none' ? 'covered' : 'unknown';
    body = (
      <div role="status" data-empty={empty} data-page-dest tabIndex={-1} className="border-border-default mt-4 rounded-md border p-3 outline-none">
        <p className="text-text-primary text-body-sm font-semibold">
          <span aria-hidden="true">{empty === 'none' ? '○ ' : empty === 'unresolved' || empty === 'unknown' ? '? ' : '— '}</span>
          {t(`health.ev.empty.${empty}Title` as MessageKey)}
        </p>
        <p className="text-text-primary text-body-sm mt-1">
          {empty === 'none'
            ? t('health.ev.empty.none', { org: view.org })
            : empty === 'unresolved'
              ? t('health.ev.empty.unresolved', { org: view.org, kind: t(KIND_TITLE[view.kind]) })
              : empty === 'unknown'
                ? t('health.ev.empty.unknown', { org: view.org, kind: t(KIND_TITLE[view.kind]) })
                : t('health.ev.empty.covered', { org: view.org, kind: t(KIND_TITLE[view.kind]) })}
        </p>
        {data.observed_at && <p className="text-text-secondary text-caption mt-1">{t('health.ev.latestEvent', { time: fmtTime(data.observed_at, locale) })}</p>}
        {wantsUnresolved && unresolvedState === 'checking' && <p className="text-text-muted text-caption mt-1">{t('health.ev.checkingUnresolved')}</p>}
        {wantsUnresolved && unresolvedQ.isError && <p className="text-text-muted text-caption mt-1">{t('health.ev.unresolvedUnknown')}</p>}
        {wantsUnresolved && !unresolvedQ.isError && unresolvedQ.data && !unresolvedQ.data.source_available && (
          <p className="text-text-muted text-caption mt-1">{t('health.ev.unresolvedUnavailable')}</p>
        )}
        {empty === 'unresolved' && (
          <Button type="button" size="sm" variant="secondary" className="mt-3" onClick={() => onChange(startView('unresolved', view.org, view.scope, windowMs))}>
            {t('health.ev.viewUnresolved')}
          </Button>
        )}
      </div>
    );
  } else {
    body = (
      <>
        <PageHeading page={view.page} count={data.items.length} headingRef={headingRef} />
        <ol className="mt-2 space-y-3">
          {data.items.map((item) => (
            <AttemptItem key={item.audit_id} item={item} kind={view.kind} org={view.org} onLeave={(id) => onLeave(id, listRef.current?.scrollTop ?? 0)} />
          ))}
        </ol>
      </>
    );
  }

  return (
    <div ref={listRef} className="min-h-0 flex-1 overflow-y-auto p-4" data-testid="evidence-list">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div className="min-w-0">
          <p id="health-ev-kind-label" className="text-text-secondary text-label">{t('health.ev.kindLabel')}</p>
          <Select value={view.kind} onValueChange={(v) => onChange(startView(v as LaunchAttemptKind, view.org, view.scope, windowMs))}>
            <SelectTrigger aria-labelledby="health-ev-kind-label" className="mt-1 w-full"><SelectValue /></SelectTrigger>
            <SelectContent>
              {LAUNCH_KINDS.map((k) => <SelectItem key={k} value={k}>{t(KIND_TITLE[k])}</SelectItem>)}
            </SelectContent>
          </Select>
        </div>
        <div className="min-w-0">
          <p id="health-ev-org-label" className="text-text-secondary text-label">{t('health.ev.orgLabel')}</p>
          <Select value={view.org} onValueChange={(v) => onChange(startView(view.kind, v, view.scope, windowMs))}>
            <SelectTrigger aria-labelledby="health-ev-org-label" className="mt-1 w-full font-mono"><SelectValue /></SelectTrigger>
            <SelectContent>
              {orgOptions.map((slug) => (
                <SelectItem key={slug} value={slug} className="font-mono">
                  {orgs.data && !loaded.includes(slug) ? t('health.ev.orgNotLoaded', { org: slug }) : slug}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>
      <div className="mt-3">
        <SegmentedControl
          aria-label={t('health.ev.scopeLabel')}
          value={view.scope}
          onValueChange={(v) => onChange(startView(view.kind, view.org, v as 'all' | 'window', windowMs))}
          options={[
            { value: 'all', label: t('health.ev.scope.all') },
            { value: 'window', label: t('health.ev.scope.window', { window: windowLabel }) },
          ]}
        />
        <p className="text-text-muted text-caption mt-1">
          {view.since ? t('health.ev.sinceFixed', { time: fmtTime(view.since, locale) }) : t('health.ev.allRetained')}
        </p>
        {notLoaded && <p className="text-text-muted text-caption mt-1">{t('health.ev.orgNotLoadedNote', { org: view.org })}</p>}
        <p className="text-text-secondary text-caption mt-2">
          {known.count === null ? t('health.ev.knownUnknown') : t('health.ev.known', { count: formatCount(known.count) })}
          {known.retained && <>{' · '}<KnownTime known={known} /></>}
          {' · '}
          {t('health.ev.listScope', { org: view.org })}
          <RetainedNote known={known} />
        </p>
      </div>
      <FieldMeanings receipts={false} />
      {body}
      {data && !q.isError && data.source_available && (data.items.length > 0 || view.page > 0) && (
        <PageFooter page={view.page} data={data} onPrev={paging.prev} onNext={() => data.next_cursor && paging.next(data.next_cursor)} onRestart={paging.restart} />
      )}
    </div>
  );
}

function ReceiptBody({ view, snapshot, windowMs, onChange, restore, onRestored, duration, lastKnown }: EvidenceDrawerProps & { view: EvidenceView; lastKnown: LastKnown }): JSX.Element {
  const { t, locale } = useTranslation();
  const listRef = useRef<HTMLDivElement>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const cursor = view.cursors[view.page] ?? null;
  const q: MetricsQuery<HealthEvidencePage<HostSessionReceiptSummary>> = useReceiptEvidencePage(cursor, view.epoch);
  const data = q.data;
  const paging = usePaging(view, onChange, headingRef, listRef, windowMs, !!data || q.isError);
  useListRestore(listRef, !!data, restore, onRestored);
  const receipts = snapshot?.host_sessions?.receipts;
  const known = pickKnown(
    { count: receipts ? receipts.published_total : null, observedAt: receipts?.observed_at ?? null, complete: !!receipts },
    lastKnown.receipts,
  );

  let body: ReactNode;
  if (q.isError) body = <LimitNotice limit={classifyLimit(q.error)} known={known} org={null} onRestart={paging.restart} receipts />;
  else if (!data) body = <p className="text-text-muted text-body-sm mt-4" aria-busy="true">{t('health.ev.loading')}</p>;
  else if (!data.source_available) body = <LimitNotice limit="unavailable" known={known} org={null} onRestart={paging.restart} receipts />;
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
      <FieldMeanings receipts />
      {body}
      {data && !q.isError && data.source_available && (data.items.length > 0 || view.page > 0) && (
        <PageFooter page={view.page} data={data} onPrev={paging.prev} onNext={() => data.next_cursor && paging.next(data.next_cursor)} onRestart={paging.restart} />
      )}
    </div>
  );
}
