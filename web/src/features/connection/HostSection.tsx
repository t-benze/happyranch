/**
 * Host management inside the Connection dialog (THR-387 S6-W3; EM M3).
 *
 * Linux Host: fixed Main-only v2 actions and retained v1 reads/commands.
 * Main-document ownership preserves new pending/partial outcomes across close.
 * The v1 commands include
 * (enable, turn off, create invite, approve / reject the requesting device,
 * select next device, revoke). Native owns every effect, prompt and record:
 * this view never renders invite bytes, comparison phrases or device
 * identities, never edits the device list optimistically and re-reads after
 * every action. Turn off and Revoke first show an in-dialog confirmation, then
 * native shows its own system consent.
 *
 * Hidden when `host.status` answers `unsupportedCommand` (Mac: no host role).
 */
import { useEffect, useRef, useState, useSyncExternalStore } from 'react';
import { Button } from '@/design-system/primitives/Button';
import { useTranslation } from '@/hooks/i18n';
import {
  callConnection,
  failureOf,
  parseActionResult,
  parseEnableAdmission,
  subscribeEnableFinished,
  parseHostSnapshot,
  UNKNOWN_FAILURE,
  isMainHostAction,
  mainHostActionSnapshot,
  subscribeMainHostActions,
  type ActionResult,
  type ConnectionFailure,
  type HostCommand,
  type EnableFinished,
} from '@/lib/native/connection';
import { ACTION_LABEL, hostView, outcomeView } from './connectionModel';
import { Actions, Hint, Notice, OutcomeNotice, Section, ToneBadge, WRAP, formatTime, joinSentences } from './parts';
import { useHostSnapshot } from './useConnectionReads';

type Confirmable = 'host.turnOff' | 'host.revokeDevice';

interface HostOutcome {
  command: HostCommand;
  /** Device label captured when the action was requested. */
  name: string | null;
  result?: ActionResult;
  failure?: ConnectionFailure;
  /** The follow-up re-read failed. */
  read?: ConnectionFailure;
}

const RECORD_BOUND: readonly HostCommand[] = ['host.approveDevice', 'host.rejectDevice', 'host.revokeDevice'];

export function HostSection(): JSX.Element | null {
  const { t, locale } = useTranslation();
  const reads = useHostSnapshot();
  const main = useSyncExternalStore(subscribeMainHostActions, mainHostActionSnapshot);
  const [localPending, setPending] = useState<HostCommand | null>(null);
  const pending = main.pending ?? localPending;
  const [outcome, setOutcome] = useState<HostOutcome | null>(null);
  // F2: an action whose effect is unknown, kept apart from the transient
  // outcome notice (Check again clears that). It holds the successful
  // observation count at the moment the action returned; only a NEWER
  // successful observation (host.status read or host.stateChanged) ends it.
  const [uncertainSince, setUncertainSince] = useState<number | null>(null);
  const [confirm, setConfirm] = useState<{ command: Confirmable; name: string | null } | null>(null);
  const confirmCancelRef = useRef<HTMLButtonElement>(null);
  const openerRef = useRef<HTMLButtonElement | null>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const invocation = useRef<{ id?: string; early?: EnableFinished; consumed: boolean } | null>(null);
  const receive = useRef<(event: EnableFinished) => void>(() => {});
  receive.current = (event) => {
    const attempt = invocation.current;
    if (!attempt || attempt.consumed) return;
    if (!attempt.id) {
      attempt.early ??= event;
      return;
    }
    if (event.operationId !== attempt.id) return;
    attempt.consumed = true;
    attempt.early = undefined;
    setUncertainSince(reads.invalidate());
    setPending(null);
    setOutcome({ command: 'host.enable', name: null, failure: event.failure ?? UNKNOWN_FAILURE });
    void reads.refresh();
  };
  useEffect(() => {
    const off = subscribeEnableFinished((event) => receive.current(event));
    return () => {
      invocation.current = null;
      off?.();
    };
  }, []);

  const { state } = reads;
  if (state.kind === 'unsupported') return null;

  const run = async (command: HostCommand, name: string | null): Promise<void> => {
    if (pending !== null) return;
    setConfirm(null);
    if (isMainHostAction(command)) {
      reads.invalidate();
      try {
        await callConnection(command);
      } catch { /* The document owner retains the closed refusal. */ }
      reads.invalidate();
      requestAnimationFrame(() => headingRef.current?.focus());
      await reads.refresh();
      requestAnimationFrame(() => {
        if (openerRef.current?.isConnected) openerRef.current.focus();
        else headingRef.current?.focus();
      });
      return;
    }
    setPending(command);
    setOutcome(null);
    const attempt = command === 'host.enable' ? { consumed: false } as {
      id?: string; early?: EnableFinished; consumed: boolean;
    } : null;
    invocation.current = attempt;
    const before = reads.revision();
    let next: HostOutcome;
    try {
      const raw = await callConnection(command);
      if (command === 'host.nextDevice') {
        const snapshot = parseHostSnapshot(raw);
        setPending(null);
        // Applied only if no newer observation arrived meanwhile.
        if (snapshot) reads.observe(snapshot, before);
        else setOutcome({ command, name, failure: UNKNOWN_FAILURE });
        return;
      }
      const admission = command === 'host.enable' ? parseEnableAdmission(raw) : null;
      if (attempt && invocation.current === attempt) {
        attempt.id = admission?.operationId;
        if (attempt.id && attempt.early) receive.current(attempt.early);
        attempt.early = undefined;
        if (attempt.consumed) return;
      }
      const result = command === 'host.enable' ? admission?.result : parseActionResult(raw);
      next = result ? { command, name, result } : { command, name, failure: UNKNOWN_FAILURE };
    } catch (error) {
      if (attempt?.consumed) return;
      next = { command, name, failure: failureOf(error) };
    }
    if (attempt && invocation.current !== attempt) return;
    if (next.result?.effect === 'unknown' || next.failure?.effect === 'unknown') setUncertainSince(reads.observedCount());
    setPending(null);
    setOutcome(next);
    // Re-read after every mutation; never edit the list optimistically.
    const fresh = await reads.refresh();
    if (!fresh) setOutcome((current) => (current === next ? { ...next, read: UNKNOWN_FAILURE } : current));
  };

  const checkAgain = (): void => {
    setOutcome((current) => current?.failure?.code === 'enablePreparationFailed' ? current : null);
    void reads.refresh();
  };

  const snapshot = state.kind === 'ready' ? state.snapshot : state.kind === 'failed' ? state.snapshot : null;
  // An uncertain action with no successful observation since: the retained snapshot proves nothing.
  const fresh = main.fresh;
  const freshMatches = fresh !== null && snapshot?.observation === 'known' && snapshot.setup === fresh.setup
    && snapshot.inviteState === fresh.inviteState && snapshot.expiresAt === fresh.expiresAt && snapshot.canReplaceFailed === fresh.canReplaceFailed && snapshot.addressState === fresh.addressState;
  const mainUncertain = main.outcome !== null && (!fresh || !freshMatches || (main.outcome.command === 'host.refreshHomeAddress' ? ['unknown', 'stale'].includes(fresh.addressState ?? 'unknown')
    : main.outcome.command === 'host.replaceFailed' ? false : main.outcome.command === 'host.retryPolicyRenewal'
    ? ['unknown', 'paused'].includes(fresh.setup) : fresh.inviteState === 'unknown'));
  const uncertain = pending === null && (mainUncertain || (uncertainSince !== null && reads.observed <= uncertainSince));
  const view = snapshot ? hostView(snapshot, uncertain, main.partialActive) : null;
  // A fresh address can prove Refresh eligibility while an older invitation
  // outcome still leaves its own cleanup/readiness unconfirmed.
  const addressView = snapshot ? hostView(snapshot, uncertain && !(state.kind === 'ready' && freshMatches)) : null;
  const busy = pending !== null;

  const button = (
    command: HostCommand,
    label: string,
    options: { variant?: 'default' | 'secondary' | 'outline' | 'destructiveOutline'; name?: string | null; ariaName?: string } = {},
  ): JSX.Element => (
    <Button
      key={command}
      size="sm"
      variant={options.variant ?? 'secondary'}
      className={WRAP}
      aria-disabled={busy || undefined}
      aria-busy={pending === command || undefined}
      aria-label={options.ariaName ? `${label}: ${options.ariaName}` : undefined}
      data-command={command}
      onClick={(event) => {
        if (busy) return;
        openerRef.current = event.currentTarget;
        if (command === 'host.turnOff' || command === 'host.revokeDevice') {
          setConfirm({ command, name: options.name ?? null });
          requestAnimationFrame(() => confirmCancelRef.current?.focus());
          return;
        }
        void run(command, options.name ?? null);
      }}
    >
      {label}
    </Button>
  );

  const outcomeNode = (() => {
    if (!outcome) return null;
    const action = t(ACTION_LABEL[outcome.command]);
    const params = { action, name: outcome.name ?? '' };
    const parts: JSX.Element[] = [];
    const ov = outcome.result
      ? outcomeView(outcome.command, { result: outcome.result }, null)
      : outcome.failure
        ? outcomeView(outcome.command, { failure: outcome.failure }, null)
        : null;
    if (ov) {
      const current = outcome.command === 'host.revokeDevice' ? (snapshot?.selected?.label ?? null) : (snapshot?.pending?.label ?? null);
      const stillApplies = !RECORD_BOUND.includes(outcome.command) || (current !== null && current === outcome.name);
      parts.push(
        <OutcomeNotice
          key="outcome"
          testId="connection-host-outcome"
          view={{ ...ov, retry: ov.retry && stillApplies,
            checkAgain: outcome.failure?.code === 'enablePreparationFailed' ? false : ov.checkAgain }}
          params={params}
          result={outcome.result}
          onCheckAgain={checkAgain}
          onRetry={() => void run(outcome.command, outcome.name)}
          retryLabel={t('connection.client.tryAgainAction', { action })}
        />,
      );
      if (outcome.failure?.code === 'enablePreparationFailed') parts.push(
        <Button key="check" size="sm" variant="outline" className={WRAP} onClick={checkAgain}>
          {t('connection.host.checkCurrentStatus')}
        </Button>,
      );
      if (ov.retry && !stillApplies) parts.push(<Hint key="gone">{t('connection.host.hRecordGone', { name: outcome.name ?? '' })}</Hint>);
    }
    // Only while the newest read still failed: a later successful observation supersedes it.
    if (outcome.read && state.kind === 'failed') {
      parts.push(
        <Notice key="read" tone="attention" announce>
          <p>{joinSentences([t('connection.client.failedAction', { action: t('connection.client.checkAgain') }), t('connection.err.unavailable')], locale)}</p>
        </Notice>,
      );
    }
    return parts;
  })();

  const mainOutcome = main.outcome;
  const mainControls = view && (view.cancelInvite || view.retryPolicyRenewal || view.recoverInvite || view.replaceFailed || addressView?.refreshHomeAddress || mainOutcome || main.partialActive);
  const mainFailureView = mainOutcome?.failure ? outcomeView(mainOutcome.command, { failure: mainOutcome.failure }, null) : null;
  const cleanupMessage = !main.cleanupUnknown ? null
    : main.pending === 'host.recoverInvite' ? 'connection.host.recoveringUnverified'
    : !fresh ? 'connection.host.statusUnverified'
    : fresh.inviteState === 'recovered' ? 'connection.host.recoveredUnverified'
    : fresh.inviteState === 'none' ? 'connection.host.noneUnverified'
    : mainOutcome?.command === 'host.recoverInvite' && mainOutcome.failure?.code === 'permissionDenied' ? 'connection.host.deniedUnverified'
    : main.partialActive && fresh.inviteState === 'cancelled' ? 'connection.host.partialCancelledBody'
    : 'connection.host.resultUnverified';

  return (
    <Section title={t('connection.host.hostEyebrow')} testId="connection-host" aside={view && <ToneBadge tone={view.tone} label={t(view.badge)} />}>
      {state.kind === 'loading' && <p className="text-text-secondary text-sm">{t('connection.host.loading')}</p>}
      {!snapshot && main.pending && <Notice tone="progress">{t(main.pending === 'host.cancelInvite' ? 'connection.host.cancellingInvite'
        : main.pending === 'host.refreshHomeAddress' ? 'connection.host.refreshingHomeAddress' : main.pending === 'host.replaceFailed' ? 'connection.host.replacingFailed' : main.pending === 'host.retryPolicyRenewal' ? 'connection.host.renewingPolicy' : 'connection.host.recoveringInvite')}</Notice>}
      {!snapshot && cleanupMessage && <Notice tone="attention">{t(cleanupMessage)}</Notice>}
      {!snapshot && mainOutcome?.result && <Notice tone="attention" announce>{t('connection.client.resultUnknown', { action: t(ACTION_LABEL[mainOutcome.command]) })}</Notice>}
      {!snapshot && mainOutcome && mainFailureView && <OutcomeNotice testId="connection-host-main-outcome"
        view={{ ...mainFailureView, retry: false, checkAgain: true }}
        params={{ action: t(ACTION_LABEL[mainOutcome.command]), name: '' }} onCheckAgain={checkAgain} />}
      {state.kind === 'failed' && !snapshot && (
        <OutcomeNotice
          testId="connection-host-read"
          view={outcomeView('host.status', { failure: state.failure }, null) ?? { lines: [], tone: 'attention', checkAgain: true, retry: false, hints: [], components: false }}
          params={{ action: t('connection.client.checkAgain'), name: '' }}
          onCheckAgain={checkAgain}
        />
      )}
      {view && snapshot && (
        <div className="space-y-3">
          <h4 ref={headingRef} tabIndex={-1} className="text-base font-semibold break-words">{t(view.title, { name: view.requester ?? '' })}</h4>
          <p className="text-text-secondary text-sm break-words">{t(view.lead)}</p>
          {state.kind === 'ready' && addressView?.addressNotice && <Notice tone="attention">{t(addressView.addressNotice)}</Notice>}
          {!confirm && mainControls && <Actions>
            {state.kind === 'ready' && addressView?.refreshHomeAddress && button('host.refreshHomeAddress', t('connection.host.refreshHomeAddress'))}
            {state.kind === 'ready' && view.replaceFailed && button('host.replaceFailed', t('connection.host.replaceFailed'), { variant: 'destructiveOutline' })}
            {view.cancelInvite && button('host.cancelInvite', t('connection.host.cancelInvite'))}
            {view.retryPolicyRenewal && button('host.retryPolicyRenewal', t('connection.host.retryPolicyRenewal'))}
            {view.recoverInvite && button('host.recoverInvite', t('connection.host.recoverInvite'))}
            <Button size="sm" variant="outline" className={WRAP} onClick={checkAgain}>{t('connection.client.checkAgain')}</Button>
          </Actions>}
          {state.kind === 'ready' && addressView?.refreshHomeAddress && <Hint>{t('connection.client.systemAsks')}</Hint>}
          {main.partialActive && view.requester && <p className="text-sm break-words">{t('connection.host.hTitleRequest', { name: view.requester })}</p>}
          {view.stale && <Notice tone="attention">{t('connection.host.hStale')}</Notice>}
          {outcomeNode}
          {main.pending && <Notice tone="progress">{t(main.pending === 'host.cancelInvite' ? 'connection.host.cancellingInvite'
            : main.pending === 'host.refreshHomeAddress' ? 'connection.host.refreshingHomeAddress' : main.pending === 'host.replaceFailed' ? 'connection.host.replacingFailed' : main.pending === 'host.retryPolicyRenewal' ? 'connection.host.renewingPolicy' : 'connection.host.recoveringInvite')}</Notice>}
          {mainOutcome?.result && <Notice tone="attention" announce>{mainOutcome.command === 'host.refreshHomeAddress'
            && state.kind === 'ready' && freshMatches && fresh?.addressState === 'current' && fresh.setup === 'ready'
            ? t('connection.host.refreshCurrent') : t('connection.client.resultUnknown', { action: t(ACTION_LABEL[mainOutcome.command]) })}</Notice>}
          {mainOutcome && mainFailureView && <OutcomeNotice testId="connection-host-main-outcome"
            view={{ ...mainFailureView, retry: false, checkAgain: !mainControls }}
            params={{ action: t(ACTION_LABEL[mainOutcome.command]), name: '' }} onCheckAgain={checkAgain} />}
          {cleanupMessage && <Notice tone="attention" testId="connection-host-cleanup">{t(cleanupMessage)}</Notice>}
          {confirm && (
            <Notice tone="danger" testId="connection-host-confirm">
              <p className="font-semibold">
                {t(confirm.command === 'host.turnOff' ? 'connection.host.hConfirmTurnOffTitle' : 'connection.host.hConfirmRevokeTitle', { name: confirm.name ?? '' })}
              </p>
              <p className="mt-1">{t(confirm.command === 'host.turnOff' ? 'connection.host.hConfirmTurnOff' : 'connection.host.hConfirmRevoke')}</p>
              <div className="mt-2 flex flex-wrap gap-2">
                <Button
                  ref={confirmCancelRef}
                  size="sm"
                  variant="outline"
                  className={WRAP}
                  onClick={() => {
                    setConfirm(null);
                    requestAnimationFrame(() => openerRef.current?.focus());
                  }}
                >
                  {t('connection.host.confirmCancel')}
                </Button>
                <Button
                  size="sm"
                  variant="destructiveOutline"
                  className={WRAP}
                  aria-disabled={busy || undefined}
                  data-command={`confirm:${confirm.command}`}
                  onClick={() => void run(confirm.command, confirm.name)}
                >
                  {t(confirm.command === 'host.turnOff' ? 'connection.host.hTurnOff' : 'connection.host.hRevokeThis')}
                </Button>
              </div>
              <p className="mt-2 text-xs">{t('connection.client.systemAsks')}</p>
            </Notice>
          )}
          {view.invite === 'issued' && (
            <Notice tone="progress">
              {snapshot.expiresAt && <p>{t('connection.client.inviteExpiresAt', { time: formatTime(snapshot.expiresAt, locale) })}</p>}
              <p className="mt-1 text-xs">{t('connection.host.hInviteNoCancel')}</p>
            </Notice>
          )}
          {view.inviteNotice && !main.partialActive && <Notice tone="attention">{t(view.inviteNotice)}</Notice>}
          {view.invite === 'expired' && <Notice tone="attention">{t('connection.host.hInviteExpired')}</Notice>}
          {view.invite === 'used' && <Notice tone="neutral">{t('connection.host.hInviteUsed')}</Notice>}
          {!confirm && (view.enable || view.approve || view.createInvite || view.checkAgain || view.cancelInvite || view.retryPolicyRenewal || view.recoverInvite || view.replaceFailed) && (
            <>
              <Actions>
                {view.enable && button('host.enable', t('connection.host.hTurnOn'), { variant: 'default' })}
                {view.approve && button('host.approveDevice', t('connection.host.hApprove'), { variant: 'default', name: view.requester, ariaName: view.requester ?? undefined })}
                {view.approve && button('host.rejectDevice', t('connection.host.hReject'), { variant: 'destructiveOutline', name: view.requester, ariaName: view.requester ?? undefined })}
                {view.createInvite && button('host.createInvite', t('connection.host.hAddDevice'), { variant: 'default' })}
                {view.checkAgain && !mainControls && (
                  <Button size="sm" variant="outline" className={WRAP} onClick={checkAgain}>
                    {t('connection.client.checkAgain')}
                  </Button>
                )}
              </Actions>
              {(view.enable || view.approve || view.createInvite || view.cancelInvite || view.retryPolicyRenewal || view.recoverInvite || view.replaceFailed) && <Hint>{t('connection.client.systemAsks')}</Hint>}
              {view.recoverInvite && main.partialActive && <Hint>{t('connection.host.recoveryAuthorization')}</Hint>}
            </>
          )}
          {view.hints.map((hint) => (
            <Hint key={hint}>{t(hint)}</Hint>
          ))}
          {view.manage && (
            <div className="space-y-2" data-testid="connection-host-devices">
              <h4 className="text-sm font-semibold">{t('connection.host.hDevicesTitle')}</h4>
              {snapshot.devices === null ? (
                <Notice tone="attention">{t('connection.host.hDevicesUnknown')}</Notice>
              ) : snapshot.devices.length === 0 ? (
                <p className="text-sm">{t('connection.host.hDevicesEmpty')}</p>
              ) : (
                <>
                  {/* Labels are not identities and can repeat: rows carry no actions. */}
                  <ul className="space-y-1 text-sm">
                    {snapshot.devices.map((device, index) => (
                      <li key={index} className="break-words">
                        {device.label}
                      </li>
                    ))}
                  </ul>
                  <Hint>{t('connection.host.hDevicesHint')}</Hint>
                  <p className="text-sm break-words">
                    <span className="text-text-secondary">{t('connection.host.hSelectedDevice')}: </span>
                    <strong>{snapshot.selected?.label ?? t('connection.host.hNoneSelected')}</strong>
                  </p>
                  {!confirm && (
                    <Actions>
                      {button('host.nextDevice', t(snapshot.selected ? 'connection.host.hNextDevice' : 'connection.host.hSelectDevice'))}
                      {snapshot.selected &&
                        button('host.revokeDevice', t('connection.host.hRevokeSelected'), {
                          variant: 'destructiveOutline',
                          name: snapshot.selected.label,
                          ariaName: snapshot.selected.label,
                        })}
                    </Actions>
                  )}
                </>
              )}
            </div>
          )}
          {view.turnOff && !confirm && <Actions>{button('host.turnOff', t('connection.host.hTurnOff'), { variant: 'destructiveOutline' })}</Actions>}
          <Hint>{t('connection.host.hNativeNote')}</Hint>
        </div>
      )}
    </Section>
  );
}
