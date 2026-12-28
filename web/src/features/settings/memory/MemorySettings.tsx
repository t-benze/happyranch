import { ArrowRight, Check } from 'lucide-react';
import { useCallback, useId, useLayoutEffect, useRef, useState } from 'react';
import { TONE_CLASS } from '@/design-system/patterns/semanticTone';
import { Badge } from '@/design-system/primitives/Badge';
import { Button } from '@/design-system/primitives/Button';
import { Card } from '@/design-system/primitives/Card';
import { Dialog, DialogContent, DialogTitle } from '@/design-system/primitives/Dialog';
import { useTranslation } from '@/hooks/i18n';
import { ApiError, identities, settings } from '@/lib/api';
import type { MessageKey } from '@/lib/i18n';
import { useRemoteHost } from '@/lib/remotePolicy';
import { MemoryConnectionForm } from './MemoryConnectionForm';
import { action, agentLabel, Destination, Policy, row, Sharing, stack, warning, type Save, type Workspace } from './Sharing';
import { denied, fitsRequest, recovery } from './connection';

type Props = { owner: boolean; available: boolean; slug: string | null };
type Modal = 'scope' | 'add' | 'disable' | { remove: string };
type Page = 'loading' | 'denied' | 'unavailable' | (Workspace & { activeIds: ReadonlySet<string> | null });

function readable(status: settings.MemoryConnectionStatus): boolean {
  if (typeof status?.revision !== 'string' || !status.revision.trim()) return false;
  if (status.issue === 'storage_unavailable') return true; // Only full revocation is possible.
  return status.issue === null && Array.isArray(status.agents) &&
    status.enabled === !!status.connection && status.enabled === (status.agents.length > 0);
}

// The host supplies resolved context. Only the local owner endpoint can
// establish the current revision. Never reuse a previously rendered snapshot.
export function MemorySettings({ owner, available, slug }: Props): JSX.Element {
  const { t } = useTranslation();
  const remote = useRemoteHost();
  if (owner !== true || available !== true || !slug?.trim() || remote !== null) {
    return <p role="alert">{t('settings.memory.access')}</p>;
  }
  return <OwnerPanel key={slug} slug={slug} />;
}

function OwnerPanel({ slug }: { slug: string }): JSX.Element {
  const { t } = useTranslation();
  const id = useId();
  const [page, setPage] = useState<Page>('loading');
  const [notice, setNotice] = useState<MessageKey | null>(null);
  const [editing, setEditing] = useState(false);
  const [modal, setModal] = useState<Modal | null>(null);
  const [saving, setSaving] = useState(false);
  const opener = useRef<HTMLButtonElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const returnToSetup = useRef(false);
  const dialogTrigger = useRef<HTMLElement | null>(null);
  const current = useRef<AbortController | null>(null);
  const writing = useRef(false);

  function resetView() {
    current.current?.abort();
    current.current = null;
    writing.current = false;
    setEditing(false);
    setModal(null);
    setSaving(false);
    setPage('loading');
    setNotice(null);
  }

  const load = useCallback(async (message: MessageKey | null = null) => {
    resetView();
    setNotice(message);
    if (message === 'settings.memory.access') {
      setPage('denied');
      return;
    }
    const controller = new AbortController();
    current.current = controller;
    const { signal } = controller;
    try {
      const status = await settings.getMemoryConnection(slug);
      if (signal.aborted) return;
      if (!readable(status)) {
        setPage('unavailable');
        return;
      }
      const names = new Map<string, string>();
      const activeIds = new Set<string>();
      if (!status.issue) {
        let roster;
        try {
          roster = await identities.listIdentities(slug, signal);
        } catch (error) {
          // Only a roster server error can fall back to this load's owner status.
          if (signal.aborted) return;
          if (!(error instanceof ApiError) || error.status !== 500 || denied(error)) throw error;
          setPage({ slug, status, names, activeIds: null });
          return;
        }
        if (signal.aborted) return;
        for (const agent of roster.identities) {
          if (agent.kind !== 'agent' || agent.lifecycle !== 'active') continue;
          activeIds.add(agent.canonical_id);
          if (agent.naming_status === 'ready' && agent.addressable_name) {
            names.set(agent.canonical_id, agent.addressable_name);
          }
        }
      }
      setPage({ slug, status, names, activeIds });
    } catch (error) {
      if (!signal.aborted) setPage(denied(error) ? 'denied' : 'unavailable');
    }
  }, [slug]);

  useLayoutEffect(() => {
    void load();
    function resume(event: PageTransitionEvent) {
      if (event.persisted) void load();
    }
    window.addEventListener('pagehide', resetView);
    window.addEventListener('pageshow', resume);
    return () => {
      current.current?.abort();
      window.removeEventListener('pagehide', resetView);
      window.removeEventListener('pageshow', resume);
    };
  }, [load]);

  useLayoutEffect(() => {
    if (returnToSetup.current && !editing) {
      returnToSetup.current = false;
      opener.current?.focus();
    } else if (notice && page !== 'loading') {
      heading.current?.focus();
    }
  }, [editing, notice, page]);

  const save: Save = async send => {
    const owner = current.current;
    if (!owner || owner.signal.aborted || writing.current || typeof page === 'string') return;
    writing.current = true;
    setSaving(true);
    try {
      const status = await send();
      if (owner.signal.aborted) return;
      if (!readable(status) || status.issue || status.revision === page.status.revision) {
        void load('settings.memory.uncertain');
        return;
      }
      setPage({ ...page, status });
      setEditing(false);
      setModal(null);
      setNotice(status.enabled ? 'settings.memory.saved' : 'settings.memory.disabled');
      writing.current = false;
      setSaving(false);
    } catch (error) {
      // The replace may have succeeded even if its response was lost.
      if (!owner.signal.aborted) void load(recovery(error) ?? 'settings.memory.uncertain');
    }
  };

  if (page === 'denied') return <p role="alert">{t('settings.memory.access')}</p>;
  const status = typeof page === 'string' ? null : page.status;
  const enabled = status?.enabled;
  const success = notice === 'settings.memory.saved' || notice === 'settings.memory.disabled';
  const refresh = (
    <Button type="button" className={action} variant="outline" onClick={() => void load()}>
      {t('settings.memory.refresh')}
    </Button>
  );

  function open(trigger: HTMLButtonElement, value: Modal) {
    dialogTrigger.current = trigger;
    setNotice(null);
    setModal(value);
  }

  return (
    <div className="@container min-w-0">
      <Card as="section" aria-labelledby={id}
        className={`${stack} text-text-primary p-3.75 text-sm wrap-anywhere shadow-none! @md:p-5`}
        onKeyDownCapture={event => {
          if (event.key === 'Enter' && event.repeat) event.preventDefault();
        }}>
        <div className="flex items-start justify-between gap-2">
          <h3 ref={heading} id={id} tabIndex={-1} className="font-display text-xl leading-6.5 font-medium outline-none">
            {t('settings.memory.feature')}
          </h3>
          {status && !status.issue && (
            <Badge toneClass={TONE_CLASS[enabled ? 'positive' : 'neutral']}
              className={`shrink-0 gap-1.25 border px-2.5 py-0.75 ${enabled ? 'border-accent-soft' : 'bg-surface-canvas text-text-primary'}`}>
              {t(enabled ? 'settings.memory.on' : 'settings.memory.off')}
            </Badge>
          )}
        </div>
        {notice && (success ? (
          <p role="status" className="text-accent-text flex items-start gap-2 font-semibold">
            <Check aria-hidden="true" className="mt-0.5 size-4 shrink-0" />{t(notice)}
          </p>
        ) : <p role="alert" className="bg-danger-soft rounded-md px-3.5 py-3">{t(notice)}</p>)}
        {page === 'loading' ? <p role="status">{t('settings.memory.loading')}</p> :
          page === 'unavailable' ? <>
            <p role="alert">{t('settings.memory.unavailable')}</p>
            <div>{refresh}</div>
          </> : editing ? (
            <MemoryConnectionForm workspace={page} save={save} saving={saving} recover={load}
              onCancel={() => {
                returnToSetup.current = true;
                setEditing(false);
              }} />
          ) : (
            <>
              {page.status.issue ? (
                <>
                  <p role="alert" className={warning}>{t('settings.memory.locked')}</p>
                  <div>{refresh}</div>
                </>
              ) : (
                <>
                  {page.status.connection ? <Destination selection={page.status.connection} /> : (
                    <>
                      <p className="text-text-secondary">{t('settings.memory.intro')}</p>
                      <p className="text-text-secondary">{t('settings.memory.separate')}</p>
                    </>
                  )}
                  {page.activeIds === null ? (
                    <p role="alert" className={warning}>{t('settings.memory.rosterUnavailable')}</p>
                  ) : !page.names.size && (!enabled || !page.activeIds.size) && (
                    <p role="status">{t('settings.memory.empty')}</p>
                  )}
                  <div className={row}>
                    {page.names.size > 0 && (
                      <Button type="button" ref={opener} className={`${action} ${enabled ? 'text-accent-text' : 'w-full @md:w-auto'}`}
                        variant={enabled ? 'ghost' : 'default'}
                        onClick={() => { setNotice(null); setEditing(true); }}>
                        {t(enabled ? 'settings.memory.switch' : 'settings.memory.setup')}
                        {!enabled && <ArrowRight aria-hidden="true" />}
                      </Button>
                    )}
                    {!enabled && <small className="text-text-secondary text-xs">{t('settings.memory.optional')}</small>}
                    {enabled && (
                      <>
                        <Button type="button" variant="ghost" className={`${action} text-accent-text`}
                          aria-haspopup="dialog" onClick={event => open(event.currentTarget, 'scope')}>{t('settings.memory.scope')}</Button>
                        {page.names.size > page.status.agents.length && page.status.agents.every(agent => page.names.has(agent)) && (
                          <Button type="button" variant="outline" size="sm" aria-haspopup="dialog" onClick={event => open(event.currentTarget, 'add')}>
                            {t('settings.memory.add')}
                          </Button>
                        )}
                      </>
                    )}
                    {refresh}
                  </div>
                  {page.status.agents.map(agent => (
                    <div key={agent} className="border-border-default flex flex-wrap items-center justify-between gap-2 border-t pt-4">
                      <code className="min-w-0 text-xs leading-4.5 font-medium">
                        {agentLabel(page.names, agent)}
                      </code>
                      {page.activeIds && !page.activeIds.has(agent) && <span>{t('settings.memory.former')}</span>}
                      <Button type="button" variant="ghost" className="text-feedback-danger" aria-haspopup="dialog"
                        aria-label={t('settings.memory.removeLabel', { agent: agentLabel(page.names, agent) })}
                        onClick={event => open(event.currentTarget, { remove: agent })}>{t('settings.memory.remove')}</Button>
                      {page.activeIds?.has(agent) && !page.names.has(agent) && (
                        <span className="text-text-secondary">{t('settings.memory.nameUnavailable')}</span>
                      )}
                    </div>
                  ))}
                </>
              )}
              {(enabled || page.status.issue) && (
                <div className="border-border-default flex justify-end border-t pt-4">
                  <Button type="button" className="text-feedback-danger" variant="ghost"
                    aria-haspopup="dialog" onClick={event => open(event.currentTarget, 'disable')}>{t('settings.memory.disable')}</Button>
                </div>
              )}
              {modal && <Confirmation workspace={page} modal={modal} busy={saving} save={save}
                close={() => setModal(null)} restore={() => {
                  if (!writing.current) dialogTrigger.current?.focus();
                }} />}
            </>
          )}
      </Card>
    </div>
  );
}

function Confirmation({ workspace, modal, busy, save, close, restore }: {
  workspace: Workspace;
  modal: Modal;
  busy: boolean;
  save: Save;
  close: () => void;
  restore: () => void;
}): JSX.Element {
  const { t } = useTranslation();
  const { slug, status: { agents, revision, connection }, names } = workspace;
  const agent = typeof modal === 'object' ? modal.remove : null;
  const title = agent ? t('settings.memory.removeTitle', { agent: agentLabel(names, agent) }) :
    t(modal === 'scope' ? 'settings.memory.sharing' : modal === 'add' ? 'settings.memory.add' : 'settings.memory.disableTitle');
  const titleRef = useRef<HTMLHeadingElement>(null);
  return (
    <Dialog open onOpenChange={open => { if (!open && !busy) close(); }}>
      <DialogContent aria-describedby={undefined} closeLabel={t('settings.memory.closeDialog')}
        onOpenAutoFocus={event => { event.preventDefault(); titleRef.current?.focus(); }}
        onCloseAutoFocus={event => { event.preventDefault(); restore(); }}
        className="@container bg-surface-raised text-text-primary block max-w-125 shadow-pasture! p-4.5 text-sm wrap-anywhere sm:p-5.5">
        <DialogTitle ref={titleRef} tabIndex={-1} className="font-display mb-4 flex min-h-8.5 items-center pr-10.5 outline-none">
          <span className="text-h1 font-medium">{title}</span>
        </DialogTitle>
        {modal === 'add' && connection ? (
          <Sharing workspace={workspace} selection={connection} adding busy={busy} onCancel={close}
            submit={selected => {
              const body = { revision, agents: selected };
              if (!fitsRequest(body)) return false;
              save(() => settings.changeMemoryAgents(slug, body));
              return true;
            }} />
        ) : modal === 'scope' && connection ? (
          <div className={stack}>
            <div className={warning}>
              <Destination selection={connection} />
              <p>{t('settings.memory.selected', { agents: agents.map(id => agentLabel(names, id)).join(', ') })}</p>
              <p>{t('settings.memory.cost')}</p>
            </div>
            <Policy />
          </div>
        ) : (
          <div className={stack}>
            <p className="text-text-secondary">
              {agent ? t(agents.length === 1 ? 'settings.memory.last' : 'settings.memory.only') :
                t('settings.memory.all', { slug })}
            </p>
            <p className={warning}>{t('settings.memory.stop')}</p>
            <p className="text-text-secondary">{t('settings.memory.again')}</p>
            <div className={row}>
              <Button type="button" variant="outline" className={action} onClick={close} disabled={busy}>
                {t('common.cancel')}
              </Button>
              <Button type="button" variant="destructive" className={action} aria-busy={busy} aria-disabled={busy}
                onClick={() => save(() => agent
                  ? settings.removeMemoryAgent(slug, { revision, agent })
                  : settings.disableMemoryConnection(slug, { revision }))}>
                {t(busy ? 'settings.memory.saving' : agent ? 'settings.memory.removeAction' : 'settings.memory.disable')}
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
