import { IdentityName } from '@/shared/identities/IdentityName';
import { useContext, useEffect, useLayoutEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Button } from '@/design-system/primitives/Button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/design-system/primitives/Dialog';
import { useAgentsList, useAgentsRoutes } from '@/hooks/agents';
import { isEligiblePolicyManager } from '@/hooks/authorityPolicy';
import { useTeamsList } from '@/hooks/teams';
import { TeamEscalationPolicyCard, usePolicyEditor } from './TeamEscalationPolicyCard';
import { useTranslation } from '@/hooks/i18n';
import { MainBehindSettings, useConfigOwner, useOwnNavigationBlocker } from '@/shared/owners';

type Manager = { name: string; team: string; role: string };

export function TeamEscalationPolicyPage(): JSX.Element {
  const { agent_name: agentName, slug } = useParams<{ agent_name: string; slug: string }>();
  const agents = useAgentsList();
  const routes = useAgentsRoutes();
  const { t, render } = useTranslation();
  const teams = useTeamsList();
  const agent = agents.data?.agents.find((item) => item.name === agentName);
  const team = agent?.team;
  const role = agent?.role;
  const eligibleAgent = team && role ? { name: agent.name, team, role } : undefined;
  const loading = agents.isLoading || teams.isLoading;
  const available = !loading && !agents.isError && !teams.isError &&
    isEligiblePolicyManager(eligibleAgent, teams.data?.teams);

  // An empty selector can be submitted without editing. Keep the editor
  // identity independently of the unsent revision reported to the leave gate.
  const [identity, setIdentity] = useState<{ org: string; agent: Manager } | null>(null);
  const [draft, setDraft] = useState<string | null>(null);
  // A confirmed change in either list invalidates this tuple even when the
  // other list is unavailable. A failed read alone establishes no change.
  const lost = identity !== null && (
    identity.org !== slug || identity.agent.name !== agentName ||
    (!agents.isLoading && !agents.isError && (team !== identity.agent.team || role !== identity.agent.role)) ||
    (!teams.isLoading && !teams.isError && !isEligiblePolicyManager(identity.agent, teams.data?.teams))
  );
  const manager = available ? eligibleAgent : lost ? undefined : identity?.agent;
  const dirty = draft !== null && !lost;
  // Discard also resets the mounted card, e.g. on an org change
  // that keeps this route mounted.
  const [draftKey, setDraftKey] = useState(0);
  const owner = useConfigOwner({
    page: 'agents.escalationPolicy',
    subject: agentName ?? null,
    org: slug ?? null,
    dirty,
    draft: dirty ? draft : null,
    ownNavigationGuard: true,
    onDiscard: () => {
      setDraft(null);
      setDraftKey((key) => key + 1);
    },
  });

  const blocker = useOwnNavigationBlocker(owner.id, lost);

  useEffect(() => {
    if (lost) setDraft(null);
    if (available && slug && agentName && team && role) {
      setIdentity({ org: slug, agent: { name: agentName, team, role } });
    } else if (lost) {
      setIdentity(null);
    }
  }, [lost, available, slug, agentName, team, role]);

  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = true;
    };
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  // The leave decision has the lifetime of the owner, not the read result.
  return (
    <>
      {loading ? (
        <div className="text-text-muted p-8">{t('agents.policy.loadingAgent')}</div>
      ) : !available || !eligibleAgent ? (
        <div className="text-text-muted p-8">{render('agents.policy.notFound', { link: <Link className="text-accent-text underline" to={routes.inbox()}>{t('agents.policy.backToAgents')}</Link> })}</div>
      ) : null}
      {manager && (
        <PolicyEditor
          key={JSON.stringify([slug, manager.name, manager.team, draftKey])}
          agent={manager}
          available={available}
          refreshing={agents.fetchStatus !== 'idle' || teams.fetchStatus !== 'idle'}
          onDraftChange={setDraft}
        />
      )}
      <Dialog open={!!blocker} onOpenChange={(open) => { if (!open) blocker?.reset(); }}>
        <DialogContent ref={blocker?.ref} data-owner-gate="prompt" aria-label={t('agents.policy.discardAria')} closeLabel={t('common.close')}>
          <DialogHeader>
            <DialogTitle>{t('agents.policy.discardTitle')}</DialogTitle>
            <DialogDescription>{t('agents.policy.discardBody')}</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button size="sm" variant="ghost" data-owner-gate-default onClick={blocker?.reset}>{t('agents.policy.stay')}</Button>
            <Button size="sm" onClick={blocker?.proceed}>{t('agents.policy.discard')}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </>
  );
}

function PolicyEditor({ agent, available, refreshing, onDraftChange }: {
  agent: Manager;
  available: boolean;
  refreshing: boolean;
  onDraftChange: (key: string | null) => void;
}) {
  const routes = useAgentsRoutes();
  const { t } = useTranslation();
  const session = usePolicyEditor(available, onDraftChange);
  const behindSettings = useContext(MainBehindSettings);
  const [recovering, setRecovering] = useState(false);
  // After a hidden outage, one list can recover while the other still
  // shows its previous result. Wait for both before remounting the card.
  useLayoutEffect(() => {
    if (behindSettings && !available) setRecovering(true);
    else if (available && !refreshing) setRecovering(false);
  }, [behindSettings, available, refreshing]);

  // The editor outlives a failed reread. Only current eligibility mounts
  // the sensitive queries, confirmation dialog and editable controls.
  if (!available) return null;
  if (recovering) return <div className="text-text-muted p-8">{t('agents.policy.loadingAgent')}</div>;
  return (
    <div className="bg-surface-canvas h-full overflow-y-auto">
      <section className="mx-auto w-full max-w-4xl p-4 sm:p-8" aria-labelledby="team-policy-page-heading">
        <Button asChild variant="ghost" size="sm"><Link to={routes.detail(agent.name)}>{t('agents.policy.backTo', { name: agent.name })}</Link></Button>
        <header className="mt-4 mb-6">
          <h1 id="team-policy-page-heading" className="font-display text-text-primary text-2xl font-medium">{t('agents.policy.title')}</h1>
          <p className="text-text-muted mt-1 text-sm">{agent.team} · <IdentityName canonicalId={agent.name} /></p>
        </header>
        <TeamEscalationPolicyCard agent={agent} session={session} />
      </section>
    </div>
  );
}
