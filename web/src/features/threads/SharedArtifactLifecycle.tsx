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
 *   replaced by "renew on {host}" copy instead of a request that must fail.
 */
import { useId, useState } from 'react';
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
import { grantExpiry, initialRetention, lifecycleView, type LifecycleView } from './sharedArtifactLifecycle';
import { useGrantSharedArtifact, useSharedArtifactLifecycle } from './useSharedArtifactLifecycle';

const K = (key: string) => `threads.sharedArtifact.${key}` as MessageKey;

type Translate = (key: MessageKey, params?: MessageParams) => string;
type Tone = 'info' | 'warn' | 'muted';

const TONE_CLASS: Record<Tone, string> = {
  info: 'border-info bg-info-soft',
  warn: 'border-attention bg-attention-soft',
  muted: 'border-border-subtle bg-surface-sunken',
};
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
      return { text: t(K('note.expires'), { date: shortDate(locale, view.expiresAt) }), warn: false };
    case 'noExpiry':
    case 'pendingNoExpiry':
      return { text: t(K('note.noExpiry')), warn: false };
    case 'recoverable':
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
      const detail = view.recoverableUntil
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

/**
 * Lifecycle notice + explicit Renew/Restore for one shared attachment.
 * `onRestored` runs after a successful Restore (the viewer re-checks access).
 */
export function SharedArtifactLifecycle({
  slug,
  name,
  onRestored,
}: {
  slug: string;
  name: string;
  onRestored?: () => void;
}): JSX.Element {
  const { t, locale } = useTranslation();
  const query = useSharedArtifactLifecycle(slug, name);
  const remoteHost = useRemoteHost();
  const [formOpen, setFormOpen] = useState(false);
  const [renewed, setRenewed] = useState<string | null>(null);

  let body: React.ReactNode;
  let tone: Tone = 'muted';
  let Icon: LucideIcon = Info;
  if (query.isPending) {
    body = <p className="text-text-secondary">{t(K('loading'))}</p>;
    Icon = LoaderCircle;
  } else if (query.isError) {
    Icon = TriangleAlert;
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
    body = <p className="text-text-secondary">{t(K('noRecord'))}</p>;
  } else {
    const entry = query.data;
    const view = lifecycleView(entry);
    const copy = copyFor(t, locale, view);
    tone = copy.tone;
    Icon = copy.icon;
    const action: 'renew' | 'restore' | null =
      view.kind === 'expires' || view.kind === 'pendingNoExpiry' ? 'renew'
        : view.kind === 'recoverable' && view.canRestore ? 'restore' : null;
    body = (
      <>
        <p className="text-text-primary font-semibold">{copy.title}</p>
        {copy.details.map((line) => <p key={line} className="text-text-secondary">{line}</p>)}
        {renewed && <p className="text-text-primary">{renewed}</p>}
        {action && remoteHost && (
          <p className="text-text-secondary">{t(K('remote'), { host: remoteHost })}</p>
        )}
        {action && !remoteHost && !formOpen && (
          <div className="pt-1">
            <Button variant="outline" size="sm" className="min-h-11 sm:min-h-0" onClick={() => { setRenewed(null); setFormOpen(true); }}>
              <CalendarClock aria-hidden="true" />
              {t(K(action === 'restore' ? 'restore' : 'renew'))}
            </Button>
          </div>
        )}
        {action && !remoteHost && formOpen && (
          <GrantForm
            slug={slug}
            entry={entry}
            action={action}
            onCancel={() => setFormOpen(false)}
            onDone={(next) => {
              setFormOpen(false);
              setRenewed(next.expires_at
                ? t(K(action === 'restore' ? 'restored' : 'renewed'), { date: fullDate(locale, next.expires_at) })
                : null);
              if (action === 'restore') onRestored?.();
            }}
          />
        )}
      </>
    );
  }

  return (
    <section
      aria-label={t(K('region'))}
      data-lifecycle={query.data ? query.data.state : query.isError ? 'error' : query.isPending ? 'loading' : 'none'}
      className="border-border-subtle shrink-0 border-b px-4 py-3 sm:px-6"
    >
      <div className={`text-body-sm flex gap-2 rounded-md border px-3 py-2 ${TONE_CLASS[tone]}`}>
        <Icon aria-hidden="true" className={`mt-0.5 size-4 shrink-0 ${ICON_CLASS[tone]}`} />
        <div className="flex min-w-0 flex-1 flex-col gap-1">{body}</div>
      </div>
      <div className="sr-only" aria-live="polite" aria-atomic="true">{renewed ?? ''}</div>
    </section>
  );
}

function GrantForm({
  slug,
  entry,
  action,
  onCancel,
  onDone,
}: {
  slug: string;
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
  const grant = useGrantSharedArtifact(slug, entry.name);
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
