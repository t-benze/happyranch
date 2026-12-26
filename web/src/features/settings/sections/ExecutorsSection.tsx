/**
 * ExecutorsSection — the Settings ▸ Executors MANAGEMENT surface (THR-107 S3).
 *
 * Registered-list-first (Step-0 §6, founder-ratified). The panel leads with the
 * registered binary list (ExecutorBinariesSection — per-kind path + validity),
 * which is the "what's already registered" management view onboarding lacks.
 * Below it a SINGLE "Connect a CLI" entry opens the shared, chrome-free connect
 * flow INLINE on the same panel — mode toggle (built-in ↔ custom) → scoped-token
 * mint → copy-paste prompt → live GET /health/prereqs poll → connected card —
 * then collapses back to the refreshed list. Inline (not modal): the WaitingBody
 * is tall and the user leaves the browser to paste into a terminal, so the poll
 * must stay mounted (Step-0 §6-3).
 *
 * ONE implementation, no fork: the built-in/custom split is a parameter of the
 * shared ConnectFlow (S1), not a second code path. Built-in connect mints a
 * RUNTIME binary token → POST /executors/runtime/register-binary; custom mints a
 * RUNTIME profile token → POST /executors/runtime/register. Connected state
 * comes ONLY from the /health/prereqs poll — no invented status (honesty fence,
 * THR-061 §D). The shared CustomConnect keeps the BUILTINS / NAME_RE
 * name-collision guard verbatim.
 *
 * Manual absolute-path entry is NOT removed — it is DEMOTED to a per-row
 * "Advanced: enter path manually" disclosure inside ExecutorBinariesSection (a
 * genuine management convenience: fast re-point of a moved binary; Step-0 §6-4).
 *
 * OUT OF SCOPE for S3 (Step-0 Q1): there is no backend route to list/remove
 * custom profiles today — that lands in S4. This surface does NOT synthesise a
 * throwaway custom-profiles list.
 */
import { Link } from 'react-router-dom';
import { useState } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { ArrowLeft, Plug } from 'lucide-react';
import { Button } from '@/design-system/primitives/Button';
import { ConnectFlow } from '@/shared/connect/ConnectFlow';
import type { ConnectMode, ConnectSettingsScope } from '@/shared/connect/useRuntimeConnect';
import { RUNTIME_PROFILES_KEY } from '@/hooks/runtime-executors';
import { NotSentError } from '@/lib/api';
import { OwnerSaveNotice, useConfigOwner, useOwnerGate } from '@/shared/owners';
import { classifySaveError } from '@/lib/owners/ownerRegistry';
import { useTranslation } from '@/hooks/i18n';
import { useOrgSlugOptional } from '@/lib/orgSlug';
import { useRemoteHost } from '@/lib/remotePolicy';
import { RemoteReadOnlyNote } from '@/shared/remotePolicy/RemoteReadOnlyNote';
import { ExecutorBinariesSection } from './ExecutorBinariesSection';
import { CustomProfilesSection } from './CustomProfilesSection';
import type { SettingsScope } from '../useSettingsScope';

/** Connected-card subtitle for the Settings mount, keyed on the originating
 *  mode. The onboarding "manage your CLIs anytime from Settings" clause is
 *  dropped — it is circular on the Settings surface itself. */
function connectedSubtitleKey(
  via: ConnectMode,
): 'settings.executors.connected.custom' | 'settings.executors.connected.builtin' {
  return via === 'custom'
    ? 'settings.executors.connected.custom'
    : 'settings.executors.connected.builtin';
}

export function ExecutorsSection({ scope }: { scope?: SettingsScope } = {}): JSX.Element {
  const { t, render } = useTranslation();
  const scopeLabel = scope?.label;
  // Absolute, so the link also resolves inside the desktop Settings dialog,
  // whose document URL is the Main page, not this Settings route.
  const orgSlug = useOrgSlugOptional();
  // null = list; '' = new connect; a profile name = reconnect that existing
  // custom CLI (#701) through the same ConnectFlow.
  const [connecting, setConnecting] = useState<string | null>(null);
  const [nameDraft, setNameDraft] = useState('');
  const { requestOwnerTransition } = useOwnerGate();
  const transition = (destination: string, proceed: () => void) => {
    requestOwnerTransition({
      effect: 'changePage',
      destination,
      affects: owner => owner.org === (orgSlug ?? null) && owner.page === 'settings.executors',
      proceed,
    });
  };
  const openConnect = (name: string) => {
    if (scope?.canAct() === false) return;
    transition(name ? t('settings.executors.reconnect.heading', { name }) : t('settings.executors.connectCli'), () => {
      if (scope?.canAct() !== false) setConnecting(name);
    });
  };
  const connectedSubtitle = (via: ConnectMode): string => t(connectedSubtitleKey(via));
  const qc = useQueryClient();
  // S8-2b: on a remote Host the lists stay readable; register, remove and
  // Connect a CLI (registration + custom CLI commit/retry/forget) are
  // unavailable. Manual path probes also require a ready local target.
  const remoteHost = useRemoteHost();
  const connectOwner = useConfigOwner({
    page: 'settings.executors',
    subject: connecting || nameDraft || null,
    org: orgSlug ?? null,
    computer: scope?.runtime,
    dirty: nameDraft.trim() !== '',
    draft: nameDraft,
    onDiscard: () => setNameDraft(''),
  });
  const connectScope: ConnectSettingsScope | undefined = scope && {
    label: scope.label,
    generation: scope.generation,
    visit: scope.readVisit,
    canAct: scope.canAct,
    blocked: connectOwner.busy || connectOwner.saveRefused,
    nameDraft,
    setNameDraft,
    changeMode: (mode, proceed) => transition(t(mode === 'builtin' ? 'settings.executors.builtinMode' : 'settings.executors.customMode'), proceed),
    run: async (action) => {
      const generation = scope.generation;
      if (!generation || !scope.canAct() || connectOwner.isBusy() || connectOwner.saveRefused) throw new NotSentError();
      const result = await connectOwner.track(async () => {
        if (!scope.canAct()) throw new NotSentError();
        return action(generation);
      }, (error) => error instanceof NotSentError ? 'failed' : classifySaveError(error));
      if (!result.ok) throw result.error;
      return result.value;
    },
  };

  /** Collapse back to the list. Invalidate BOTH management queries so a connect
   *  (which registers via the runtime route, bypassing either mutation's own
   *  invalidation) is reflected immediately — the "refreshed list on connect"
   *  the design calls for. The custom-profiles query carries a 10s staleTime,
   *  so without this invalidation CustomProfilesSection remounts inside the
   *  stale window and reuses the pre-connect (often empty) payload — a custom
   *  CLI just connected would stay invisible until the cache lapsed. */
  const backToList = (): void => {
    transition(t('settings.executors.back'), () => {
      void qc.invalidateQueries({ queryKey: ['executor-binaries'] });
      void qc.invalidateQueries({ queryKey: RUNTIME_PROFILES_KEY });
      setConnecting(null);
    });
  };

  return (
    <section className="space-y-8" data-testid="executors-section">
      {remoteHost && <RemoteReadOnlyNote host={remoteHost} className="" />}
      {connecting !== null && remoteHost === null ? (
        <div data-testid="executors-connect">
        {scopeLabel && <p className="text-text-secondary mb-3 break-words text-sm">{t('settings.executors.actionScope', { scope: scopeLabel })}</p>}
        <OwnerSaveNotice owner={connectOwner} />
        <ConnectFlow
          key={connecting}
          settingsScope={connectScope}
          reconnectName={connecting === '' ? undefined : connecting}
          connectedSubtitle={connectedSubtitle}
          formHeading={
            <div className="mb-1">
              <button
                type="button"
                onClick={backToList}
                className="text-text-secondary hover:text-text-primary inline-flex items-center gap-1.5 text-xs"
              >
                <ArrowLeft aria-hidden="true" size={14} />
                {t('settings.executors.back')}
              </button>
              <h3 className="font-display text-text-primary mt-3 text-base font-semibold">
                {connecting === ''
                  ? t('settings.executors.connectCli')
                  : t('settings.executors.reconnect.heading', { name: connecting })}
              </h3>
              {connecting !== '' && (
                <p className="text-text-secondary mt-1 text-sm">
                  {t('settings.executors.reconnect.body')}
                </p>
              )}
            </div>
          }
          connectedPrimaryAction={
            <Button type="button" onClick={backToList}>
              {t('settings.executors.done')}
            </Button>
          }
        />
        </div>
      ) : (
        <div className="space-y-8" data-testid="executors-list">
          {scopeLabel && <p className="text-text-secondary break-words text-sm">{t('settings.executors.actionScope', { scope: scopeLabel })}</p>}
          {/* Registered list — the primary management view (Step-0 §6-1). */}
          <ExecutorBinariesSection scope={scope} />

          {/* Custom CLIs connected via the shared custom flow — list + remove
              (THR-107 S4b), consuming the S4a list/remove backend. Adapter-backed
              CLIs join the approved adapter executable here, and approved-unbound
              recovery affordances live in this area rather than a separate list. */}
          <CustomProfilesSection scope={scope} onReconnect={openConnect} />

          {/* The single "Connect a CLI" entry into the shared connect flow. */}
          {remoteHost === null && <Button
            type="button"
            variant="secondary"
            onClick={() => openConnect('')}
            data-testid="connect-a-cli"
          >
            <Plug aria-hidden="true" size={16} />
            {t('settings.executors.connectCli')}
          </Button>}
        </div>
      )}

      {/* Read-only notice — always visible at the bottom, verbatim (Step-0 §6-5). */}
      <div className="bg-surface-raised border-border-default shadow-pasture-sm rounded-lg border p-4">
        <h3 className="text-text-primary text-sm font-medium">
          {t('settings.executors.assignment.title')}
        </h3>
        <p className="text-text-secondary mt-1 text-sm">
          {render('settings.executors.assignment.body', {
            link: (
              <Link to={orgSlug ? `/orgs/${orgSlug}/agents` : '../agents'} className="text-accent-default hover:underline">
                {orgSlug ? t('settings.executors.assignment.agentsForOrg', { org: orgSlug })
                  : t('settings.executors.assignment.agentsPage')}
              </Link>
            ),
          })}
        </p>
      </div>
    </section>
  );
}
