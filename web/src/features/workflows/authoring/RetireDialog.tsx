/**
 * Delete (org workflow) / Remove from organization (Coding) — THR-424 v4 P5b.
 *
 * Shown only when the server's `actions` include 'retire' (founder-only). The flow and its
 * safety model live in `useRetire` (hooks.ts) and `WorkflowDrafts.retire`: one send with the
 * claim stored first, Check status reads only the original operation, and the editor lock is
 * held while the dialog is open so a tab where another tab edits the workflow can't delete it.
 */
import { Link } from 'react-router-dom';
import { Trash2 } from 'lucide-react';
import { Button } from '@/design-system/primitives/Button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/design-system/primitives/Dialog';
import { useTranslation } from '@/hooks/i18n';
import type { MessageKey } from '@/lib/i18n';
import type { RetireFlow } from './hooks';
import { Banner } from './parts';

/** Detail-page action (text button) or list-row action (icon button named for the workflow). */
export function RetireButton({ flow, preset, name, icon = false }: { flow: RetireFlow; preset: boolean; name: string; icon?: boolean }): JSX.Element {
  const { t } = useTranslation();
  const opening = flow.phase.kind === 'opening';
  if (icon) {
    return <Button variant="ghost" size="icon" disabled={opening} aria-label={t(preset ? 'wfa.retire.removeNamed' : 'wfa.retire.deleteNamed', { name })}
      onClick={() => void flow.open()}><Trash2 aria-hidden="true" /></Button>;
  }
  return <Button variant="outline" disabled={opening} onClick={() => void flow.open()}>
    <Trash2 aria-hidden="true" />{t(preset ? 'wfa.retire.remove' : 'wfa.retire.delete')}</Button>;
}

/** An unresolved Delete from this browser (for example after a reload): Check status is the only way on. */
export function PendingRetireBanner({ flow }: { flow: RetireFlow }): JSX.Element {
  const { t } = useTranslation();
  return <Banner tone="warn" role="status" action={<Button variant="outline" size="sm" onClick={() => void flow.open()}>{t('wfa.retire.check')}</Button>}>
    <strong>{t('wfa.retire.pendingTitle')}</strong> {t('wfa.retire.pendingBody')}</Banner>;
}

const NOT_SENT: Record<string, MessageKey> = {
  workflow_storage_unavailable: 'wfa.retire.storage', workflow_storage_unverified: 'wfa.retire.storage',
  workflow_local_changes_lost: 'wfa.storage.lost', workflow_draft_locked: 'wfa.retire.locked',
};

export function RetireDialog({ flow, preset, name, slug }: { flow: RetireFlow; preset: boolean; name: string; slug: string }): JSX.Element {
  const { t } = useTranslation();
  const { phase } = flow;
  const open = phase.kind !== 'closed' && phase.kind !== 'opening';
  // Focus returns to the control that opened the dialog (captured by `flow.open`).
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
            {phase.kind === 'refused' && <p role="alert">{t(phase.code === 'base_version_stale' ? 'wfa.retire.stale' : 'wfa.retire.refused')} <span className="font-mono text-xs">{phase.code}</span></p>}
            {phase.kind === 'notSent' && <p role="alert">{t(NOT_SENT[phase.code] ?? 'wfa.retire.notSent')} <span className="font-mono text-xs">{phase.code}</span></p>}
          </div>
        </DialogDescription>
      </DialogHeader>
      <DialogFooter>
        {(phase.kind === 'confirm' || phase.kind === 'sending') && <>
          <Button variant="outline" disabled={inFlight} onClick={flow.close}>{t('wfa.cancel')}</Button>
          <Button variant="destructive" loading={inFlight} disabled={inFlight} onClick={() => void flow.confirm()}>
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
