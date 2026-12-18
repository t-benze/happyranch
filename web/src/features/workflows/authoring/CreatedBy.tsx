/** "Created by <agent> · <TASK-n>" for agent-created org workflows (THR-424 v4 item 3). */
import { Link } from 'react-router-dom';
import { useTranslation } from '@/hooks/i18n';
import type { AuthorSummary } from '@/hooks/workflowAuthoring';
import { IdentityName } from '@/shared/identities/IdentityName';

/**
 * Founder-created workflows (and presets) show nothing extra; only an agent creator is named,
 * so same-named workflows can be told apart. The agent shows its current Name · ID.
 * `nameTo` (the list's whole-row link target) puts the name above that row link in a mouse-only,
 * AT-hidden link to the same place, so its hover title stays reachable and a click still opens the
 * workflow; the name stays in the accessible text and the row keeps one navigation tab stop.
 */
export function CreatedBy({ w, slug, className, nameTo }: { w: Pick<AuthorSummary, 'created_by'>; slug: string; className?: string; nameTo?: string }): JSX.Element | null {
  const { t } = useTranslation();
  const by = w.created_by;
  if (by?.kind !== 'agent') return null;
  return <span className={className ?? 'text-text-secondary text-caption wrap-anywhere'}>
    {t('wfa.createdBy')} {nameTo
      ? <><Link to={nameTo} tabIndex={-1} aria-hidden="true" className="relative z-10"><IdentityName canonicalId={by.agent_id} className="text-text-primary font-medium wrap-anywhere" /></Link><IdentityName canonicalId={by.agent_id} className="sr-only" /></>
      : <IdentityName canonicalId={by.agent_id} className="text-text-primary font-medium wrap-anywhere" />}
    <span aria-hidden="true" className="text-text-muted mx-1.5">·</span>
    <Link className="text-id-task relative z-10 font-mono whitespace-nowrap hover:underline" to={`/orgs/${slug}/tasks/${encodeURIComponent(by.task_id)}`}>{by.task_id}</Link>
  </span>;
}
