/** Shared Settings panels, with a full-page shell in browser mode. */
import { useEffect, useRef } from 'react';
import {
  Link,
  Navigate,
  NavLink,
  Route,
  Routes,
  useLocation,
  useParams,
} from 'react-router-dom';
import {
  Home as HomeIcon,
  Terminal,
  Gauge,
  Languages,
  KeyRound,
  Tag,
  type LucideIcon,
} from 'lucide-react';
import type { ReactNode } from 'react';
import type { SettingsReadScope } from '@/design-system/providers/DataContext';
import { useSettings } from '@/hooks/settings';
import { useI18n, useTranslation } from '@/hooks/i18n';
import type { MessageKey } from '@/lib/i18n';
import { PageTitle } from '@/design-system/patterns/PageTitle';
import { Button } from '@/design-system/primitives/Button';
import { ContentWrap } from '@/design-system/layouts/ContentWrap/ContentWrap';
import { useNativeRecovery } from '@/hooks/nativeRecovery';
import { NativeRecoveryFence } from '@/shared/connection/NativeRecoveryPanel';
import { useRemoteHost } from '@/lib/remotePolicy';
import { RemoteUnavailablePage } from '@/shared/remotePolicy/RemoteReadOnlyNote';
import { features } from '@/config/features';
import { TaskAttributesSection } from './task-attributes/TaskAttributesSection';
import { SecretsSection } from './secrets/SecretsSection';
import { useSettingsScope, type SettingsScope } from './useSettingsScope';

const SECTIONS = [
  { key: 'organization', labelKey: 'settings.nav.general', icon: HomeIcon },
  { key: 'secrets', labelKey: 'settings.nav.secrets', icon: KeyRound },
  { key: 'task-attributes', labelKey: 'settings.nav.taskAttributes', icon: Tag },
  { key: 'daemon-capacity', labelKey: 'settings.nav.daemonCapacity', icon: Gauge },
  { key: 'executors', labelKey: 'settings.nav.executors', icon: Terminal },
] as const satisfies ReadonlyArray<{
  key: string;
  labelKey: MessageKey;
  icon: LucideIcon;
}>;

/** Client-only section; listed last (W3b-2: always mounted). */
const PREFERENCES_SECTION = {
  key: 'preferences',
  labelKey: 'desktopDialogs.settings.nav.language',
  icon: Languages,
} as const satisfies { key: string; labelKey: MessageKey; icon: LucideIcon };

export type SettingsSection =
  | (typeof SECTIONS)[number]['key']
  | (typeof PREFERENCES_SECTION)['key'];

/**
 * The sections this build shows. `task-attributes` stays in the type so typed
 * code is stable whatever the flag says, and is filtered out at runtime when
 * `task_attributes_ui` is off (UI visibility only, not access control).
 */
const VISIBLE_SECTIONS = SECTIONS.filter((s) => s.key !== 'task-attributes' || features.task_attributes_ui);

/**
 * SettingsPage — the outer shell: left sub-nav + right panel outlet.
 *
 * Rendered by the router at /orgs/:slug/settings and
 * /orgs/:slug/settings/:section.
 */
export function SettingsPage(): JSX.Element {
  const { slug, '*': path } = useParams();
  const { search, hash, key } = useLocation();
  const { t } = useTranslation();
  const scope = useSettingsScope(slug, key, VISIBLE_SECTIONS.some(({ key }) => path === key || path?.startsWith(`${key}/`)));
  const panel = (section: SettingsSection): JSX.Element => (
    <SettingsContent scopeLabel={scope.label}>
      <SettingsPane key={scope.key} section={section} scope={scope} />
    </SettingsContent>
  );

  return (
    <div className="bg-surface-canvas h-full">
      <ContentWrap className="max-w-content-narrow">
        <PageTitle className="mb-6" title={t('settings.page.title')} />

        {/* Panels are keyed by org (as the desktop Settings panes are): an org
            change after Discard consent never carries a draft into another org. */}
        <Routes>
          {/* Default, legacy and unknown routes resolve before the API gate. */}
          <Route index element={<Navigate to={`/orgs/${slug}/settings/organization${search}${hash}`} replace />} />
          <Route path="preferences" element={panel('preferences')} />
          <Route path="coding" element={<Navigate to={`/orgs/${slug}/settings/organization${search}#workflow-setup`} replace />} />
          <Route path="daemon-capacity" element={panel('daemon-capacity')} />
          <Route path="organization" element={panel('organization')} />
          <Route path="executors" element={panel('executors')} />
          <Route path="secrets" element={panel('secrets')} />
          {features.task_attributes_ui && <Route path="task-attributes" element={panel('task-attributes')} />}
          <Route path="*" element={<UnavailableSettingsRoute />} />
        </Routes>
      </ContentWrap>
    </div>
  );
}

function UnavailableSettingsRoute(): JSX.Element {
  const params = useParams();
  return <SettingsContent><UnavailableSettings page={params['*'] ?? ''} slug={params.slug} /></SettingsContent>;
}

export function UnavailableSettings({ page, slug }: { page: string; slug?: string }): JSX.Element {
  const { t } = useTranslation();
  const heading = useRef<HTMLHeadingElement>(null);
  useEffect(() => { heading.current?.focus(); }, [page]);
  return (
    <section className="max-w-2xl p-4 break-words sm:p-8">
      <h2 ref={heading} tabIndex={-1} className="font-display mb-2 text-lg font-semibold">{t('settings.page.unavailable', { page })}</h2>
      {slug && <Link className="text-accent-text underline" to={`/orgs/${slug}/${page === 'agents' ? 'agents' : 'settings/organization'}`}>
        {t(page === 'agents' ? 'shell.nav.agents' : 'settings.page.openGeneral')}
      </Link>}
    </section>
  );
}

/** Personal Settings remain available while no organization is selected. */
export function RecoverySettingsPage(): JSX.Element {
  const recovery = useNativeRecovery();
  const { t } = useTranslation();
  const base = '/settings';
  const fenced = (
    <SettingsContent base={base}>
      {recovery ? <NativeRecoveryFence>{null}</NativeRecoveryFence> : (
        <div className="space-y-2 p-4 sm:p-8" role="status">
          <p>{t('desktopDialogs.settings.noOrg')}</p>
          <Link className="text-accent-text underline" to="/">{t('settings.page.chooseOrg')}</Link>
        </div>
      )}
    </SettingsContent>
  );
  return (
    <div className="bg-surface-canvas h-full">
      <ContentWrap className="max-w-content-narrow">
        <PageTitle className="mb-6" title={t('settings.page.title')} />
        <Routes>
          <Route index element={<Navigate to={`${base}/preferences`} replace />} />
          <Route
            path="preferences"
            element={
              <SettingsContent base={base}>
                <PreferencesPanel />
              </SettingsContent>
            }
          />
          <Route path="daemon-capacity" element={fenced} />
          <Route path="organization" element={fenced} />
          <Route path="executors" element={fenced} />
          <Route path="secrets" element={fenced} />
          {features.task_attributes_ui && <Route path="task-attributes" element={fenced} />}
          <Route path="*" element={<Navigate to={`${base}/preferences`} replace />} />
        </Routes>
      </ContentWrap>
    </div>
  );
}

/** a-settings set-wrap: nav + content column capped at 1000, centered. */
function SettingsContent({ children, base, scopeLabel }: { children: ReactNode; base?: string; scopeLabel?: string | null }): JSX.Element {
  const { slug } = useParams<{ slug: string }>();
  return (
    <div
      className="mx-auto flex min-w-0 w-full flex-col sm:flex-row"
      data-testid="settings-content"
    >
      <SettingsSubNav base={base ?? `/orgs/${slug}/settings`} scopeLabel={scopeLabel} />
      <main className="min-w-0 flex-1">{children}</main>
    </div>
  );
}

/**
 * SettingsSubNav — wrapped links below 640px; left rail at 640px and wider.
 * Each link navigates to <base>/:section (/orgs/:slug/settings, or the
 * org-less recovery /settings).
 * Each link carries a leading icon (per design ref `a-settings`).
 * Active link uses Pasture rounded-full pill style.
 */
function SettingsSubNav({ base, scopeLabel }: { base: string; scopeLabel?: string | null }): JSX.Element {
  const { t } = useTranslation();
  const groups = [
    { label: 'settings.nav.organization', sections: VISIBLE_SECTIONS.filter(({ key }) => key !== 'daemon-capacity' && key !== 'executors') },
    { label: 'desktopDialogs.settings.nav.runtime', sections: VISIBLE_SECTIONS.filter(({ key }) => key === 'daemon-capacity' || key === 'executors') },
    { label: 'settings.nav.thisBrowser', sections: [PREFERENCES_SECTION] },
  ] as const;

  return (
    <aside className="border-border-default bg-surface-sunken w-full min-w-0 shrink-0 border-b p-3 sm:w-50 sm:border-r sm:border-b-0">
      {groups.map(({ label, sections }) => <section key={label} className="mb-3 last:mb-0">
        <h3 className="text-overline text-text-secondary mb-2 tracking-wider uppercase">{t(label)}</h3>
        {label !== 'settings.nav.thisBrowser' && scopeLabel && (
          <p className="text-text-muted mb-2 break-words text-xs">{scopeLabel}</p>
        )}
        <ul className="flex flex-wrap gap-0.5 sm:block sm:space-y-0.5">
        {sections.map((s) => (
          <li key={s.key} className="min-w-0">
            <NavLink
              to={`${base}/${s.key}`}
              className={({ isActive }) =>
                `flex w-full min-w-0 items-center gap-2 rounded-full px-3 py-1 text-left text-sm transition-colors ${
                  isActive
                    ? 'bg-accent-soft text-accent-text'
                    : 'text-text-secondary hover:bg-surface-hover hover:text-text-primary'
                }`
              }
            >
              <s.icon size={16} aria-hidden="true" className="shrink-0" />
              <span className="min-w-0 break-words">{t(s.labelKey)}</span>
            </NavLink>
          </li>
        ))}
        </ul>
      </section>)}
    </aside>
  );
}

/**
 * THR-387 S6-W1: one Settings section as a pane of the desktop Settings
 * dialog. It renders the same panels and the same loading/error/recovery
 * gates as the full page, without the page title or sub-nav (the dialog owns
 * its own navigation). Runtime pages must render inside an `/orgs/:slug/*`
 * route with an `OrgProvider` (the sections read the org from the route);
 * Language (`preferences`) needs no org.
 */
export function SettingsPane({ section, scope }: { section: SettingsSection; scope: SettingsScope }): JSX.Element {
  const { t } = useTranslation();
  const recovery = useNativeRecovery();
  const admitted = useRef<string | null>(null);
  if (scope.label) admitted.current = scope.key;
  if (section === 'preferences') return <PreferencesPanel />;
  const retained = admitted.current === scope.key;
  return (
    <>
      {!scope.label && (recovery ? <NativeRecoveryFence>{null}</NativeRecoveryFence> : (
        <div className="space-y-2 p-4 sm:p-8" role="status">
          <p>{t(scope.error ?? 'settings.page.loading')}</p>
          {(scope.error === 'settings.page.orgLookupError' || scope.error === 'settings.page.orgUnavailable') && (
            <Button variant="secondary" onClick={() => void scope.retry()}>{t('recovery.recheck')}</Button>
          )}
        </div>
      ))}
      {retained && (
        <div hidden={!scope.label}>
          <p className="text-text-secondary px-4 pt-4 text-sm break-words sm:px-8">{scope.label}</p>
          <TargetSettingsPane section={section} scope={scope} />
        </div>
      )}
    </>
  );
}

function TargetSettingsPane({ section, scope }: { section: Exclude<SettingsSection, 'preferences'>; scope: SettingsScope }): JSX.Element {
  const { t } = useTranslation();
  const remoteHost = useRemoteHost();

  const unavailableLabel = section === 'daemon-capacity' ? 'settings.nav.daemonCapacity'
    : section === 'task-attributes' ? 'settings.nav.taskAttributes' : null;
  if (remoteHost && unavailableLabel) {
    return (
      <RemoteUnavailablePage
        host={remoteHost}
        page={t(unavailableLabel)}
        scope={section === 'daemon-capacity' ? t('remotePolicy.capacityScope', { host: remoteHost }) : undefined}
      />
    );
  }
  if (section === 'task-attributes') {
    return features.task_attributes_ui ? <NativeRecoveryFence><TaskAttributesSection scope={scope} /></NativeRecoveryFence> : <PreferencesPanel />;
  }
  if (section === 'secrets') return <NativeRecoveryFence><SecretsSection scope={scope} /></NativeRecoveryFence>;
  if (section === 'daemon-capacity') return <NativeRecoveryFence><DaemonCapacityPanel scope={scope} /></NativeRecoveryFence>;
  if (section === 'executors') return <NativeRecoveryFence><ExecutorsPanel scope={scope} /></NativeRecoveryFence>;
  return <OrgSettingsProjection scope={scope} />;
}

function OrgSettingsProjection({ scope }: { scope: SettingsScope }): JSX.Element {
  const settingsQuery = useSettings({ generation: scope.generation, visit: scope.readVisit });
  const retained = useRef(settingsQuery.data);
  const canActRef = useRef(false);
  const admitted = settingsQuery.data !== undefined && !settingsQuery.isError && !!scope.label;
  if (admitted) retained.current = settingsQuery.data;
  canActRef.current = admitted;
  const sectionScope = {
    ...scope,
    label: admitted ? scope.label : null,
    canAct: () => canActRef.current && scope.canAct(),
  };
  const recovery = useNativeRecovery();
  const { t } = useTranslation();
  const loading = !recovery && settingsQuery.isLoading && (
    <div className="text-text-secondary p-8 text-sm" role="status">{t('settings.page.loading')}</div>
  );
  // A failed REREAD (e.g. a Check result read) keeps the previously read
  // data, so the editors stay mounted with the error shown above them, as on
  // the full page (S6-W2a: an editor's draft and unresolved save result must
  // survive a read failure). Only a failed FIRST read shows the error alone.
  const loadError = !recovery && settingsQuery.isError && (
    <div className="text-feedback-danger p-8 text-sm">
      {t('settings.page.loadError')}
      {settingsQuery.error?.message && <> {settingsQuery.error.message}</>}
    </div>
  );
  const data = retained.current;
  return (
    <NativeRecoveryFence>
      {loading}
      {loadError}
      {data && <div hidden={!admitted}><OrganizationPanel org={data.org} globalTimeout={data.system?.session_timeout_seconds?.value} scope={sectionScope} /></div>}
    </NativeRecoveryFence>
  );
}

// ----------------------------------------------------------------
// Panel components — imported lazily to avoid circular deps.
// The lazy imports allow each panel to use its own hooks.
// ----------------------------------------------------------------

import { OrganizationSection } from './sections/OrganizationSection';
import { SequentialSetup } from '@/shared/workflows/SequentialSetup';
import { WorkflowSetupStatusCard } from '@/shared/workflows/SequentialTaskBanner';
import { GuestAppsSection } from './sections/GuestAppsSection';
import { useOrgSlugOptional } from '@/lib/orgSlug';
import { ExecutorsSection } from './sections/ExecutorsSection';
import { DaemonCapacitySection } from './sections/DaemonCapacitySection';
import { PreferencesSection } from './sections/PreferencesSection';
import type { OrgSettings } from '@/lib/api/types';

function DaemonCapacityPanel({ scope }: { scope: SettingsScope }): JSX.Element {
  // The capacity section owns its own heading and description, matching the
  // approved desktop target. Repeating them here produced two stacked headers.
  return <div className="max-w-3xl p-4 sm:p-8"><DaemonCapacitySection scope={scope} /></div>;
}

function OrganizationPanel({ org, globalTimeout, scope }: { org: OrgSettings; globalTimeout?: number | string; scope: SettingsScope }): JSX.Element {
  const { t } = useTranslation();
  const scopeLabel = scope.label;
  const scopedSlug = useOrgSlugOptional();
  const { slug: routeSlug } = useParams<{ slug: string }>();
  const slug = scopedSlug ?? routeSlug ?? null;
  const remoteHost = useRemoteHost();
  const pane = useRef<HTMLDivElement>(null);
  const { hash, search } = useLocation();
  const active = scopeLabel !== null;
  const lastScopeLabel = useRef(scopeLabel);
  if (scopeLabel) lastScopeLabel.current = scopeLabel;
  const retainedLabel = lastScopeLabel.current;
  useEffect(() => {
    if (!active || !['#workflow-setup', '#settings-guest-apps', '#settings-work-hours', '#settings-storage', '#settings-dreaming'].includes(hash)) return;
    const target = pane.current?.querySelector<HTMLElement>(hash);
    if (!target) return;
    target.tabIndex = -1;
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: 'start' });
  }, [active, hash, search]);
  return (
    <div ref={pane} className="max-w-2xl p-4 sm:p-8">
      <h2 className="font-display mb-4 text-lg font-semibold">{t('settings.nav.general')}</h2>
      <p className="text-text-secondary mb-4 text-sm">
        {t('settings.panel.organization.description')}
      </p>
      {hash === '#settings-work-hours' && !features.work_hours_ui && (
        <section id="settings-work-hours">
          <UnavailableSettings page={t('settings.organization.operating.workHours')} slug={slug ?? undefined} />
        </section>
      )}
      <OrganizationSection org={org} globalTimeout={globalTimeout} scopeLabel={scopeLabel} canAct={scope.canAct}
        readScope={{ generation: scope.generation, visit: active ? scope.readVisit : null }} />
      {/* THR-362: read-only desktop-app guest setup text; calls no route. */}
      {slug && !remoteHost && <GuestAppsSection slug={slug} />}
      {hash === '#settings-guest-apps' && remoteHost && (
        <section id="settings-guest-apps">
          <RemoteUnavailablePage host={remoteHost} page={t('settings.guests.title')} />
          {slug && <Link className="text-accent-text underline" to={`/orgs/${slug}/settings/organization`}>{t('settings.page.openGeneral')}</Link>}
        </section>
      )}
      {/* THR-424 v4: workflow admission (Allow/Disable) and ceilings moved here from Workflows.
          Its reads and fences take the slug from the route. The desktop Settings dialog renders
          outside Main's routes, so there it mounts under a matching /orgs/:slug route. */}
      {remoteHost ? (
        <section id="workflow-setup"><RemoteUnavailablePage host={remoteHost} page={t('settings.workflowSetup.title')} /></section>
      ) : retainedLabel && routeSlug ? (
        <WorkflowSetupSection slug={routeSlug} scopeLabel={retainedLabel} runtime={scope.runtime ?? null} active={active} readScope={{ generation: scope.generation, visit: active ? scope.readVisit : null }} canAct={scope.canAct} />
      ) : retainedLabel && (
        <Routes><Route path="/orgs/:slug/*" element={<RoutedWorkflowSetupSection scopeLabel={retainedLabel} runtime={scope.runtime ?? null} active={active} readScope={{ generation: scope.generation, visit: active ? scope.readVisit : null }} canAct={scope.canAct} />} /></Routes>
      )}
    </div>
  );
}

function RoutedWorkflowSetupSection({ scopeLabel, runtime, active, readScope, canAct }: { scopeLabel: string; runtime: string | null; active: boolean; readScope: SettingsReadScope; canAct: SettingsScope['canAct'] }): JSX.Element {
  const { slug = '' } = useParams<{ slug: string }>();
  return <WorkflowSetupSection key={slug} slug={slug} scopeLabel={scopeLabel} runtime={runtime} active={active} readScope={readScope} canAct={canAct} />;
}

function WorkflowSetupSection({ slug, scopeLabel, runtime, active, readScope, canAct }: { slug: string; scopeLabel: string; runtime: string | null; active: boolean; readScope: SettingsReadScope; canAct: SettingsScope['canAct'] }): JSX.Element {
  const { t } = useTranslation();
  return (
    <section id="workflow-setup" aria-labelledby="workflow-setup-title" className="border-border-default mt-8 scroll-mt-4 border-t pt-6">
      <h3 id="workflow-setup-title" className="font-display mb-1 text-base font-semibold">{t('settings.workflowSetup.title')}</h3>
      <p className="text-text-secondary mb-3 text-sm">{t('settings.workflowSetup.description')}</p>
      {active && <WorkflowSetupStatusCard scope={readScope} />}
      <p className="bg-info-soft text-text-primary my-3 rounded-md px-3 py-2 text-sm">{t('seqwf.setup.note')}</p>
      <SequentialSetup key={slug} slug={slug} scopeLabel={scopeLabel} runtime={runtime} active={active} readScope={readScope} canAct={canAct} />
    </section>
  );
}

function ExecutorsPanel({ scope }: { scope: SettingsScope }): JSX.Element {
  const { t } = useTranslation();
  return (
    <div className="max-w-2xl p-4 sm:p-8">
      <h2 className="font-display mb-1 text-lg font-semibold">{t('settings.panel.executors.title')}</h2>
      <p className="text-text-secondary mb-8 text-sm">
        {t('settings.panel.executors.description')}
      </p>
      <ExecutorsSection scope={scope} />
    </div>
  );
}

function PreferencesPanel(): JSX.Element {
  const { t, authority } = useI18n();
  return (
    <div className="max-w-2xl min-w-0 p-4 break-words sm:p-8">
      <h2 className="font-display mb-1 text-lg font-semibold">{t('settings.panel.preferences.title')}</h2>
      <p className="text-text-secondary mb-8 text-sm">
        {t(authority === 'native' ? 'settings.panel.preferences.native.description' : 'settings.panel.preferences.description')}
      </p>
      <PreferencesSection />
    </div>
  );
}
