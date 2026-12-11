import { renderThreadErrorDetail, type ThreadErrorDetail } from '@/lib/threadErrors';
import { AddressableNameEditor } from '@/shared/identities/AddressableNameEditor';
import { useIdentityOptions, usePreflightAddresses, namingAddressError } from '@/hooks/identities';
/**
 * OrganizationSection — editable org settings with real saves via PUT /settings/org.
 *
 * Clean⇄Dirty state machine:
 * - Every field change dirties the form
 * - Sticky save bar appears when dirty: Discard + Save changes
 * - Saving → Saving state (button disabled, spinner)
 * - Save success → Saved feedback, form re-syncs from response
 * - Save error → inline error message
 *
 * Live-vs-restart (derived from daemon config-loading code — see KB
 * org-config-reload-semantics):
 * - session_timeout_seconds: re-read per session spawn → LIVE ✓
 * - dreaming.*: re-read per scheduler tick (≤60s) → LIVE ✓
 * - threads.*: re-read per request/invocation → LIVE ✓
 *
 * ALL org fields are live-apply. None require restart.
 *
 * Unsaved-changes guard: prompts on nav-away via beforeunload.
 *
 * THR-387 S6-W2a: the form is a config owner (`settings.organization`) and
 * the Work Hours toggle a second one (`settings.workHours`), so the owner
 * gate holds a pending/unknown save and prompts for unsent edits. A save is
 * tagged with the draft revision it was sent for: when the user kept editing
 * during the save, the success updates the saved baseline only and the newer
 * draft stays unsaved. A failed save shows the C3 copy; an unknown result
 * offers Check result (a fresh same-org read compared with what was sent). A
 * changed org read never overwrites unsent edits.
 */
import { forwardRef, useState, useCallback, useEffect, useRef, useMemo } from 'react';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/design-system/primitives/Dialog';
import { Button } from '@/design-system/primitives/Button';
import { EligibilityEditorDialog } from '@/shared/work-hours/EligibilityEditorDialog';
import { SavedBanner } from '@/shared/work-hours/SavedBanner';
import { extractServerErrors, renderServerError } from '@/shared/work-hours/extractServerErrors';
import type { OrgSettings, OrgSettingsPatch } from '@/lib/api/types';
import { useReadOrgSettingsNow, useUpdateOrgSettings } from '@/hooks/settings';
import { OwnerSaveNotice, useConfigOwner } from '@/shared/owners';
import { REMOTE_OPS, isRemoteReadOnlyError, useRemoteReadOnly } from '@/lib/remotePolicy';
import { RemoteReadOnlyNote } from '@/shared/remotePolicy/RemoteReadOnlyNote';
import { useAgentsList } from '@/hooks/agents';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/design-system/primitives/Select';
import { RecipientsInput } from '@/design-system/patterns/RecipientsInput';
import { useParams } from 'react-router-dom';
import { useTranslation } from '@/hooks/i18n';
import { features } from '@/config/features';
import { isOrgSecretContentRefused, ORG_SECRET_CONTENT_REFUSED_KEY } from '@/lib/orgSecretRefusal';
import { ApiError } from '@/lib/api';
import { SharedArtifactsCleanupStatus } from './SharedArtifactsCleanupStatus';
import { useQueryClient } from '@tanstack/react-query';
import { sharedArtifactLifecycleRoot } from '@/lib/sharedArtifactLifecycleKeys';

interface FieldState {
  timeout: string;
  dreamEnabled: boolean;
  dreamTime: string;
  dreamTz: string;
  dreamCatchUp: boolean;
  dreamMode: string;
  dreamInclude: string;
  dreamExclude: string;
  threadsTimeout: string;
  /** Shared Artifacts automatic cleanup (THR-417); sent only when changed. */
  sharedCleanup: boolean;
}

type SaveState =
  | { phase: 'idle' }
  | { phase: 'saving' }
  | { phase: 'saved' }
  | { phase: 'error'; message: string; refused?: boolean };

function buildFieldState(org: OrgSettings): FieldState {
  return {
    timeout: org.session_timeout_seconds === null ? '' : String(org.session_timeout_seconds),
    dreamEnabled: org.dreaming.enabled,
    dreamTime: org.dreaming.schedule.time,
    dreamTz: org.dreaming.schedule.timezone,
    dreamCatchUp: org.dreaming.catch_up_on_startup,
    dreamMode: org.dreaming.agents.mode,
    dreamInclude: org.dreaming.agents.include.join(', '),
    dreamExclude: org.dreaming.agents.exclude.join(', '),
    threadsTimeout:
      org.threads.invocation_timeout_seconds === null
        ? ''
        : String(org.threads.invocation_timeout_seconds),
    sharedCleanup: org.shared_artifacts.automatic_cleanup,
  };
}

/**
 * Check result (S6-W2a): whether a reread org snapshot matches EVERY field of
 * the submitted patch, including the resolved dreaming include/exclude IDs
 * (as sets). Any difference means the save did not (fully) apply.
 */
function patchApplied(patch: OrgSettingsPatch, org: OrgSettings): boolean {
  const sameSet = (a: readonly string[], b: readonly string[]) =>
    JSON.stringify([...a].sort()) === JSON.stringify([...b].sort());
  if ('session_timeout_seconds' in patch && patch.session_timeout_seconds !== org.session_timeout_seconds) return false;
  const dreaming = patch.dreaming;
  if (dreaming) {
    const saved = org.dreaming;
    if (dreaming.enabled !== undefined && dreaming.enabled !== saved.enabled) return false;
    if (dreaming.schedule && (dreaming.schedule.time !== saved.schedule.time || dreaming.schedule.timezone !== saved.schedule.timezone)) return false;
    if (dreaming.catch_up_on_startup !== undefined && dreaming.catch_up_on_startup !== saved.catch_up_on_startup) return false;
    const agents = dreaming.agents;
    if (agents) {
      if (agents.mode !== undefined && agents.mode !== saved.agents.mode) return false;
      if (agents.include !== undefined && !sameSet(agents.include, saved.agents.include)) return false;
      if (agents.exclude !== undefined && !sameSet(agents.exclude, saved.agents.exclude)) return false;
    }
  }
  const threads = patch.threads;
  if (threads) {
    if (threads.enabled !== undefined && threads.enabled !== org.threads.enabled) return false;
    if (threads.invocation_timeout_seconds !== undefined && threads.invocation_timeout_seconds !== org.threads.invocation_timeout_seconds) return false;
  }
  if (patch.shared_artifacts && patch.shared_artifacts.automatic_cleanup !== org.shared_artifacts.automatic_cleanup) return false;
  return true;
}

/**
 * Filter a comma-separated agent-name string to only tokens present in the
 * given roster. Non-roster tokens are silently dropped. Used at the save
 * boundary so that actively-typed (uncommitted) non-roster names never reach
 * the server, regardless of whether the user typed a trailing comma.
 */
function rosterTokens(raw: string, roster: Set<string>): string {
  if (!raw) return raw;
  return raw
    .split(/\s*,\s*/)
    .filter((t) => t === '' || roster.has(t))
    .join(', ');
}

interface Props {
  org: OrgSettings;
}

export function OrganizationSection({ org }: Props): JSX.Element {
  const [fields, setFields] = useState<FieldState>(() => buildFieldState(org));
  const [lastSaved, setLastSaved] = useState<FieldState>(() => buildFieldState(org));
  const [saveState, setSaveState] = useState<SaveState>({ phase: 'idle' });
  const { t, render } = useTranslation();
  const mutation = useUpdateOrgSettings();
  const queryClient = useQueryClient();
  const readOnlyHost = useRemoteReadOnly(REMOTE_OPS.orgSettings, REMOTE_OPS.teamsSettings);
  const agentsQuery = useAgentsList();
  const agentsList = useMemo(
    () => agentsQuery.data?.agents ?? [],
    [agentsQuery.data?.agents],
  );

  const identityOptions = useIdentityOptions(agentsList);
  const identityPreflight = usePreflightAddresses();
  const [identityError, setIdentityError] = useState<ThreadErrorDetail | null>(null);
  const savingLatch = useRef(false);
  const readOrgSettings = useReadOrgSettingsNow();
  /** The complete patch the latest save sent, for Check result. */
  const submittedRef = useRef<OrgSettingsPatch | null>(null);
  const fieldsRef = useRef(fields);
  fieldsRef.current = fields;

  // ── Operating controls (work-hours enablement + eligibility) ──
  const { slug: orgSlug } = useParams<{ slug: string }>();
  const orgGeneration = useRef(0);
  useEffect(() => { orgGeneration.current += 1; return () => { orgGeneration.current += 1; }; }, [orgSlug]);
  const wh = org.working_hours;
  const allAgentNames = useMemo(
    () => agentsList.map((a) => a.name),
    [agentsList],
  );
  const [confirmDisable, setConfirmDisable] = useState(false);
  const workHoursToggleRef = useRef<HTMLButtonElement>(null);
  const [editEligibility, setEditEligibility] = useState(false);
  // Semantic status, not rendered copy: the banner is translated at render so
  // an already-visible banner follows a locale switch without a resave.
  const [whSaved, setWhSaved] = useState(false);
  const [whError, setWhError] = useState<string | null>(null);

  const closeConfirmDisable = useCallback(() => {
    setConfirmDisable(false);
    workHoursToggleRef.current?.focus();
  }, []);

  const workHoursSentRef = useRef<boolean | null>(null);
  async function setEnabled(next: boolean) {
    if (workHoursOwner.isBusy() || readOnlyHost !== null) return; setWhError(null); // one save at a time: keep the sent value (Check result)
    workHoursSentRef.current = next;
    const result = await workHoursOwner.track(() => mutation.mutateAsync({ working_hours: { enabled: next } }));
    if (result.ok) setWhSaved(true);
    // An unknown result is shown (with Check result) by the owner notice.
    // A remote_read_only refusal is shown by the owner notice (S8-2b).
    else if (result.outcome === 'failed' && !isRemoteReadOnlyError(result.error)) setWhError(extractServerErrors(result.error).join('; '));
  }

  // Reset fields when org data changes externally
  // A changed read (another org, or a fresh read of this one) re-bases the
  // form. Unsent edits of the SAME org are kept (S6-W2a: a reread never
  // overwrites a draft); another org always starts from its own values.
  const prevOrgRef = useRef(org);
  const prevSlugRef = useRef(orgSlug);
  const lastSavedRef = useRef(lastSaved);
  lastSavedRef.current = lastSaved;
  useEffect(() => {
    if (prevOrgRef.current !== org) {
      prevOrgRef.current = org;
      const sameOrg = prevSlugRef.current === orgSlug;
      prevSlugRef.current = orgSlug;
      const fresh = buildFieldState(org);
      const hasDraft = JSON.stringify(fieldsRef.current) !== JSON.stringify(lastSavedRef.current);
      if (!sameOrg || !hasDraft) setFields(fresh);
      setLastSaved(fresh);
      if (!sameOrg || !hasDraft) setSaveState({ phase: 'idle' });
    }
  }, [org, orgSlug]);

  const rosterNames = useMemo(
    () => new Set(agentsList.map((a) => a.name)),
    [agentsList],
  );

  const addresses = useMemo(
    () => new Set([...rosterNames, ...identityOptions.flatMap((option) => option.addressable_name ? [option.addressable_name] : [])]),
    [rosterNames, identityOptions],
  );

  const dirty = useMemo(() => {
    const filteredInclude = rosterTokens(fields.dreamInclude, addresses);
    const filteredExclude = rosterTokens(fields.dreamExclude, addresses);
    const savedInclude = rosterTokens(lastSaved.dreamInclude, addresses);
    const savedExclude = rosterTokens(lastSaved.dreamExclude, addresses);
    return (
      fields.timeout !== lastSaved.timeout ||
      fields.dreamEnabled !== lastSaved.dreamEnabled ||
      fields.dreamTime !== lastSaved.dreamTime ||
      fields.dreamTz !== lastSaved.dreamTz ||
      fields.dreamCatchUp !== lastSaved.dreamCatchUp ||
      fields.dreamMode !== lastSaved.dreamMode ||
      filteredInclude !== savedInclude ||
      filteredExclude !== savedExclude ||
      fields.threadsTimeout !== lastSaved.threadsTimeout ||
      fields.sharedCleanup !== lastSaved.sharedCleanup
    );
  }, [fields, lastSaved, addresses]);

  const owner = useConfigOwner({
    page: 'settings.organization',
    org: orgSlug ?? null,
    dirty,
    draft: fields,
    onDiscard: () => {
      setFields({ ...lastSavedRef.current });
      setSaveState({ phase: 'idle' });
    },
    checkResult: async () => {
      const sent = submittedRef.current;
      if (!sent) return 'unknown';
      const snapshot = await readOrgSettings();
      // A resolved unknown cleanup-setting write refreshes the org's thread
      // attachment lifecycle reads, whichever way it settled.
      if (sent.shared_artifacts && orgSlug) void queryClient.invalidateQueries({ queryKey: sharedArtifactLifecycleRoot(orgSlug) });
      // The complete submitted payload, resolved dreaming IDs included.
      return patchApplied(sent, snapshot.org) ? 'saved' : 'not_saved';
    },
  });
  const workHoursOwner = useConfigOwner({
    page: 'settings.workHours',
    org: orgSlug ?? null,
    dirty: false,
    draft: null,
    checkResult: async () => {
      const snapshot = await readOrgSettings();
      return snapshot.org.working_hours.enabled === workHoursSentRef.current ? 'saved' : 'not_saved';
    },
  });

  const update = useCallback(
    <K extends keyof FieldState>(key: K, value: FieldState[K]) => {
      setFields((prev) => ({ ...prev, [key]: value }));
    },
    [],
  );

  const handleDiscard = useCallback(() => {
    setFields({ ...lastSaved });
    setSaveState({ phase: 'idle' });
  }, [lastSaved]);

  const buildPatch = useCallback((): OrgSettingsPatch => {
    // Only the sections the user changed are sent (THR-417 F1): an unchanged
    // section is never re-sent, so a toggle-only cleanup save is exactly
    // {shared_artifacts:{automatic_cleanup}} and still saves while the org
    // YAML is unreadable (configuration_unavailable). Combined edits send
    // every changed section in the one PUT.
    const patch: OrgSettingsPatch = {};
    if (fields.timeout !== lastSaved.timeout) {
      patch.session_timeout_seconds = fields.timeout.trim() ? Number(fields.timeout) : null;
    }

    const dreamingChanged =
      fields.dreamEnabled !== lastSaved.dreamEnabled ||
      fields.dreamTime !== lastSaved.dreamTime ||
      fields.dreamTz !== lastSaved.dreamTz ||
      fields.dreamCatchUp !== lastSaved.dreamCatchUp ||
      fields.dreamMode !== lastSaved.dreamMode ||
      rosterTokens(fields.dreamInclude, addresses) !== rosterTokens(lastSaved.dreamInclude, addresses) ||
      rosterTokens(fields.dreamExclude, addresses) !== rosterTokens(lastSaved.dreamExclude, addresses);
    if (dreamingChanged) patch.dreaming = {
      enabled: fields.dreamEnabled,
      schedule: { time: fields.dreamTime, timezone: fields.dreamTz },
      catch_up_on_startup: fields.dreamCatchUp,
      agents: {
        mode: fields.dreamMode,
        include: fields.dreamInclude
          ? rosterTokens(fields.dreamInclude, rosterNames).split(/\s*,\s*/).filter(Boolean)
          : [],
        exclude: fields.dreamExclude
          ? rosterTokens(fields.dreamExclude, rosterNames).split(/\s*,\s*/).filter(Boolean)
          : [],
      },
    };

    if (fields.threadsTimeout !== lastSaved.threadsTimeout) {
      patch.threads = {
        invocation_timeout_seconds: fields.threadsTimeout.trim() ? Number(fields.threadsTimeout) : null,
      };
    }
    // reviewer_agents is never sent: the Organization page has no reviewer
    // control (THR-336), so a save never sends, clears or prunes it.
    // Shared Artifacts cleanup is sent only when the toggle changed.
    if (fields.sharedCleanup !== lastSaved.sharedCleanup) {
      patch.shared_artifacts = { automatic_cleanup: fields.sharedCleanup };
    }
    return patch;
  }, [fields, lastSaved, rosterNames, addresses]);

  const handleSave = useCallback(async () => {
    if (savingLatch.current || !orgSlug || readOnlyHost !== null) return;
    // No new save while a prior result is unknown (Check result first).
    if (owner.saveRefused) return;
    const generation = orgGeneration.current;
    savingLatch.current = true; setIdentityError(null);
    setSaveState({ phase: 'saving' });
    // The draft revision this patch is BUILT from. The ticket is bound to it
    // even though identity resolution is awaited first: an edit made during
    // resolution is a newer draft and stays unsaved.
    const builtRevision = owner.draftRevision;
    try {
      const patch = buildPatch();
      // Picker selections are IDs. Typed current names resolve before the existing ID-valued patch.
      const resolve = async (raw: string) => raw ? (await identityPreflight.mutateAsync({ slug: orgSlug, context: 'lookup', recipients: raw.split(',').map((s) => s.trim()).filter(Boolean), canonicalAgentIds: agentsList.map((a) => a.name) })).recipients.filter((id) => agentsList.some((a) => a.name === id)) : [];
      // Typed names resolve only when the dreaming section is being sent.
      if (patch.dreaming?.agents) {
        const include = await resolve(fields.dreamInclude);
        const exclude = await resolve(fields.dreamExclude);
        patch.dreaming.agents.include = include; patch.dreaming.agents.exclude = exclude;
      }
      if (orgGeneration.current !== generation) return;
      const ticket = owner.begin(builtRevision);
      if (ticket === null) { setSaveState({ phase: 'idle' }); return; }
      submittedRef.current = patch;
      const result = await owner.track(() => mutation.mutateAsync(patch), undefined, ticket);
      if (orgGeneration.current !== generation) return;
      if (!result.ok) throw result.error;
      const fresh = buildFieldState(result.value.org);
      // Saved applies only to the revision that was sent: a newer draft
      // entered during the save stays in the form, unsaved.
      if (result.current) setFields(fresh);
      setLastSaved(fresh);
      setSaveState(result.current ? { phase: 'saved' } : { phase: 'idle' });
    } catch (err: unknown) {
      if (orgGeneration.current !== generation) return;
      // A 422 refusal (e.g. cleanup ON while configuration is unavailable)
      // shows the server's message verbatim.
      const msg = err instanceof ApiError && err.status === 422 ? extractServerErrors(err).join('; ')
        : err instanceof Error ? err.message : String(err);
      const naming = namingAddressError(err);
      if (naming) { setIdentityError(naming); setSaveState({ phase: 'idle' }); }
      // Org-secret refusal: render the fixed catalog copy, never the error text.
      else if (isOrgSecretContentRefused(err)) setSaveState({ phase: 'error', message: '', refused: true });
      else setSaveState({ phase: 'error', message: isRemoteReadOnlyError(err) ? '' : msg });
    } finally { savingLatch.current = false; }
  }, [buildPatch, mutation, orgSlug, identityPreflight, fields, agentsList, owner, readOnlyHost]);

  // Unsaved-changes guard on nav-away
  useEffect(() => {
    const handler = (e: BeforeUnloadEvent) => {
      if (dirty) {
        e.preventDefault();
      }
    };
    window.addEventListener('beforeunload', handler);
    return () => window.removeEventListener('beforeunload', handler);
  }, [dirty]);

  return (
    <section>
      <div className="mb-4"><AddressableNameEditor kind="founder" canonicalId="founder" /></div>
      {identityError && <p role="alert" className="text-feedback-danger mb-4 text-sm">{renderThreadErrorDetail(identityError, t)}</p>}
      {/* C3 failed / unknown + Check result / pending (S6-W2a). */}
      <OwnerSaveNotice owner={owner} detail={saveState.phase === 'error' ? (saveState.refused ? t(ORG_SECRET_CONTENT_REFUSED_KEY) : saveState.message) : null} />
      {saveState.phase === 'saved' && (
        <div className="border-tier-green bg-feedback-success/10 text-tier-green mb-4 rounded-sm border p-3 text-sm">
          {t('settings.organization.saved')}
        </div>
      )}

      {/* S8-2b: on a remote Host every Organization control (incl. Work
          Hours) stays visible but read-only; native refuses the writes. */}
      {readOnlyHost && owner.remoteRefusal === null && <RemoteReadOnlyNote host={readOnlyHost} />}
      <fieldset disabled={readOnlyHost !== null} className="m-0 min-w-0 border-0 p-0" data-testid="organization-fields">
      {/* session timeout */}
      <h4 className="mb-2 text-sm font-medium">{t('settings.organization.session.heading')}</h4>
      <div className="border-border-default divide-border-default mb-4 divide-y rounded-md border">
        <EditableRow label={t('settings.organization.session.timeout')} badge={t('settings.organization.badge.live')}>
          <input
            type="number"
            min={1}
            value={fields.timeout}
            onChange={(e) => update('timeout', e.target.value)}
            placeholder={t('settings.organization.session.timeoutPlaceholder')}
            className="bg-surface-raised border-border-default text-text-primary w-32 rounded-sm border px-2 py-0.5 text-sm"
          />
        </EditableRow>
      </div>

      {/* dreaming */}
      <h4 className="mb-2 text-sm font-medium">{t('settings.organization.dreaming.heading')}</h4>
      <div className="border-border-default divide-border-default mb-4 divide-y rounded-md border">
        <EditableRow label={t('settings.organization.enabled')} badge={t('settings.organization.badge.live')}>
          <BooleanToggle value={fields.dreamEnabled} onChange={(v) => update('dreamEnabled', v)} />
        </EditableRow>
        <EditableRow label={t('settings.organization.dreaming.scheduleTime')} badge={t('settings.organization.badge.live')}>
          <input
            type="text"
            value={fields.dreamTime}
            onChange={(e) => update('dreamTime', e.target.value)}
            placeholder="HH:MM"
            className="bg-surface-raised border-border-default text-text-primary w-24 rounded-sm border px-2 py-0.5 text-sm"
          />
        </EditableRow>
        <EditableRow label={t('settings.organization.dreaming.scheduleTimezone')} badge={t('settings.organization.badge.live')}>
          <input
            type="text"
            value={fields.dreamTz}
            onChange={(e) => update('dreamTz', e.target.value)}
            placeholder="UTC"
            className="bg-surface-raised border-border-default text-text-primary w-48 rounded-sm border px-2 py-0.5 text-sm"
          />
        </EditableRow>
        <EditableRow label={t('settings.organization.dreaming.catchUp')} badge={t('settings.organization.badge.live')}>
          <BooleanToggle
            value={fields.dreamCatchUp}
            onChange={(v) => update('dreamCatchUp', v)}
          />
        </EditableRow>
        <EditableRow label={t('settings.organization.dreaming.agentMode')} badge={t('settings.organization.badge.live')}>
          <Select value={fields.dreamMode} onValueChange={(v) => update('dreamMode', v)}>
            <SelectTrigger className="w-28">
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectItem value="all">all</SelectItem>
              <SelectItem value="whitelist">whitelist</SelectItem>
            </SelectContent>
          </Select>
        </EditableRow>
        <EditableRow label={t('settings.organization.dreaming.included')} badge={t('settings.organization.badge.live')}>
          <RecipientsInput
            value={fields.dreamInclude}
            onChange={(next) => update('dreamInclude', next)}
            agents={identityOptions}
            restrictToOptions
            placeholder={t('settings.organization.dreaming.addAgentsPlaceholder')}
            className="bg-surface-raised border-border-default text-text-primary w-56 rounded-sm border px-2 py-0.5 text-sm"
          />
        </EditableRow>
        <EditableRow label={t('settings.organization.dreaming.excluded')} badge={t('settings.organization.badge.live')}>
          <RecipientsInput
            value={fields.dreamExclude}
            onChange={(next) => update('dreamExclude', next)}
            agents={identityOptions}
            restrictToOptions
            placeholder={t('settings.organization.dreaming.addAgentsPlaceholder')}
            className="bg-surface-raised border-border-default text-text-primary w-56 rounded-sm border px-2 py-0.5 text-sm"
          />
        </EditableRow>
      </div>

      {/* threads */}
      <h4 className="mb-2 text-sm font-medium">{t('settings.organization.threads.heading')}</h4>
      <div className="border-border-default divide-border-default mb-4 divide-y rounded-md border">
        <EditableRow label={t('settings.organization.threads.invocationTimeout')} badge={t('settings.organization.badge.live')}>
          <input
            type="number"
            min={1}
            value={fields.threadsTimeout}
            onChange={(e) => update('threadsTimeout', e.target.value)}
            placeholder={t('settings.organization.threads.timeoutPlaceholder')}
            className="bg-surface-sunken border-border-default text-text-primary w-28 rounded-lg border px-2 py-0.5 text-sm"
          />
        </EditableRow>
      </div>

      {/* Storage: Shared Artifacts automatic cleanup (THR-417 seq13–17). */}
      <h4 className="mb-2 text-sm font-medium">{t('settings.organization.storage.heading')}</h4>
      <div className="border-border-default divide-border-default mb-4 divide-y rounded-md border" data-testid="storage-controls">
        <EditableRow label={t('settings.organization.storage.cleanup')} labelId="shared-artifacts-cleanup-label" badge={t('settings.organization.badge.live')}>
          <BooleanToggle
            aria-labelledby="shared-artifacts-cleanup-label"
            value={fields.sharedCleanup}
            onChange={(v) => update('sharedCleanup', v)}
          />
        </EditableRow>
        <SharedArtifactsCleanupStatus value={org.shared_artifacts} unsaved={fields.sharedCleanup !== org.shared_artifacts.automatic_cleanup} />
      </div>

      {/* ── Operating controls ── */}
      {/* THR-305: the whole Work Hours block is UI-gated; its hooks above stay
          unconditional and the general Save never sends working_hours. */}
      {features.work_hours_ui && (
        <>
          <h4 className="mb-2 text-sm font-medium">{t('settings.organization.operating.heading')}</h4>
          <p className="text-text-secondary mb-3 text-xs">
            {render('settings.organization.operating.description', {
              link: (
                <a
                  href={`/orgs/${orgSlug}/work-hours`}
                  className="text-accent-text hover:underline"
                >
                  {t('settings.organization.operating.workHoursLink')}
                </a>
              ),
            })}
          </p>

          {whSaved && (
            <SavedBanner message={t('settings.organization.workHoursSaved')} />
          )}
          <OwnerSaveNotice owner={workHoursOwner} />
          {whError && (
            <div
              role="alert"
              className="border-tier-red bg-feedback-danger/10 text-tier-red mb-4 rounded-sm border p-3 text-sm"
            >
              {renderServerError(whError, t)}
            </div>
          )}

          <div className="border-border-default divide-border-default mb-4 divide-y rounded-md border" data-testid="operating-controls">
            <EditableRow label={t('settings.organization.operating.workHours')} labelId="work-hours-switch-label" badge={t('settings.organization.badge.live')}>
              <div className="flex items-center gap-2">
                <BooleanToggle
                  ref={workHoursToggleRef}
                  aria-labelledby="work-hours-switch-label"
                  value={wh?.enabled ?? false}
                  onChange={(v) => {
                    if (v) {
                      setEnabled(true);
                    } else {
                      setConfirmDisable(true);
                    }
                  }}
                />
                <span className="text-text-muted text-xs" aria-hidden="true">
                  {wh?.enabled ? t('settings.organization.operating.on') : t('settings.organization.operating.off')}
                </span>
              </div>
            </EditableRow>
            <EditableRow label={t('settings.organization.operating.eligibility')}>
              <div className="flex items-center gap-2">
                <span className="text-text-muted text-xs">
                  {wh?.agents?.mode === 'whitelist'
                    ? t('settings.organization.operating.whitelist', { count: wh.agents.include.length })
                    : t('settings.organization.operating.allAgents')}
                  {wh?.agents?.exclude.length
                    ? t('settings.organization.operating.excluded', { count: wh.agents.exclude.length })
                    : ''}
                </span>
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => setEditEligibility(true)}
                >
                  {t('settings.organization.operating.editEligibility')}
                </Button>
              </div>
            </EditableRow>
          </div>
        </>
      )}

      </fieldset>

      {/* Sticky save bar */}
      {dirty && (
        <div className="border-border-default bg-surface-sunken sticky bottom-0 -mx-8 mt-8 -mb-8 flex items-center gap-3 border-t px-8 py-3">
          <button
            type="button"
            onClick={handleSave}
            disabled={saveState.phase === 'saving' || owner.saveRefused || readOnlyHost !== null}
            className="bg-accent-default text-text-inverse hover:bg-accent-hover rounded-sm px-4 py-1.5 text-sm font-medium transition-colors disabled:opacity-50"
          >
            {saveState.phase === 'saving' ? t('settings.organization.saveBar.saving') : t('settings.organization.saveBar.save')}
          </button>
          <button
            type="button"
            onClick={handleDiscard}
            disabled={saveState.phase === 'saving'}
            className="text-text-secondary hover:text-text-primary rounded-sm px-4 py-1.5 text-sm transition-colors disabled:opacity-50"
          >
            {t('settings.organization.saveBar.discard')}
          </button>
        </div>
      )}

      {features.work_hours_ui && (
        <>
          {/* Confirm-before-disable the global feature switch. */}
          <Dialog
            open={confirmDisable}
            onOpenChange={(open) => {
              if (!open) closeConfirmDisable();
            }}
          >
            <DialogContent closeLabel={t('common.close')}
              onCloseAutoFocus={(event) => {
                event.preventDefault();
                workHoursToggleRef.current?.focus();
              }}
            >
              <DialogHeader>
                <DialogTitle>{t('settings.organization.disableDialog.title')}</DialogTitle>
                <DialogDescription>
                  {t('settings.organization.disableDialog.description')}
                </DialogDescription>
              </DialogHeader>
              <DialogFooter>
                <Button variant="ghost" onClick={closeConfirmDisable}>
                  {t('settings.organization.disableDialog.cancel')}
                </Button>
                <Button
                  variant="destructive"
                  onClick={() => {
                    closeConfirmDisable();
                    void setEnabled(false);
                  }}
                >
                  {t('settings.organization.disableDialog.confirm')}
                </Button>
              </DialogFooter>
            </DialogContent>
          </Dialog>

          {/* Eligibility editor — shared dialog from work-hours-config. */}
          {editEligibility && wh && (
            <EligibilityEditorDialog
              open={editEligibility}
              onOpenChange={setEditEligibility}
              wh={wh}
              allAgents={allAgentNames}
              onSaved={() => {
                setWhSaved(true);
              }}
            />
          )}
        </>
      )}

    </section>
  );
}

// ----------------------------------------------------------------
// Shared components
// ----------------------------------------------------------------

function EditableRow({
  label,
  labelId,
  badge,
  children,
}: {
  label: string;
  labelId?: string;
  badge?: string;
  children: React.ReactNode;
}): JSX.Element {
  return (
    <div className="flex items-center justify-between px-3 py-2 text-sm">
      <span id={labelId} className="text-text-secondary">{label}</span>
      <span className="flex items-center gap-2">
        {children}
        {badge && (
          <span className="bg-surface-raised text-tier-green rounded-sm px-1.5 py-0.5 text-xs font-medium">
            {badge}
          </span>
        )}
      </span>
    </div>
  );
}

const BooleanToggle = forwardRef<HTMLButtonElement, {
  value: boolean;
  onChange: (v: boolean) => void;
  'aria-labelledby'?: string;
}>(function BooleanToggle({
  value,
  onChange,
  'aria-labelledby': ariaLabelledBy,
}, ref): JSX.Element {
  return (
    <button
      ref={ref}
      type="button"
      role="switch"
      aria-checked={value}
      aria-labelledby={ariaLabelledBy}
      onClick={(e) => {
        // Ignore keyboard-synthesized clicks; keyboard activation is handled
        // in onKeyDown so Enter/Space toggle exactly once.
        if (e.detail === 0) return;
        onChange(!value);
      }}
      onKeyDown={(e) => {
        if (
          e.key === 'Enter' ||
          e.key === ' ' ||
          e.key === 'Space' ||
          e.key === 'Spacebar'
        ) {
          e.preventDefault();
          onChange(!value);
        }
      }}
      className={`inline-flex h-6 w-9 items-center rounded-full transition-colors ${
        value ? 'bg-accent-default' : 'bg-surface-raised border-border-default border'
      }`}
    >
      <span
        className={`inline-block h-3.5 w-3.5 rounded-full bg-white shadow-pasture-sm transition-transform ${
          value ? 'translate-x-4' : 'translate-x-0.5'
        }`}
      />
    </button>
  );
});
