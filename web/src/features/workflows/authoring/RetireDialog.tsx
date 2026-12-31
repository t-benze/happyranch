/**
 * Delete (org workflow) / Remove from organization (Coding) — THR-424 v4 P5b.
 *
 * Shown only when the server's `actions` include 'retire' (founder-only). The flow and its
 * safety model live in `useRetire` (hooks.ts) and `WorkflowDrafts.retire`: one send with the
 * claim stored first, Check status reads only the original operation, and the editor lock is
 * held while the Delete dialog is open so a tab where another tab edits the workflow can't delete it
 * (Check status from a banner or recovery row is check-only and takes no lock).
 */
import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Trash2 } from 'lucide-react';
import { Button } from '@/design-system/primitives/Button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/design-system/primitives/Dialog';
import { useTranslation } from '@/hooks/i18n';
import type { MessageKey } from '@/lib/i18n';
import type { RetireClaim } from '@/lib/workflowDrafts';
import { PageTitle } from '@/design-system/patterns/PageTitle';
import { retireOperation, retireSettled, retireTargetOf, useRetire, type RetireFlow } from './hooks';
import { Banner, Tag, useWorkflowName } from './parts';
import { Breadcrumbs } from './Breadcrumbs';

/**
 * Detail-page action (text button) or list-row action (icon button named for the workflow).
 * `claim`: the unresolved Delete of this workflow the page displays. Then the button is check-only,
 * like the banner: it binds that claim at click time, before anything awaits, so a peer tab settling
 * it meanwhile can never turn the click into a fresh confirmation or a second key.
 */
export function RetireButton({ flow, preset, name, icon = false, claim }: { flow: RetireFlow; preset: boolean; name: string; icon?: boolean; claim?: RetireClaim }): JSX.Element {
  const { t } = useTranslation();
  const opening = flow.phase.kind === 'opening';
  const activate = () => { if (claim) flow.inspect(claim); else void flow.open(); };
  if (icon) {
    // The keyed list flow can outlive its row. Track the actual button
    // on remount, and clear the reference whenever that row disappears.
    return <Button variant="ghost" size="icon" disabled={opening} aria-label={t(preset ? 'wfa.retire.removeNamed' : 'wfa.retire.deleteNamed', { name })}
      ref={node => { flow.opener.current = node; }} onClick={activate}><Trash2 aria-hidden="true" /></Button>;
  }
  return <Button variant="outline" disabled={opening} onClick={activate}>
    <Trash2 aria-hidden="true" />{t(preset ? 'wfa.retire.remove' : 'wfa.retire.delete')}</Button>;
}

/** An unresolved Delete from this browser (for example after a reload): Check status is the only way on.
 * Its button is check-only (`flow.inspect`): it binds the claim shown here at click time, before
 * anything awaits, and never reaches the confirmation, even if another tab settles the claim meanwhile. */
export function PendingRetireBanner({ flow, claim }: { flow: RetireFlow; claim?: RetireClaim }): JSX.Element {
  const { t } = useTranslation();
  return <Banner tone="warn" role="status" action={<Button variant="outline" size="sm" onClick={() => flow.inspect(claim)}>{t('wfa.retire.check')}</Button>}>
    <strong>{t('wfa.retire.pendingTitle')}</strong> {t('wfa.retire.pendingBody')}</Banner>;
}

const NOT_SENT: Record<string, MessageKey> = {
  workflow_storage_unavailable: 'wfa.retire.storage', workflow_storage_unverified: 'wfa.retire.storage',
  workflow_local_changes_lost: 'wfa.storage.lost', workflow_draft_locked: 'wfa.retire.locked',
  workflow_setup_pending: 'wfa.retire.setupPending', workflow_retire_unavailable: 'wfa.retire.unavailable',
  workflow_retire_changed: 'wfa.retire.changed', workflow_retire_pending: 'wfa.retire.alreadyPending',
};

const REFUSED: Record<string, MessageKey> = {
  base_version_stale: 'wfa.retire.stale', retired: 'wfa.retire.retired',
  preset_read_only: 'wfa.retire.readOnly', workflow_not_found: 'wfa.notFound',
  invalid_request: 'wfa.retire.invalid', request_too_large: 'wfa.retire.large',
  org_secret_content_refused: 'wfa.retire.secret', store_unavailable: 'wfa.retire.storeUnavailable',
  remote_read_only: 'wfa.retire.remote',
  too_many_requests: 'nativeNotice.throttled.title', busy: 'nativeNotice.busy.title',
  no_target: 'recovery.noTarget.title', target_starting: 'recovery.targetStarting.title',
  target_unreachable: 'recovery.targetUnreachable.title', incompatible: 'recovery.incompatible.unknown.title',
  target_changed: 'recovery.targetChanged.title',
};

export function RetireDialog({ flow, preset, name, slug, canConfirm = true }: {
  flow: RetireFlow; preset: boolean; name: string; slug: string; canConfirm?: boolean;
}): JSX.Element {
  const { t } = useTranslation();
  const { phase } = flow;
  const open = phase.kind !== 'closed' && phase.kind !== 'opening';
  // List rows can replace the original opener with its current equivalent.
  const { opener } = flow;
  const inFlight = phase.kind === 'sending' || (phase.kind === 'uncertain' && phase.lookup === 'checking');
  const title = t(phase.kind === 'uncertain' ? 'wfa.retire.uncertainTitle' : preset ? 'wfa.retire.titlePreset' : 'wfa.retire.title', { name });
  const listPath = `/orgs/${slug}/workflows`;
  const done = <Button variant="outline" onClick={flow.close}>{t('wfa.retire.close')}</Button>;
  return <Dialog open={open} onOpenChange={next => { if (!next) flow.close(); }}>
    <DialogContent closeLabel={t('common.close')}
      onEscapeKeyDown={e => { if (inFlight) e.preventDefault(); }} onInteractOutside={e => { if (inFlight) e.preventDefault(); }}
      onCloseAutoFocus={e => { if (opener.current?.isConnected) { e.preventDefault(); const el = opener.current; requestAnimationFrame(() => el.focus()); } }}>
      <DialogHeader>
        <DialogTitle className="wrap-anywhere">{title}</DialogTitle>
        <DialogDescription asChild>
          <div className="grid gap-2 text-sm">
            {(phase.kind === 'confirm' || phase.kind === 'sending') && <>
              <p>{t(preset ? 'wfa.retire.bodyPreset' : 'wfa.retire.body')}</p>
              {phase.kind === 'confirm' && phase.unsaved && <p className="text-text-primary font-medium">{t('wfa.retire.unsaved')}</p>}
            </>}
            {phase.kind === 'busy' && <p>{t('wfa.retire.busy')}</p>}
            {phase.kind === 'uncertain' && <>
              <p>{t('wfa.retire.uncertainBody')}</p>
              {phase.lookup === 'checking' && <p role="status">{t('wfa.retire.checking')}</p>}
              {phase.lookup === 'absent' && <p role="status">{t('wfa.checkAbsent')}</p>}
              {phase.lookup === 'error' && <p role="alert">{t('wfa.retire.checkError')} <span className="font-mono text-xs">{phase.detail}</span></p>}
            </>}
            {phase.kind === 'refused' && <p role="alert">{t(REFUSED[phase.code] ?? 'wfa.retire.refused')} <span className="font-mono text-xs">{phase.code}</span></p>}
            {phase.kind === 'notSent' && <p role="alert">{t(NOT_SENT[phase.code] ?? 'wfa.retire.notSent')} <span className="font-mono text-xs">{phase.code}</span></p>}
          </div>
        </DialogDescription>
      </DialogHeader>
      <DialogFooter>
        {(phase.kind === 'confirm' || phase.kind === 'sending') && <>
          <Button variant="outline" disabled={inFlight} onClick={flow.close}>{t('wfa.cancel')}</Button>
          <Button variant="destructive" loading={inFlight} disabled={inFlight || !canConfirm} onClick={() => void flow.confirm()}>
            {t(inFlight ? 'wfa.retire.sending' : preset ? 'wfa.retire.remove' : 'wfa.retire.confirm')}</Button>
        </>}
        {phase.kind === 'uncertain' && <>
          <Button variant="outline" disabled={inFlight} onClick={flow.close}>{t('wfa.retire.close')}</Button>
          <Button loading={inFlight} disabled={inFlight} onClick={() => void flow.check()}>{t('wfa.retire.check')}</Button>
        </>}
        {phase.kind === 'refused' && phase.code === 'base_version_stale' && <Button asChild variant="outline"><Link to={listPath} onClick={flow.close}>{t('wfa.backToList')}</Link></Button>}
        {(phase.kind === 'busy' || phase.kind === 'notSent' || phase.kind === 'refused') && done}
      </DialogFooter>
    </DialogContent>
  </Dialog>;
}

/** The name a Delete claim recorded (display only); Coding shows its product name. */
function useClaimName(): (c: RetireClaim) => string {
  const { t } = useTranslation();
  const name = useWorkflowName();
  return c => {
    const { identity, origin } = retireTargetOf(c);
    return name({ identity, origin, name: c.name ?? '' }) || t('wfa.untitledWorkflow');
  };
}

/**
 * Unresolved Deletes from this browser whose workflow the list no longer shows. A committed Delete
 * hides the workflow from the list and detail, but absence never proves it: each one offers only
 * Check status, which reads its persisted original request.
 */
export function UnlistedRetires({ slug, claims }: { slug: string; claims: readonly RetireClaim[] }): JSX.Element | null {
  const { t } = useTranslation();
  // Keep the open flow mounted through journal release. Only current claims
  // contribute a pending row. The dialog itself is portaled outside the panel.
  const [inspecting, setInspecting] = useState<RetireClaim | null>(null);
  const active = inspecting && retireOperation(slug, inspecting);
  const retained = inspecting && !retireSettled(slug, inspecting)
    && !claims.some(c => retireOperation(slug, c) === active) ? inspecting : null;
  if (!claims.length && !retained) return null;
  const flows = retained ? [...claims, retained] : claims;
  return <section hidden={!claims.length} aria-labelledby="wf-unlisted-retires" className="border-attention/35 bg-attention-soft mb-4 rounded-lg border px-4 py-3.5">
    <h2 id="wf-unlisted-retires" className="text-text-primary text-body-sm font-semibold">{t('wfa.retire.unlistedTitle', { count: claims.length })}</h2>
    <p className="text-text-secondary mt-0.5 text-caption">{t('wfa.retire.unlistedBody')}</p>
    <ul className="mt-2 grid gap-1.5">{flows.map(c => <UnlistedRetire key={retireOperation(slug, c)} slug={slug} claim={c}
      pending={c !== retained} inspecting={retireOperation(slug, c) === active} setInspecting={setInspecting} />)}</ul>
  </section>;
}

function UnlistedRetire({ slug, claim, pending, inspecting, setInspecting }: {
  slug: string; claim: RetireClaim; pending: boolean; inspecting: boolean; setInspecting: (claim: RetireClaim | null) => void;
}): JSX.Element {
  const { t } = useTranslation();
  const name = useClaimName()(claim);
  const target = retireTargetOf(claim);
  const flow = useRetire(slug, target, name, claim);
  const preset = target.origin === 'release';
  useEffect(() => {
    if (inspecting && flow.phase.kind === 'closed') setInspecting(null);
  }, [inspecting, flow.phase.kind, setInspecting]);
  return <>
    {pending && <li className="flex flex-wrap items-center gap-x-2.5 gap-y-1">
      <span className="text-text-primary text-sm font-semibold wrap-anywhere">{name}</span>
      <Tag tone="danger">{t('wfa.retire.pendingTag')}</Tag>
      <Button variant="outline" size="sm" aria-label={t('wfa.retire.checkNamed', { name })}
        onClick={() => { setInspecting(claim); flow.inspect(claim); }}>{t('wfa.retire.check')}</Button>
    </li>}
    <RetireDialog flow={flow} preset={preset} name={name} slug={slug} />
  </>;
}

/** A detail URL that reads 404 while this browser holds an unresolved Delete of that definition. */
export function RetireRecoveryDetail({ slug, claim }: { slug: string; claim: RetireClaim }): JSX.Element {
  const { t } = useTranslation();
  const name = useClaimName()(claim);
  const target = retireTargetOf(claim);
  const flow = useRetire(slug, target, name, claim);
  return <div className="max-w-290">
    <Breadcrumbs current={name} />
    <PageTitle className="mt-2.5 mb-5 sm:items-end" title={<span className="wrap-anywhere">{name}</span>} lede={t('wfa.retire.unavailableBody')} />
    <PendingRetireBanner flow={flow} claim={claim} />
    <RetireDialog flow={flow} preset={target.origin === 'release'} name={name} slug={slug} />
  </div>;
}
