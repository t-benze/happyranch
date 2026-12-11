/**
 * THR-413 upload queue UI shared by the New thread dialog and the reply
 * composer. v2.0 design rows: hairline-separated, icon → filename (opens a
 * Details disclosure) → friendly original size → one state line → optional
 * 4 px bar → adjacent actions (dropping under the text below 560 px with
 * 44 px targets). Ready rows are quiet.
 */
import { useEffect, useMemo, useState, useSyncExternalStore } from 'react';
import { Check, ChevronDown, CircleAlert, Clock, CloudOff, File as FileIcon, TriangleAlert, X } from 'lucide-react';
import { Button } from '@/design-system/primitives/Button';
import { useTranslation } from '@/hooks/i18n';
import type { MessageKey } from '@/lib/i18n/catalog';
import { getThreadFileCapabilities, type ThreadFileCapabilities } from '@/lib/api/threadFiles';
import { useNativeAppStatus, useTargetGeneration, useTargetIdentity } from '@/lib/native/hooks';
import { currentTargetIdentity } from '@/lib/native/target';
import { formatAttachmentSize } from '@/lib/threadAttachments';
import { cn } from '@/lib/utils';
import { MiddleTruncatedName } from '@/design-system/patterns/MiddleTruncatedName';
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

type Tone = 'wait' | 'busy' | 'ok' | 'bad' | 'warn' | 'neutral';

/**
 * THR-413 v2 row view. `unavailable` / `usageRefresh` / `busy` are the
 * temporary storage situations: neutral tone, Retry, selection kept, no
 * duration promise (the server returns one 503 usage_unavailable reason, so
 * only the generic copy ships). Quota / disk refusals are confirmed: danger,
 * Remove only. Unknown outcomes: attention, Check status only.
 */
function rowView(row: UploadRow): { key: MessageKey; tone: Tone; bar: 'det' | 'indet' | null } {
  switch (row.state) {
    case 'queued': return { key: 'threads.uploadQueue.state.queued', tone: 'wait', bar: null };
    case 'uploading':
      if (row.sizeBytes === null || row.pass === null) {
        return { key: 'threads.uploadQueue.state.preparing', tone: 'busy', bar: 'indet' };
      }
      return row.pass === 2
        ? { key: 'threads.uploadQueue.state.saving', tone: 'busy', bar: 'det' }
        : { key: 'threads.uploadQueue.state.preparingStep', tone: 'busy', bar: 'det' };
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
        case 'unavailable':
        case 'usageRefresh':
          return { key: 'threads.uploadQueue.state.unavailable', tone: 'neutral', bar: null };
        case 'busy': return { key: 'threads.uploadQueue.state.busy', tone: 'neutral', bar: null };
        case 'custodyRefused': return { key: 'threads.uploadQueue.state.custodyRefused', tone: 'bad', bar: null };
        case 'secret': return { key: 'threads.uploadQueue.state.secret', tone: 'bad', bar: null };
        case 'expired': return { key: 'threads.uploadQueue.state.expired', tone: 'bad', bar: null };
        case 'disabled': return { key: 'threads.uploadQueue.state.disabled', tone: 'bad', bar: null };
        default: return { key: 'threads.uploadQueue.state.failed', tone: 'bad', bar: null };
      }
    default: return { key: 'threads.uploadQueue.state.unknown', tone: 'warn', bar: null };
  }
}

/** Low-strength row tint; ready/busy/wait rows stay quiet (no tint). */
const TONE_ROW: Record<Tone, string> = {
  wait: '',
  busy: '',
  ok: '',
  neutral: '',
  bad: 'bg-danger-soft/40',
  warn: 'bg-attention-soft/40',
};
const TONE_TEXT: Record<Tone, string> = {
  wait: 'text-text-secondary',
  busy: 'text-text-secondary',
  ok: 'text-feedback-success',
  neutral: 'text-text-primary',
  bad: 'text-feedback-danger font-semibold',
  warn: 'text-attention-text font-semibold',
};
function ToneIcon({ tone }: { tone: Tone }): JSX.Element | null {
  const cls = 'mt-px h-3.5 w-3.5 shrink-0';
  if (tone === 'ok') return <Check className={cn(cls, 'text-feedback-success')} aria-hidden="true" />;
  if (tone === 'busy') return <Clock className={cn(cls, 'text-text-secondary')} aria-hidden="true" />;
  if (tone === 'neutral') return <CloudOff className={cn(cls, 'text-text-secondary')} aria-hidden="true" />;
  if (tone === 'bad') return <CircleAlert className={cn(cls, 'text-feedback-danger')} aria-hidden="true" />;
  if (tone === 'warn') return <TriangleAlert className={cn(cls, 'text-attention-text')} aria-hidden="true" />;
  return null;
}

/**
 * Retry for generic failure / temporary storage unavailability / cancelled /
 * expired only. Confirmed quota or disk refusals offer Remove only (v2.0
 * product default), as do secret / too-large / disabled.
 */
function canRetry(row: UploadRow): boolean {
  if (row.state === 'cancelled') return true;
  if (row.state !== 'failed') return false;
  return row.failure !== 'quota' && row.failure !== 'disk' && row.failure !== 'secret'
    && row.failure !== 'tooLarge' && row.failure !== 'disabled';
}

interface QueueProps {
  controller: ThreadUploadController;
  state: UploadControllerState;
  locale?: string;
}

/** Bytes confirmed inside the active pass (pass 2 starts after one full size). */
function stepBytes(row: UploadRow): number {
  if (row.sizeBytes === null) return row.confirmedBytes;
  const inStep = row.pass === 2 ? row.confirmedBytes - row.sizeBytes : row.confirmedBytes;
  return Math.max(0, Math.min(row.sizeBytes, inStep));
}

export function ThreadUploadQueue({ controller, state, locale }: QueueProps): JSX.Element {
  const { t } = useTranslation();
  const fmt = useMemo(() => new Intl.NumberFormat(locale), [locale]);
  const [open, setOpen] = useState<ReadonlySet<string>>(() => new Set());
  const [capOpen, setCapOpen] = useState(false);
  const toggle = (rowId: string) => setOpen((prev) => {
    const next = new Set(prev);
    if (next.has(rowId)) next.delete(rowId); else next.add(rowId);
    return next;
  });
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
    const pctText = pct === null ? null : t('threads.uploadQueue.state.preparationPct', { pct: String(Math.floor(pct * 100)) });
    const status = row.busy
      ? t('threads.uploadQueue.state.checkingOriginal')
      : view.bar === 'det' && pctText ? `${t(view.key)} · ${pctText}` : t(view.key);
    const size = formatAttachmentSize(row.sizeBytes, locale);
    const detailsId = `upload-details-${row.rowId}`;
    const isOpen = open.has(row.rowId);
    const type = row.file?.type || null;
    const quotaDetail = row.state === 'failed' ? row.capacityError : null;
    const actionCls = 'min-h-11 @[35rem]:min-h-9';
    // Narrow: an icon-only Remove stays inline at the right; text actions
    // wrap below, indented under the filename (v2.0 mock-up at 390 px).
    const iconOnly = !detached && (row.state === 'ready' || ((row.state === 'failed' || row.state === 'committed') && !canRetry(row)));
    return (
      <li
        key={row.rowId}
        data-testid="upload-row"
        data-state={row.state}
        data-failure={row.failure ?? undefined}
        data-tone={view.tone}
        className={cn(
          // shrink-0: the list is a height-capped flex column; rows must
          // scroll, never compress (narrow rows wrap actions to a 2nd line).
          'grid min-h-14 shrink-0 items-start gap-x-3 gap-y-1.5 px-3 py-2.5 @[35rem]:grid-cols-[18px_minmax(0,1fr)_auto]',
          iconOnly ? 'grid-cols-[18px_minmax(0,1fr)_auto]' : 'grid-cols-[18px_minmax(0,1fr)]',
          TONE_ROW[view.tone],
        )}
      >
        <FileIcon className="text-text-secondary mt-0.5 h-[18px] w-[18px]" aria-hidden="true" />
        <div className="min-w-0">
          <div className="flex min-w-0 items-baseline gap-2">
            <button
              type="button"
              className="text-label text-text-primary flex min-w-0 items-center gap-1 rounded-sm text-left font-semibold hover:underline focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-accent-default"
              aria-expanded={isOpen}
              aria-controls={detailsId}
              aria-label={t('threads.uploadQueue.detailsFor', { name: row.name })}
              onClick={() => toggle(row.rowId)}
              data-testid="upload-row-name"
            >
              <MiddleTruncatedName name={row.name} />
              <ChevronDown className={cn('h-3.5 w-3.5 shrink-0 text-text-secondary transition-transform motion-reduce:transition-none', isOpen && 'rotate-180')} aria-hidden="true" />
            </button>
            <span className="text-caption text-text-secondary shrink-0 whitespace-nowrap">
              {size ?? t('threads.uploadQueue.sizeUnknown')}
            </span>
          </div>
          {/* Size and tone on separate elements: tailwind-merge treats
              text-caption and text-<colour> as one group. */}
          <div className="text-caption mt-0.5 flex items-start gap-1.5" role="status">
            <ToneIcon tone={view.tone} />
            <span className={TONE_TEXT[view.tone]}>{status}</span>
          </div>
          {view.bar === 'det' && pct !== null && (
            // One continuous bar over both steps: confirmed work ÷ (2 × file
            // bytes); it never resets at the step change.
            <progress
              className="bg-surface-sunken mt-1.5 block h-1 w-full max-w-[420px] appearance-none overflow-hidden rounded-sm [&::-moz-progress-bar]:bg-info [&::-webkit-progress-bar]:bg-surface-sunken [&::-webkit-progress-value]:bg-info"
              aria-label={t('threads.uploadQueue.progressAria', { name: row.name })}
              max={100}
              value={Math.floor(pct * 100)}
            />
          )}
          {(view.bar === 'indet' || (view.bar === 'det' && pct === null)) && (
            // Indeterminate (final check / no byte counts): a styled native
            // <progress> without a value draws nothing in Chromium, so use a
            // progressbar role with no value and a pulsing fill.
            <div
              role="progressbar"
              aria-label={t('threads.uploadQueue.progressAria', { name: row.name })}
              className="bg-surface-sunken mt-1.5 block h-1 w-full max-w-[420px] overflow-hidden rounded-sm"
              data-testid="upload-progress-indeterminate"
            >
              <div className="bg-info/60 h-full w-full animate-pulse motion-reduce:animate-none" />
            </div>
          )}
          {isOpen && (
            <dl
              id={detailsId}
              className="text-caption bg-surface-sunken mt-2 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 rounded-sm px-2.5 py-2"
              data-testid="upload-row-details"
            >
              <dt className="text-text-secondary">{t('threads.uploadQueue.details.fullName')}</dt>
              <dd className="wrap-anywhere">{row.name}</dd>
              <dt className="text-text-secondary">{t('threads.uploadQueue.details.size')}</dt>
              <dd>
                {row.sizeBytes === null
                  ? t('threads.uploadQueue.sizeUnknown')
                  : t('threads.uploadQueue.details.bytes', { n: fmt.format(row.sizeBytes) })}
              </dd>
              {type && (
                <>
                  <dt className="text-text-secondary">{t('threads.uploadQueue.details.type')}</dt>
                  <dd className="font-mono wrap-anywhere">{type}</dd>
                </>
              )}
              {row.state === 'uploading' && row.pass !== null && row.sizeBytes !== null && (
                <>
                  <dt className="text-text-secondary">{t('threads.uploadQueue.details.progress')}</dt>
                  <dd>
                    {t('threads.uploadQueue.details.confirmed', {
                      step: String(row.pass), done: fmt.format(stepBytes(row)), total: fmt.format(row.sizeBytes),
                    })}
                  </dd>
                </>
              )}
              {quotaDetail && (
                <>
                  <dt className="text-text-secondary">{t('threads.uploadQueue.capacity.used')}</dt>
                  <dd>{t('threads.uploadQueue.details.bytes', { n: fmt.format(quotaDetail.used_bytes) })}</dd>
                  <dt className="text-text-secondary">{t('threads.uploadQueue.capacity.pending')}</dt>
                  <dd>{t('threads.uploadQueue.details.bytes', { n: fmt.format(quotaDetail.reserved_bytes) })}</dd>
                  <dt className="text-text-secondary">{t('threads.uploadQueue.capacity.thisFile')}</dt>
                  <dd>{t('threads.uploadQueue.details.bytes', { n: fmt.format(quotaDetail.requested_bytes) })}</dd>
                  <dt className="text-text-secondary">{t('threads.uploadQueue.capacity.limit')}</dt>
                  <dd>{t('threads.uploadQueue.details.bytes', { n: fmt.format(quotaDetail.limit_bytes) })}</dd>
                </>
              )}
            </dl>
          )}
        </div>
        <div className={cn('flex flex-wrap gap-1.5', iconOnly ? 'justify-end' : 'col-start-2 justify-start @[35rem]:col-start-auto @[35rem]:justify-end')}>
          {(row.state === 'queued' || row.state === 'uploading' || row.state === 'checking') && (
            <Button size="sm" variant="ghost" className={actionCls} disabled={locked} onClick={() => void controller.cancel(row.rowId)}>
              {t('threads.uploadQueue.action.cancel')}
            </Button>
          )}
          {row.state === 'cancelling' && (
            <Button size="sm" variant="outline" className={actionCls} disabled loading>
              {t('threads.uploadQueue.action.cancel')}
            </Button>
          )}
          {(row.state === 'unknown' || row.state === 'cancelUnknown') && (
            <Button size="sm" variant="outline" className={actionCls} disabled={row.busy || noRecovery} onClick={() => void controller.checkStatus(row.rowId)}>
              {t('threads.uploadQueue.action.checkStatus')}
            </Button>
          )}
          {detached && (row.state === 'unknown' || row.state === 'cancelUnknown') && !inSend(row) && (
            // Custody only: cancel is safe on the ORIGINAL operation ID.
            <Button size="sm" variant="outline" className={actionCls} disabled={row.busy || noRecovery} onClick={() => void controller.cancel(row.rowId)}>
              {t('threads.uploadQueue.action.cancel')}
            </Button>
          )}
          {!detached && canRetry(row) && (
            <Button size="sm" variant="outline" className={actionCls} disabled={locked || row.busy} onClick={() => void controller.retry(row.rowId)}>
              {t('threads.uploadQueue.action.retry')}
            </Button>
          )}
          {row.state === 'ready' && !(detached && inSend(row)) && (
            <Button
              size="icon" variant="ghost" className="size-11 @[35rem]:size-9"
              aria-label={t('threads.uploadQueue.action.removeFor', { name: row.name })}
              disabled={locked} onClick={() => void controller.cancel(row.rowId)}
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </Button>
          )}
          {(row.state === 'failed' || row.state === 'cancelled' || row.state === 'committed') && (
            <Button
              size="icon" variant="ghost" className="size-11 @[35rem]:size-9"
              aria-label={t('threads.uploadQueue.action.removeFor', { name: row.name })}
              disabled={locked || row.busy} onClick={() => controller.dismiss(row.rowId)}
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </Button>
          )}
          {row.state === 'refused' && (
            <Button size="sm" variant="ghost" className={actionCls} disabled={locked} onClick={() => controller.dismiss(row.rowId)}>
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
    <div className="@container divide-border-default flex flex-col divide-y empty:hidden" data-testid="upload-queue">
      {state.capacity?.warning && (
        // F8: authoritative warning from Status.capacity, separate from a 413
        // quota refusal on a row. Values sit behind Storage details.
        <div className="px-3 pt-2.5" data-testid="upload-capacity-warning">
          <div className="text-caption flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="text-attention-text flex items-center gap-1.5 font-semibold" role="status">
              <TriangleAlert className="h-3.5 w-3.5 shrink-0" aria-hidden="true" />
              {t('threads.uploadQueue.quotaWarning')}
            </span>
            <button
              type="button"
              className="text-accent-text min-h-6 rounded-sm underline-offset-2 hover:underline"
              aria-expanded={capOpen}
              onClick={() => setCapOpen((v) => !v)}
            >
              {t('threads.uploadQueue.capacity.details')}
            </button>
          </div>
          {capOpen && (
            <dl className="text-caption bg-surface-sunken mt-1.5 grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1 rounded-sm px-2.5 py-2">
              <dt className="text-text-secondary">{t('threads.uploadQueue.capacity.used')}</dt>
              <dd>{t('threads.uploadQueue.details.bytes', { n: fmt.format(state.capacity.used_bytes) })}</dd>
              <dt className="text-text-secondary">{t('threads.uploadQueue.capacity.pending')}</dt>
              <dd>{t('threads.uploadQueue.details.bytes', { n: fmt.format(state.capacity.reserved_bytes) })}</dd>
              <dt className="text-text-secondary">{t('threads.uploadQueue.capacity.limit')}</dt>
              <dd>{t('threads.uploadQueue.details.bytes', { n: fmt.format(state.capacity.limit_bytes) })}</dd>
            </dl>
          )}
        </div>
      )}
      {custodyRefused && (
        <p className="text-caption text-feedback-danger px-3 pt-2.5 font-semibold" role="status" data-testid="upload-custody-refused" data-custody={custodyStatus}>
          {custodyStatus === 'unsaved'
            ? t('threads.uploadQueue.custodyUnsaved')
            : t('threads.uploadQueue.custodyFull', { max: MAX_CUSTODY_RECORDS })}
        </p>
      )}
      {accepted.length > 0 && (
        <ul className="divide-border-default flex max-h-[38vh] flex-col divide-y overflow-y-auto @[35rem]:max-h-[300px]" aria-label={t('threads.uploadQueue.listAria')}>
          {accepted.map(renderRow)}
        </ul>
      )}
      {(notAdded.length > 0 || state.overLimit) && (
        <div className="flex flex-col">
          <p className="text-caption text-text-secondary px-3 pt-2 font-semibold">{t('threads.uploadQueue.notAdded')}</p>
          <ul className="divide-border-default flex flex-col divide-y">{notAdded.map(renderRow)}</ul>
          {state.overLimit && (
            <div
              className="bg-danger-soft/40 flex flex-wrap items-center justify-between gap-2 px-3 py-2"
              data-testid="upload-over-limit"
            >
              <span className="text-caption text-feedback-danger font-semibold" role="status">
                {t('threads.uploadQueue.state.overLimit')}
              </span>
              <Button size="sm" variant="ghost" className="min-h-11 @[35rem]:min-h-9" onClick={() => controller.dismissOverLimit()}>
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
    <div className="flex flex-wrap items-center gap-2 px-3 py-2" data-testid="upload-send-status" data-send={state.send}>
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
          <ThreadUploadQueue controller={c} state={c.getSnapshot()} locale={locale} />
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
