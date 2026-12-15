/**
 * New-run admission for one org workflow on its detail view (THR-424 v4 item 3).
 * Reads the existing settings view and sends only the existing Founder admission
 * command (Allowed) with the read generation and definition pin. There is no Disable here
 * (Settings → Organization keeps Allow/Disable for presets). The provider owns the
 * one-send-per-org fence; this view never resends and never claims an unconfirmed Allow.
 */
import { useEffect, useState } from 'react';
import { Button } from '@/design-system/primitives/Button';
import { useTranslation } from '@/hooks/i18n';
import { useSequentialSetupSettings, useSequentialSettingsActions, useSequentialSettingsFence } from '@/hooks/workflows';
import type { AuthorDetail } from '@/hooks/workflowAuthoring';
import { ApiError } from '@/lib/api';
import { errorCode } from './hooks';
import { Banner } from './parts';

type SetupSettings = Awaited<ReturnType<ReturnType<typeof useSequentialSettingsActions>['admission']>>['original'];
const CONFLICT = new Set(['sequential_settings_generation_stale', 'sequential_settings_operation_conflict']);
type Failure = { kind: 'notSent' } | { kind: 'conflict'; code: string } | { kind: 'refused'; code: string };

export function RunAdmission({ d }: { d: AuthorDetail }): JSX.Element | null {
  const { t } = useTranslation();
  const settings = useSequentialSetupSettings(d.identity);
  const actions = useSequentialSettingsActions();
  const orgFence = useSequentialSettingsFence();
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<Failure | null>(null);
  const [checkError, setCheckError] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);
  // This view's own confirmed receipt; a current read older than it never lowers what is shown.
  const [committed, setCommitted] = useState<SetupSettings | null>(null);

  const current = settings.data ?? null;
  const readOk = !settings.isError && !settings.refreshFailed && !!current;
  const shown = committed && (!current || current.generation < committed.generation) ? committed : current;
  const fence = orgFence && orgFence.command.definition.identity === d.identity ? orgFence : null;
  const uncertain = fence?.phase === 'uncertain' && fence.command.format === 'workflow-sequential-admission@1' ? fence : null;
  const pin = shown?.snapshot.definition;
  const pinMatches = !!pin && pin.identity === d.identity && pin.version === d.version && pin.definition_digest === d.definition_digest;

  // A refused generation is adopted only after a newer current read (never on cached data still
  // refreshing). This also releases a conflict left by an earlier mount of this view.
  useEffect(() => {
    if (fence?.phase !== 'conflict' || !readOk || settings.isFetching || !current) return;
    if (current.generation > fence.command.expected_generation) actions.adoptConflict(fence.command.operation_key);
  }, [fence, readOk, settings.isFetching, current, actions]);

  if (d.origin !== 'org') return null;

  // Gate on a CURRENT read: success, not refreshing, this exact head, Disabled, and no org send outstanding.
  const canAllow = readOk && !settings.isFetching && !!current && shown === current && pinMatches
    && current.snapshot.admission === 'Disabled' && !orgFence && !sending;
  const allow = async () => {
    if (!canAllow || !current) return;
    setFailure(null); setCheckError(null); setSending(true);
    const command = { format: 'workflow-sequential-admission@1' as const, operation_key: `sequential-admission:${crypto.randomUUID()}`,
      expected_generation: current.generation, definition: current.snapshot.definition, admission: 'Allowed' as const };
    try {
      const receipt = await actions.admission(command);
      setCommitted(receipt.original);
    } catch (error) {
      if (error instanceof Error && error.message === 'sequential_settings_send_in_progress') return;
      const code = errorCode(error);
      if (error instanceof Error && error.message === 'sequential_settings_not_sent') setFailure({ kind: 'notSent' });
      else if (CONFLICT.has(code)) { setFailure({ kind: 'conflict', code }); void settings.refetch(); }
      else if (error instanceof ApiError) setFailure({ kind: 'refused', code });
      // Anything else: the provider keeps the original as unconfirmed (Check status below).
    } finally { setSending(false); }
  };
  const check = async () => {
    if (!uncertain || checking) return;
    setChecking(true); setCheckError(null);
    try {
      const receipt = await actions.readOperation(uncertain.command.operation_key);
      setCommitted(receipt.original);
    } catch (error) {
      setCheckError(errorCode(error));
    } finally { setChecking(false); }
  };

  const allowed = shown?.snapshot.admission === 'Allowed';
  // The original unconfirmed Allow and a refused send stay visible even when the current read fails.
  return <>
    {uncertain ? <Banner tone="warn" role="alert" action={<Button size="sm" variant="outline" onClick={() => void check()} aria-disabled={checking} className="aria-disabled:opacity-50">{t(checking ? 'seqwf.setup.checking' : 'seqwf.setup.check')}</Button>}>
      <strong>{t('wfa.runs.uncertainTitle')}</strong> {t('wfa.runs.uncertainBody')}
      {checkError && <span className="text-text-muted mt-1 block font-mono text-xs wrap-anywhere">{checkError}</span>}
    </Banner>
      : settings.isError && !shown ? <Banner tone="bad" role="alert" action={<Button size="sm" variant="outline" onClick={() => void settings.refetch()}>{t('wfa.retry')}</Button>}>
        <strong>{t('wfa.runs.readError')}</strong> <span className="text-text-muted font-mono text-xs wrap-anywhere">{errorCode(settings.error)}</span>
      </Banner>
        : !shown ? <p role="status" aria-busy="true" className="text-text-muted mb-4 text-body-sm">{t('wfa.runs.loading')}</p>
          : allowed ? <Banner tone="ok"><strong>{t('wfa.runs.allowedTitle')}</strong> {t('wfa.runs.allowedBody')}</Banner>
            : <Banner tone="warn" action={pinMatches && <Button size="sm" onClick={() => void allow()} aria-disabled={!canAllow} className="aria-disabled:opacity-50">{t(sending ? 'wfa.runs.allowing' : 'wfa.runs.allow')}</Button>}>
              <strong>{t('wfa.runs.disabledTitle')}</strong> {t('wfa.runs.disabledBody')}
              {orgFence && !fence && <span className="mt-1 block">{t('wfa.runs.otherPending')}</span>}
            </Banner>}
    {failure && !uncertain && <Banner tone="bad" role="alert">
      <strong>{t('wfa.runs.failedTitle')}</strong> {t(failure.kind === 'conflict' ? 'wfa.runs.conflictBody' : failure.kind === 'notSent' ? 'wfa.runs.notSentBody' : 'wfa.runs.refusedBody')}
      {failure.kind !== 'notSent' && <span className="text-text-muted mt-1 block font-mono text-xs wrap-anywhere">{failure.code}</span>}
    </Banner>}
  </>;
}
