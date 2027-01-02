import { taskFailureNote } from '@/shared/tasks/failure';
import { EscalationText } from '@/shared/EscalationText';
import { IdentityName } from '@/shared/identities/IdentityName';
import { useState } from 'react';
import type { TaskRecallNode } from '@/lib/api/types';
import { IdBadge } from '@/design-system/patterns/IdBadge';
import { StatusBadge } from '@/design-system/patterns/StatusBadge';
import { Markdown } from '@/design-system/patterns/Markdown';
import { useTasksRoutes } from '@/hooks/tasks';
import { useTranslation } from '@/hooks/i18n';

// Depth-to-Tailwind padding map. Tailwind needs static class names at build
// time, so we cannot interpolate `pl-[${depth*16}px]`. Clamp at 10 levels —
// deeper recall trees indent at the same step as level 10.
const DEPTH_PL = [
  'pl-0', 'pl-4', 'pl-8', 'pl-12', 'pl-16',
  'pl-20', 'pl-24', 'pl-28', 'pl-32', 'pl-36', 'pl-40',
] as const;

const COLLAPSE_THRESHOLD = 240;

const TOGGLE_KEYS = {
  brief: { show: 'tasks.recall.showFullBrief', hide: 'tasks.recall.hideBrief' },
  summary: { show: 'tasks.recall.showFullSummary', hide: 'tasks.recall.hideSummary' },
} as const;

function CollapsibleBody({
  body,
  kind,
  muted = false,
}: {
  body: string;
  kind: keyof typeof TOGGLE_KEYS;
  muted?: boolean;
}): JSX.Element {
  const { t } = useTranslation();
  const [expanded, setExpanded] = useState(false);
  const shouldCollapse = body.length > COLLAPSE_THRESHOLD;
  const shown = shouldCollapse && !expanded
    ? body.slice(0, COLLAPSE_THRESHOLD).replace(/\s+\S*$/, '') + '…'
    : body;
  return (
    <div className={muted ? 'text-text-secondary text-xs' : 'text-text-primary text-sm'}>
      <Markdown body={shown} mermaidLoadingLabel={t('common.mermaidLoading')} remoteImageLabel={t('common.remoteImageBlocked')} />
      {shouldCollapse && (
        <button
          type="button"
          onClick={() => setExpanded((v) => !v)}
          className="text-accent-text mt-1 text-xs hover:underline"
        >
          {expanded
            ? t(TOGGLE_KEYS[kind].hide)
            : t(TOGGLE_KEYS[kind].show, { count: body.length })}
        </button>
      )}
    </div>
  );
}

export function TaskRecallTree({ node, depth = 0 }: { node: TaskRecallNode; depth?: number }): JSX.Element {
  const routes = useTasksRoutes();
  const { t } = useTranslation();
  const group = depth === 0 && node.status === 'escalated' &&
    (node.escalation_reason?.primary || node.escalation_reason?.secondary)
    ? node.escalation_reason : null;
  const summary = node.status === 'failed'
    ? taskFailureNote(node.output_summary, t('tasks.group.status.failed'))
    : node.output_summary;
  const pl = DEPTH_PL[Math.min(depth, DEPTH_PL.length - 1)];
  return (
    <div className={`${pl} py-2`}>
      <div className="flex min-w-0 flex-wrap items-center gap-2 text-sm break-all [&>a]:max-w-full">
        <IdBadge kind="task" id={node.task_id} to={routes.detail(node.task_id)} />
        {node.assigned_agent && (
          <span className="text-text-secondary"><IdentityName canonicalId={node.assigned_agent} /></span>
        )}
        <StatusBadge status={node.status} />
      </div>
      {node.brief && (
        <div className="mt-1">
          <CollapsibleBody body={node.brief} kind="brief" />
        </div>
      )}
      {(group || summary) && (
        <div className="mt-2 border-l-2 border-border-subtle pl-3">
          <div className="text-text-secondary text-xs font-medium tracking-wider uppercase">
            {t('tasks.recall.outcome')}
          </div>
          {group ? <EscalationText value={group} t={t} />
            : <CollapsibleBody body={summary ?? ''} kind="summary" muted />}
        </div>
      )}
      {node.children.map((c) => (
        <TaskRecallTree key={c.task_id} node={c} depth={depth + 1} />
      ))}
    </div>
  );
}
