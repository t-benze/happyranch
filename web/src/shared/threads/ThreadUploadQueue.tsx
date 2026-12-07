/**
 * THR-413 P8 upload queue UI shared by the New thread dialog and the reply
 * composer. Copy and layout follow the v1.2 design rows (`.up`): icon, name,
 * size, status line with tone, optional progress bar, actions on the right
 * (wrapping under the row in narrow containers).
 */
import { useEffect, useMemo, useState, useSyncExternalStore } from 'react';
import { File as FileIcon } from 'lucide-react';
import { Button } from '@/design-system/primitives/Button';
import { useTranslation } from '@/hooks/i18n';
import type { MessageKey } from '@/lib/i18n/catalog';
import { getThreadFileCapabilities, type ThreadFileCapabilities } from '@/lib/api/threadFiles';
import { useNativeAppStatus, useTargetGeneration, useTargetIdentity } from '@/lib/native/hooks';
import { currentTargetIdentity } from '@/lib/native/target';
import { cn } from '@/lib/utils';
import {
  ThreadUploadController,
  rowProgress,
  type UploadControllerState,
  type UploadRow,
} from './threadUploadController';
import { MAX_CUSTODY_RECORDS, custodyJournal, unresolvedCustody, useUnresolvedCustodyVersion } from './unresolvedUploadCustody';

/**
 * T17: once per page load, rebuild the custody entries journaled before a
 * reload (IDs only). They join the same unresolved-operations panel and Send
 * block as entries detached in this page; nothing is sent or checked until
 * the user asks.
 */
let custodyRestored = false;
export function restoreJournaledCustody(): void {
  if (custodyRestored) return;
  custodyRestored = true;
  for (const record of custodyJournal.records()) unresolvedCustody.add(ThreadUploadController.restore(record));
}
restoreJournaledCustody();

/**
 * Capability gate. `true` only when the server answers Capabilities with
 * large_uploads_enabled AND capacity_configured. Absent route / old server /
 * any error → `false`, and callers keep today's small-file attach flow.
 * `null` while unknown (callers also keep the legacy flow meanwhile).
 */
export function useLargeUploadsEnabled(slug: string | null | undefined): boolean | null {
  // F6: a capability answer belongs to one native target generation.
  const generation = useTargetGeneration();
  const [state, setState] = useState<{ key: string; value: boolean } | null>(null);
  const key = `${generation ?? ''}:${slug ?? ''}`;
  useEffect(() => {
    if (!slug || !generation) return undefined;
    const abort = new AbortController();
    getThreadFileCapabilities(slug, undefined, abort.signal)
      .then((caps: ThreadFileCapabilities) => {
        if (!abort.signal.aborted) {
          setState({ key, value: caps.large_uploads_enabled === true && caps.capacity_configured === true });
        }
      })
      .catch(() => { if (!abort.signal.aborted) setState({ key, value: false }); });
    return () => abort.abort();
  }, [slug, generation, key]);
  if (!slug || !generation || state?.key !== key) return null;
  return state.value;
}

/**
 * One controller per mounted composer instance, destination key and native
 * target generation (F6). A new key (org/thread switch, dialog reopen, target
 * switch) creates a fresh instance; the old one is disposed, which detaches
 * anything uncertain to the unresolved-operations custody (F2) so its late
 * results can never touch the new draft.
 */
export function useThreadUploadController(
  slug: string | null | undefined, key: string, scope: string, active: boolean,
): { controller: ThreadUploadController | null; state: UploadControllerState | null } {
  const generation = useTargetGeneration();
  const [controller, setController] = useState<ThreadUploadController | null>(null);
  useEffect(() => {
    if (!active || !slug || !generation) {
      setController(null);
      return undefined;
    }
    // R2-F4: custody is keyed by the stable target identity captured with
    // this generation; no identity (desktop without a target) = no queue.
    const identity = currentTargetIdentity();
    if (!identity) {
      setController(null);
      return undefined;
    }
    // Created in the effect (not render) so StrictMode's mount/unmount/mount
    // never leaves a disposed instance in use.
    const next = new ThreadUploadController({
      slug, scope, targetGeneration: generation, targetIdentity: identity, instanceId: `${key}:${crypto.randomUUID()}`,
    });
    setController(next);
    return () => next.dispose();
  }, [slug, key, scope, active, generation]);
  const live = controller && controller.targetGeneration === generation ? controller : null;
  const state = useSyncExternalStore(
    live ? live.subscribe : noopSubscribe,
    live ? live.getSnapshot : nullSnapshot,
  );
  return { controller: live, state };
}

/**
 * True while a detached send for this scope is unresolved on the current
 * target identity, or a committed send's draft settlement is pending (F2,
 * R2-F2, R2-F4). Independent of capabilities and of any live controller.
 */
export function useCustodyBlocksSend(slug: string | null | undefined, scope: string): boolean {
  useUnresolvedCustodyVersion();
  const identity = useTargetIdentity();
  return unresolvedCustody.blocksSend(identity, slug, scope);
}

/** Imperative check at a submission boundary (R2-F1). */
export function custodyBlocksSendNow(slug: string | null | undefined, scope: string): boolean {
  return unresolvedCustody.blocksSend(currentTargetIdentity(), slug, scope);
}
const noopSubscribe = () => () => undefined;
const nullSnapshot = () => null;

type Tone = 'wait' | 'busy' | 'ok' | 'bad' | 'warn';

function rowView(row: UploadRow): { key: MessageKey; tone: Tone; bar: 'det' | 'indet' | null } {
  switch (row.state) {
    case 'queued': return { key: 'threads.uploadQueue.state.queued', tone: 'wait', bar: null };
    case 'uploading':
      return row.sizeBytes === null
        ? { key: 'threads.uploadQueue.state.uploadingIndeterminate', tone: 'busy', bar: 'indet' }
        : { key: 'threads.uploadQueue.state.uploading', tone: 'busy', bar: 'det' };
    case 'checking': return { key: 'threads.uploadQueue.state.checking', tone: 'busy', bar: 'indet' };
    case 'ready': return { key: 'threads.uploadQueue.state.ready', tone: 'ok', bar: null };
    case 'committed': return { key: 'threads.uploadQueue.state.committed', tone: 'ok', bar: null };
    case 'refused': return { key: 'threads.uploadQueue.state.tooLarge', tone: 'bad', bar: null };
    case 'cancelling': return { key: 'threads.uploadQueue.state.cancelling', tone: 'busy', bar: 'indet' };
    case 'cancelled': return { key: 'threads.uploadQueue.state.cancelled', tone: 'wait', bar: null };
    case 'cancelUnknown': return { key: 'threads.uploadQueue.state.cancelUnknown', tone: 'warn', bar: null };
    case 'unknown': return { key: 'threads.uploadQueue.state.unknown', tone: 'warn', bar: null };
    case 'failed':
      switch (row.failure) {
        case 'tooLarge': return { key: 'threads.uploadQueue.state.tooLarge', tone: 'bad', bar: null };
        case 'quota': return { key: 'threads.uploadQueue.state.quota', tone: 'bad', bar: null };
        case 'disk': return { key: 'threads.uploadQueue.state.disk', tone: 'bad', bar: null };
        case 'unavailable': return { key: 'threads.uploadQueue.state.unavailable', tone: 'bad', bar: null };
        case 'busy': return { key: 'threads.uploadQueue.state.busy', tone: 'bad', bar: null };
        case 'usageRefresh': return { key: 'threads.uploadQueue.state.usageRefresh', tone: 'bad', bar: null };
        case 'custodyRefused': return { key: 'threads.uploadQueue.state.custodyRefused', tone: 'bad', bar: null };
        case 'secret': return { key: 'threads.uploadQueue.state.secret', tone: 'bad', bar: null };
        case 'expired': return { key: 'threads.uploadQueue.state.expired', tone: 'bad', bar: null };
        case 'disabled': return { key: 'threads.uploadQueue.state.disabled', tone: 'bad', bar: null };
        default: return { key: 'threads.uploadQueue.state.failed', tone: 'bad', bar: null };
      }
    default: return { key: 'threads.uploadQueue.state.unknown', tone: 'warn', bar: null };
  }
}

const TONE_BORDER: Record<Tone, string> = {
  wait: 'border-border-default',
  busy: 'border-border-default',
  ok: 'border-accent-default/40',
  bad: 'border-feedback-danger/45',
  warn: 'border-border-default',
};
const TONE_TEXT: Record<Tone, string> = {
  wait: 'text-text-secondary',
  busy: 'text-info',
  ok: 'text-accent-text font-semibold',
  bad: 'text-feedback-danger font-semibold',
  warn: 'text-attention-text font-semibold',
};

/** Retry is offered for U07/U11/U12t/U14 only (never U10 quota or U12r secret). */
function canRetry(row: UploadRow): boolean {
  if (row.state === 'cancelled') return true;
  if (row.state !== 'failed') return false;
  return row.failure !== 'quota' && row.failure !== 'secret' && row.failure !== 'tooLarge' && row.failure !== 'disabled';
}

interface QueueProps {
  controller: ThreadUploadController;
  state: UploadControllerState;
  locale?: string;
  /** Hide the U01 limit helper (e.g. when the caller renders it itself). */
  hideLimit?: boolean;
}

export function ThreadUploadQueue({ controller, state, locale, hideLimit }: QueueProps): JSX.Element {
  const { t } = useTranslation();
  const fmt = useMemo(() => new Intl.NumberFormat(locale), [locale]);
  const detached = controller.isDetached;
  const locked = !detached && controller.mutationsLocked();
  // Review F1: re-render when the journal's admission/save status changes.
  useUnresolvedCustodyVersion();
  const custodyStatus = custodyJournal.status();
  const custodyRefused = !detached && !custodyJournal.admits(controller.instanceId);
  // R2-F4: by-ID recovery needs the original generation or a verified repin.
  const noRecovery = controller.recoveryGeneration() === null;
  const rows = state.rows;
  const accepted = rows.filter((r) => r.state !== 'refused');
  const notAdded = rows.filter((r) => r.state === 'refused');

  const inSend = (row: UploadRow) => controller.sendUnresolved() && Boolean(state.snapshot?.rowIds.includes(row.rowId));
  const renderRow = (row: UploadRow) => {
    const view = rowView(row);
    const pct = rowProgress(row);
    const total = row.sizeBytes === null ? 0 : row.sizeBytes * 2;
    const status = view.key === 'threads.uploadQueue.state.uploading'
      ? t(view.key, { pct: String(Math.floor((pct ?? 0) * 100)), sent: fmt.format(row.confirmedBytes), total: fmt.format(total) })
      : t(view.key);
    return (
      <li
        key={row.rowId}
        data-testid="upload-row"
        data-state={row.state}
        data-failure={row.failure ?? undefined}
        className={cn(
          'bg-surface-raised grid grid-cols-[20px_minmax(0,1fr)] gap-x-2.5 gap-y-1 rounded-sm border px-2.5 py-2 @lg:grid-cols-[20px_minmax(0,1fr)_auto]',
          TONE_BORDER[view.tone],
        )}
      >
        <FileIcon className="text-text-secondary mt-0.5 h-4 w-4" aria-hidden="true" />
        <div className="min-w-0">
          <div className="text-label font-semibold wrap-anywhere">{row.name}</div>
          {row.sizeBytes !== null && (
            <div className="text-caption text-text-secondary">
              {row.state === 'refused'
                ? t('threads.uploadQueue.state.tooLargeSize', { size: fmt.format(row.sizeBytes) })
                : `${fmt.format(row.sizeBytes)} B`}
            </div>
          )}
          {/* Size and tone on separate elements: tailwind-merge treats
              text-caption and text-<colour> as one group. */}
          <div className="text-caption mt-0.5" role="status">
            <span className={TONE_TEXT[view.tone]}>
              {row.busy ? t('threads.uploadQueue.state.checkingOriginal') : status}
            </span>
          </div>
          {row.state === 'uploading' && row.pass !== null && row.sizeBytes !== null && (
            <div className="text-caption text-text-secondary">
              {t('threads.uploadQueue.state.uploadingPass', { pass: String(row.pass) })}
            </div>
          )}
          {row.state === 'failed' && row.capacityError && (
            <div className="text-caption text-text-secondary">
              {t('threads.uploadQueue.state.quotaDetail', {
                used: fmt.format(row.capacityError.used_bytes),
                reserved: fmt.format(row.capacityError.reserved_bytes),
                requested: fmt.format(row.capacityError.requested_bytes),
                limit: fmt.format(row.capacityError.limit_bytes),
              })}
            </div>
          )}
          {view.bar && (
            // Native <progress>: no `value` = indeterminate (U04/U05/U13).
            <progress
              className="bg-surface-sunken mt-1.5 block h-1.5 w-full appearance-none overflow-hidden rounded-sm [&::-moz-progress-bar]:bg-info [&::-webkit-progress-bar]:bg-surface-sunken [&::-webkit-progress-value]:bg-info"
              aria-label={t('threads.uploadQueue.progressAria', { name: row.name })}
              max={100}
              {...(view.bar === 'det' && pct !== null ? { value: Math.floor(pct * 100) } : {})}
            />
          )}
        </div>
        <div className="col-span-2 flex flex-wrap justify-start gap-1.5 self-center @lg:col-span-1 @lg:justify-end">
          {(row.state === 'queued' || row.state === 'uploading' || row.state === 'checking') && (
            <Button size="sm" variant="outline" disabled={locked} onClick={() => void controller.cancel(row.rowId)}>
              {t('threads.uploadQueue.action.cancel')}
            </Button>
          )}
          {row.state === 'cancelling' && (
            <Button size="sm" variant="outline" disabled loading>
              {t('threads.uploadQueue.action.cancel')}
            </Button>
          )}
          {(row.state === 'unknown' || row.state === 'cancelUnknown') && (
            <Button size="sm" variant="outline" disabled={row.busy || noRecovery} onClick={() => void controller.checkStatus(row.rowId)}>
              {t('threads.uploadQueue.action.checkStatus')}
            </Button>
          )}
          {detached && (row.state === 'unknown' || row.state === 'cancelUnknown') && !inSend(row) && (
            // Custody only: cancel is safe on the ORIGINAL operation ID.
            <Button size="sm" variant="outline" disabled={row.busy || noRecovery} onClick={() => void controller.cancel(row.rowId)}>
              {t('threads.uploadQueue.action.cancel')}
            </Button>
          )}
          {!detached && canRetry(row) && (
            <Button size="sm" variant="outline" disabled={locked || row.busy} onClick={() => void controller.retry(row.rowId)}>
              {t('threads.uploadQueue.action.retry')}
            </Button>
          )}
          {row.state === 'ready' && !(detached && inSend(row)) && (
            <Button size="sm" variant="ghost" disabled={locked} onClick={() => void controller.cancel(row.rowId)}>
              {t('threads.uploadQueue.action.remove')}
            </Button>
          )}
          {(row.state === 'failed' || row.state === 'cancelled' || row.state === 'committed') && (
            <Button size="sm" variant="ghost" disabled={locked || row.busy} onClick={() => controller.dismiss(row.rowId)}>
              {t('threads.uploadQueue.action.remove')}
            </Button>
          )}
          {row.state === 'refused' && (
            <Button size="sm" variant="ghost" disabled={locked} onClick={() => controller.dismiss(row.rowId)}>
              {t('threads.uploadQueue.action.dismiss')}
            </Button>
          )}
        </div>
      </li>
    );
  };

  const preparing = accepted.some((r) => r.state === 'queued' || r.state === 'uploading' || r.state === 'checking');
  const allReady = accepted.length > 0 && accepted.every((r) => r.state === 'ready');

  return (
    <div className="@container flex flex-col gap-2" data-testid="upload-queue">
      {!hideLimit && !detached && rows.length === 0 && (
        <p className="text-caption text-text-secondary">{t('threads.uploadQueue.limit')}</p>
      )}
      {state.capacity?.warning && (
        // F8: authoritative 40 GB warning from Status.capacity, separate
        // from a 413 quota refusal on a row.
        <p className="text-caption text-attention-text font-semibold" role="status" data-testid="upload-capacity-warning">
          {t('threads.uploadQueue.quotaWarning', {
            used: fmt.format(state.capacity.used_bytes),
            limit: fmt.format(state.capacity.limit_bytes),
          })}
        </p>
      )}
      {custodyRefused && (
        <p className="text-caption text-feedback-danger font-semibold" role="status" data-testid="upload-custody-refused" data-custody={custodyStatus}>
          {custodyStatus === 'unsaved'
            ? t('threads.uploadQueue.custodyUnsaved')
            : t('threads.uploadQueue.custodyFull', { max: MAX_CUSTODY_RECORDS })}
        </p>
      )}
      {accepted.length > 0 && (
        <ul className="flex flex-col gap-1.5" aria-label={t('threads.uploadQueue.listAria')}>
          {accepted.map(renderRow)}
        </ul>
      )}
      {(notAdded.length > 0 || state.overLimit) && (
        <div className="flex flex-col gap-1.5">
          <p className="text-caption text-text-secondary font-semibold">{t('threads.uploadQueue.notAdded')}</p>
          <ul className="flex flex-col gap-1.5">{notAdded.map(renderRow)}</ul>
          {state.overLimit && (
            <div
              className="border-feedback-danger/45 bg-surface-raised flex flex-wrap items-center justify-between gap-2 rounded-sm border px-2.5 py-2"
              data-testid="upload-over-limit"
            >
              <span className="text-caption text-feedback-danger font-semibold" role="status">
                {t('threads.uploadQueue.state.overLimit')}
              </span>
              <Button size="sm" variant="ghost" onClick={() => controller.dismissOverLimit()}>
                {t('threads.uploadQueue.action.dismiss')}
              </Button>
            </div>
          )}
        </div>
      )}
      <SendStatus controller={controller} state={state} preparing={preparing} allReady={allReady} />
    </div>
  );
}

function SendStatus({ controller, state, preparing, allReady }: {
  controller: ThreadUploadController; state: UploadControllerState; preparing: boolean; allReady: boolean;
}): JSX.Element | null {
  const { t } = useTranslation();
  const noRecovery = controller.recoveryGeneration() === null;
  let key: MessageKey | null = null;
  let tone: Tone = 'wait';
  switch (state.send) {
    case 'sending': key = 'threads.uploadQueue.send.sending'; tone = 'busy'; break;
    case 'failed': key = 'threads.uploadQueue.send.failed'; tone = 'bad'; break;
    case 'unknown': key = 'threads.uploadQueue.send.unknown'; tone = 'warn'; break;
    case 'checking': key = 'threads.uploadQueue.send.checking'; tone = 'busy'; break;
    case 'notStarted': key = 'threads.uploadQueue.send.notStarted'; tone = 'warn'; break;
    case 'committed': key = 'threads.uploadQueue.send.sent'; tone = 'ok'; break;
    case 'released': key = 'threads.uploadQueue.send.released'; tone = 'warn'; break;
    default:
      if (controller.isDetached) break;
      if (preparing) key = 'threads.uploadQueue.preparing';
      else if (allReady) { key = 'threads.uploadQueue.filesReady'; tone = 'ok'; }
  }
  if (!key) return null;
  return (
    <div className="flex flex-wrap items-center gap-2" data-testid="upload-send-status" data-send={state.send}>
      <span className="text-caption" role="status"><span className={TONE_TEXT[tone]}>{t(key)}</span></span>
      {state.send === 'unknown' && (
        <Button size="sm" variant="outline" disabled={noRecovery} onClick={() => void controller.checkSendStatus()}>
          {t('threads.uploadQueue.action.checkSendStatus')}
        </Button>
      )}
      {state.send === 'notStarted' && (
        // F7: the SAME send ID with the complete frozen payload.
        <Button size="sm" variant="outline" disabled={noRecovery} onClick={() => void controller.resendNotStarted()}>
          {t('threads.uploadQueue.action.sendAgain')}
        </Button>
      )}
    </div>
  );
}

/**
 * F2: the separate unresolved-operations row, held above any composer. Lists
 * detached controllers for this org, stable target identity and scope (any
 * generation, R2-F4), each with its original rows and Check status actions.
 * Rendered independently of capabilities and of a live controller (R2-F1).
 * Dismiss appears only after positive resolution.
 */
export function UnresolvedUploadsPanel({ slug, scopes, exclude, locale }: {
  slug: string | null | undefined;
  scopes: readonly string[];
  /** The live composer's own controller (never listed here). */
  exclude?: ThreadUploadController | null;
  locale?: string;
}): JSX.Element | null {
  const { t } = useTranslation();
  useUnresolvedCustodyVersion();
  const identity = useTargetIdentity();
  // Re-render when the app state changes (verified-repin availability).
  useNativeAppStatus();
  const entries = scopes.flatMap((scope) => unresolvedCustody.list(identity, slug, scope))
    .filter((c) => c !== exclude);
  // Review F3: the don't-reload warning must not depend on a live composer.
  // A live queue already shows it; otherwise show it here while custody can't
  // be saved: with entries listed, or after an actual failed write.
  const unsaved = custodyJournal.status() === 'unsaved'
    && !(exclude && !exclude.isDetached)
    && (entries.length > 0 || custodyJournal.writeFailed());
  if (entries.length === 0 && !unsaved) return null;
  const warning = unsaved && (
    <p className="text-caption text-feedback-danger font-semibold" role="status" data-testid="upload-custody-refused" data-custody="unsaved">
      {t('threads.uploadQueue.custodyUnsaved')}
    </p>
  );
  if (entries.length === 0) return <div data-testid="upload-custody-unsaved">{warning}</div>;
  return (
    <section
      className="border-border-default bg-surface-raised flex flex-col gap-2 rounded-sm border px-2.5 py-2"
      data-testid="upload-custody"
      aria-label={t('threads.uploadQueue.custody.title')}
    >
      <p className="text-caption text-attention-text font-semibold">{t('threads.uploadQueue.custody.title')}</p>
      {warning}
      {entries.map((c) => (
        <div key={c.instanceId} className="flex flex-col gap-1.5" data-testid="upload-custody-entry">
          <ThreadUploadQueue controller={c} state={c.getSnapshot()} locale={locale} hideLimit />
          {c.resolved() && (
            <div>
              <Button size="sm" variant="ghost" onClick={() => c.dismissCustody()}>
                {t('threads.uploadQueue.action.dismiss')}
              </Button>
            </div>
          )}
        </div>
      ))}
    </section>
  );
}
