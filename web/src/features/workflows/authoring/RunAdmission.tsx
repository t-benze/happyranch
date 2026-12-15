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
 * The admission state shown is the CURRENT matching read only: read errors take priority,
 * a failed refresh or a different head never claims Allowed/Disabled, and a confirmed
 * receipt is kept as history, never as current state below a newer read.
 */
import { Link, useParams } from 'react-router-dom';
import { Button } from '@/design-system/primitives/Button';
import { useTranslation } from '@/hooks/i18n';
import { useSequentialSetupSettings, useSequentialSettingsActions, useSequentialSettingsFence } from '@/hooks/workflows';
import type { AuthorDetail } from '@/hooks/workflowAuthoring';
import { ApiError } from '@/lib/api';
import { OriginalOperation, actionsReleased, checkOriginal, useSetupMemory, withCommit } from '@/shared/workflows/SequentialSetup';
import { errorCode } from './hooks';
import { Banner } from './parts';

const CONFLICT = new Set(['sequential_settings_generation_stale', 'sequential_settings_operation_conflict']);
const RETIRED = 'sequential_definition_retired';

export function RunAdmission({ d }: { d: AuthorDetail }): JSX.Element | null {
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
  const readPin = current?.snapshot.definition;
  const pinMatches = !!readPin && readPin.identity === d.identity && readPin.version === d.version && readPin.definition_digest === d.definition_digest;
  // A confirmed receipt newer than the matching current read (its cache is still catching up) is
  // the newest observed generation; an older receipt is history only.
  const viaReceipt = !!current && pinMatches && !!committed && committed.generation > current.generation
    && committed.snapshot.definition.definition_digest === d.definition_digest;
  const state = viaReceipt ? committed : pinMatches ? current : null;
  const allowedNow = state?.snapshot.admission === 'Allowed';

  // A refused CAS basis is adopted only by an explicit Founder action from a qualifying read:
  // newer than the refused generation for a stale conflict, never below the known commit.
  const conflict = outcome.kind === 'conflict' ? { code: outcome.code, rejected: outcome.rejected }
    : fence?.phase === 'conflict' ? { code: 'sequential_settings_operation_conflict', rejected: fence.command.expected_generation } : null;
  const adoptFloor = !conflict ? Infinity
    : Math.max(committed?.generation ?? 0, conflict.code === 'sequential_settings_generation_stale' ? conflict.rejected + 1 : conflict.rejected);
  const adoptable = !!conflict && !uncertain && !sending && fresh && pinMatches && !!current && current.generation >= adoptFloor;

  // A definite retirement refusal is final for this identity: Allow is never offered again.
  const retired = outcome.kind === 'refused' && outcome.code === RETIRED;
  if (d.origin !== 'org') return null;

  // Gate on a CURRENT read: success, fresh, this exact head, Disabled, no conflict and no org send outstanding.
  const canAllow = fresh && pinMatches && !viaReceipt && current?.snapshot.admission === 'Disabled' && !orgFence && !conflict && !retired;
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
      if (error instanceof Error && error.message === 'sequential_settings_not_sent') update(m => ({ ...m, outcome: { kind: 'notSent' } }));
      else if (CONFLICT.has(code)) { update(m => ({ ...m, lookup: null, outcome: { kind: 'conflict', code, rejected: command.expected_generation } })); void settings.refetch(); }
      else if (error instanceof ApiError && actionsReleased(code)) update(m => ({ ...m, outcome: { kind: 'refused', status: error.status, code } }));
      // Anything else (5xx, lost transport, unverifiable reply) is uncertain: the provider keeps the original.
    }
  };
  const adopt = async () => {
    if (!adoptable || !conflict) return;
    const held = outcome;
    // The provider reconciles the journal before releasing the conflict; a kept conflict keeps this outcome.
    if (fence?.phase === 'conflict' && !await actions.adoptConflict(fence.command.operation_key)) return;
    update(m => m.outcome === held ? { ...m, outcome: { kind: 'none' } } : m);
  };
  const check = () => checkOriginal(actions, uncertain, lookup, update, d.identity);

  // A definite refusal is obsolete once this head reads Allowed (or the original was confirmed).
  const failure = !uncertain && !allowedNow && (outcome.kind === 'refused' || outcome.kind === 'notSent') ? outcome : null;
  const receipt = (outcome.kind === 'saved' || outcome.kind === 'confirmed') && !uncertain ? outcome.receipt : null;
  const refresh = <Button size="sm" variant="outline" onClick={() => void settings.refetch()}>{t('workflows.refresh')}</Button>;

  return <>
    {uncertain && <Banner tone="warn" role="alert" action={<Button size="sm" variant="outline" onClick={() => void check()} aria-disabled={lookup?.kind === 'reading'} className="aria-disabled:opacity-50">{t(lookup?.kind === 'reading' ? 'seqwf.setup.checking' : 'seqwf.setup.check')}</Button>}>
      <strong>{t('wfa.runs.uncertainTitle')}</strong> {t('wfa.runs.uncertainBody')}
      <span className="text-text-muted mt-1 block font-mono text-xs break-all">{uncertain.command.operation_key}</span>
      {lookup?.kind === 'absent' && <span className="mt-1 block">{t('seqwf.setup.lookupAbsent')}</span>}
      {lookup?.kind === 'error' && <span className="mt-1 block">{t('seqwf.setup.lookupError')} <span className="text-text-muted font-mono text-xs wrap-anywhere">{lookup.detail}</span></span>}
    </Banner>}
    {settings.isError ? <Banner tone="bad" role="alert" action={<Button size="sm" variant="outline" onClick={() => void settings.refetch()}>{t('wfa.retry')}</Button>}>
      <strong>{t('wfa.runs.readError')}</strong> <span className="text-text-muted font-mono text-xs wrap-anywhere">{errorCode(settings.error)}</span>
    </Banner>
      : uncertain ? null
        : settings.refreshFailed ? <Banner tone="warn" role="status" action={refresh}>
          <strong>{t('wfa.runs.staleTitle')}</strong> {t('wfa.runs.staleBody')}
          <span className="text-text-muted mt-1 block font-mono text-xs wrap-anywhere">{errorCode(settings.refreshError)}</span>
        </Banner>
          : !current ? <p role="status" aria-busy="true" className="text-text-muted mb-4 text-body-sm">{t('wfa.runs.loading')}</p>
            : !pinMatches ? <Banner tone="warn" role="status" action={refresh}>
              <strong>{t('wfa.runs.changedTitle')}</strong> {t('wfa.runs.changedBody', { current: readPin?.version ?? '?', shown: d.version })}
              <Link className="mt-1 block w-fit underline" to={`/orgs/${slug}/workflows`}>{t('wfa.backToList')}</Link>
            </Banner>
              : allowedNow ? <Banner tone="ok"><strong>{t('wfa.runs.allowedTitle')}</strong> {t('wfa.runs.allowedBody')}</Banner>
                : <Banner tone="warn" action={!conflict && !retired && <Button size="sm" onClick={() => void allow()} aria-disabled={!canAllow} className="aria-disabled:opacity-50">{t(sending ? 'wfa.runs.allowing' : 'wfa.runs.allow')}</Button>}>
                  <strong>{t('wfa.runs.disabledTitle')}</strong> {t('wfa.runs.disabledBody')}
                  {otherFence && <span className="mt-1 block">{t('wfa.runs.otherPending')}</span>}
                </Banner>}
    {conflict && !uncertain && !sending && <Banner tone="bad" role="alert" action={<div className="flex flex-wrap justify-end gap-2">
      <Button size="sm" variant="outline" onClick={() => void adopt()} aria-disabled={!adoptable} className="aria-disabled:opacity-50">{t('seqwf.setup.adopt')}</Button>
      {!adoptable && refresh}</div>}>
      <strong>{t('wfa.runs.failedTitle')}</strong> {adoptable && current ? t('wfa.runs.conflictReady', { generation: current.generation }) : t('wfa.runs.conflictWaiting', { generation: adoptFloor - 1 })}
      <span className="text-text-muted mt-1 block font-mono text-xs wrap-anywhere">{conflict.code}</span>
    </Banner>}
    {failure && <Banner tone="bad" role="alert">
      <strong>{t('wfa.runs.failedTitle')}</strong> {t(failure.kind === 'notSent' ? 'wfa.runs.notSentBody' : failure.code === RETIRED ? 'wfa.runs.retiredBody' : 'wfa.runs.refusedBody')}
      {failure.kind === 'refused' && <span className="text-text-muted mt-1 block font-mono text-xs wrap-anywhere">{failure.code}</span>}
    </Banner>}
    {receipt && <p role="status" className="text-text-muted mb-4 text-body-sm wrap-anywhere">{t('seqwf.setup.admissionConfirmed', { generation: receipt.original.generation })}</p>}
    {otherFence && <div className="mb-4"><OriginalOperation key={otherFence.command.operation_key} slug={slug} fence={otherFence} note="wfa.runs.originalNote" /></div>}
  </>;
}
