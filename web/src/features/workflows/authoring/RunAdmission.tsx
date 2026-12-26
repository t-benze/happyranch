/**
 * New-run admission for one org workflow on its detail view (THR-424 v4 item 3).
 * Reads the existing settings view and sends only the existing Founder admission
 * command (Allowed) with the read generation and definition pin. There is no Disable here
 * (Settings → Organization keeps Allow/Disable for Coding). The provider owns the
 * one-send-per-org fence; this view never resends and never claims an unconfirmed Allow.
 *
 * Outcomes, lookups and confirmed receipts live in the Setup memory shared with
 * Settings → Organization (per org and identity), so they survive navigation and locale
 * changes, and Check original operation is the same read-only recovery (THR-436).
 * The admission state shown is the CURRENT matching read only: known retirement takes priority, then
 * read errors; nothing about admission (and no Allow) shows until the parent's journal snapshot is ready; a failed refresh or a different head never claims Allowed/Disabled, and a confirmed
 * receipt is kept as history, never as current state below a newer read.
 */
import { useEffect, useRef } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Button } from '@/design-system/primitives/Button';
import { useTranslation } from '@/hooks/i18n';
import { useSequentialSetupSettings, useSequentialSettingsActions, useSequentialSettingsFence } from '@/hooks/workflows';
import type { AuthorDetail } from '@/hooks/workflowAuthoring';
import { ApiError } from '@/lib/api';
import { OriginalOperation, actionsReleased, checkOriginal, conflictFloor, useSetupMemory, withCommit } from '@/shared/workflows/SequentialSetup';
import { errorCode, wasRetired, type PendingSaves } from './hooks';
import { Banner } from './parts';

const CONFLICT = new Set(['sequential_settings_generation_stale', 'sequential_settings_operation_conflict']);
const RETIRED = 'sequential_definition_retired';
/** The pinned head is no longer the active head: the read basis is obsolete until re-read. */
const HEAD_CHANGED = 'sequential_definition_conflict';

/** `journal` is the detail page's own snapshot (the same read that shows a pending Delete), never a second read. */
export function RunAdmission({ d, journal }: { d: AuthorDetail; journal: PendingSaves }): JSX.Element | null {
  const { t } = useTranslation();
  const { slug = '' } = useParams();
  const settings = useSequentialSetupSettings(d.identity);
  const actions = useSequentialSettingsActions();
  const orgFence = useSequentialSettingsFence();
  const [memory, update] = useSetupMemory(slug, d.identity);

  const fence = orgFence && orgFence.command.definition.identity === d.identity ? orgFence : null;
  const otherFence = orgFence && !fence ? orgFence : null;
  const uncertain = fence?.phase === 'uncertain' && fence.command.format === 'workflow-sequential-admission@1' ? fence : null;
  const sending = fence?.phase === 'sending';
  const lookup = uncertain && memory.lookup?.key === uncertain.command.operation_key ? memory.lookup.state : null;
  const committed = memory.committed?.identity === d.identity ? memory.committed.settings : null;
  const outcome = memory.outcome;

  // Only a successful, fresh (not refreshing, not retained after a failed refresh) read is current.
  const current = !settings.isError && !settings.refreshFailed ? settings.data ?? null : null;
  const fresh = !!current && !settings.isFetching;
  // A changed-head refusal invalidates the read it was sent from until a read made after it settles.
  const headChanged = outcome.kind === 'refused' && outcome.code === HEAD_CHANGED && !outcome.reread;
  const readPin = current?.snapshot.definition;
  const pinMatches = !!readPin && readPin.identity === d.identity && readPin.version === d.version && readPin.definition_digest === d.definition_digest;
  // A confirmed receipt newer than the matching current read (its cache is still catching up) is
  // the newest observed generation; an older receipt is history only.
  const viaReceipt = !!current && pinMatches && !!committed && committed.generation > current.generation
    && committed.snapshot.definition.definition_digest === d.definition_digest;
  const state = viaReceipt ? committed : pinMatches ? current : null;
  // Until the journal snapshot is read, a verified retirement from another tab may be unknown: hold.
  const ready = journal.ready;
  const allowedNow = ready && fresh && state?.snapshot.admission === 'Allowed';

  // A refused CAS basis is adopted only by an explicit Founder action from a qualifying read:
  // newer than the refused generation for a stale conflict, never below the known commit.
  const conflict = outcome.kind === 'conflict' ? { code: outcome.code, rejected: outcome.rejected }
    : fence?.phase === 'conflict' ? { code: 'sequential_settings_operation_conflict', rejected: fence.command.expected_generation } : null;
  const adoptFloor = conflictFloor(outcome, fence, committed);
  const adoptable = !!conflict && !uncertain && !sending && fresh && pinMatches && !!current && current.generation >= adoptFloor;
  // A peer applied Allowed first: nothing is left to continue, so the conflict is settled through
  // the provider's journal reconciliation (no write is adopted) and reported neutrally.
  const peerAllowed = adoptable && allowedNow;

  // Known retirement (this identity's definite refusal, a Delete confirmed on this page, or a Delete of
  // this exact definition ID another tab confirmed with a verified receipt in this browser's journal)
  // is final: it takes precedence over any admission state, since settings keep the last row after
  // retirement. A claim the journal refused under its lock for that retirement (notSent, no PUT) is the
  // same knowledge. A bare 404 is never retirement.
  const retired = (outcome.kind === 'refused' || outcome.kind === 'notSent') && outcome.code === RETIRED || wasRetired(slug, d.definition_id)
    || journal.retiredDefinitions.has(d.definition_id);

  const adopt = async () => {
    if (!adoptable || !conflict) return;
    const held = outcome;
    // The provider reconciles the journal before releasing the conflict; a kept conflict keeps this outcome.
    if (fence?.phase === 'conflict' && !await actions.adoptConflict(fence.command.operation_key)) return;
    update(m => m.outcome === held ? { ...m, outcome: peerAllowed ? { kind: 'superseded', code: conflict.code } : { kind: 'none' } } : m);
  };
  const settling = useRef(false);
  useEffect(() => {
    if (!peerAllowed || settling.current) return;
    settling.current = true;
    void adopt().finally(() => { settling.current = false; });
  });
  if (d.origin !== 'org') return null;

  // Gate on a CURRENT read: success, fresh, this exact head, Disabled, no conflict, no obsolete basis and no org send outstanding.
  const canAllow = ready && fresh && pinMatches && !viaReceipt && current?.snapshot.admission === 'Disabled' && !orgFence && !conflict && !retired && !headChanged;
  // Re-reads after a changed-head refusal; only a read that settles after it re-qualifies the basis.
  const rereadHead = async (held: typeof outcome) => {
    const result = await settings.refetch() as { status?: string } | undefined;
    if (result?.status === 'success') update(m => m.outcome === held && held.kind === 'refused' ? { ...m, outcome: { ...held, reread: true } } : m);
  };
  const allow = async () => {
    if (!canAllow || !current) return;
    update(m => ({ ...m, outcome: { kind: 'none' }, lookup: null }));
    const command = { format: 'workflow-sequential-admission@1' as const, operation_key: `sequential-admission:${crypto.randomUUID()}`,
      expected_generation: current.generation, definition: current.snapshot.definition, admission: 'Allowed' as const };
    // The continuation writes to provider-lifetime memory, so it lands even after this view unmounts.
    try {
      const receipt = await actions.admission(command);
      update(m => withCommit(m, d.identity, { kind: 'saved', receipt }));
    } catch (error) {
      if (error instanceof Error && error.message === 'sequential_settings_send_in_progress') return;
      const code = errorCode(error);
      // Not sent: a refused local claim, the shell's pre-forward 429 (code too_many_requests), or a claim the
      // journal refused under its lock because this definition's Delete is verified (code sequential_definition_retired,
      // shown as known retirement). Never resent.
      if (error instanceof Error && error.message === 'sequential_settings_not_sent') {
        const reason = (error as { code?: unknown }).code;
        update(m => ({ ...m, outcome: typeof reason === 'string' ? { kind: 'notSent', code: reason } : { kind: 'notSent' } }));
      }
      else if (CONFLICT.has(code)) { update(m => ({ ...m, lookup: null, outcome: { kind: 'conflict', code, rejected: command.expected_generation } })); void settings.refetch(); }
      else if (error instanceof ApiError && actionsReleased(code)) {
        const held = { kind: 'refused' as const, status: error.status, code };
        update(m => ({ ...m, outcome: held }));
        if (code === HEAD_CHANGED) void rereadHead(held);
      }
      // Anything else (5xx, lost transport, unverifiable reply) is uncertain: the provider keeps the original.
    }
  };
  const check = () => checkOriginal(actions, uncertain, lookup, update, d.identity);

  // A definite refusal is obsolete once this head reads Allowed (or the original was confirmed);
  // retirement and a changed head have their own banners.
  const failure = ready && !uncertain && !allowedNow && !retired && !headChanged && (outcome.kind === 'refused' || outcome.kind === 'notSent') ? outcome : null;
  const receipt = (outcome.kind === 'saved' || outcome.kind === 'confirmed') && !uncertain ? outcome.receipt : null;
  const refresh = <Button size="sm" variant="outline" onClick={() => void settings.refetch()}>{t('workflows.refresh')}</Button>;
  const otherNote = otherFence?.phase === 'conflict' ? 'wfa.runs.otherConflict' : otherFence?.phase === 'sending' ? 'wfa.runs.otherSending' : 'wfa.runs.otherPending';

  return <>
    {uncertain && <Banner tone="warn" role="alert" stack action={uncertain.verificationUnavailable ? undefined : <Button size="sm" variant="outline" onClick={() => void check()} aria-disabled={lookup?.kind === 'reading'} className="aria-disabled:opacity-50">{t(lookup?.kind === 'reading' ? 'seqwf.setup.checking' : 'seqwf.setup.check')}</Button>}>
      <strong>{t('wfa.runs.uncertainTitle')}</strong> {t('wfa.runs.uncertainBody')}
      <span className="text-text-muted mt-1 block font-mono text-xs break-all">{uncertain.command.operation_key}</span>
      {uncertain.verificationUnavailable && <p className="mt-2">{t('seqwf.setup.originalTargetUnavailable')}</p>}
      {lookup?.kind === 'absent' && <span className="mt-1 block">{t('seqwf.setup.lookupAbsent')}</span>}
      {lookup?.kind === 'error' && <span className="mt-1 block">{t('seqwf.setup.lookupError')} <span className="text-text-muted font-mono text-xs wrap-anywhere">{lookup.detail}</span></span>}
    </Banner>}
    {retired ? <Banner tone="bad" role="alert">
      <strong>{t('wfa.runs.retiredTitle')}</strong> {t('wfa.runs.retiredBody')}
      {(outcome.kind === 'refused' || outcome.kind === 'notSent') && outcome.code === RETIRED && <span className="text-text-muted mt-1 block font-mono text-xs wrap-anywhere">{outcome.code}</span>}
    </Banner>
      // Admission presentation and Allow wait for the journal snapshot (existing checking state).
      : !ready ? <p role="status" aria-busy="true" className="text-text-muted mb-4 text-body-sm">{t('wfa.runs.loading')}</p>
      : settings.isError ? <Banner tone="bad" role="alert" stack action={<Button size="sm" variant="outline" onClick={() => void settings.refetch()}>{t('wfa.retry')}</Button>}>
        <strong>{t('wfa.runs.readError')}</strong> <span className="text-text-muted font-mono text-xs wrap-anywhere">{errorCode(settings.error)}</span>
      </Banner>
        : uncertain ? null
          : headChanged ? <Banner tone="warn" role="alert" stack busy={settings.isFetching}
            action={<Button size="sm" variant="outline" onClick={() => void rereadHead(outcome)} aria-disabled={settings.isFetching} className="aria-disabled:opacity-50">{t('workflows.refresh')}</Button>}>
            <strong>{t('wfa.runs.changedTitle')}</strong> {t('wfa.runs.headChangedBody')}
            <span className="text-text-muted mt-1 block font-mono text-xs wrap-anywhere">{HEAD_CHANGED}</span>
            <Link className="mt-1 block w-fit underline" to={`/orgs/${slug}/workflows`}>{t('wfa.backToList')}</Link>
          </Banner>
            : settings.refreshFailed && !settings.isFetching ? <Banner tone="warn" role="status" stack action={refresh}>
              <strong>{t('wfa.runs.staleTitle')}</strong> {t('wfa.runs.staleBody')}
              <span className="text-text-muted mt-1 block font-mono text-xs wrap-anywhere">{errorCode(settings.refreshError)}</span>
            </Banner>
              // While any read is in flight the previous state is not current: show checking only.
              : !current || settings.isFetching ? <p role="status" aria-busy="true" className="text-text-muted mb-4 text-body-sm">{t('wfa.runs.loading')}</p>
                : !pinMatches ? <Banner tone="warn" role="status" stack action={refresh}>
                  <strong>{t('wfa.runs.changedTitle')}</strong> {t('wfa.runs.changedBody', { current: readPin?.version ?? '?', shown: d.version })}
                  <Link className="mt-1 block w-fit underline" to={`/orgs/${slug}/workflows`}>{t('wfa.backToList')}</Link>
                </Banner>
                  : allowedNow ? <Banner tone="ok"><strong>{t('wfa.runs.allowedTitle')}</strong> {t('wfa.runs.allowedBody')}</Banner>
                    : <Banner tone="warn" stack action={!conflict && <Button size="sm" onClick={() => void allow()} aria-disabled={!canAllow} className="aria-disabled:opacity-50">{t(sending ? 'wfa.runs.allowing' : 'wfa.runs.allow')}</Button>}>
                      <strong>{t('wfa.runs.disabledTitle')}</strong> {t('wfa.runs.disabledBody')}
                      {otherFence && <span className="mt-1 block">{t(otherNote)}</span>}
                    </Banner>}
    {/* The failed attempt is reported apart from current admission and never contradicts it. */}
    {!retired && allowedNow && (conflict || outcome.kind === 'superseded') && <Banner tone="info" role="status">
      <strong>{t('wfa.runs.supersededTitle')}</strong> {t('wfa.runs.supersededBody')}
    </Banner>}
    {ready && conflict && !allowedNow && !uncertain && !sending && <Banner tone="bad" role="alert" stack action={<div className="flex flex-wrap gap-2 sm:justify-end">
      <Button size="sm" variant="outline" onClick={() => void adopt()} aria-disabled={!adoptable} className="aria-disabled:opacity-50">{t('seqwf.setup.adopt')}</Button>
      {!adoptable && refresh}</div>}>
      <strong>{t('wfa.runs.failedTitle')}</strong> {adoptable && current ? t('wfa.runs.conflictReady', { generation: current.generation }) : t('wfa.runs.conflictWaiting', { generation: adoptFloor - 1 })}
      <span className="text-text-muted mt-1 block font-mono text-xs wrap-anywhere">{conflict.code}</span>
    </Banner>}
    {failure && <Banner tone="bad" role="alert">
      <strong>{t('wfa.runs.failedTitle')}</strong> {t(failure.kind === 'notSent' ? 'wfa.runs.notSentBody' : 'wfa.runs.refusedBody')}
      {failure.code && <span className="text-text-muted mt-1 block font-mono text-xs wrap-anywhere">{failure.code}</span>}
    </Banner>}
    {receipt && <p role="status" className="text-text-muted mb-4 text-body-sm wrap-anywhere">{t('seqwf.setup.admissionConfirmed', { generation: receipt.original.generation })}</p>}
    {otherFence && <div className="mb-4"><OriginalOperation key={otherFence.command.operation_key} slug={slug} fence={otherFence} note="wfa.runs.originalNote" /></div>}
  </>;
}
