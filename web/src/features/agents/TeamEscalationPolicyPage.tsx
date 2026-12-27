import { IdentityName } from '@/shared/identities/IdentityName';
import { useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Button } from '@/design-system/primitives/Button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/design-system/primitives/Dialog';
import { useAgentsList, useAgentsRoutes } from '@/hooks/agents';
import { isEligiblePolicyManager } from '@/hooks/authorityPolicy';
import { useTeamsList } from '@/hooks/teams';
import { TeamEscalationPolicyCard } from './TeamEscalationPolicyCard';
import { useTranslation } from '@/hooks/i18n';
import { useConfigOwner, useOwnNavigationBlocker } from '@/shared/owners';

export function TeamEscalationPolicyPage(): JSX.Element {
  const { agent_name: agentName, slug } = useParams<{ agent_name: string; slug: string }>();
  const agents = useAgentsList();
  const routes = useAgentsRoutes();
  const { t, render } = useTranslation();
  const teams = useTeamsList();
  const [dirty, setDirty] = useState(false);
  // THR-387 S6-W2a: the policy draft is a Main config owner. Its own leave
  // dialog stays the router guard while it is the only unsaved owner; when
  // another owner is unsaved too the shared gate (registered last) names it
  // with the others, so the shared blocker never shadows this draft.
  // Discard remounts the card (its draft lives there), e.g. on an org change
  // that keeps this route mounted.
  const [draftKey, setDraftKey] = useState(0);
  const owner = useConfigOwner({
    page: 'agents.escalationPolicy',
    subject: agentName ?? null,
    org: slug ?? null,
    dirty,
    draft: dirty,
    ownNavigationGuard: true,
    onDiscard: () => {
      setDirty(false);
      setDraftKey((key) => key + 1);
    },
  });

  const blocker = useOwnNavigationBlocker(dirty, owner.record);

  if (agents.isLoading || teams.isLoading) return <div className="text-text-muted p-8">{t('agents.policy.loadingAgent')}</div>;
  const agent = agents.data?.agents.find((item) => item.name === agentName);
  const eligibleAgent = agent?.team && agent.role
    ? { name: agent.name, team: agent.team, role: agent.role }
    : undefined;
  if (agents.isError || teams.isError || !isEligiblePolicyManager(eligibleAgent, teams.data?.teams)) {
    return <div className="text-text-muted p-8">{render('agents.policy.notFound', { link: <Link className="text-accent-text underline" to={routes.inbox()}>{t('agents.policy.backToAgents')}</Link> })}</div>;
  }
  const policyAgent = eligibleAgent!;

  return (
    <div className="bg-surface-canvas h-full overflow-y-auto">
      <section className="mx-auto w-full max-w-4xl p-4 sm:p-8" aria-labelledby="team-policy-page-heading">
        <Button asChild variant="ghost" size="sm"><Link to={routes.detail(policyAgent.name)}>{t('agents.policy.backTo', { name: policyAgent.name })}</Link></Button>
        <header className="mt-4 mb-6">
          <h1 id="team-policy-page-heading" className="font-display text-text-primary text-2xl font-medium">{t('agents.policy.title')}</h1>
          <p className="text-text-muted mt-1 text-sm">{policyAgent.team} · <IdentityName canonicalId={policyAgent.name} /></p>
        </header>
        <TeamEscalationPolicyCard key={`${slug ?? ''}/${policyAgent.name}/${draftKey}`} agent={policyAgent} onDirtyChange={setDirty} />
      </section>
      <Dialog open={blocker.state === 'blocked'} onOpenChange={(open) => { if (!open && blocker.state === 'blocked') blocker.reset(); }}>
        <DialogContent aria-label={t('agents.policy.discardAria')} closeLabel={t('common.close')}>
          <DialogHeader>
            <DialogTitle>{t('agents.policy.discardTitle')}</DialogTitle>
            <DialogDescription>{t('agents.policy.discardBody')}</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button size="sm" variant="ghost" onClick={() => blocker.state === 'blocked' && blocker.reset()}>{t('agents.policy.stay')}</Button>
            <Button size="sm" onClick={() => blocker.state === 'blocked' && blocker.proceed()}>{t('agents.policy.discard')}</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  );
}
