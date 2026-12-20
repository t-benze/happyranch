import type { Ref } from 'react';
import { ChevronDown, ChevronRight } from 'lucide-react';
import { Link } from 'react-router-dom';
import { Button } from '@/design-system/primitives/Button';
import type { useAgentsList } from '@/hooks/agents';
import { useAgentsRoutes } from '@/hooks/agents';
import type { useIdentityPresentation } from '@/hooks/identities';
import { useTranslation } from '@/hooks/i18n';
import type { useTeamsList } from '@/hooks/teams';
import type { AgentSummary } from '@/lib/api/types';

interface TeamsListProps {
  teamsQuery: ReturnType<typeof useTeamsList>;
  agentsQuery: ReturnType<typeof useAgentsList>;
  presentation: ReturnType<typeof useIdentityPresentation>;
  selected: string | null;
  selectedRef: Ref<HTMLButtonElement>;
  onToggle: (team: string | null) => void;
  onProfile: () => void;
}

const columns = 'grid grid-cols-3 items-center gap-x-3 md:grid-cols-5';
const profile = 'text-accent-text focus-visible:ring-ring inline-flex min-h-11 max-w-full items-center rounded-sm font-medium underline underline-offset-2 focus-visible:ring-2 focus-visible:outline-none';

export function TeamsList({ teamsQuery, agentsQuery, presentation, selected, selectedRef, onToggle, onProfile }: TeamsListProps): JSX.Element {
  const { t } = useTranslation();
  const routes = useAgentsRoutes();
  const teams = teamsQuery.data?.teams;
  if (teamsQuery.fetchStatus === 'fetching' && !teams?.length) return <p role="status">{t('agents.common.loading')}</p>;
  if (teamsQuery.isError || teamsQuery.fetchStatus === 'paused' || !teams) {
    return (
      <div role="alert" className="space-y-2">
        <p>{t('agents.teams.error')}</p>
        <Button variant="outline" onClick={() => void teamsQuery.refetch()}>{t('common.retry')}</Button>
      </div>
    );
  }
  if (!teams.length) return <p role="status">{t('agents.teams.empty')}</p>;

  // Retirement invalidates both reads. During a refetch isLoading can be
  // false with pre-retirement data still in either cache. Keep disclosures
  // usable, but only join members once both reads have settled successfully.
  const loading = teamsQuery.fetchStatus === 'fetching' || agentsQuery.fetchStatus === 'fetching';
  const roster = !loading && !agentsQuery.isError && agentsQuery.fetchStatus === 'idle'
    ? agentsQuery.data?.agents : undefined;
  const active = new Map<string, AgentSummary>();
  const workerCounts = new Map<string, number>();
  for (const agent of roster ?? []) {
    if (presentation.identity(agent.name, 'agent')?.lifecycle === 'terminated') continue;
    active.set(agent.name, agent);
    if (agent.team && agent.role === 'worker') {
      workerCounts.set(agent.team, (workerCounts.get(agent.team) ?? 0) + 1);
    }
  }
  const rows = teams.map((team) => {
    const human = team.manager_kind === 'human' && team.human_manager === 'founder';
    const manager = team.manager && active.get(team.manager);
    const managerId = manager && manager.team === team.name && manager.role === 'manager' ? manager.name : null;
    const workers: AgentSummary[] = [];
    for (const id of new Set(team.workers)) {
      const worker = active.get(id);
      if (id !== team.manager && worker?.team === team.name && worker.role === 'worker') workers.push(worker);
    }
    const complete = !!roster && workers.length === team.workers.length && workers.length === (workerCounts.get(team.name) ?? 0);
    return { name: team.name, human, managerId, workers, complete };
  });
  const unavailable = !loading && rows.some((row) => !row.complete || (!row.human && !row.managerId));
  const fallback = t(loading ? 'agents.common.loading' : 'agents.teams.unavailable');
  const profileLink = (id: string) => (
    <Link className={profile} to={routes.detail(id)} onClick={onProfile}>
      <span>{presentation.label(id)}</span>
    </Link>
  );

  return (
    <>
      {loading && <p className="mb-3" role="status">{t('agents.teams.loadingRoster')}</p>}
      {unavailable && (
        <div role="alert" className="mb-3 flex flex-wrap items-center gap-2">
          <p>{t('agents.teams.incomplete')}</p>
          <Button variant="outline" onClick={() => {
            void teamsQuery.refetch();
            void agentsQuery.refetch();
          }}>{t('common.retry')}</Button>
        </div>
      )}
      <div className="border-border-default bg-surface-raised rounded-lg border">
        <div aria-hidden="true" className={`${columns} text-text-muted hidden px-4 py-3 text-xs font-semibold md:grid`}>
          <span className="col-span-2 pl-6">{t('agents.create.teamLabel')}</span>
          <span className="col-span-2">{t('agents.role.manager')}</span>
          <span className="text-right">{t('agents.teams.workers')}</span>
        </div>
        <ul className="divide-border-subtle md:border-border-subtle divide-y wrap-anywhere md:border-t">
          {rows.map(({ name, human, managerId, workers, complete }) => {
            const expanded = selected === name;
            const Chevron = expanded ? ChevronDown : ChevronRight;
            return (
              <li key={name}>
                <div className={`${columns} px-4 py-1.5`}>
                  <button
                    type="button"
                    ref={expanded ? selectedRef : undefined}
                    aria-expanded={expanded}
                    onClick={() => onToggle(expanded ? null : name)}
                    className="text-text-primary hover:bg-surface-hover focus-visible:ring-ring col-span-2 col-start-1 row-start-1 flex min-h-11 items-center gap-2 rounded-md text-left font-semibold focus-visible:ring-2 focus-visible:outline-none"
                  >
                    <Chevron aria-hidden="true" className="h-4 w-4 shrink-0" />
                    <span>{name}</span>
                  </button>
                  <div className="col-span-3 row-start-2 pl-6 md:col-span-2 md:col-start-3 md:row-start-1 md:pl-0">
                    <span className="text-text-muted mr-2 text-xs md:sr-only">{t('agents.role.manager')}</span>
                    {human ? t('agents.teams.founder') : managerId ? profileLink(managerId) : fallback}
                  </div>
                  <span className="text-text-muted col-start-3 row-start-1 text-right tabular-nums md:col-start-5">
                    {complete ? t('agents.teams.count', { count: workers.length }) : fallback}
                  </span>
                </div>
                {expanded && (
                  <div className="bg-surface-sunken px-4 py-2">
                    {workers.length > 0 && (
                      <ul>
                        {workers.map((worker) => (
                          <li key={worker.name} className="grid items-center gap-x-3 md:grid-cols-5">
                            <div className="pl-8 md:col-span-2">{profileLink(worker.name)}</div>
                            {worker.description && <p className="text-text-muted pl-8 whitespace-pre-wrap md:col-span-3 md:pl-0">{worker.description}</p>}
                          </li>
                        ))}
                      </ul>
                    )}
                    {(!complete || workers.length === 0) && (
                      <p className="text-text-muted py-2">{complete ? t('agents.teams.noWorkers') : fallback}</p>
                    )}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      </div>
    </>
  );
}
