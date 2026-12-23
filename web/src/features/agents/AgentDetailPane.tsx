import { OwnerSaveNotice, useConfigOwner } from '@/shared/owners';
import { REMOTE_OPS, isRemoteReadOnlyError, useRemoteReadOnly } from '@/lib/remotePolicy';
import { RemoteReadOnlyNote } from '@/shared/remotePolicy/RemoteReadOnlyNote';
import { classifySaveError } from '@/lib/owners/ownerRegistry';
import { AddressableNameEditor } from '@/shared/identities/AddressableNameEditor';
import { useIdentityPresentation } from '@/hooks/identities';
import { IdentityName } from '@/shared/identities/IdentityName';
import { SystemPromptEditor } from './SystemPromptEditor';
/**
 * AgentDetailPane — inline right detail/edit pane (Direction-A Pasture).
 *
 * Direction-A Pasture styling: font-display for agent name / section headings,
 * cards with shadow-pasture-sm + rounded-lg (18px), tag pills (rounded-full,
 * led dot), tabular-nums for counts/IDs.
 *
 * Sections: Header (agent identity), executor dropdown (live-derived from
 * useExecutorOptions — same source as AddAgentDialog, no hard-coded list),
 * repo/tool chips, system prompt collapsible, accountability metrics,
 * recent tasks/memory/jobs. Sticky save bar at the top, below the header.
 */
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { MessageCircle, Plus, X, AlertCircle } from 'lucide-react';
import { AgentTaskCard } from './AgentTaskCard';
import { Button } from '@/design-system/primitives/Button';
import {
  useAgentsList,
  useAgentTasks,
  useCleanupActivity,
  useManageAgentRepo,
  useSetAgentExecutor,
  useSetAgentModel,
} from '@/hooks/agents';
import { useTasksRoutes } from '@/hooks/tasks';
import { useJobsList } from '@/hooks/jobs';
import { useDensity } from '@/hooks/density';
import { useTeamsList } from '@/hooks/teams';
import { isEligiblePolicyManager } from '@/hooks/authorityPolicy';
import { Avatar } from '@/design-system/primitives/Avatar';
import { agentInitials } from './agentInitials';
import { useExecutorOptions } from '@/hooks/executor-options';
import { TeamEscalationPolicyEntryCard } from './TeamEscalationPolicyCard';
import { AgentKnowledge } from './instill/AgentKnowledge';
import { RetireAgentDialog } from './RetireAgentDialog';
import { useTranslation } from '@/hooks/i18n';
import { formatDateShapeFor } from '@/lib/i18n/format';
import { ORG_SECRET_CONTENT_REFUSED_KEY } from '@/lib/orgSecretRefusal';
import { classifyAgentError, renderAgentError, type AgentErrorView, type Translate } from './strings';

interface AgentDetailPaneProps {
  agentName: string;
  teamUrl: (team: string) => string;
  onClose: () => void;
  /** Called when the user clicks Start Thread for this agent. */
  onStartThread?: () => void;
  /** Called after this agent's retirement was confirmed. */
  onRetired?: (agentName: string) => void;
}

/** Sparse dirty-state tracker: only keys that differ from the last-saved snapshot. */
interface DirtyState {
  executor?: string;
  /** Per-agent model string; empty string = unset/default (matches CLI clear semantics). */
  model?: string;
  modelProvider?: string;
  reasoningEffort?: string;
  selectionExecutor?: string;
  /** Repos as a whole-dict replace: the current (possibly edited) map. */
  repos?: Record<string, string>;
  /** Names of repos removed since last save. */
  removedRepos?: Set<string>;
}

/**
 * One locale-neutral save-error entry. Held in state and rendered through `t`
 * on every render, so a locale switch re-translates the copy while daemon
 * diagnostics (via `classifyAgentError`) stay verbatim.
 */
type SaveErrorItem =
  | { kind: 'executorUnavailable'; name: string }
  | { kind: 'executor' | 'model' | 'modelProvider'; view: AgentErrorView }
  | { kind: 'repo'; name: string; view: AgentErrorView };

function renderSaveError(item: SaveErrorItem, t: Translate): string {
  switch (item.kind) {
    case 'executorUnavailable':
      return t('agents.detail.saveErr.executorUnavailable', { name: item.name });
    case 'executor':
      return t('agents.detail.saveErr.executor', { message: renderAgentError(item.view, t) });
    case 'modelProvider':
      return t('agents.detail.saveErr.modelProvider', { message: renderAgentError(item.view, t) });
    case 'model':
      return t('agents.detail.saveErr.model', { message: renderAgentError(item.view, t) });
    case 'repo':
      // An org-secret refusal never echoes the submitted repository name.
      if (item.view.kind === 'message' && item.view.key === ORG_SECRET_CONTENT_REFUSED_KEY) {
        return renderAgentError(item.view, t);
      }
      return t('agents.detail.saveErr.repo', { name: item.name, message: renderAgentError(item.view, t) });
  }
}

function useAccountabilityMetrics(agentName: string) {
  const tasksQuery = useAgentTasks(agentName);
  const tasks = tasksQuery.data?.tasks ?? [];
  const done = tasks.filter((t) => t.status === 'completed' || t.status === 'superseded').length;
  const total = tasks.length;
  // Acceptance rate = (APPROVE+PASS verdicts) / reviewed tasks.
  // review_verdict is not a first-class TaskRecord field (it's on the audit log);
  // the DERIVE route (D-2) that would compute it from the audit_log is not yet
  // built. v1 renders only task counts — real derived counts, never estimates.
  return { tasksQuery, done, total };
}

export function AgentDetailPane({ agentName, teamUrl, onClose, onStartThread, onRetired }: AgentDetailPaneProps): JSX.Element {
  const { slug } = useParams<{ slug: string }>();
  const { t, locale, render } = useTranslation();
  const agentsQuery = useAgentsList();
  const identityPresentation = useIdentityPresentation();
  const teamsQuery = useTeamsList();
  const { density } = useDensity();
  const taskRoutes = useTasksRoutes();
  const jobsQuery = useJobsList({ agent: agentName, status: 'all', limit: 10 });
  const { done, total, tasksQuery } = useAccountabilityMetrics(agentName);
  const cleanupQuery = useCleanupActivity(agentName);

  const setExecutor = useSetAgentExecutor();
  const setModel = useSetAgentModel();
  // S8-2b: model/effort is agent configuration (PUT …/model); read-only on a
  // remote Host. Other agent controls keep their existing behavior.
  const modelReadOnlyHost = useRemoteReadOnly(REMOTE_OPS.agentModel);
  const manageRepo = useManageAgentRepo();
  const executorOptions = useExecutorOptions();

  const agent = agentsQuery.data?.agents.find((a) => a.name === agentName);
  const policyAgent = agent?.team && agent.role
    ? { name: agent.name, team: agent.team, role: agent.role }
    : undefined;
  const repos = useMemo(() => agent?.repos ?? {}, [agent?.repos]);

  // --- Dirty state ---
  const [dirty, setDirty] = useState<DirtyState>({});
  const [saveError, setSaveError] = useState<SaveErrorItem[] | null>(null);
  const [saving, setSaving] = useState(false);
  const saveInFlight = useRef(false);
  const [repoAddName, setRepoAddName] = useState('');
  const [repoAddUrl, setRepoAddUrl] = useState('');
  const [showRepoAdd, setShowRepoAdd] = useState(false);
  const [retireOpen, setRetireOpen] = useState(false);
  const retireOpenerRef = useRef<HTMLButtonElement>(null);

  // Reset dirty state when the agent or org changes: the editor (including
  // Add repository staging) is bound to one org + agent.
  useEffect(() => {
    setRetireOpen(false);
    setDirty({});
    setSaveError(null);
    setSaving(false);
    setShowRepoAdd(false);
    setRepoAddName('');
    setRepoAddUrl('');
  }, [agentName, slug]);

  const isDirty = dirty.executor !== undefined || dirty.model !== undefined || dirty.modelProvider !== undefined || dirty.reasoningEffort !== undefined || dirty.repos !== undefined;
  const repoStagingDirty = showRepoAdd && (repoAddName.trim() !== '' || repoAddUrl.trim() !== '');

  // A display placeholder is never an executor identity for a draft or request.
  const selectedExecutor = dirty.executor ?? agent?.executor;
  const displayExecutor = selectedExecutor ?? '—';
  const displayModel = dirty.model ?? (dirty.executor ? '' : agent?.model ?? '');
  const displayProvider = dirty.modelProvider ?? (dirty.executor ? '' : agent?.model_provider ?? '');
  const displayEffort = dirty.reasoningEffort ?? (dirty.executor ? '' : agent?.reasoning_effort ?? '');
  const effortOption = [...executorOptions.selectable, ...executorOptions.unavailable]
    .find((option) => option.name === displayExecutor);
  const agentReady = !agentsQuery.isLoading && !agentsQuery.isError && !!agent?.executor;
  const selectionReady = agentReady && executorOptions.state === 'ready' && effortOption?.present === true;
  const providerMode = effortOption?.modelProviderMode;
  const providerHelp = providerMode === 'platform' ? 'agents.detail.providerClaude'
    : providerMode === 'prefix' ? 'agents.detail.providerOpenCode'
    : providerMode === 'flag' ? 'agents.detail.providerPi'
    : providerMode === 'config' ? 'agents.detail.providerCodex'
    : 'agents.detail.providerUnsupported';
  const effortSupported = selectionReady && effortOption?.present === true && (effortOption.kind === 'builtin' ||
    (effortOption.kind === 'custom' && (effortOption.reasoningEffortValues?.length ?? 0) > 0));
  const selectionHelpKey = agentsQuery.isLoading ? 'agents.detail.selectionLoading'
    : agentsQuery.isError ? 'agents.detail.selectionError'
    : !agent?.executor ? 'agents.detail.selectionMissing'
    : executorOptions.state === 'loading' ? 'agents.detail.selectionLoading'
    : executorOptions.state === 'error' ? 'agents.detail.executorError'
    : executorOptions.state === 'empty' ? 'agents.detail.selectionEmpty'
    : !selectionReady ? 'agents.detail.selectionUnavailable' : null;
  const effortHelpKey = selectionHelpKey ?? (!effortSupported ? 'agents.detail.effortUnsupported'
    : effortOption?.kind === 'custom' ? 'agents.detail.effortCustomHelp' : 'agents.detail.effortHelp');
  const displayRepos = dirty.repos ?? repos;

  // Is the agent's current executor (or the dirty value) available as a
  // selectable live option? Used to guard save + display.
  const currentExecutorName = agent?.executor ?? '';
  const liveSelectableNames = useMemo(
    () => new Set(executorOptions.selectable.map((o) => o.name)),
    [executorOptions.selectable],
  );
  const allLiveNames = useMemo(
    () => new Set([
      ...executorOptions.selectable.map((o) => o.name),
      ...executorOptions.unavailable.map((o) => o.name),
    ]),
    [executorOptions.selectable, executorOptions.unavailable],
  );
  // The current executor is "stale" when it is neither selectable nor
  // listed as unavailable — it has completely disappeared from the live
  // data (e.g., custom profile was removed). It must still be shown but
  // cannot be assigned.
  const currentExecutorIsStale =
    currentExecutorName !== '' && !allLiveNames.has(currentExecutorName);

  const onExecutorChange = useCallback((val: string) => {
    // Prevent selecting an unavailable option.
    if (saveInFlight.current || !agentReady || executorOptions.state !== 'ready' || !liveSelectableNames.has(val)) return;
    if (val === currentExecutorName) {
      setDirty((prev) => {
        const next = { ...prev };
        delete next.executor;
        delete next.model;
        delete next.modelProvider;
        delete next.reasoningEffort;
        delete next.selectionExecutor;
        return next;
      });
    } else {
      setDirty((prev) => {
        const next = { ...prev, executor: val, selectionExecutor: val };
        delete next.model;
        delete next.modelProvider;
        delete next.reasoningEffort;
        return next;
      });
    }
    setSaveError(null);
  }, [agentReady, executorOptions.state, currentExecutorName, liveSelectableNames]);

  const changeSelection = (field: 'model' | 'modelProvider' | 'reasoningEffort', value: string) => {
    if (saveInFlight.current || !selectionReady || !selectedExecutor) return;
    if ((field === 'modelProvider' && !providerMode) || (field === 'reasoningEffort' && !effortSupported)) return;
    const saved = { model: agent?.model, modelProvider: agent?.model_provider, reasoningEffort: agent?.reasoning_effort };
    setDirty((prev) => {
      const next = { ...prev };
      if (value === (prev.executor ? '' : saved[field] ?? '')) {
        delete next[field];
        if (next.model === undefined && next.modelProvider === undefined &&
            next.reasoningEffort === undefined && next.executor === undefined) delete next.selectionExecutor;
      } else {
        next[field] = value;
        next.selectionExecutor ??= selectedExecutor;
      }
      return next;
    });
    setSaveError(null);
  };

  // Repository draft actions refuse while a save is in flight: a newer draft
  // can never be cleared by the older save's success.
  const onRepoRemove = useCallback((key: string) => {
    if (saveInFlight.current) return;
    setDirty((prev) => {
      const current = prev.repos ?? { ...repos };
      const next = { ...current };
      delete next[key];
      const removed = new Set(prev.removedRepos ?? []);
      removed.add(key);
      return { ...prev, repos: next, removedRepos: removed };
    });
    setSaveError(null);
  }, [repos]);

  const onRepoAdd = useCallback(() => {
    const name = repoAddName.trim();
    const url = repoAddUrl.trim();
    if (saveInFlight.current || !name || !url) return;
    setDirty((prev) => {
      const current = prev.repos ?? { ...repos };
      return { ...prev, repos: { ...current, [name]: url } };
    });
    setRepoAddName('');
    setRepoAddUrl('');
    setShowRepoAdd(false);
    setSaveError(null);
  }, [repoAddName, repoAddUrl, repos]);

  // THR-387 S6-W2a: Main Agents config owner (executor / model + reasoning
  // effort via PUT .../agents/{name}/model / repos) for this agent.
  const owner = useConfigOwner({
    page: 'agents.agent',
    subject: agentName,
    org: slug ?? null,
    // Typed-but-not-added Add repository fields are part of this draft.
    dirty: isDirty || repoStagingDirty,
    draft: {
      ...dirty,
      removedRepos: dirty.removedRepos ? [...dirty.removedRepos] : undefined,
      repoStaging: showRepoAdd ? { name: repoAddName, url: repoAddUrl } : null,
    },
    onDiscard: () => {
      setDirty({});
      setSaveError(null);
      setShowRepoAdd(false);
      setRepoAddName('');
      setRepoAddUrl('');
    },
  });

  const hasSelectionDraft = dirty.executor !== undefined || dirty.model !== undefined || dirty.modelProvider !== undefined || dirty.reasoningEffort !== undefined;
  const canSave = agentReady && (!hasSelectionDraft || selectionReady);

  const onSave = useCallback(async () => {
    if (!slug || !isDirty || !canSave || !selectedExecutor || saveInFlight.current) return;
    // One owner ticket for the whole save; any unclassifiable failure makes
    // the result unknown, otherwise a refusal is a confirmed failure. No
    // ticket while a prior result is unknown: nothing is sent.
    const ticket = owner.begin();
    if (ticket === null) return;
    saveInFlight.current = true;
    setSaving(true);
    const rawErrors: unknown[] = [];
    try {
      setSaveError(null);
      const errors: SaveErrorItem[] = [];
      // S6-W2b: send nothing until native acknowledged this save as pending.
      // Held: the ticket settles failed (the owner notice says so).
      if (!(await owner.sendable())) {
        rawErrors.push({ status: 422 });
        return;
      }

      // Save executor if dirty — guard: don't send an executor that is no
      // longer selectable (e.g., refetched away or unavailable).
      if (dirty.executor && dirty.executor !== agent?.executor) {
        if (!liveSelectableNames.has(dirty.executor)) {
          errors.push({ kind: 'executorUnavailable', name: dirty.executor });
          rawErrors.push({ status: 422 });
          setSaveError(errors);
          return;
        } else {
          try {
            await setExecutor.mutateAsync({
              agentName,
              body: { executor: dirty.executor },
            });
            // A later model refusal must never replay a completed switch.
            setDirty((prev) => {
              const next = { ...prev };
              delete next.executor;
              return next;
            });
          } catch (err: unknown) {
            rawErrors.push(err);
            errors.push({ kind: 'executor', view: classifyAgentError(err, 'agents.error.saveFailed') });
            // Preserve dirty state on error — user can retry.
            setSaveError(errors);
            return;
          }
        }
      }

      // Save model and effort together against the CLI displayed by this draft.
      if (dirty.model !== undefined || dirty.modelProvider !== undefined || dirty.reasoningEffort !== undefined) {
        try {
          await setModel.mutateAsync({
            agentName,
            body: {
              ...(dirty.model !== undefined ? { model: dirty.model || null } : {}),
              ...(dirty.modelProvider !== undefined ? { model_provider: dirty.modelProvider || null } : {}),
              ...(dirty.reasoningEffort !== undefined ? { reasoning_effort: dirty.reasoningEffort || null } : {}),
              expected_executor: dirty.selectionExecutor ?? selectedExecutor,
            },
          });
        } catch (err: unknown) {
          rawErrors.push(err);
          const kind = (err as { code?: string } | null)?.code === 'invalid_model_provider' ? 'modelProvider' : 'model';
          errors.push({ kind, view: classifyAgentError(err, 'agents.error.saveFailed') });
        }
      }

      // Save repo changes if dirty
      if (dirty.repos) {
        const original = agent?.repos ?? {};
        const current = dirty.repos;
        // Removals
        for (const key of dirty.removedRepos ?? []) {
          if (!(key in current) && key in original) {
            try {
              await manageRepo.mutateAsync({
                agentName,
                body: { action: 'remove', repo_name: key },
              });
            } catch (err: unknown) {
            rawErrors.push(err);
              errors.push({ kind: 'repo', name: key, view: classifyAgentError(err, 'agents.error.removeFailed') });
            }
          }
        }
        // Adds
        for (const [key, url] of Object.entries(current)) {
          if (!(key in original)) {
            try {
              await manageRepo.mutateAsync({
                agentName,
                body: { action: 'add', repo_name: key, url },
              });
            } catch (err: unknown) {
            rawErrors.push(err);
              errors.push({ kind: 'repo', name: key, view: classifyAgentError(err, 'agents.error.addFailed') });
            }
          }
        }
        // Updates (repo existed before but URL changed)
        for (const [key, url] of Object.entries(current)) {
          if (key in original && original[key] !== url) {
            try {
              await manageRepo.mutateAsync({
                agentName,
                body: { action: 'update', repo_name: key, url },
              });
            } catch (err: unknown) {
            rawErrors.push(err);
              errors.push({ kind: 'repo', name: key, view: classifyAgentError(err, 'agents.error.updateFailed') });
            }
          }
        }
      }

      if (errors.length > 0) {
        setSaveError(errors);
      } else {
        setDirty({});
      }
    } finally {
      // No request was sent for a locally refused executor: nothing unknown.
      const outcome = rawErrors.some((err) => classifySaveError(err) === 'unknown')
        ? 'unknown'
        : rawErrors.length > 0 ? 'failed' : 'saved';
      owner.settle(ticket, outcome, rawErrors.find(isRemoteReadOnlyError));
      saveInFlight.current = false;
      setSaving(false);
    }
  }, [slug, isDirty, canSave, dirty, agentName, agent, selectedExecutor, setExecutor, setModel, manageRepo, liveSelectableNames, owner]);

  const onReset = useCallback(() => {
    if (saveInFlight.current) return;
    setDirty({});
    setSaveError(null);
  }, []);


  return (
    <section className="flex h-full flex-col">
      {/* --- Header --- */}
      <header className="border-border-default flex items-start gap-3.5 border-b px-6 py-4">
        {/* AGENTS-04: detail-hero avatar anchor (Direction-A `a-agents`),
            reusing the roster's role-colored initial chip. */}
        <Avatar initials={agentInitials(identityPresentation.name(agentName))} tone={agent?.role === 'manager' ? 'manager' : 'worker'} size="lg" />
        <div className="min-w-0 flex-1">
          <div className="flex items-center gap-3">
            <h2 className="font-display text-text-primary truncate text-xl font-medium">
              <IdentityName canonicalId={agentName} />
            </h2>
            <span
              aria-hidden="true"
              className={`inline-block h-2 w-2 shrink-0 rounded-full ${
                agent?.role === 'manager'
                  ? 'bg-agent-manager'
                  : 'bg-agent-worker'
              }`}
            />
          </div>
          <div className="text-text-muted mt-1 flex flex-wrap items-center gap-x-2 gap-y-0.5 text-xs">
            <span className="bg-surface-sunken border-border-default rounded-full border px-2 py-px text-xs font-medium">
              {agent?.role ?? '…'}
            </span>
            <span className="min-w-0 tabular-nums wrap-anywhere">
              {agent?.team ? (
                <Link className="text-accent-text focus-visible:ring-ring inline-flex min-h-8 max-w-full items-center rounded-sm underline underline-offset-2 focus-visible:ring-2 focus-visible:outline-none" to={teamUrl(agent.team)}>
                  {agent.team}
                </Link>
              ) : '—'}
              {teamsQuery.data?.teams.some((entry) => entry.name === agent?.team && entry.manager_kind === 'human')
                ? ` · ${t('agents.team.founderManaged')}` : ''}
            </span>
            {agent?.executor && (
              <>
                <span aria-hidden="true" className="text-text-muted">·</span>
                <span className="bg-accent-soft text-accent-text rounded-full px-2 py-px text-xs font-medium">
                  {agent.executor}
                </span>
              </>
            )}
            {agent?.model && (
              <>
                <span aria-hidden="true" className="text-text-muted">·</span>
                <span className="bg-surface-sunken border-border-default rounded-full border px-2 py-px text-xs font-medium">
                  {agent.model}
                </span>
              </>
            )}
          </div>
          {agent?.description && (
            <p className="text-text-secondary mt-2 text-sm leading-relaxed">{agent.description}</p>
          )}
        </div>
        {onStartThread ? (
          <Button size="sm" className="shrink-0" onClick={onStartThread}>
            <MessageCircle size={14} className="mr-1" aria-hidden="true" />
            {t('agents.detail.startThread')}
          </Button>
        ) : (
          <Button variant="ghost" size="sm" className="shrink-0" onClick={onClose} aria-label={t('common.close')}>
            <X size={16} />
          </Button>
        )}
      </header>

      {/* --- Save bar — sticky at the top of the pane (founder THR-404 msg 91),
          directly below the header, so Save/Reset stay reachable without
          scrolling to the bottom. AgentsPage's outer page column is the single
          scroll owner at all widths (THR-376 A13), so `sticky top-0` sticks to
          that container; the opaque background and z-index keep scrolled
          content from showing through. Shown only while dirty. --- */}
      {isDirty && (
        <footer className="border-border-default bg-surface-sunken sticky top-0 z-10 flex items-center justify-between gap-3 border-b px-4 py-3">
          <div className="flex items-center gap-2">
            {(owner.record?.status === 'failed' || owner.record?.status === 'unknown') ? (
              <OwnerSaveNotice
                owner={owner}
                className="text-xs"
                detail={saveError ? saveError.map((item) => renderSaveError(item, t)).join('; ') : null}
              />
            ) : saveError && (
              <div className="text-tier-red flex items-center gap-1.5 text-xs">
                <AlertCircle size={12} />
                <span>{t('agents.detail.saveError', { message: saveError.map((item) => renderSaveError(item, t)).join('; ') })}</span>
              </div>
            )}
            {!saveError && (
              <p className="text-text-muted text-xs">
                {t('agents.detail.unsaved')}
              </p>
            )}
          </div>
          <div className="flex gap-2">
            <Button variant="ghost" size="sm" onClick={onReset} disabled={saving}>
              {t('agents.detail.reset')}
            </Button>
            <Button size="sm" onClick={onSave} disabled={saving || !canSave || owner.saveRefused}>
              {saving ? t('agents.detail.saving') : t('agents.detail.save')}
            </Button>
          </div>
        </footer>
      )}

      {/* --- Editable fields — Pasture card sections --- */}
      {/* THR-376 r2 A13: AgentsPage's page column owns the single scroll at
          all widths; below md this pane keeps its content height (no clip). */}
      <div className="flex-1 space-y-6 px-6 py-4 max-md:overflow-y-auto">
        <AddressableNameEditor canonicalId={agentName} />
        {isEligiblePolicyManager(
          policyAgent,
          teamsQuery.data?.teams,
        ) && policyAgent && (
          <TeamEscalationPolicyEntryCard agent={policyAgent} />
        )}
        {/* S8-2b: a CLI change also resets the model, so both are read-only
            on a remote Host. */}
        {modelReadOnlyHost && <RemoteReadOnlyNote host={modelReadOnlyHost} className="" />}
        {/* Executor — live-derived dropdown (same source as AddAgentDialog) */}
        <section className="bg-surface-raised border-border-default shadow-pasture-sm rounded-lg border p-4">
          <h3 className="text-overline text-text-muted mb-3 tracking-wider uppercase">
            {t('agents.executor.label')}
          </h3>
          {executorOptions.state === 'loading' ? (
            <p className="text-text-muted text-sm">{t('agents.executor.loading')}</p>
          ) : executorOptions.state === 'error' ? (
            <p className="text-tier-red text-xs">
              {t('agents.detail.executorError')}
            </p>
          ) : (
            <select
              value={displayExecutor}
              disabled={saving || !agentReady || executorOptions.state !== 'ready' || modelReadOnlyHost !== null}
              onChange={(e) => onExecutorChange(e.target.value)}
              className="border-border-subtle bg-surface-raised w-full max-w-xs rounded-sm border p-2 text-sm"
              aria-label={t('agents.executor.label')}
            >
              {/* Stale current executor — visible but not assignable */}
              {currentExecutorIsStale && (
                <option key={currentExecutorName} value={currentExecutorName} disabled>
                  {t('agents.detail.staleOption', { name: currentExecutorName })}
                </option>
              )}
              {/* Unavailable current executor that IS known but not launchable */}
              {!currentExecutorIsStale &&
                executorOptions.unavailable.some((o) => o.name === displayExecutor) && (
                <option key={displayExecutor} value={displayExecutor} disabled>
                  {t('agents.detail.unavailableCurrentOption', { name: displayExecutor })}
                </option>
              )}
              {executorOptions.selectable.map((opt) => (
                <option key={opt.name} value={opt.name}>
                  {opt.kind === 'custom' ? t('agents.executor.customOption', { name: opt.name }) : opt.name}
                </option>
              ))}
              {executorOptions.unavailable
                .filter((o) => o.name !== displayExecutor)
                .length > 0 && (
                <>
                  <option disabled>{t('agents.executor.unavailableHeader')}</option>
                  {executorOptions.unavailable
                    .filter((o) => o.name !== displayExecutor)
                    .map((opt) => (
                      <option key={opt.name} value={opt.name} disabled>
                        {opt.kind === 'custom'
                          ? t('agents.detail.customUnavailableOption', { name: opt.name })
                          : t('agents.detail.notRegisteredOption', { name: opt.name })}
                      </option>
                    ))}
                </>
              )}
            </select>
          )}
          <p className="text-text-muted mt-2 text-xs">
            {t('agents.detail.nextTask')}
            {currentExecutorIsStale && (
              <>
                {' '}
                {t('agents.detail.staleNote', { name: currentExecutorName })}
              </>
            )}
          </p>
          {/* Settings → Executors navigation link for stale/unavailable executors */}
          {slug && (currentExecutorIsStale || executorOptions.unavailable.length > 0) && (
            <p className="text-text-muted mt-1 text-xs">
              {currentExecutorIsStale
                ? t('agents.detail.staleLink')
                : t('agents.executor.needRegister')}{' '}
              <Link to={`/orgs/${slug}/settings/executors`} className="text-accent-text underline">
                {t('agents.executor.settingsLink')}
              </Link>
            </p>
          )}
        </section>

        <section className="bg-surface-raised border-border-default shadow-pasture-sm rounded-lg border p-4">
          <label htmlFor="agent-model-provider" className="text-overline text-text-muted mb-3 block tracking-wider uppercase">
            {t('agents.detail.modelProvider')}
          </label>
          <input id="agent-model-provider" type="text" value={displayProvider}
            placeholder={t('agents.detail.effortDefault')}
            aria-describedby="agent-model-provider-help"
            disabled={saving || !selectionReady || !providerMode || modelReadOnlyHost !== null}
            onChange={(event) => changeSelection('modelProvider', event.target.value)}
            className="border-border-subtle bg-surface-raised w-full max-w-xs rounded-md border px-3 py-1.5 text-sm focus:outline-none focus:ring-1 focus:ring-accent-soft" />
          <p id="agent-model-provider-help" className="text-text-muted mt-2 text-xs break-words">
            {t(selectionHelpKey ?? providerHelp)}
            {selectionReady && providerMode && <> {t('agents.detail.providerDefault')}</>}
          </p>
        </section>

        {/* Model — freeform text input (executor-dependent, not a fixed enum) */}
        <section className="bg-surface-raised border-border-default shadow-pasture-sm rounded-lg border p-4">
          <h3 className="text-overline text-text-muted mb-3 tracking-wider uppercase">
            {t('agents.detail.model')}
          </h3>
          <input
            type="text"
            value={displayModel}
            disabled={saving || !selectionReady || modelReadOnlyHost !== null}
            onChange={(e) => changeSelection('model', e.target.value)}
            placeholder={displayExecutor !== '—' ? t('agents.detail.modelDefault', { executor: displayExecutor }) : t('agents.detail.modelUnset')}
            className="border-border-subtle bg-surface-raised w-full max-w-xs rounded-md border px-3 py-1.5 text-sm focus:outline-none focus:ring-1 focus:ring-accent-soft"
            aria-label={t('agents.detail.model')}
          />
          <p className="text-text-muted mt-2 text-xs">
            {t(selectionHelpKey ?? 'agents.detail.modelHelp')}
          </p>
        </section>

        <section className="bg-surface-raised border-border-default shadow-pasture-sm rounded-lg border p-4">
          <label htmlFor="agent-reasoning-effort" className="text-overline text-text-muted mb-3 block tracking-wider uppercase">
            {t('agents.detail.reasoningEffort')}
          </label>
          <input id="agent-reasoning-effort" type="text" value={displayEffort}
            placeholder={t('agents.detail.effortDefault')}
            aria-describedby="agent-reasoning-effort-help"
            disabled={saving || !effortSupported || modelReadOnlyHost !== null}
            onChange={(event) => changeSelection('reasoningEffort', event.target.value)}
            className="border-border-subtle bg-surface-raised w-full max-w-xs rounded-md border px-3 py-1.5 text-sm focus:outline-none focus:ring-1 focus:ring-accent-soft" />
          <p id="agent-reasoning-effort-help" className="text-text-muted mt-2 text-xs">
            {t(effortHelpKey)}
            {effortSupported && effortOption?.kind === 'custom' && ` ${effortOption.reasoningEffortValues?.join(', ')}`}
            {dirty.selectionExecutor && dirty.selectionExecutor !== displayExecutor && <span role="alert">{t('agents.error.effortExecutorChanged')}</span>}
          </p>
        </section>

        <SystemPromptEditor key={JSON.stringify([slug, agentName])}
          slug={slug ?? ''} agentName={agentName} agent={agent}
          loading={agentsQuery.isLoading} failed={agentsQuery.isError}
          empty={agentsQuery.data?.agents.length === 0} />

        {/* Description — READ-ONLY */}
        {agent?.description && (
          <section className="bg-surface-raised border-border-default shadow-pasture-sm rounded-lg border p-4">
            <h3 className="text-overline text-text-muted mb-2 tracking-wider uppercase">
              {t('agents.field.description')}
            </h3>
            <p className="text-text-secondary text-sm leading-relaxed">{agent.description}</p>
            <div className="text-text-muted mt-2 flex items-center gap-1.5 text-xs">
              <AlertCircle size={12} />
              <span>{t('agents.detail.descriptionReadOnly')}</span>
            </div>
          </section>
        )}

        {/* Repo chips — rounded-full tag pattern */}
        <section className="bg-surface-raised border-border-default shadow-pasture-sm rounded-lg border p-4">
          <h3 className="text-overline text-text-muted mb-3 tracking-wider uppercase">
            {t('agents.detail.repos')}
          </h3>
          <div className="mb-3 flex flex-wrap gap-1.5">
            {Object.entries(displayRepos).map(([key, url]) => (
              <span
                key={key}
                className="bg-surface-sunken border-border-default text-text-secondary inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium"
              >
                <span className="bg-agent-worker inline-block h-1.5 w-1.5 shrink-0 rounded-full" />
                <a
                  href={url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="hover:text-accent-text transition-colors"
                >
                  {key}
                </a>
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => onRepoRemove(key)}
                  className="text-text-muted hover:text-tier-red ml-0.5 transition-colors"
                  aria-label={t('agents.detail.removeRepo', { name: key })}
                >
                  <X size={12} />
                </button>
              </span>
            ))}
            {Object.keys(displayRepos).length === 0 && (
              <span className="text-text-muted text-xs">{t('agents.detail.noRepos')}</span>
            )}
          </div>
          {showRepoAdd ? (
            <div className="bg-surface-sunken border-border-default space-y-2 rounded-lg border p-3">
              <input
                className="border-border-subtle bg-surface-raised w-full rounded-md border px-2.5 py-1.5 text-xs"
                placeholder={t('agents.detail.repoNamePlaceholder')}
                value={repoAddName}
                onChange={(e) => setRepoAddName(e.target.value)}
              />
              <input
                className="border-border-subtle bg-surface-raised w-full rounded-md border px-2.5 py-1.5 text-xs"
                placeholder={t('agents.detail.repoUrlPlaceholder')}
                value={repoAddUrl}
                onChange={(e) => setRepoAddUrl(e.target.value)}
              />
              <div className="flex gap-2">
                <Button size="sm" onClick={onRepoAdd} disabled={saving || !repoAddName.trim() || !repoAddUrl.trim()}>
                  {t('agents.detail.repoAdd')}
                </Button>
                <Button size="sm" variant="ghost" onClick={() => setShowRepoAdd(false)}>
                  {t('common.cancel')}
                </Button>
              </div>
            </div>
          ) : (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => setShowRepoAdd(true)}
            >
              <Plus size={14} className="mr-1" />
              {t('agents.detail.addRepo')}
            </Button>
          )}
        </section>

        {/* Accountability metrics — display font, card */}
        <section className="bg-surface-raised border-border-default shadow-pasture-sm rounded-lg border p-4">
          <h3 className="text-overline text-text-muted mb-3 tracking-wider uppercase">
            {t('agents.detail.accountability')}
          </h3>
          {tasksQuery.isLoading ? (
            <p className="text-text-muted text-xs">{t('agents.common.loading')}</p>
          ) : tasksQuery.isError ? (
            <p className="text-tier-red text-xs">
              {renderAgentError(classifyAgentError(tasksQuery.error, 'agents.detail.taskCountsError'), t)}
            </p>
          ) : (
            <div className="flex items-baseline gap-3">
              <span className="font-display text-text-primary text-2xl font-medium tabular-nums">
                {total}
              </span>
              <span className="text-text-secondary text-sm tabular-nums">
                {t('agents.detail.tasksUnit', { count: total })}
              </span>
              <span aria-hidden="true" className="text-text-muted">·</span>
              <span className="font-display text-text-primary text-2xl font-medium tabular-nums">
                {done}
              </span>
              <span className="text-text-secondary text-sm tabular-nums">
                {t('agents.detail.doneUnit', { count: done })}
              </span>
            </div>
          )}
        </section>

        {/* Recent tasks */}
        <section>
          <h3 className="text-overline text-text-muted mb-3 tracking-wider uppercase">
            {t('agents.detail.recentTasks')}
          </h3>
          {tasksQuery.isLoading ? (
            <p className="text-text-muted text-xs">{t('agents.detail.loadingTasks')}</p>
          ) : tasksQuery.data && tasksQuery.data.tasks.length > 0 ? (
            <ul className="space-y-2">
              {tasksQuery.data.tasks.map((task) => (
                <li key={task.task_id}>
                  <AgentTaskCard
                    task={task}
                    agentLabel={task.assigned_agent ? <IdentityName canonicalId={task.assigned_agent} /> : undefined}
                    to={taskRoutes.detail(task.task_id)}
                    density={density}
                    taskRoutes={taskRoutes}
                    labels={{
                      age: {
                        justNow: t('tasks.age.justNow'),
                        minutes: (count) => t('tasks.age.minutes', { count }),
                        hours: (count) => t('tasks.age.hours', { count }),
                        days: (count) => t('tasks.age.days', { count }),
                      },
                      supersedes: (id) => render('tasks.row.supersedes', { id }),
                      supersededBy: (id) => render('tasks.row.supersededBy', { id }),
                    }}
                  />
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-text-muted text-xs">
              {t('agents.detail.noTasks')}
            </p>
          )}
        </section>

        <section>
          <h3 className="text-overline text-text-muted mb-3 tracking-wider uppercase">{t('agents.detail.cleanup')}</h3>
          {cleanupQuery.isLoading ? <p className="text-text-muted text-xs">{t('agents.detail.cleanupLoading')}</p>
            : cleanupQuery.isError ? <div><p className="text-tier-red text-xs">{renderAgentError(classifyAgentError(cleanupQuery.error, 'agents.detail.cleanupError'), t)}</p><Button size="sm" variant="ghost" onClick={() => cleanupQuery.refetch()}>{t('common.retry')}</Button></div>
            : cleanupQuery.data?.activities.length ? <ul className="space-y-2">{cleanupQuery.data.activities.map((activity) => {
              const summary = activity.output_summary?.trim() || t('agents.detail.summaryUnavailable');
              return <li key={activity.task_id} className="border-border-default bg-surface-raised shadow-pasture-sm rounded-lg border p-3"><Link to={taskRoutes.detail(activity.task_id)} className="text-accent-text break-all text-sm hover:underline">{activity.task_id}</Link><p className="text-text-muted mt-1 text-xs">{t('agents.detail.cleanupRun', { date: formatDateShapeFor(locale, new Date(activity.created_at), 'monthDayYear'), status: activity.status })}{activity.result_status ? ` · ${t('agents.detail.cleanupResult', { result: activity.result_status })}` : ''}</p><p className="text-text-primary mt-2 break-words text-sm whitespace-pre-wrap">{summary}</p></li>;
            })}</ul> : <p className="text-text-muted text-xs">{t('agents.detail.noCleanup')}</p>}
        </section>

        <AgentKnowledge agentName={agentName} displayName={identityPresentation.name(agentName)} />

        {/* Recent jobs — object-ID click-through */}
        {jobsQuery.data && jobsQuery.data.jobs.length > 0 && (
          <section>
            <h3 className="text-overline text-text-muted mb-3 tracking-wider uppercase">
              {t('agents.detail.recentJobs')}
            </h3>
            <ul className="space-y-1.5 text-sm">
              {jobsQuery.data.jobs.map((j) => (
                <li
                  key={j.id}
                  className="border-border-default bg-surface-raised shadow-pasture-sm rounded-lg border px-3 py-2"
                >
                  {slug ? (
                    <Link
                      to={`/orgs/${slug}/jobs/${j.id}`}
                      className="text-accent-text font-mono text-xs tabular-nums hover:underline"
                    >
                      {j.id}
                    </Link>
                  ) : (
                    <span className="font-mono text-xs tabular-nums">{j.id}</span>
                  )}
                  <span className="text-text-primary ml-2">{j.title}</span>
                  <span className="text-text-muted ml-2 text-xs">
                    <span className="bg-surface-sunken border-border-default rounded-full border px-1.5 py-px text-xs font-medium">
                      {j.status}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          </section>
        )}

        {/* Retire — Founder-only; the daemon decides eligibility on confirm. */}
        {agent && (
          <section className="bg-surface-raised border-border-default shadow-pasture-sm rounded-lg border p-4">
            <h3 className="text-overline text-text-muted mb-2 tracking-wider uppercase">
              {t('agents.retire.action')}
            </h3>
            <p className="text-text-secondary mb-3 text-sm leading-relaxed">{t('agents.retire.sectionBody')}</p>
            <Button ref={retireOpenerRef} variant="destructiveOutline" size="sm" onClick={() => setRetireOpen(true)}>
              {t('agents.retire.open')}
            </Button>
          </section>
        )}
      </div>

      {retireOpen && agent && (
        <RetireAgentDialog
          agentName={agentName}
          displayName={identityPresentation.name(agentName)}
          role={agent.role}
          team={agent.team}
          onClose={() => setRetireOpen(false)}
          onCloseAutoFocus={(event) => {
            // The opener is not a Radix trigger; without this, focus drops to <body>.
            event.preventDefault();
            retireOpenerRef.current?.focus();
          }}
          onRetired={(name) => {
            setRetireOpen(false);
            if (onRetired) onRetired(name);
            else onClose();
          }}
        />
      )}
    </section>
  );
}
