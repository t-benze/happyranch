/**
 * Shared Artifacts lifecycle notice and explicit Renew/Restore (THR-417,
 * product_lead msg 8 item 2). Shown in the thread attachment viewer for a
 * shared attachment (`artifact_name`, no `thread_attachment_id`); task-scoped
 * thread attachments are not Shared Artifacts and never show it.
 *
 * - Shows only dates the daemon returned (list route projection). A missing
 *   date is said to be missing, never derived.
 * - Explains the seven-day recovery window and that viewing/downloading never
 *   renews. Renew/Restore run only from the form's explicit submit.
 * - Remote targets: the remote surface denies renew/restore, so the control is
 *   replaced by "renew/restore on {host}" copy instead of a request that must fail.
 * - A source refusal (`sourceGone`: the file's GET answered 410) is newer than
 *   the cached list read: GET can itself move an active file to recoverable.
 *   The notice then re-reads the lifecycle (a read; never a renew/restore) and
 *   offers no action until a read newer than the refusal arrives, so its copy,
 *   deadline and action match the server's current state.
 */
import { useEffect, useId, useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { CalendarClock, History, Info, LoaderCircle, RotateCcw, Trash2, TriangleAlert, type LucideIcon } from 'lucide-react';
import { Button } from '@/design-system/primitives/Button';
import { Input } from '@/design-system/primitives/Input';
import { Label } from '@/design-system/primitives/Label';
import { SegmentedControl } from '@/design-system/primitives/SegmentedControl';
import { Textarea } from '@/design-system/primitives/Textarea';
import { ApiError } from '@/lib/api';
import type { ArtifactLifecycle } from '@/lib/api/types';
import { formatDateShapeFor, type Locale, type MessageKey, type MessageParams } from '@/lib/i18n';
import { useRemoteHost } from '@/lib/remotePolicy';
import { useTranslation } from '@/hooks/i18n';
import { grantExpiry, initialRetention, lifecycleView, type LifecycleView } from './sharedArtifactLifecycleModel';
import { sharedArtifactLifecycleRoot, useGrantSharedArtifact, useSharedArtifactLifecycle } from './useSharedArtifactLifecycle';

const K = (key: string) => `threads.sharedArtifact.${key}` as MessageKey;

type Translate = (key: MessageKey, params?: MessageParams) => string;
type Tone = 'info' | 'warn' | 'muted';

const ICON_CLASS: Record<Tone, string> = {
  info: 'text-info',
  warn: 'text-attention-text',
  muted: 'text-text-muted',
};

function fullDate(locale: Locale, iso: string): string {
  return formatDateShapeFor(locale, new Date(iso), 'dateTime');
}

function shortDate(locale: Locale, iso: string): string {
  return formatDateShapeFor(locale, new Date(iso), 'monthDayYear');
}

/** Short chip/rail note for a lifecycle entry, or null when nothing honest applies. */
export function lifecycleNote(t: Translate, locale: Locale, entry: ArtifactLifecycle): { text: string; warn: boolean } | null {
  const view = lifecycleView(entry);
  switch (view.kind) {
    case 'expires':
      if (view.cleanupOff) return { text: t(K('note.cleanupOff')), warn: false };
      return { text: t(K('note.expires'), { date: shortDate(locale, view.expiresAt) }), warn: false };
    case 'noExpiry':
    case 'pendingNoExpiry':
      return { text: t(K('note.noExpiry')), warn: false };
    case 'recoverable':
      if (view.cleanupOff) return { text: t(K('note.recoverableCleanupOff')), warn: true };
      return {
        text: view.recoverableUntil
          ? t(K('note.recoverable'), { date: shortDate(locale, view.recoverableUntil) })
          : t(K('note.expired')),
        warn: true,
      };
    case 'deleted':
      return { text: t(K('note.deleted')), warn: true };
    case 'held':
      return { text: t(K('note.held')), warn: false };
    case 'other':
      return null;
  }
}

interface Copy {
  icon: LucideIcon;
  tone: Tone;
  title: string;
  details: string[];
}

function copyFor(t: Translate, locale: Locale, view: LifecycleView): Copy {
  const recovery = t(K('recoveryExplanation'));
  switch (view.kind) {
    case 'expires': {
      const date = fullDate(locale, view.expiresAt);
      if (view.cleanupOff) {
        // OFF (THR-417 seq13–17): no deletion date is promised; the stored date stays as metadata.
        const offDetails = [t(K('cleanupOffDetail'), { date })];
        if (view.legacy) offDetails.unshift(t(K('legacyDetail')));
        if (view.held) offDetails.push(t(K('heldDetail'), { reason: view.held }));
        return { icon: Info, tone: 'muted', title: t(K('cleanupOffTitle')), details: offDetails };
      }
      const details = view.legacy ? [t(K('legacyDetail')), recovery] : [recovery];
      if (view.held) details.push(t(K('heldDetail'), { reason: view.held }));
      return {
        icon: CalendarClock,
        tone: view.legacy ? 'warn' : 'info',
        title: t(K(view.legacy ? 'legacyTitle' : 'expiresTitle'), { date }),
        details,
      };
    }
    case 'noExpiry':
      return { icon: Info, tone: 'muted', title: t(K('noExpiryTitle')), details: [t(K('noExpiryDetail'))] };
    case 'pendingNoExpiry':
      return { icon: Info, tone: 'muted', title: t(K('pendingTitle')), details: [t(K('pendingDetail'))] };
    case 'recoverable': {
      const title = view.expiredOn
        ? t(K('recoverableTitle'), { date: fullDate(locale, view.expiredOn) })
        : t(K('recoverableTitleUndated'));
      const detail = view.cleanupOff
        ? t(K('recoverableDetailCleanupOff'))
        : view.recoverableUntil
        ? t(K('recoverableDetail'), { date: fullDate(locale, view.recoverableUntil) })
        : t(K('recoverableDetailUndated'));
      const details = [detail];
      if (!view.canRestore) details.push(t(K('restoreClosed')));
      return { icon: History, tone: 'warn', title, details };
    }
    case 'deleted':
      return {
        icon: Trash2,
        tone: 'muted',
        title: view.deletedAt ? t(K('deletedTitle'), { date: fullDate(locale, view.deletedAt) }) : t(K('deletedTitleUndated')),
        details: [t(K('deletedDetail'))],
      };
    case 'held':
      return { icon: LoaderCircle, tone: 'muted', title: t(K('heldTitle')), details: [t(K('heldPendingDetail'))] };
    case 'other':
      return { icon: Info, tone: 'muted', title: t(K('otherTitle'), { state: view.state }), details: [recovery] };
  }
}

/** The refusal copy for a failed renew/restore; raw codes stay verbatim. */
function grantErrorText(t: Translate, locale: Locale, error: unknown): string {
  if (error instanceof ApiError) {
    const detail = (error.detail ?? {}) as { expires_at?: unknown };
    if (error.code === 'artifact_legacy_deadline_shortening_refused' && typeof detail.expires_at === 'string') {
      return t(K('error.shortening'), { date: fullDate(locale, detail.expires_at) });
    }
    if (error.code === 'org_secret_content_refused') return t(K('error.secret'));
    if (error.status === 403) return t(K('error.denied'));
    return t(K('error.code'), { code: error.code ?? String(error.status) });
  }
  return t(K('error.network'));
}

/** A completed grant: kept as data and translated at render in the current locale. */
interface GrantDone {
  action: 'renew' | 'restore';
  expiresAt: string | null;
  /** When it succeeded; a grant newer than a source refusal supersedes it. */
  at: number;
}

/**
 * Lifecycle notice + explicit Renew/Restore for one shared attachment.
 * `onRestored` reports a successful Restore. Expired HTML requires a new
 * open to check access. Other refused formats can retry in this viewer.
 * `sourceGone` is true while the viewer's own read of the file was refused
 * as expired/deleted (410).
 */
export function SharedArtifactLifecycle({
  slug,
  name,
  sourceGone = false,
  onRestored,
}: {
  slug: string;
  name: string;
  sourceGone?: boolean;
  onRestored?: () => void;
}): JSX.Element {
  const { t, locale } = useTranslation();
  const query = useSharedArtifactLifecycle(slug, name);
  const queryClient = useQueryClient();
  const remoteHost = useRemoteHost();
  const [formOpen, setFormOpen] = useState(false);
  // THR-413 v2: explanation and forms open on request (Retention details).
  const [expanded, setExpanded] = useState(false);
  const panelId = useId();
  const [done, setDone] = useState<GrantDone | null>(null);
  // When the source refusal was first seen; lifecycle data older than it is stale.
  const [refusedAt, setRefusedAt] = useState<number | null>(null);
  if (sourceGone && refusedAt === null) {
    setRefusedAt(Date.now());
    setFormOpen(false);
  }
  if (!sourceGone && refusedAt !== null) setRefusedAt(null);
  useEffect(() => {
    // Re-read every lifecycle projection for the org (viewer, chips, rail).
    if (refusedAt !== null) void queryClient.invalidateQueries({ queryKey: sharedArtifactLifecycleRoot(slug) });
  }, [refusedAt, slug, queryClient]);
  // Owned here (not by the form) so its success callback survives the form unmounting.
  const grant = useGrantSharedArtifact(slug, name);
  const grantedSinceRefusal = refusedAt !== null && done !== null && done.at >= refusedAt;
  const awaitingRead = refusedAt !== null && !grantedSinceRefusal && query.dataUpdatedAt < refusedAt;
  const doneText = done?.expiresAt
    ? t(K(done.action === 'restore' ? 'restored' : 'renewed'), { date: fullDate(locale, done.expiresAt) })
    : null;

  let body: React.ReactNode;
  // One-line summary for the compact row; null = the body is the summary.
  let summary: string | null = null;
  let rowAction: 'renew' | 'restore' | null = null;
  let tone: Tone = 'muted';
  let Icon: LucideIcon = Info;
  if (query.isPending || (awaitingRead && !query.isError)) {
    summary = t(K(awaitingRead ? 'reconciling' : 'loading'));
    body = null;
    Icon = LoaderCircle;
  } else if (query.isError) {
    Icon = TriangleAlert;
    summary = t(K('loadFailed'));
    body = (
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <p className="text-text-secondary">{t(K('loadFailed'))}</p>
        <Button variant="ghost" size="sm" className="min-h-11 sm:min-h-0" onClick={() => void query.refetch()}>
          <RotateCcw aria-hidden="true" />
          {t(K('retry'))}
        </Button>
      </div>
    );
  } else if (query.data === null) {
    summary = t(K('noRecord'));
    body = null;
  } else if (sourceGone && !grantedSinceRefusal && ['expires', 'noExpiry', 'pendingNoExpiry'].includes(lifecycleView(query.data).kind)) {
    // A read newer than the refusal still says available: never offer Renew
    // for a file the server just refused; let the user re-check instead.
    Icon = TriangleAlert;
    tone = 'warn';
    summary = t(K('sourceMismatch'));
    body = (
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <p className="text-text-secondary">{t(K('sourceMismatch'))}</p>
        <Button variant="ghost" size="sm" className="min-h-11 sm:min-h-0" onClick={() => void query.refetch()}>
          <RotateCcw aria-hidden="true" />
          {t(K('retry'))}
        </Button>
      </div>
    );
  } else {
    const entry = query.data;
    const view = lifecycleView(entry);
    const copy = copyFor(t, locale, view);
    tone = copy.tone;
    Icon = copy.icon;
    // Renew/Restore availability is unchanged from THR-417 (EM ruling d):
    // pendingNoExpiry keeps Renew; noExpiry gets none.
    const action: 'renew' | 'restore' | null =
      view.kind === 'expires' || view.kind === 'pendingNoExpiry' ? 'renew'
        : view.kind === 'recoverable' && view.canRestore ? 'restore' : null;
    summary = summaryFor(t, locale, view);
    if (action && !remoteHost) rowAction = action;
    body = (
      <>
        <p className="text-text-primary font-semibold">{copy.title}</p>
        {copy.details.map((line) => <p key={line} className="text-text-secondary">{line}</p>)}
        {doneText && <p className="text-text-primary">{doneText}</p>}
        {action && remoteHost && (
          <p className="text-text-secondary">{t(K(action === 'restore' ? 'remoteRestore' : 'remote'), { host: remoteHost })}</p>
        )}
        {action && !remoteHost && formOpen && (
          <GrantForm
            grant={grant}
            entry={entry}
            action={action}
            onCancel={() => setFormOpen(false)}
            onDone={(next) => {
              setFormOpen(false);
              setDone({ action, expiresAt: next.expires_at ?? null, at: Date.now() });
              if (action === 'restore') onRestored?.();
            }}
          />
        )}
      </>
    );
  }

  const openForm = () => { setDone(null); grant.reset(); setExpanded(true); setFormOpen(true); };
  const urgent = tone === 'warn';
  return (
    <section
      aria-label={t(K('region'))}
      data-lifecycle={awaitingRead && !query.isError ? 'reconciling' : query.data ? query.data.state : query.isError ? 'error' : query.isPending ? 'loading' : 'none'}
      className="shared-retention border-border-subtle shrink-0 border-b"
    >
      {/* THR-413 v2 compact summary row (>= 40 px): scope + deadline +
          Retention details + Renew…/Restore… (when permitted). */}
      <div className={`shared-retention-row text-body-sm flex min-h-10 flex-wrap items-center gap-x-3 gap-y-1 px-5 py-1.5 ${urgent ? 'bg-attention-soft' : ''}`}>
        <Icon aria-hidden="true" className={`size-4 shrink-0 ${ICON_CLASS[tone]}`} />
        <p className="text-text-primary min-w-0 flex-1" data-testid="retention-summary">
          <span className="font-semibold">{t(K('summary.shared'))}</span>
          {summary && (
            <>
              <span className="text-text-secondary" aria-hidden="true"> · </span>
              <span className={urgent ? 'text-attention-text font-semibold' : ''}>{summary}</span>
            </>
          )}
        </p>
        {body !== null && (
          <button
            type="button"
            className="text-accent-text focus-visible:ring-ring min-h-11 rounded-sm hover:underline focus-visible:ring-2 focus-visible:outline-none sm:min-h-8"
            aria-expanded={expanded}
            aria-controls={panelId}
            onClick={() => setExpanded((v) => !v)}
          >
            {t(K(expanded ? 'summary.hide' : 'summary.details'))}
          </button>
        )}
        {rowAction && !formOpen && (
          <Button variant="outline" size="sm" className="min-h-11 sm:min-h-8" onClick={openForm}>
            {t(K(rowAction === 'restore' ? 'restore' : 'renew'))}
          </Button>
        )}
      </div>
      {body !== null && expanded && (
        <div id={panelId} className="shared-retention-panel text-body-sm flex flex-col gap-1 overflow-auto px-5 pb-3" data-testid="retention-panel">
          {body}
        </div>
      )}
      {body !== null && !expanded && <span id={panelId} hidden />}
      <div className="sr-only" aria-live="polite" aria-atomic="true">{doneText ?? ''}</div>
    </section>
  );
}

/** The compact summary line; only returned dates, never derived ones. */
function summaryFor(t: Translate, locale: Locale, view: LifecycleView): string {
  switch (view.kind) {
    case 'expires': return t(K('summary.keptUntil'), { date: fullDate(locale, view.expiresAt) });
    case 'recoverable':
      return view.recoverableUntil
        ? t(K('summary.recoverable'), { date: fullDate(locale, view.recoverableUntil) })
        : t(K('recoverableTitleUndated'));
    case 'deleted': return t(K('summary.deleted'));
    case 'other': return t(K('otherTitle'), { state: view.state });
    case 'noExpiry':
    case 'pendingNoExpiry':
    case 'held':
      return t(K('summary.missingDate'));
  }
}

function GrantForm({
  grant,
  entry,
  action,
  onCancel,
  onDone,
}: {
  grant: ReturnType<typeof useGrantSharedArtifact>;
  entry: ArtifactLifecycle;
  action: 'renew' | 'restore';
  onCancel: () => void;
  onDone: (next: ArtifactLifecycle) => void;
}): JSX.Element {
  const { t, locale } = useTranslation();
  const [now] = useState(() => Date.now());
  const [retention, setRetention] = useState<'default' | 'reference'>(() => initialRetention(entry, now));
  const [continuingUse, setContinuingUse] = useState('');
  const [reason, setReason] = useState(entry.reference_reason ?? '');
  const [invalid, setInvalid] = useState<'use' | 'reason' | null>(null);
  const useId_ = useId();
  const reasonId = useId();
  const errorId = useId();
  const expiry = grantExpiry(retention, now);

  const submit = (event: React.FormEvent) => {
    event.preventDefault();
    if (grant.isPending) return;
    if (!continuingUse.trim()) { setInvalid('use'); return; }
    if (retention === 'reference' && !reason.trim()) { setInvalid('reason'); return; }
    setInvalid(null);
    grant.mutate(
      {
        action,
        continuingUse: continuingUse.trim(),
        expiresAt: expiry.toISOString(),
        retention,
        ...(retention === 'reference' ? { reason: reason.trim() } : {}),
      },
      { onSuccess: onDone },
    );
  };

  const error = invalid === 'use' ? t(K('form.useRequired'))
    : invalid === 'reason' ? t(K('form.reasonRequired'))
      : grant.isError ? grantErrorText(t, locale, grant.error) : null;

  return (
    <form onSubmit={submit} noValidate className="flex flex-col gap-2 pt-1" aria-describedby={error ? errorId : undefined}>
      <div className="flex flex-col gap-1">
        <Label htmlFor={useId_}>{t(K('form.useLabel'))}</Label>
        <Textarea
          id={useId_}
          rows={2}
          value={continuingUse}
          onChange={(event) => setContinuingUse(event.target.value)}
          aria-invalid={invalid === 'use' || undefined}
          placeholder={t(K('form.usePlaceholder'))}
        />
      </div>
      <div className="flex flex-col items-start gap-1">
        <span className="text-text-primary font-semibold" id={`${useId_}-ret`}>{t(K('form.retention'))}</span>
        <SegmentedControl
          aria-labelledby={`${useId_}-ret`}
          value={retention}
          onValueChange={(value) => setRetention(value as 'default' | 'reference')}
          options={[
            { value: 'default', label: t(K('form.default')) },
            { value: 'reference', label: t(K('form.reference')) },
          ]}
        />
      </div>
      {retention === 'reference' && (
        <div className="flex flex-col gap-1">
          <Label htmlFor={reasonId}>{t(K('form.reasonLabel'))}</Label>
          <Input
            id={reasonId}
            value={reason}
            onChange={(event) => setReason(event.target.value)}
            aria-invalid={invalid === 'reason' || undefined}
          />
        </div>
      )}
      <p className="text-text-secondary">{t(K('form.newExpiry'), { date: fullDate(locale, expiry.toISOString()) })}</p>
      {error && <p id={errorId} role="alert" className="text-danger">{error}</p>}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="sm" className="min-h-11 sm:min-h-0" loading={grant.isPending}>
          {t(K(action === 'restore' ? 'form.submitRestore' : 'form.submitRenew'))}
        </Button>
        <Button type="button" variant="ghost" size="sm" className="min-h-11 sm:min-h-0" onClick={onCancel} disabled={grant.isPending}>
          {t(K('form.cancel'))}
        </Button>
      </div>
    </form>
  );
}
