import { taskFailureNote } from '@/shared/tasks/failure';
import { EscalationText } from '@/shared/EscalationText';
import { childWaitState, resolveTaskWaitingQualifier, taskWaitingLabels } from '@/shared/tasks/child-wait';
import { finishedJobsQualifier, partitionJobsByLifecycle, type BlockedJobEntry } from '@/shared/tasks/finished-jobs';
import { IdentityName } from '@/shared/identities/IdentityName';
/**
 * Task detail — Direction-A Pasture, full-page surface.
 *
 * Reached via the `tasks/:task_id` route (mirrors the Jobs surface's
 * `jobs/:job_id -> JobDetailPage`). A '‹ All tasks' back-nav returns to the
 * roots list; the Tasks list navigates here rather than opening an overlay.
 *
 * Shows the task identity card (Pasture card style), the brief, execution
 * subtasks (from recall), live events, and jobs cross-link. The former
 * 'Workflow chain — step N of M' timeline was removed (THR-358).
 *
 * Uses ds.css .card styling (bg-surface-raised, rounded-lg, shadow-pasture-sm).
 * Title in serif font-display.
 */
import { useEffect, useRef, useState, type ReactNode } from 'react';
import { Link, Navigate, useLocation, useNavigate, useParams } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Button } from '@/design-system/primitives/Button';
import { ContentWrap } from '@/design-system/layouts/ContentWrap/ContentWrap';
import { IdBadge } from '@/design-system/patterns/IdBadge';
import { WorkflowTaskStatusBadge } from '@/shared/workflows/WorkflowRunSteps';
import { StatusBadge } from '@/design-system/patterns/StatusBadge';
import type { Tone } from '@/design-system/patterns/semanticTone';
import { CurrentAgentChip as AgentChip } from '@/shared/identities/CurrentAgentChip';
import { Markdown } from '@/design-system/patterns/Markdown';
import { useTask, useTaskDiscussion, useTaskRecall, useTasksRoutes } from '@/hooks/tasks';
import { useThreadRoutes } from '@/hooks/threads';
import { useJobsList } from '@/hooks/jobs';
import { useTranslation } from '@/hooks/i18n';
import type { Locale, MessageKey, MessageParams } from '@/lib/i18n';
// eslint-disable-next-line no-restricted-imports -- no @/hooks accessor exposes getTask (useTask deliberately drops active_chain); routed direct per THR-011 founder ruling (option 3), pending a future hook
import { getTask } from '@/lib/api/tasks';
import { isProjectionUnavailable } from '@/shared/workflows/SequentialTaskBanner';
import { useTaskRunGroups } from '@/hooks/workflows';
import { hiddenStepNodes, placeSubtaskSlots, presentTaskTree, type PlaceableRun } from '@/lib/taskRunPresentation';
import { formatDateShapeFor } from '@/lib/i18n/format';
import {
  ExpandAllRuns, RunHeldBadge, RunsListNote, WorkflowRunRow, WorkflowSkeleton, WorkflowStepContext, WorkflowUnavailable,
  runEntrySummary, runToggleId, useTaskRunRows,
} from '@/shared/workflows/TaskWorkflowRuns';
import type {
  ActiveChainResponse,
  EscalationReason,
  JobRecord,
  TaskRecallNode,
  TaskRecord,
  TaskWorkflowPresentation,
  WorkStatusResponse,
} from '@/lib/api/types';
import { TaskRecallTree } from './TaskRecallTree';
import { TaskEventsLog } from './TaskEventsLog';
import { FanoutBand, type FanoutMode } from './FanoutBand';
import { ExecutionTrackList, isTrackNode, type ExecutionListItem } from './ExecutionTracks';
import { useSubtaskReturn } from './useSubtaskReturn';
import {
  parseActiveFanout,
  latestFanoutJoin,
  summarizeChildStatuses,
  snippet,
  type ChildStatusCounts,
  type FanoutPlannedChild,
  type JoinedFanout,
} from './fanout';
import { TaskPauseControls } from './TaskPauseControls';
import { CancelTaskDialog } from './CancelTaskDialog';
import { RevisitTaskDialog } from './RevisitTaskDialog';
import { TaskSelectionSummary, latestSessionSelection, type LastRunSelection, type LastRunState } from './TaskSelectionSummary';
import { ResolveEscalationDialog } from './ResolveEscalationDialog';
import { DiscussTaskDialog } from './DiscussTaskDialog';
import { DiscussionRecovery } from './DiscussionRecovery';
import { usePendingDiscussions, type PendingDiscussionSend } from './discussionStore';
import { useDiscussionWinners } from './discussionWinners';
import { threadRef } from './TaskListRow';
import { useTargetIdentity } from '@/lib/native/hooks';
import { features } from '@/config/features';
import { TaskAttributesCard } from './attributes/TaskAttributesCard';

type Translate = (key: MessageKey, params?: MessageParams) => string;

/** Detail-page waiting qualifier: finished-job state first, then the shared projection. */
function detailWaitingQualifier(task: TaskRecord, blockedOnJobs: BlockedJobEntry[] | null | undefined, t: Translate): string | null {
  if (task.pause?.effective_hold) return null;
  return finishedJobsQualifier(task, blockedOnJobs, t) ?? resolveTaskWaitingQualifier(task, taskWaitingLabels(t));
}

/** Validate the whole selected recursive tree; never filter partial recall into zero. */
function selectedRecall(raw: unknown, taskId: string): TaskRecallNode | null {
  const supported = new Set(['pending', 'in_progress', 'escalated', 'completed', 'failed', 'cancelled', 'superseded']);
  const stack: unknown[] = [raw];
  const ids = new Set<string>();
  while (stack.length) {
    const value = stack.pop();
    if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
    const node = value as TaskRecallNode;
    if (typeof node.task_id !== 'string' || !node.task_id.trim() || ids.has(node.task_id)
      || !supported.has(node.status) || typeof node.brief !== 'string' || !Array.isArray(node.children)
      || (node.output_summary != null && typeof node.output_summary !== 'string')
      || (node.assigned_agent != null && typeof node.assigned_agent !== 'string')) return null;
    ids.add(node.task_id);
    stack.push(...node.children);
  }
  return (raw as TaskRecallNode).task_id === taskId ? raw as TaskRecallNode : null;
}

/** Localized label for a KNOWN derived flavor; an unknown one stays verbatim. */
const FLAVOR_LABEL_KEY: Record<string, MessageKey> = {
  'needs-decision': 'tasks.detail.flavor.needsDecision',
  'over-budget': 'tasks.detail.flavor.overBudget',
  exhausted: 'tasks.detail.flavor.exhausted',
};

/**
 * THR-037 Change B §G: derive the escalated display flavor from the latest
 * escalation audit reason. Mirrors the daemon-side classifier
 * (dashboard_summary.classify_escalation_flavor). Best-effort: returns null
 * when no reason is recoverable, so the surface shows plain "escalated".
 */
function classifyEscalationFlavor(reason: string | null | undefined): string | null {
  if (!reason) return null;
  const low = reason.toLowerCase();
  if (low.includes('failure-round bound') && low.includes('exhausted')) {
    return 'exhausted';
  }
  if (low.includes('max steps') && low.includes('exceeded')) {
    return 'over-budget';
  }
  return 'needs-decision';
}

/** Pull the most recent escalation reason from an audit-log array (DERIVE). */
function latestEscalationReason(auditLog: unknown[] | undefined): string | null {
  if (!Array.isArray(auditLog)) return null;
  for (let i = auditLog.length - 1; i >= 0; i--) {
    const entry = auditLog[i] as { action?: unknown; payload?: unknown };
    if (entry?.action === 'escalation') {
      const payload = entry.payload as { reason?: unknown } | null | undefined;
      const reason = payload?.reason;
      return typeof reason === 'string' ? reason : null;
    }
  }
  return null;
}

/* ================================================================
 * Execution subtasks — pulled from recall tree
 * ================================================================ */

interface SubtaskRowProps {
  node: TaskRecallNode;
  depth?: number;
}

const DEPTH_PL = [
  'ml-0', 'ml-4', 'ml-16', 'ml-12', 'ml-16',
  'ml-20', 'ml-24', 'ml-28', 'ml-32',
] as const;

function SubtaskRow({ node, depth = 0 }: SubtaskRowProps): JSX.Element {
  const routes = useTasksRoutes();
  const { t } = useTranslation();
  const ml = DEPTH_PL[Math.min(depth, DEPTH_PL.length - 1)];
  // Prompt/summary excerpts — backed excerpts only; omitted when absent.
  const brief = snippet(node.brief, 88);
  const summary = snippet(node.status === 'failed'
    ? taskFailureNote(node.output_summary, t('tasks.group.status.failed'))
    : node.output_summary, 96);
  return (
    <div className={`${ml}`}>
      <div className="flex flex-wrap items-start gap-2 py-1.5 pl-3 text-sm sm:flex-nowrap">
        <span
          className={`mt-1.5 inline-block h-2 w-2 shrink-0 rounded-full ${
            node.status === 'completed'
              ? 'bg-status-open'
              : node.status === 'failed'
                ? 'bg-status-abandoned'
                : node.status === 'in_progress'
                  ? 'bg-accent-default'
                  : 'bg-border-strong'
          }`}
          aria-hidden
        />
        <div className="min-w-0 flex-1">
          {brief ? (
            <p className="text-text-primary truncate">{brief}</p>
          ) : (
            <p className="text-text-muted italic">{t('tasks.detail.subtasks.noBrief')}</p>
          )}
          {(node.assigned_agent || summary) && (
            <p className="text-text-muted mt-0.5 truncate text-xs">
              {node.assigned_agent && <IdentityName canonicalId={node.assigned_agent} />}
              {node.assigned_agent && summary && ' · '}
              {summary}
            </p>
          )}
        </div>
        <div className="flex w-full min-w-0 max-w-full flex-wrap items-center gap-2 pl-4 break-all sm:w-auto sm:shrink-0 sm:pl-0 [&>a]:min-w-0 [&>a]:max-w-full">
          <IdBadge kind="task" id={node.task_id} to={routes.detail(node.task_id)} />
          <WorkflowTaskStatusBadge status={node.status} />
        </div>
      </div>
      {node.children.map((c) => (
        <SubtaskRow key={c.task_id} node={c} depth={depth + 1} />
      ))}
    </div>
  );
}

/**
 * Recall is absent or unusable: distinguish an in-flight request, a failed
 * request (with Retry) and data that failed selectedRecall's fail-closed check.
 */
function RecallFallback({
  recall,
  loadingKey,
  className = '',
}: {
  recall: ReturnType<typeof useTaskRecall>;
  loadingKey: MessageKey;
  className?: string;
}): JSX.Element {
  const { t } = useTranslation();
  if (recall.isError) {
    return (
      <div className={`flex items-center gap-2 ${className}`.trim()} role="alert">
        <p className="text-text-muted text-xs">{t('tasks.detail.recall.loadError')}</p>
        <Button
          size="sm"
          variant="outline"
          disabled={recall.isFetching}
          onClick={() => { void recall.refetch(); }}
        >
          {t('tasks.detail.recall.retry')}
        </Button>
      </div>
    );
  }
  if (recall.data === undefined) {
    return <p className={`text-text-muted text-xs ${className}`.trim()} role="status">{t(loadingKey)}</p>;
  }
  return <p className={`text-text-muted text-xs ${className}`.trim()}>{t('tasks.detail.recall.unavailable')}</p>;
}

function ExecutionSubtasks({ recall }: { recall: TaskRecallNode }): JSX.Element {
  const { t } = useTranslation();
  const hasSubtasks = recall.children && recall.children.length > 0;
  // THR-358: fan-out pipeline carriers render as grouped tracks; ordinary
  // children keep SubtaskRow unchanged. Without carriers the view is as before.
  if (hasSubtasks && recall.children.some(isTrackNode)) {
    return <ExecutionTrackList nodes={recall.children} renderPlain={(c) => <SubtaskRow node={c} />} />;
  }
  return (
    <section className="mt-6">
      <h3 className="text-text-secondary mb-2 text-xs font-semibold tracking-wider uppercase">
        {t('tasks.detail.subtasks.heading')}
      </h3>
      {!hasSubtasks ? (
        <p className="text-text-muted text-xs">{t('tasks.detail.subtasks.none')}</p>
      ) : (
        <div className="space-y-0">
          {recall.children.map((c) => (
            <SubtaskRow key={c.task_id} node={c} />
          ))}
        </div>
      )}
    </section>
  );
}

/**
 * THR-424 P8: one Subtasks list holding ordinary subtasks, Tracks and workflow runs in recorded order. A run sits
 * where its carrier task sits in the recall children (carriers and node tasks stay hidden; node tasks appear only
 * inside their run); runs without a carrier in recall go after, by run number. While the run list loads or after
 * it failed, an inline row takes the runs' place and ordinary rows stay visible; a zero is never claimed.
 */
type RunsState = 'ok' | 'loading' | 'fail' | 'stale';
type SequentialRunLinkV2 = Parameters<typeof runEntrySummary>[0];
function TaskSubtasks({
  scope, base, rawChildren, shownChildren, carrierIds, runs, runsState, staleAt, retryRuns, paused, fallbackSteps, linkedRun, restoring, rowsPending,
}: {
  scope: string; base: string; rawChildren: TaskRecallNode[]; shownChildren: TaskRecallNode[]; carrierIds: string[];
  runs: SequentialRunLinkV2[]; runsState: RunsState; staleAt: string | null; retryRuns: () => unknown; paused: boolean;
  fallbackSteps: TaskRecallNode[]; linkedRun: string | null; restoring: boolean; rowsPending: boolean;
}): JSX.Element {
  const { t } = useTranslation();
  const summaries = runs.map(runEntrySummary);
  const rows = useTaskRunRows(scope, summaries.map((r) => r.id));
  const showRuns = runsState === 'ok' || runsState === 'stale';
  // Deep link: `?run=RUN-88` opens that run, scrolls it into view and focuses its toggle once it has loaded.
  const linked = showRuns && linkedRun ? summaries.find((r) => r.display_id === linkedRun || r.id === linkedRun) ?? null : null;
  const linkedReady = !!linked && !!rows.expandable[linked.id];
  const consumed = useRef<string | null>(null);
  useEffect(() => {
    if (!linked || !linkedReady || restoring || consumed.current === `${scope}:${linked.id}`) return;
    consumed.current = `${scope}:${linked.id}`;
    if (!rows.isOpen(linked.id)) rows.set([linked.id], true);
    window.requestAnimationFrame(() => {
      const toggle = document.getElementById(runToggleId(linked.display_id));
      if (!toggle) return;
      // Scroll only the page's own scroll surface (ContentWrap), never the document behind the app shell.
      let scroller = toggle.parentElement;
      while (scroller && !/(auto|scroll)/.test(getComputedStyle(scroller).overflowY)) scroller = scroller.parentElement;
      if (scroller) scroller.scrollTop += toggle.getBoundingClientRect().top - scroller.getBoundingClientRect().top - 12;
      toggle.focus({ preventScroll: true });
    });
  }, [linked, linkedReady, restoring, scope, rows]);
  const placeable: PlaceableRun<SequentialRunLinkV2 | null>[] = showRuns
    ? runs.map((entry, i) => ({ id: summaries[i]!.id, runNumber: summaries[i]!.run_number, entry,
      carrierIds: summaries[i]!.tasks.filter((link) => link.relationship === 'carrier').map((link) => link.task_id) }))
    // Runs unknown yet: hold the first carrier's place for the inline loading/unavailable row.
    : carrierIds.map((id) => ({ id: `pending:${id}`, runNumber: 0, carrierIds: [id], entry: null }));
  const note = (key: string) => ({ key, element: <div key={key} data-runs-note="" className="border-border-default border-b last:border-b-0">
    <RunsListNote state={runsState === 'ok' ? 'loading' : runsState} retry={retryRuns} base={base}
      fallbackSteps={runsState === 'fail' ? hiddenStepNodes(fallbackSteps, shownChildren) : []} /></div> });
  const items: ExecutionListItem[] = [];
  let noted = runsState === 'ok';
  for (const slot of placeSubtaskSlots(rawChildren, shownChildren, placeable)) {
    if (slot.kind === 'node') { items.push({ key: slot.node.task_id, node: slot.node }); continue; }
    if (!noted) { items.push(note('runs-note')); noted = true; }
    const entry = slot.run.entry;
    if (!entry) continue;
    const id = slot.run.id;
    items.push({ key: `run:${id}`, element: <WorkflowRunRow key={`run:${id}`} entry={entry} base={base} open={rows.isOpen(id)}
      onToggle={() => rows.set([id], !rows.isOpen(id))} onExpandable={rows.reportExpandable} fallbackSteps={fallbackSteps}
      staleAt={runsState === 'stale' ? staleAt : null} /> });
  }
  if (!noted) items.push(note('runs-note'));
  const tracks = shownChildren.filter(isTrackNode).length;
  const plain = shownChildren.length - tracks;
  const count = [
    plain ? t('tasks.detail.subtasks.countTasks', { count: plain }) : '',
    tracks ? t('tasks.detail.tracks.countTracks', { count: tracks }) : '',
    runsState === 'loading' ? t('tasks.detail.subtasks.runsLoading')
      : runsState === 'fail' ? t('tasks.detail.subtasks.runsUnavailable')
        : runsState === 'stale' ? t('tasks.detail.subtasks.countRunsStale', { count: runs.length })
          : runs.length ? t('tasks.detail.subtasks.countRuns', { count: runs.length }) : '',
  ].filter(Boolean).join(' · ');
  return (
    <ExecutionTrackList
      nodes={shownChildren}
      items={items}
      count={count}
      storageScope={scope}
      rowsPending={rowsPending}
      renderPlain={(c) => <SubtaskRow node={c} />}
      actions={showRuns && runs.length > 1 && rows.openable.length > 0 ? <ExpandAllRuns rows={rows} /> : null}
      notice={paused && showRuns && runs.length > 0 ? <p className="bg-info-soft mb-2.5 rounded-md p-3 text-sm">{t('taskRuns.paused')}</p> : null}
    />
  );
}

/* ================================================================
 * Brief section
 * ================================================================ */

const BRIEF_COLLAPSE_THRESHOLD = 600;

function BriefSection({ brief }: { brief: string }): JSX.Element {
  const { t } = useTranslation();
  const [expanded, setExpanded] = useState(false);
  const shouldCollapse = brief.length > BRIEF_COLLAPSE_THRESHOLD;
  const preview =
    shouldCollapse && !expanded
      ? brief.slice(0, BRIEF_COLLAPSE_THRESHOLD).replace(/\s+\S*$/, '') + '…'
      : brief;

  return (
    <section className="mt-6">
      <h3 className="text-text-secondary mb-2 text-xs font-semibold tracking-wider uppercase">
        {t('tasks.detail.brief.heading')}
      </h3>
      <div className="border-border-default bg-surface-sunken rounded-md border p-3">
        <Markdown body={preview} mermaidLoadingLabel={t('common.mermaidLoading')} remoteImageLabel={t('common.remoteImageBlocked')} />
        {shouldCollapse && (
          <button
            type="button"
            onClick={() => setExpanded((v) => !v)}
            className="text-accent-text mt-2 text-xs hover:underline"
          >
            {expanded
              ? t('tasks.detail.brief.showLess')
              : t('tasks.detail.brief.showFull', { count: brief.length })}
          </button>
        )}
      </div>
    </section>
  );
}

/* ================================================================
 * Revisit & dependency chain — predecessor lineage timeline
 * (a-task-detail reference "Revisit & dependency chain" card).
 *
 * PRESENTATIONAL: renders the revisit / parent PREDECESSOR lineage as a
 * vertical timeline of clickable task nodes, entirely from data already on
 * the TaskDetailResponse envelope — `revisit_chain` ([this, predecessor, …,
 * original]), `parent_task_id`, and `direct_revisits` (tasks that revisit
 * THIS one). The current task node is highlighted.
 *
 * Honesty fence: predecessor / revised-by nodes are id-only links — the chain
 * arrays carry ids, not records, so there is no per-node status/agent/title to
 * render without fabricating it. Only the current node carries a real
 * StatusBadge + title (from the fetched TaskRecord). Forward *dependents*
 * traversal (the blocked-dependent graph the mockup hints at) needs backend
 * assembly and is intentionally omitted, never faked. The superseded-by
 * successor stays in the header lineage strip (already shipped + tested) to
 * avoid a duplicate rendering.
 * ================================================================ */

type ChainNodeState = 'done' | 'current' | 'pending';

/** Locale-neutral lineage role: the React key and the catalog lookup. */
type ChainRole = 'initiator' | 'parent' | 'revisitOf' | 'thisTask' | 'revisedBy';

const CHAIN_ROLE_KEY: Record<ChainRole, MessageKey> = {
  initiator: 'taskRuns.initiator',
  parent: 'tasks.detail.lineage.parent',
  revisitOf: 'tasks.detail.lineage.revisitOf',
  thisTask: 'tasks.detail.lineage.thisTask',
  revisedBy: 'tasks.detail.lineage.revisedBy',
};

interface ChainCardNode {
  id: string;
  role: ChainRole;
  state: ChainNodeState;
}

function chainDotClass(state: ChainNodeState): string {
  switch (state) {
    case 'current':
      return 'bg-accent-default ring-2 ring-offset-1 ring-offset-surface-raised';
    case 'done':
      return 'bg-status-open';
    case 'pending':
      return 'bg-border-strong';
  }
}

function ChainNodeItem({
  node,
  isLast,
  detailHref,
  current,
}: {
  node: ChainCardNode;
  isLast: boolean;
  detailHref: string;
  current?: { status: TaskRecord['status']; title: string | null };
}): JSX.Element {
  const { t } = useTranslation();
  return (
    <li className="flex gap-3">
      {/* Connector: node dot + vertical line to the next node */}
      <div className="flex flex-col items-center">
        <div
          className={`mt-3 h-2.5 w-2.5 shrink-0 rounded-full ${chainDotClass(node.state)}`}
        />
        {!isLast && <div className="bg-border-default mt-1 w-0.5 flex-1" />}
      </div>
      <div
        className={`mb-2 min-w-0 flex-1 rounded-md border p-3 ${
          node.state === 'current'
            ? 'border-accent-default bg-surface-sunken'
            : 'border-border-default'
        }`}
      >
        <p className="text-text-muted text-xs font-medium tracking-wider uppercase">
          {t(CHAIN_ROLE_KEY[node.role])}
        </p>
        <div className="mt-1 flex min-w-0 flex-wrap items-center gap-2 break-all">
          {node.state === 'current' ? (
            <IdBadge kind="task" id={node.id} />
          ) : (
            <IdBadge kind="task" id={node.id} to={detailHref} />
          )}
          {current && <WorkflowTaskStatusBadge status={current.status} />}
        </div>
        {current?.title && (
          <p className="text-text-secondary mt-1 truncate text-sm">
            {current.title}
          </p>
        )}
      </div>
    </li>
  );
}

function RevisitDependencyChain({
  task,
  initiator = false,
  revisitChain,
  directRevisits,
  routes,
}: {
  task: TaskRecord;
  initiator?: boolean;
  revisitChain: string[];
  directRevisits: string[];
  routes: ReturnType<typeof useTasksRoutes>;
}): JSX.Element | null {
  const { t } = useTranslation();
  const parentId = task.parent_task_id;
  // revisit_chain = [this, predecessor, …, original]; predecessors are
  // slice(1) reversed so they read oldest → newest ahead of the current node.
  const predecessors = revisitChain.slice(1).reverse();
  const hasLineage =
    !!parentId || predecessors.length > 0 || directRevisits.length > 0;
  if (!hasLineage) return null;

  const nodes: ChainCardNode[] = [];
  if (parentId) nodes.push({ id: parentId, role: initiator ? 'initiator' : 'parent', state: 'done' });
  for (const id of predecessors) {
    nodes.push({ id, role: 'revisitOf', state: 'done' });
  }
  nodes.push({ id: task.task_id, role: 'thisTask', state: 'current' });
  for (const id of directRevisits) {
    nodes.push({ id, role: 'revisedBy', state: 'pending' });
  }

  const title = snippet(task.brief, 72);
  return (
    <section className="mt-6">
      <h3 className="text-text-secondary mb-3 text-xs font-semibold tracking-wider uppercase">
        {t('tasks.detail.lineage.heading')}
      </h3>
      <ol>
        {nodes.map((n, i) => (
          <ChainNodeItem
            key={`${n.role}-${n.id}`}
            node={n}
            isLast={i === nodes.length - 1}
            detailHref={routes.detail(n.id)}
            current={
              n.state === 'current' ? { status: task.status, title } : undefined
            }
          />
        ))}
      </ol>
    </section>
  );
}

/* ================================================================
 * Chain + block context query
 * ================================================================ */

interface ChainWithBlock {
  presentation: TaskWorkflowPresentation | null;
  chain: ActiveChainResponse | null;
  blockedOnJobs: BlockedJobEntry[] | null;
  /** THR-037 §G: derived escalated flavor from the latest escalation audit. */
  escalationFlavor: string | null;
  /** DERIVE from escalation_superseded audit: successor task_id when this
   *  task was auto-resolved to SUPERSEDED. Null otherwise. */
  superseded_by_task_id: string | null;
  /** DERIVE from the latest `fanout_join` audit row: joined fan-out context.
   *  Null when the task never joined a fan-out. `active_fanout` is cleared
   *  after join, so this audit row is the only backing for the joined band. */
  joinedFanout: JoinedFanout | null;
  /** DERIVE from the latest `session_start` audit row: what the most recent
   *  session was launched with (THR-356). Null before any session. */
  /** Undefined when the response carried no audit log to read. */
  lastRun: LastRunSelection | null | undefined;
  /** Revisit lineage from the envelope: `[this, predecessor, …, original]`.
   *  Length 1 (or empty) means the task was never revisited. Backs the
   *  "Revisit & dependency chain" predecessor timeline. */
  revisitChain: string[];
  /** Task ids that revisit THIS task (forward, single-hop — NOT a dependents
   *  traversal). Rendered as trailing "Revised by" nodes on the chain. */
  directRevisits: string[];
  /** TASK-5522: derived work-status summary from the envelope. Null when the
   *  daemon response lacks it (legacy daemon / stubbed fixture) — the page
   *  then renders no execution-status card (empty behavior preserved). */
  workStatus: WorkStatusResponse | null;
  escalationReason: EscalationReason | null;
}

function parseEscalationReason(rr: Record<string, unknown>): EscalationReason | null {
  const value = rr.escalation_reason;
  if (!value || typeof value !== 'object') return null;
  const candidate = value as Record<string, unknown>;
  const nullableString = (field: unknown) => field === null || typeof field === 'string';
  if (
    !nullableString(candidate.primary) ||
    !nullableString(candidate.refusal_code) ||
    !nullableString(candidate.secondary)
  ) return null;
  return candidate as unknown as EscalationReason;
}

function parseWorkStatus(rr: Record<string, unknown>): WorkStatusResponse | null {
  const ws = rr.work_status;
  if (!ws || typeof ws !== 'object') return null;
  const candidate = ws as WorkStatusResponse;
  // Defensive shape gate: the card renders only when the envelope really
  // carried a usable summary — never fabricate one from partial data.
  if (typeof candidate.state !== 'string' || typeof candidate.applicable !== 'boolean') {
    return null;
  }
  return candidate;
}

function useChainWithBlock(slug: string | undefined, taskId: string | undefined, status?: TaskRecord['status']) {
  // task_blocked ends the event stream. A Continue read may still be
  // pending when the next result commits, with no further push to wake us.
  const escalated = useRef<string | null>(null);
  const scope = `${slug}:${taskId}`;
  useEffect(() => {
    if (status === 'escalated') escalated.current = scope;
    else if (escalated.current !== scope || (status && TERMINAL_STATUSES.has(status))) escalated.current = null;
  }, [scope, status]);
  return useQuery({
    queryKey: ['task', slug, taskId],
    queryFn: ({ signal }) => getTask(slug as string, taskId as string, { signal }),
    refetchInterval: ({ state }) => {
      const status = state.data?.task.status;
      return escalated.current === scope && (status === 'pending' || status === 'in_progress')
        ? 3000 : false;
    },
    select: (r): ChainWithBlock => {
      if (r.task?.task_id !== taskId) throw new Error('task_selection_mismatch');
      const rr = r as Record<string, unknown>;
      const bj = rr.blocked_on_jobs;
      const blockedOnJobs: BlockedJobEntry[] | null =
        Array.isArray(bj)
          ? bj.filter(
              (v): v is BlockedJobEntry =>
                typeof v === 'object' &&
                v !== null &&
                typeof (v as Record<string, unknown>).job_id === 'string',
            )
          : null;
      const sbti = rr.superseded_by_task_id;
      const rc = rr.revisit_chain;
      const revisitChain = Array.isArray(rc)
        ? rc.filter((v): v is string => typeof v === 'string')
        : [];
      const dr = rr.direct_revisits;
      const directRevisits = Array.isArray(dr)
        ? dr.filter((v): v is string => typeof v === 'string')
        : [];
      return {
        presentation: r.workflow_presentation ?? null,
        chain: r.active_chain ?? null,
        blockedOnJobs,
        escalationFlavor: classifyEscalationFlavor(
          latestEscalationReason(r.audit_log),
        ),
        superseded_by_task_id:
          typeof sbti === 'string' && sbti ? sbti : null,
        joinedFanout: latestFanoutJoin(r.audit_log),
        lastRun: r.history_truncated ? undefined : latestSessionSelection(r.audit_log),
        revisitChain,
        directRevisits,
        workStatus: parseWorkStatus(rr),
        escalationReason: parseEscalationReason(rr),
      };
    },
    enabled: !!slug && !!taskId,
  });
}

/* ================================================================
 * Property rail — labeled metadata grid (a-task-detail / TASKDET-03)
 * ================================================================ */

function formatDateTime(iso: string | null | undefined, locale: Locale): string | null {
  if (!iso) return null;
  return new Date(iso).toLocaleString(locale);
}

/** Localized label for a KNOWN work-status state; an unknown state keeps the
 *  daemon-supplied label verbatim. */
const WORK_STATE_LABEL_KEY: Record<string, MessageKey> = {
  newly_started: 'tasks.exec.label.newlyStarted',
  recent_progress: 'tasks.exec.label.recentProgress',
  stale_no_receipt: 'tasks.exec.label.staleNoReceipt',
  stale_old_receipt: 'tasks.exec.label.staleOldReceipt',
  heartbeat_stale: 'tasks.exec.label.heartbeatStale',
  heartbeat_unavailable: 'tasks.exec.label.heartbeatUnavailable',
  unavailable: 'tasks.exec.label.unavailable',
  not_applicable: 'tasks.exec.label.notApplicable',
};

/** Only the founder is distinguishable; every other agent is a worker. */
function chipRole(name: string): 'worker' | 'founder' {
  return name === 'founder' ? 'founder' : 'worker';
}

/** One label/value row inside the property rail card. */
function RailRow({
  label,
  children,
  valueClassName,
}: {
  label: string;
  children: ReactNode;
  valueClassName?: string;
}): JSX.Element {
  return (
    <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
      <dt className="text-text-muted w-20 shrink-0 text-xs">{label}</dt>
      <dd
        className={`${valueClassName ?? 'min-w-0'} flex-1 break-words`}
      >
        {children}
      </dd>
    </div>
  );
}

// Job lifecycle -> the shared Pasture tone vocabulary (same tones StatusBadge
// uses for pending/completed/failed); unknown statuses stay neutral.
const JOB_STATUS_TONE: Record<string, Tone> = {
  pending: 'attention',
  running: 'info',
  completed: 'positive',
  failed: 'danger',
  rejected: 'neutral',
};

/**
 * Rail 'Job' value: live jobs (pending/running/unknown) first, then finished
 * (completed/failed/rejected), each under a counted label. Empty groups are
 * omitted. Every entry keeps the job link and shows its status tag.
 */
function RailJobGroups({ jobs, slug }: { jobs: JobRecord[]; slug: string | undefined }): JSX.Element {
  const { t } = useTranslation();
  const { running, finished } = partitionJobsByLifecycle(jobs);
  const groups = [
    { key: 'running', label: t('tasks.rail.jobsRunning', { count: running.length }), items: running },
    { key: 'finished', label: t('tasks.rail.jobsFinished', { count: finished.length }), items: finished },
  ].filter((g) => g.items.length > 0);
  return (
    <div className="flex flex-col gap-2">
      {groups.map((g) => (
        <div key={g.key} data-testid={`rail-jobs-${g.key}`}>
          <div className="text-text-secondary mb-1 text-xs font-medium">{g.label}</div>
          <ul className="flex flex-col gap-1">
            {g.items.map((j) => (
              <li key={j.id} className="flex min-w-0 flex-wrap items-center gap-x-2 gap-y-0.5">
                {slug ? (
                  <Link
                    to={`/orgs/${slug}/jobs/${j.id}`}
                    className="text-accent-default break-all font-mono text-xs hover:underline"
                  >
                    {j.id}
                  </Link>
                ) : (
                  <span className="break-all font-mono text-xs">{j.id}</span>
                )}
                <StatusBadge tone={JOB_STATUS_TONE[j.status] ?? 'neutral'} label={j.status} />
              </li>
            ))}
          </ul>
        </div>
      ))}
    </div>
  );
}

/**
 * Execution status card — TASK-5522 right-rail summary of observed work
 * activity, rendered from the server-derived `work_status` envelope field
 * (same task-detail fetch — no extra endpoint).
 *
 * Honesty contract: the card visibly separates the heartbeat/liveness
 * observation (its own labeled row with an explicit freshness suffix) from
 * the actual agent-written update row, which is populated ONLY from a real
 * `progress` audit receipt. Distinguish withheld history from a confirmed
 * absence of updates. A fresh heartbeat alone never implies progress.
 */
export function ExecutionStatusDetails({ status }: { status: WorkStatusResponse }): JSX.Element {
  const { locale, t } = useTranslation();
  const start = formatDateTime(status.session_start_ts, locale);
  const hbTs = formatDateTime(status.heartbeat?.timestamp ?? null, locale);
  const hbFreshness = status.heartbeat?.freshness;
  const hbSuffix =
    hbFreshness === 'fresh'
      ? t('tasks.exec.fresh')
      : hbFreshness === 'stale'
        ? t('tasks.exec.stale')
        : t('tasks.exec.unavailable');
  const prog = status.latest_progress;
  const progTs = formatDateTime(prog?.timestamp ?? null, locale);
  const stateLabel = Object.prototype.hasOwnProperty.call(WORK_STATE_LABEL_KEY, status.state)
    ? t(WORK_STATE_LABEL_KEY[status.state])
    : status.label;

  return (
    <section aria-label={t('tasks.exec.heading')} className="min-w-0">
      <h3 className="text-text-secondary mb-3 text-xs font-semibold tracking-wider uppercase">
        {t('tasks.exec.heading')}
      </h3>
      <dl className="min-w-0 space-y-3 text-sm">
          <RailRow label={t('tasks.exec.state')}>
            <span className="text-text-primary font-medium">{stateLabel}</span>
          </RailRow>
          {start && (
            <RailRow label={t('tasks.exec.start')}>
              <span className="text-text-primary font-mono text-xs tabular-nums">
                {start}
              </span>
            </RailRow>
          )}
          <RailRow label={t('tasks.exec.heartbeat')}>
            <span className="text-text-primary font-mono text-xs tabular-nums">
              {hbTs ?? t('tasks.exec.noneObserved')}{' '}
              <span className="text-text-muted">{hbSuffix}</span>
            </span>
          </RailRow>
          {status.applicable ? (
            <RailRow label={t('tasks.exec.update')}>
              {prog ? (
                <span className="text-text-secondary min-w-0">
                  {progTs}
                  {prog.message ? (
                    <span className="text-text-primary"> — {prog.message}</span>
                  ) : (
                    <span className="text-text-muted"> {t('tasks.exec.contentUnavailable')}</span>
                  )}
                </span>
              ) : status.reason === 'history_truncated' ? (
                <span className="text-text-secondary">{t('tasks.exec.updateUnavailable')}</span>
              ) : (
                <span className="text-status-escalated font-medium">
                  {t('tasks.exec.noUpdate')}
                </span>
              )}
            </RailRow>
          ) : (
            <RailRow label={t('tasks.exec.reason')}>
              <span className="text-text-secondary font-mono text-xs">
                {status.reason ?? '—'}
              </span>
            </RailRow>
          )}
      </dl>
    </section>
  );
}

/**
 * Metadata rail — right-rail card styled per the a-task-detail reference
 * (TASKDET-03), mirroring the JobDetailPage PropertyRail idiom (JOBDET-01).
 *
 * Renders ONLY property-grid fields with a real backing value in the
 * TaskRecord payload the page already fetches: Status, Assignee, Thread,
 * Job, Created. The reference's Executor / Churn (token usage) / Priority
 * rows have NO backing field in the task-detail contract, so they are
 * honestly omitted rather than fabricated — surfacing them would need a
 * daemon/data-contract change, out of scope for this presentation-only leg.
 */
/** First non-empty brief line, shortened, as a dialog subtitle. */
function briefTitle(brief: string | null | undefined): string {
  const line = (brief ?? '').split('\n').map((l) => l.trim()).find(Boolean) ?? '';
  return line.length > 80 ? `${line.slice(0, 79)}…` : line;
}

export function TaskStatusCard({
  task,
  slug,
  jobs,
  workStatus,
  blockedOnJobs = null,
  lastRun = { status: 'loading' },
}: {
  task: TaskRecord;
  slug: string | undefined;
  jobs: JobRecord[];
  workStatus: WorkStatusResponse | null;
  blockedOnJobs?: BlockedJobEntry[] | null;
  lastRun?: LastRunState;
}): JSX.Element {
  const { locale, t } = useTranslation();
  // THR-441: an explicit discussion projection (including `unavailable`) wins over legacy fields.
  const threadId = threadRef(task);
  const withheld = task.discussion?.kind === 'manual' && task.discussion.delivery === 'withheld';
  const created = formatDateTime(task.created_at, locale);
  const held = task.pause?.effective_hold === true;
  const childrenSettled = childWaitState(task) === 'continuation_pending';

  return (
    <aside aria-label={t('tasks.rail.label')} className="min-w-0 lg:w-80 lg:shrink-0">
      <div className="border-border-default bg-surface-raised min-w-0 rounded-md border p-4">
        <h2 className="text-text-secondary mb-3 text-xs font-semibold tracking-wider uppercase">
          {t('tasks.rail.heading')}
        </h2>
        <dl className="space-y-3 text-sm">
          <RailRow label={t('tasks.rail.status')}>
            <span className="inline-flex max-w-full flex-wrap">
              <WorkflowTaskStatusBadge
                status={task.status}
                waitingQualifier={detailWaitingQualifier(task, blockedOnJobs, t)}
              />
            </span>
          </RailRow>
          {task.block_kind && !held && !childrenSettled && (
            <RailRow label={t('tasks.rail.blockKind')}>
              <span className="text-text-secondary break-words font-mono text-xs">
                {task.block_kind}
              </span>
            </RailRow>
          )}
          {task.assigned_agent && (
            <RailRow label={t('tasks.rail.assignee')}>
              <span className="block max-w-full">
                <AgentChip
                  name={task.assigned_agent}
                  role={chipRole(task.assigned_agent)}
                  wrap
                />
              </span>
            </RailRow>
          )}
          {typeof threadId === 'string' && threadId && (
            <RailRow label={t('tasks.rail.thread')}>
              <span className="flex flex-wrap items-center gap-1.5">
                <IdBadge
                  id={threadId}
                  kind="thread"
                  to={slug ? `/orgs/${slug}/threads/${threadId}` : undefined}
                />
                {task.originating_task_id && task.originating_task_id !== task.task_id && (
                  <span title={t('tasks.detail.revisitOf', { id: task.originating_task_id })}>
                    ↩ <IdBadge
                      id={task.originating_task_id}
                      kind="task"
                      to={slug ? `/orgs/${slug}/tasks/${task.originating_task_id}` : undefined}
                    />
                  </span>
                )}
              </span>
            </RailRow>
          )}
          {withheld && (
            <RailRow label={t('tasks.discuss.resultNotShared')}>
              <span className="text-text-secondary block text-xs break-words">
                {withheldReason(task.discussion?.reason ?? null, t)} {t('tasks.discuss.resultNotSharedBody')}
              </span>
            </RailRow>
          )}
          {jobs.length > 0 && (
            <RailRow label={t('tasks.rail.job')} valueClassName="min-w-0">
              <RailJobGroups jobs={jobs} slug={slug} />
            </RailRow>
          )}
          {created && (
            <RailRow label={t('tasks.rail.created')}>
              <span className="text-text-primary font-mono text-xs tabular-nums">
                {created}
              </span>
            </RailRow>
          )}
        </dl>
        {workStatus && !held && !childrenSettled && (
          <div className="border-border-default mt-4 min-w-0 border-t pt-4">
            <ExecutionStatusDetails status={workStatus} />
          </div>
        )}
        <TaskSelectionSummary task={task} lastRun={lastRun} />
      </div>
      {/* THR-390 PR7: mounted only inside a loaded task; gets the ID, never the status.
          Keyed on org + task so the card, its dialogs, baseline and draft never
          survive a task-identity change (e.g. browser Back between cached tasks). */}
      {features.task_attributes_ui && (
        <TaskAttributesCard key={`${slug ?? ''}:${task.task_id}`} taskId={task.task_id} taskTitle={briefTitle(task.brief)} />
      )}
    </aside>
  );
}

const WITHHELD_KEYS: Record<string, MessageKey> = {
  thread_archived: 'tasks.discuss.withheld.threadArchived',
  audience_changed: 'tasks.discuss.withheld.audienceChanged',
  native_thread: 'tasks.discuss.withheld.nativeThread',
};

/** Known withholding reasons are translated; an unknown one stays verbatim. */
function withheldReason(reason: string | null, t: (key: MessageKey, params?: MessageParams) => string): string {
  if (!reason) return '';
  return Object.prototype.hasOwnProperty.call(WITHHELD_KEYS, reason)
    ? t(WITHHELD_KEYS[reason])
    : t('tasks.discuss.withheld.other', { reason });
}

/* ================================================================
 * Main pane
 * ================================================================ */

const TERMINAL_STATUSES: ReadonlySet<string> = new Set([
  'failed',
  'completed',
  'cancelled',
  'superseded',
]);

export function TaskDetailPage(): JSX.Element {
  const { slug, task_id: taskIdParam } = useParams<{ slug: string; task_id: string }>();
  const taskId = taskIdParam ?? '';
  const routes = useTasksRoutes();
  const { locale, t, render } = useTranslation();
  const location = useLocation();
  const subtaskScope = `${slug ?? ''}:${taskId}`;
  const subtaskReturn = useSubtaskReturn(subtaskScope);
  const taskQuery = useTask(taskId);
  const task = {...taskQuery, data: !taskQuery.isError && taskQuery.data?.task_id === taskId ? taskQuery.data : undefined};
  const recall = useTaskRecall(taskId);
  const jobsQuery = useJobsList({ task_id: taskId, status: 'all', limit: 100 });
  const chainQuery = useChainWithBlock(slug, taskId, task.data?.status);
  const workflowQuery = useTaskRunGroups(taskId);
  const presentation = !chainQuery.isError ? chainQuery.data?.presentation : null;
  const workflowData = !workflowQuery.isError && workflowQuery.data && !isProjectionUnavailable(workflowQuery.data) ? workflowQuery.data : null;
  const entries = workflowData?.runs ?? [];
  const sourceRuns = entries.filter(e => (e.abi === '@1' ? e.run : e).tasks.some(link => link.relationship === 'source' && link.task_id === taskId));
  const stepRun = entries.find(e => (e.abi === '@1' ? e.run : e).tasks.some(link => link.relationship === 'visit' && link.task_id === taskId));
  const stepRunId = stepRun ? stepRun.abi === '@1' ? stepRun.run.id : stepRun.id : null;
  const heldRuns = sourceRuns.filter(e => (e.abi === '@1' ? e.run : e).state === 'held').length;
  const [dialog, setDialog] = useState<
    null | 'cancel' | 'revisit' | 'resolve-continue' | 'discuss'
  >(null);
  const threadRoutes = useThreadRoutes();
  const navigate = useNavigate();
  const discussionActions = useTaskDiscussion(taskId);
  const discussion = task.data?.discussion;
  const discussionThread = discussion?.thread_id ?? null;
  // Stored sends for this step on the current target are recovered whatever the link state.
  const targetIdentity = useTargetIdentity();
  const pendingDiscussions = usePendingDiscussions(targetIdentity, slug ?? '', taskId);
  // The server already named this tree's destination in this tab; the cached
  // "none" is stale until the refetch lands, so Discuss task stays hidden.
  const knownWinner = useDiscussionWinners(targetIdentity, slug ?? '')[taskId] ?? null;
  // The composer (and any reopened draft) belongs to the target, org and step
  // it was opened for. This route component is reused across task IDs, so a
  // change of any of them closes it instead of carrying it to another scope.
  const discussScopeKey = `${targetIdentity ?? ''}:${slug ?? ''}:${taskId}`;
  const [discussFor, setDiscussFor] = useState<{ scopeKey: string; editing?: PendingDiscussionSend } | null>(null);
  const discussOpen = dialog === 'discuss' && discussFor?.scopeKey === discussScopeKey;
  useEffect(() => {
    if (discussFor && discussFor.scopeKey !== discussScopeKey) {
      setDiscussFor(null);
      setDialog((current) => (current === 'discuss' ? null : current));
    }
  }, [discussFor, discussScopeKey]);
  const dialogOrigin = useRef<HTMLButtonElement | null>(null);
  const openDialog = (next: Exclude<typeof dialog, null>, origin: HTMLButtonElement) => {
    dialogOrigin.current = origin;
    setDialog(next);
  };
  useEffect(() => {
    // These page-owned dialogs have no Radix DialogTrigger. Return to the
    // actual action node; locale changes keep that node and the open draft.
    if (dialog === null) {
      const origin = dialogOrigin.current;
      dialogOrigin.current = null;
      if (origin?.isConnected && !origin.disabled) origin.focus();
    }
  }, [dialog]);

  // THR-037 Change B dual-read: Path B top-level `escalated` status OR
  // legacy `blocked` + `escalated` block_kind (transition window).
  const isEscalated =
    task.data?.status === 'escalated' ||
    (task.data?.status === 'blocked' && task.data?.block_kind === 'escalated');
  const isTerminal = task.data ? TERMINAL_STATUSES.has(task.data.status) : false;
  const isFailed = task.data?.status === 'failed';
  const note = task.data ? (task.data as { note?: unknown }).note : undefined;
  const failureNote = isFailed ? taskFailureNote(note, t('tasks.group.status.failed')) : null;
  const escalationNote =
    isEscalated && typeof note === 'string' && note ? note : null;
  const projectedEscalation = chainQuery.data?.escalationReason ?? null;
  const escalation = isEscalated && (projectedEscalation?.primary || projectedEscalation?.secondary)
    ? projectedEscalation
    : escalationNote && !escalationNote.startsWith('authority_v2_refusal:')
      ? { primary: escalationNote }
      : null;
  const rawRecall = !recall.isError ? selectedRecall(recall.data, taskId) : null;
  const runsFailed = workflowQuery.isError || isProjectionUnavailable(workflowQuery.data);
  const validRecall = rawRecall && presentation ? presentTaskTree(rawRecall, presentation, runsFailed) : null;
  // The Subtasks list never promotes node tasks to loose rows: with the run list unavailable they are grouped
  // under its Unavailable row (and stay in the execution tree below), out of the top-level count.
  const subtaskRecall = rawRecall && presentation ? presentTaskTree(rawRecall, presentation, false) : null;
  // A failed refresh keeps the last loaded runs as stale; an empty retained list is unavailable, never zero.
  const runsState: RunsState = workflowData ? workflowQuery.refreshFailed ? sourceRuns.length ? 'stale' : 'fail' : 'ok'
    : runsFailed ? 'fail' : 'loading';
  const subtasksWithRuns = !(runsState === 'ok' && sourceRuns.length === 0);
  // The ordinary rows come from recall (and the presentation that classifies them): while either is still
  // pending the list is incomplete, so a Back restore waits for it to resolve or fail.
  const subtaskRowsPending = (recall.data === undefined && !recall.isError) || (chainQuery.data === undefined && !chainQuery.isError);
  // Recall supplies the children. Only the current task envelope owns
  // the root status and request, even if a prior recall finishes last.
  const recallNode = validRecall && task.data ? {
    ...validRecall,
    status: task.data.status,
    escalation_reason: isEscalated ? projectedEscalation : null,
    output_summary: validRecall.status === task.data.status && !isEscalated
      ? validRecall.output_summary : null,
  } : null;
  const brief = task.data?.brief ?? '';
  // §G derived escalated flavor (graceful: null → plain "escalated").
  const escalationFlavor = isEscalated ? chainQuery.data?.escalationFlavor ?? null : null;

  const fanoutCtx = parseActiveFanout(task.data?.active_fanout);
  // ── Fan-out status band derivation ──────────────────────────────────────
  // Three lifecycle states, all DERIVED from data already fetched. Regular
  // (non-fan-out) tasks produce `null` and render no band. Honesty rules from
  // the TASK-1696 Step 0 note are enforced in fanout.ts (no fabricated data).
  const recallChildren = validRecall?.children;
  const joinedFanout = chainQuery.data?.joinedFanout ?? null;
  interface FanoutBandData {
    mode: FanoutMode;
    width: number | null;
    counts: ChildStatusCounts | null;
    plannedChildren: FanoutPlannedChild[];
  }
  let fanoutBand: FanoutBandData | null = null;
  if (fanoutCtx?.status === 'spawned') {
    // Spawned metadata identifies the context; exact membership admits current row counts.
    fanoutBand = {
      mode: 'spawned',
      width: fanoutCtx.width,
      counts: summarizeChildStatuses(recallChildren, fanoutCtx.childrenIds, fanoutCtx.width),
      plannedChildren: [],
    };
  } else if (joinedFanout) {
    // Joined: active_fanout is cleared after join, so counts come from recall
    // children and width from the fanout_join audit row.
    fanoutBand = {
      mode: 'joined',
      width: joinedFanout.width,
      counts: summarizeChildStatuses(recallChildren, joinedFanout.childrenIds, joinedFanout.width),
      plannedChildren: [],
    };
  }

  // THR-292 seq77: ordinary header actions share one row with the root Pause control.
  const headerActions = (
    <>
      {/* THR-441: one discussion per tree. A destination opens; none offers the composer. */}
      {discussionThread ? (
        <Button size="sm" variant="outline" asChild>
          <Link to={threadRoutes.detail(discussionThread)} aria-label={t('tasks.discuss.openThreadAria', { thread: discussionThread })}>
            {t('tasks.discuss.openThread')}
          </Link>
        </Button>
      ) : discussion?.kind === 'none' && !knownWinner ? (
        <Button size="sm" variant="outline" onClick={(event) => { setDiscussFor({ scopeKey: discussScopeKey }); openDialog('discuss', event.currentTarget); }}>
          {t('tasks.discuss.action')}
        </Button>
      ) : discussion?.kind === 'unavailable' ? (
        <Button
          size="sm"
          variant="ghost"
          title={t('tasks.discuss.unavailableReason')}
          onClick={() => void discussionActions.refresh()}
        >
          {t('tasks.discuss.unavailable')} · {t('common.retry')}
        </Button>
      ) : null}
      {isEscalated ? (
        <>
          {/* THR-080: Continue via resolve-escalation; Cancel via
              generic /cancel route (removed from resolve vocabulary). */}
          <Button size="sm" onClick={(event) => openDialog('resolve-continue', event.currentTarget)}>
            {t('tasks.detail.continue')}
          </Button>
          <Button
            size="sm"
            variant="ghost"
            onClick={(event) => openDialog('cancel', event.currentTarget)}
          >
            {t('tasks.detail.cancel')}
          </Button>
        </>
      ) : (
        <>
          <Button size="sm" variant="ghost" onClick={(event) => openDialog('revisit', event.currentTarget)}>
            {t('tasks.detail.revisit')}
          </Button>
          <Button
            size="sm"
            variant="ghost"
            onClick={(event) => openDialog('cancel', event.currentTarget)}
            disabled={isTerminal}
            title={
              isTerminal
                ? t('tasks.detail.cannotCancel', { status: task.data?.status ?? '' })
                : undefined
            }
          >
            {t('tasks.detail.cancel')}
          </Button>
        </>
      )}
      {slug && (
        <Link
          to={`/orgs/${slug}/audit?task_id=${taskId}`}
          className="text-accent-text ml-auto self-center text-xs hover:underline"
        >
          {t('tasks.detail.viewAudit')}
        </Link>
      )}
    </>
  );

  // The independent native classification must arrive before any task row or
  // parent is rendered. A late workflow response cannot flash a carrier.
  // The open composer sits at a fixed position outside the refresh-dependent
  // page body: a failed task or chain refresh (for example after another
  // tab's send committed) never unmounts it or loses its unsent text. It
  // keeps the last task snapshot of its own scope, and Send stays disabled
  // until both authoritative reads are available again.
  const discussTask = taskQuery.data?.task_id === taskId ? taskQuery.data : undefined;
  const discussDialog = discussOpen && discussTask ? (
    <DiscussTaskDialog
      key={discussScopeKey}
      task={discussTask}
      unavailable={!task.data || !presentation}
      editing={discussFor?.editing}
      onClose={() => { setDialog(null); setDiscussFor(null); }}
      onCommitted={(threadId) => { setDialog(null); setDiscussFor(null); navigate(threadRoutes.detail(threadId)); }}
    />
  ) : null;

  if (!presentation) return (
    <>
      <ContentWrap>{chainQuery.isError || chainQuery.data
        ? <WorkflowUnavailable retry={() => chainQuery.refetch()} /> : <WorkflowSkeleton />}</ContentWrap>
      {discussDialog}
    </>
  );
  if (presentation.is_carrier) return <Navigate replace to={presentation.parent_task_id ? routes.detail(presentation.parent_task_id) : routes.inbox()} />;
  const shownTask = task.data ? { ...task.data, parent_task_id: presentation.parent_task_id } : null;

  return (
    <>
      <ContentWrap scrollRef={subtaskReturn.scrollRef}>
          {/* Back-nav — return to the roots list */}
          <nav className="mb-4">
            <Link
              to={routes.inbox()}
              className="text-text-muted hover:text-text-primary text-xs transition-colors"
            >
              {t('tasks.detail.back')}
            </Link>
          </nav>

          {/* Two-column body: primary content + right-rail property grid (TASKDET-03) */}
          <div className="flex flex-col gap-8 lg:flex-row lg:items-start">
            <div className="min-w-0 flex-1">
          {/* Header — identity card */}
          <header className="border-border-default border-b pb-4">
            {presentation.is_step && stepRunId && <WorkflowStepContext runId={stepRunId} taskId={taskId} base={`/orgs/${slug}`} />}
            <h1 className="flex flex-wrap items-center gap-2">
              <span className="font-display text-h1 text-text-primary min-w-0 max-w-full font-medium break-all">
                {taskId}
              </span>
              {task.data && (
                <WorkflowTaskStatusBadge
                  status={task.data.status}
                  waitingQualifier={detailWaitingQualifier(task.data, chainQuery.data?.blockedOnJobs ?? null, t)}
                />
              )}
              <RunHeldBadge count={heldRuns} />
              {escalationFlavor && (
                <span className="text-text-muted text-xs font-medium">
                  ·{' '}
                  {Object.prototype.hasOwnProperty.call(FLAVOR_LABEL_KEY, escalationFlavor)
                    ? t(FLAVOR_LABEL_KEY[escalationFlavor])
                    : escalationFlavor}
                </span>
              )}
            </h1>
            {task.data && (
              <div className="text-text-muted mt-2 flex flex-wrap items-center gap-x-2 gap-y-1 font-mono text-xs tabular-nums">
                <span>{task.data.team}</span>
                {!presentation.is_step && presentation.parent_task_id && (
                  <span>
                    {render('tasks.detail.parent', {
                      id: (
                        <Link
                          to={routes.detail(presentation.parent_task_id!)}
                          className="text-id-task hover:underline"
                        >
                          {presentation.parent_task_id}
                        </Link>
                      ),
                    })}
                  </span>
                )}
                {task.data.revisit_of_task_id && (
                  <span>
                    {render('tasks.detail.revisitOf', {
                      id: (
                        <Link
                          to={routes.detail(task.data.revisit_of_task_id)}
                          className="text-id-task hover:underline"
                        >
                          {task.data.revisit_of_task_id}
                        </Link>
                      ),
                    })}
                  </span>
                )}
                {chainQuery.data?.superseded_by_task_id && (
                  <span>
                    {render('tasks.detail.supersededBy', {
                      id: (
                        <Link
                          to={routes.detail(chainQuery.data.superseded_by_task_id)}
                          className="text-id-task hover:underline"
                        >
                          {chainQuery.data.superseded_by_task_id}
                        </Link>
                      ),
                    })}
                  </span>
                )}
              </div>
            )}
            {presentation.is_step && !stepRunId && !workflowData && (workflowQuery.isError || isProjectionUnavailable(workflowQuery.data) ? <WorkflowUnavailable retry={() => workflowQuery.refetch()} /> : <WorkflowSkeleton />)}
            {failureNote && (
              <div
                role="alert"
                className="bg-tier-red-tint text-status-abandoned mt-3 rounded-md px-3 py-2 text-sm"
              >
                <span className="font-semibold">{t('tasks.detail.failureReason')}</span>{' '}
                <span className="font-mono">{failureNote}</span>
              </div>
            )}
            {escalation && (
              <div className="bg-attention-soft text-text-primary text-body mt-3 rounded-md px-3 py-2">
                <EscalationText value={escalation} t={t} />
              </div>
            )}
            {task.data?.status === 'in_progress' && task.data.block_kind === 'delegated'
              && !task.data.pause?.effective_hold
              && (!childWaitState(task.data) || childWaitState(task.data) === 'unavailable')
              && <p className="text-text-secondary mt-2 text-xs">{t('tasks.waiting.childUnavailable')}</p>}
            {discussion?.kind === 'unavailable' && (
              <p className="text-text-secondary mt-2 text-xs">{t('tasks.discuss.unavailableReason')}</p>
            )}
            <TaskPauseControls task={task.data} routes={routes} actions={headerActions} />
            <div className="mt-3 empty:hidden">
              {targetIdentity && (
                <DiscussionRecovery
                  scope={{ target: targetIdentity, slug: slug ?? '', taskId }}
                  records={pendingDiscussions}
                  latest={task.data ? { discussion: task.data.discussion } : null}
                  onEdit={(record) => { setDiscussFor({ scopeKey: discussScopeKey, editing: record }); setDialog('discuss'); }}
                />
              )}
            </div>
          </header>

          {/* Fan-out status band — spawned / prior audit join. Only mounted
              when real fan-out evidence exists; regular tasks render nothing. */}
          {fanoutBand && task.data && (
            <FanoutBand
              task={task.data}
              mode={fanoutBand.mode}
              width={fanoutBand.width}
              counts={fanoutBand.counts}
            />
          )}

          {/* Body */}
          <section className="py-4">
            {task.data?.brief && <BriefSection brief={brief} />}

            {shownTask && (
              <RevisitDependencyChain
                task={shownTask}
                initiator={presentation.is_step}
                revisitChain={chainQuery.data?.revisitChain ?? []}
                directRevisits={chainQuery.data?.directRevisits ?? []}
                routes={routes}
              />
            )}

            {!validRecall && <RecallFallback recall={recall} loadingKey="tasks.detail.subtasks.loading" className="mt-6" />}
            {validRecall && !subtasksWithRuns && <ExecutionSubtasks recall={validRecall} />}
            {subtasksWithRuns && (
              <div data-subtasks data-subtasks-loading={subtaskRowsPending ? '' : undefined} onClickCapture={subtaskReturn.onClickCapture}>
                <TaskSubtasks
                  scope={subtaskScope}
                  base={`/orgs/${slug}`}
                  rawChildren={subtaskRecall && rawRecall ? rawRecall.children : []}
                  shownChildren={subtaskRecall?.children ?? []}
                  carrierIds={presentation.carrier_task_ids}
                  runs={sourceRuns}
                  runsState={runsState}
                  staleAt={runsState === 'stale' ? formatDateShapeFor(locale, workflowQuery.dataUpdatedAt, 'clock24') : null}
                  retryRuns={() => workflowQuery.refetch()}
                  paused={!!task.data?.pause?.effective_hold}
                  fallbackSteps={rawRecall ? presentTaskTree(rawRecall, presentation, true).children : []}
                  linkedRun={new URLSearchParams(location.search).get('run')}
                  restoring={subtaskReturn.restoring}
                  rowsPending={subtaskRowsPending}
                />
              </div>
            )}

            <section className="mt-6">
              <h3 className="text-text-secondary mb-2 text-xs font-semibold tracking-wider uppercase">
                {t('tasks.detail.recall.heading')}
              </h3>
              {recallNode ? (
                <TaskRecallTree node={recallNode} />
              ) : (
                <RecallFallback recall={recall} loadingKey="tasks.detail.recall.loading" />
              )}
            </section>

            <section className="mt-6">
              <h3 className="text-text-secondary mb-2 text-xs font-semibold tracking-wider uppercase">
                {t('tasks.detail.activity.heading')}
              </h3>
              <TaskEventsLog key={taskId} taskId={taskId} hiddenTaskIds={presentation.carrier_task_ids} />
            </section>

            {jobsQuery.data && jobsQuery.data.jobs.length > 0 && (
              <section className="mt-6">
                <h3 className="text-text-secondary mb-2 text-xs font-semibold tracking-wider uppercase">
                  {t('tasks.detail.jobs.heading')}
                </h3>
                <ul className="space-y-1 text-sm">
                  {jobsQuery.data.jobs.map((j) => (
                    <li key={j.id}>
                      {slug ? (
                        <Link
                          to={`/orgs/${slug}/jobs/${j.id}`}
                          className="text-accent-default font-mono hover:underline"
                        >
                          {j.id}
                        </Link>
                      ) : (
                        <span className="font-mono">{j.id}</span>
                      )}
                      {' — '}
                      {j.title}{' '}
                      <span className="text-text-muted">({j.status})</span>
                    </li>
                  ))}
                </ul>
              </section>
            )}
          </section>
            </div>

            {task.data && (
              <>
                <TaskStatusCard
                  task={task.data}
                  slug={slug}
                  jobs={jobsQuery.data?.jobs ?? []}
                  workStatus={chainQuery.data?.workStatus ?? null}
                  blockedOnJobs={chainQuery.data?.blockedOnJobs ?? null}
                  lastRun={
                    chainQuery.data
                      ? (chainQuery.data.lastRun === undefined
                        ? { status: 'unavailable' }
                        : { status: 'ready', value: chainQuery.data.lastRun })
                      : { status: chainQuery.isError ? 'unavailable' : 'loading' }
                  }
                />
              </>
            )}
          </div>
      </ContentWrap>
      {discussDialog}

      {dialog === 'cancel' && (
        <CancelTaskDialog taskId={taskId} onClose={() => setDialog(null)} />
      )}
      {dialog === 'revisit' && (
        <RevisitTaskDialog taskId={taskId} onClose={() => setDialog(null)} />
      )}
      {dialog === 'resolve-continue' && (
        <ResolveEscalationDialog
          intent="continue"
          taskId={taskId}
          onClose={() => setDialog(null)}
        />
      )}
    </>
  );
}
