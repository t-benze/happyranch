import { AddressableNameEditor } from '@/shared/identities/AddressableNameEditor';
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
import { Link, useParams } from 'react-router-dom';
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
    threadsTimeout:
      org.threads.invocation_timeout_seconds === null
        ? ''
        : String(org.threads.invocation_timeout_seconds),
    sharedCleanup: org.shared_artifacts.automatic_cleanup,
  };
}

/**
 * Check result (S6-W2a): whether a reread org snapshot matches EVERY field of
 * the submitted patch. Any difference means the save did not fully apply.
 */
function patchApplied(patch: OrgSettingsPatch, org: OrgSettings): boolean {
  if ('session_timeout_seconds' in patch && patch.session_timeout_seconds !== org.session_timeout_seconds) return false;
  const dreaming = patch.dreaming;
  if (dreaming) {
    const saved = org.dreaming;
    if (dreaming.enabled !== undefined && dreaming.enabled !== saved.enabled) return false;
    if (dreaming.schedule && (dreaming.schedule.time !== saved.schedule.time || dreaming.schedule.timezone !== saved.schedule.timezone)) return false;
    if (dreaming.catch_up_on_startup !== undefined && dreaming.catch_up_on_startup !== saved.catch_up_on_startup) return false;
  }
  const threads = patch.threads;
  if (threads) {
    if (threads.enabled !== undefined && threads.enabled !== org.threads.enabled) return false;
    if (threads.invocation_timeout_seconds !== undefined && threads.invocation_timeout_seconds !== org.threads.invocation_timeout_seconds) return false;
  }
  if (patch.shared_artifacts && patch.shared_artifacts.automatic_cleanup !== org.shared_artifacts.automatic_cleanup) return false;
  return true;
}

interface Props {
  org: OrgSettings;
  page: 'organization' | 'storage' | 'work-hours' | 'workflow-setup';
}

export function OrganizationSection({ org, page }: Props): JSX.Element {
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

  const dirty = useMemo(() => {
    return (
      fields.timeout !== lastSaved.timeout ||
      fields.dreamEnabled !== lastSaved.dreamEnabled ||
      fields.dreamTime !== lastSaved.dreamTime ||
      fields.dreamTz !== lastSaved.dreamTz ||
      fields.dreamCatchUp !== lastSaved.dreamCatchUp ||
      fields.threadsTimeout !== lastSaved.threadsTimeout ||
      fields.sharedCleanup !== lastSaved.sharedCleanup
    );
  }, [fields, lastSaved]);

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
      fields.dreamCatchUp !== lastSaved.dreamCatchUp;
    if (dreamingChanged) patch.dreaming = {
      enabled: fields.dreamEnabled,
      schedule: { time: fields.dreamTime, timezone: fields.dreamTz },
      catch_up_on_startup: fields.dreamCatchUp,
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
  }, [fields, lastSaved]);

  const handleSave = useCallback(async () => {
    if (savingLatch.current || !orgSlug || readOnlyHost !== null) return;
    // No new save while a prior result is unknown (Check result first).
    if (owner.saveRefused) return;
    const generation = orgGeneration.current;
    savingLatch.current = true;
    setSaveState({ phase: 'saving' });
    try {
      const patch = buildPatch();
      const ticket = owner.begin(owner.draftRevision);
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
      // Org-secret refusal: render the fixed catalog copy, never the error text.
      if (isOrgSecretContentRefused(err)) setSaveState({ phase: 'error', message: '', refused: true });
      else setSaveState({ phase: 'error', message: isRemoteReadOnlyError(err) ? '' : msg });
    } finally { savingLatch.current = false; }
  }, [buildPatch, mutation, orgSlug, owner, readOnlyHost]);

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

  const general = page === 'organization';
  const shared = general || page === 'storage';
  return (
    <section hidden={page === 'workflow-setup'}>
      <div hidden={!general} className="mb-4"><AddressableNameEditor kind="founder" canonicalId="founder" /></div>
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
      <div hidden={!general}>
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

      </div>

      {/* Storage: Shared Artifacts automatic cleanup (THR-417 seq13–17). */}
      <div hidden={page !== 'storage'} className="border-border-default divide-border-default mb-4 divide-y rounded-md border" data-testid="storage-controls">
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
        <div hidden={page !== 'work-hours'}>
          <h4 className="mb-2 text-sm font-medium">{t('settings.organization.operating.heading')}</h4>
          <p className="text-text-secondary mb-3 text-xs">
            {render('settings.organization.operating.description', {
              link: (
                <Link
                  to={`/orgs/${orgSlug}/work-hours`}
                  className="text-accent-text hover:underline"
                >
                  {t('settings.organization.operating.workHoursLink')}
                </Link>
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
        </div>
      )}

      </fieldset>

      {/* Sticky save bar */}
      {shared && dirty && (
        <div className="border-border-default bg-surface-sunken sticky bottom-0 mt-8 flex flex-wrap items-center gap-3 border-t py-3">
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
