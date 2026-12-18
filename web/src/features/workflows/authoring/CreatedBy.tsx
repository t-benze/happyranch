/** "Created by <agent> · <TASK-n>" for agent-created org workflows (THR-424 v4 item 3). */
import { Link } from 'react-router-dom';
import { useTranslation } from '@/hooks/i18n';
import type { AuthorSummary } from '@/hooks/workflowAuthoring';
import { IdentityName } from '@/shared/identities/IdentityName';

/**
 * Founder-created workflows (and presets) show nothing extra; only an agent creator is named,
 * so same-named workflows can be told apart. The agent shows its current Name · ID.
 */
export function CreatedBy({ w, slug, className }: { w: Pick<AuthorSummary, 'created_by'>; slug: string; className?: string }): JSX.Element | null {
  const { t } = useTranslation();
  const by = w.created_by;
  if (by?.kind !== 'agent') return null;
  return <span className={className ?? 'text-text-secondary text-caption wrap-anywhere'}>
    {t('wfa.createdBy')} <IdentityName canonicalId={by.agent_id} className="text-text-primary font-medium wrap-anywhere" />
    <span aria-hidden="true" className="text-text-muted mx-1.5">·</span>
    <Link className="text-id-task relative z-10 font-mono whitespace-nowrap hover:underline" to={`/orgs/${slug}/tasks/${encodeURIComponent(by.task_id)}`}>{by.task_id}</Link>
  </span>;
}
