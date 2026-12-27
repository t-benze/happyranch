import { IdentityName } from '@/shared/identities/IdentityName';
import { useCallback, useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { Button } from '@/design-system/primitives/Button';
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/design-system/primitives/Dialog';
import { useAgentsList, useAgentsRoutes } from '@/hooks/agents';
import { isEligiblePolicyManager } from '@/hooks/authorityPolicy';
import { useTeamsList } from '@/hooks/teams';
import { TeamEscalationPolicyCard, type V2EditorState } from './TeamEscalationPolicyCard';
import { useTranslation } from '@/hooks/i18n';
import { useConfigOwner, useOwnNavigationBlocker } from '@/shared/owners';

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

  // The card and its sensitive queries must unmount when either list fails.
  // Keep only unsent editor state here, never a cached projection or controls.
  const [draft, setDraft] = useState<{
    org: string;
    agent: { name: string; team: string; role: string };
    editor: V2EditorState;
    key: string;
  } | null>(null);
  const remember = useCallback((editor: V2EditorState | null, key: string | null) => {
    setDraft(editor && key && slug && agentName && team && role
      ? { org: slug, agent: { name: agentName, team, role }, editor, key }
      : null);
  }, [slug, agentName, team, role]);
  // A confirmed change in either list invalidates this tuple even when the
  // other list is unavailable. A failed read alone establishes no change.
  const lost = draft !== null && (
    draft.org !== slug || draft.agent.name !== agentName ||
    (!agents.isLoading && !agents.isError && (team !== draft.agent.team || role !== draft.agent.role)) ||
    (!teams.isLoading && !teams.isError && !isEligiblePolicyManager(draft.agent, teams.data?.teams))
  );
  const dirty = draft !== null && !lost;
  // Discard also resets the mounted card, e.g. on an org change
  // that keeps this route mounted.
  const [draftKey, setDraftKey] = useState(0);
  const owner = useConfigOwner({
    page: 'agents.escalationPolicy',
    subject: agentName ?? null,
    org: slug ?? null,
    dirty,
    draft: dirty ? draft.key : null,
    ownNavigationGuard: true,
    onDiscard: () => {
      setDraft(null);
      setDraftKey((key) => key + 1);
    },
  });

  const blocker = useOwnNavigationBlocker(owner.id, lost);

  useEffect(() => {
    if (lost) setDraft(null);
  }, [lost]);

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
      ) : (
        <div className="bg-surface-canvas h-full overflow-y-auto">
          <section className="mx-auto w-full max-w-4xl p-4 sm:p-8" aria-labelledby="team-policy-page-heading">
            <Button asChild variant="ghost" size="sm"><Link to={routes.detail(eligibleAgent.name)}>{t('agents.policy.backTo', { name: eligibleAgent.name })}</Link></Button>
            <header className="mt-4 mb-6">
              <h1 id="team-policy-page-heading" className="font-display text-text-primary text-2xl font-medium">{t('agents.policy.title')}</h1>
              <p className="text-text-muted mt-1 text-sm">{eligibleAgent.team} · <IdentityName canonicalId={eligibleAgent.name} /></p>
            </header>
            <TeamEscalationPolicyCard
              key={JSON.stringify([slug, eligibleAgent.name, eligibleAgent.team, draftKey])}
              agent={eligibleAgent}
              initialEditor={dirty ? draft.editor : null}
              onDraftChange={remember}
            />
          </section>
        </div>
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
