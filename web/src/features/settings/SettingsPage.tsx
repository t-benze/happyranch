import { useLayoutEffect, useRef } from 'react';
import { Link, Navigate, useLinkClickHandler, useLocation, useParams } from 'react-router-dom';
import {
  Activity, Clock, Gauge, GitFork, Home, KeyRound, Languages, Package, Plug, Tag, Terminal, Users,
  type LucideIcon,
} from 'lucide-react';
import { features } from '@/config/features';
import { ContentWrap } from '@/design-system/layouts/ContentWrap/ContentWrap';
import { PageTitle } from '@/design-system/patterns/PageTitle';
import { Button } from '@/design-system/primitives/Button';
import { useI18n, useTranslation } from '@/hooks/i18n';
import { useNativeRecovery } from '@/hooks/nativeRecovery';
import { useSettings } from '@/hooks/settings';
import type { MessageKey } from '@/lib/i18n';
import { workflowSetupDestination } from '@/lib/workflowSetupLocation';
import { useRemoteHost } from '@/lib/remotePolicy';
import { NativeRecoveryFence } from '@/shared/connection/NativeRecoveryPanel';
import { useOpenConnection } from '@/shared/connection/openConnection';
import { OwnerScope } from '@/shared/owners';
import { RemoteUnavailablePage } from '@/shared/remotePolicy/RemoteReadOnlyNote';
import { SequentialSetup } from '@/shared/workflows/SequentialSetup';
import { WorkflowSetupStatusCard } from '@/shared/workflows/SequentialTaskBanner';
import { LocalServicePage, useLocalCommandsAdmitted } from './local/LocalServicePage';
import { SecretsSection } from './secrets/SecretsSection';
import { DaemonCapacitySection } from './sections/DaemonCapacitySection';
import { ExecutorsSection } from './sections/ExecutorsSection';
import { GuestAppsSection } from './sections/GuestAppsSection';
import { OrganizationSection } from './sections/OrganizationSection';
import { PreferencesSection } from './sections/PreferencesSection';
import { TaskAttributesSection } from './task-attributes/TaskAttributesSection';
import './settings.css';

// Organization fragments share a route, owner identity and mounted draft.
const PAGES = {
  organization: ['settings.panel.organization.title', Home],
  'work-hours': ['settings.nav.workHours', Clock],
  'workflow-setup': ['settings.workflowSetup.title', GitFork],
  secrets: ['settings.nav.secrets', KeyRound],
  'task-attributes': ['settings.nav.taskAttributes', Tag],
  storage: ['settings.organization.storage.heading', Package],
  'daemon-capacity': ['settings.nav.daemonCapacity', Gauge],
  executors: ['settings.nav.executors', Terminal],
  preferences: ['desktopDialogs.settings.nav.language', Languages],
  local: ['desktopDialogs.settings.nav.local', Activity],
} as const satisfies Record<string, [MessageKey, LucideIcon]>;

type Page = keyof typeof PAGES;
interface Group {
  name: MessageKey;
  scope?: string;
  pages: Page[];
}

function segment(page: Page): string {
  return page === 'storage' || page === 'work-hours' || page === 'workflow-setup'
    ? `organization#${page}` : page;
}

function stacked(): boolean {
  return window.matchMedia('(width < 600px)').matches;
}

// In a short window, scrolling the focused link into view alone can hide
// the scope above it. Keep both together whenever the available height fits.
function revealGroup(row: HTMLElement, scroll: HTMLElement): void {
  const label = row.closest('section')?.firstElementChild;
  if (!label) return;
  const edge = scroll.getBoundingClientRect().top + scroll.clientTop;
  const start = label.getBoundingClientRect().top;
  const bounds = row.getBoundingClientRect();
  const room = scroll.clientHeight - (bounds.bottom - start);
  const top = room >= 4 ? start - Math.min(6, room - 4) : bounds.top - 5;
  const bottom = bounds.bottom + (room >= 4 ? 4 : 5);
  if (top < edge) scroll.scrollTop -= Math.ceil(edge - top);
  else if (bottom > edge + scroll.clientHeight) scroll.scrollTop += Math.ceil(bottom - edge - scroll.clientHeight);
}

export function SettingsPage(): JSX.Element {
  const { slug, '*': path = '' } = useParams();
  const { search, hash, state } = useLocation();
  const { t } = useTranslation();
  const openConnection = useOpenConnection();
  const desktop = !!openConnection;
  const host = useRemoteHost();
  const admitted = useLocalCommandsAdmitted(desktop);
  const base = slug ? `/orgs/${slug}/settings` : '/settings';
  const org: Page[] = ['organization'];
  if (slug) {
    if (features.work_hours_ui) org.push('work-hours');
    org.push('workflow-setup', 'secrets');
    if (features.task_attributes_ui) org.push('task-attributes');
    org.push('storage');
  }
  const groups: Group[] = [{ name: 'settings.nav.organization', scope: slug ?? t('settings.nav.noOrg'), pages: org }];
  if (slug) groups.push({ name: 'desktopDialogs.settings.nav.runtime', scope: t('settings.nav.allOrgs'), pages: ['daemon-capacity', 'executors'] });
  groups.push({ name: 'settings.nav.preferences', scope: t('settings.nav.localOnly'), pages: ['preferences'] });
  if (desktop && admitted !== false) {
    groups.push({
      name: 'desktopDialogs.settings.nav.thisComputer',
      scope: host ? t('desktopDialogs.settings.localScope', { host }) : undefined,
      pages: ['local'],
    });
  }

  const part = desktop ? path.split('/')[0] : path.replace(/\/$/, '');
  if (slug && part === 'coding') return <Navigate replace {...workflowSetupDestination(base, search)} />;
  const pages = groups.flatMap(group => group.pages);
  // Desktop bridge calls require a fragment-free document URL. Keep the
  // logical subpage on the existing Organization history entry.
  const subpage = desktop && !hash ? state?.settingsPage : hash.slice(1);
  const page = part === 'organization'
    ? org.find(item => segment(item) === `organization#${subpage}`) ?? 'organization'
    : pages.find(item => segment(item) === part);
  if (!page && !(desktop && part === 'local')) {
    return <Navigate replace to={`${base}/${slug ? 'daemon-capacity' : 'preferences'}`} />;
  }
  return (
    <SettingsContent key={slug ?? ''} page={page ?? 'local'} groups={groups} base={base}
      localTitle={!slug || part === 'local' || (host !== null && page !== 'preferences')}
      localUnavailable={part === 'local' && admitted === false} slug={slug} />
  );
}

function SettingsContent({ page, groups, base, localTitle, localUnavailable, slug }: {
  page: Page;
  groups: Group[];
  base: string;
  localTitle: boolean;
  localUnavailable: boolean;
  slug?: string;
}): JSX.Element {
  const { t } = useTranslation();
  const openConnection = useOpenConnection();
  const { key, search } = useLocation();
  const outer = useRef<HTMLDivElement>(null);
  const rail = useRef<HTMLElement>(null);
  const pane = useRef<HTMLDivElement>(null);
  const heading = useRef<HTMLHeadingElement>(null);
  const selected = useRef<HTMLAnchorElement>(null);
  const group = groups.find(g => g.pages.includes(page));
  const scope = group ? [t(group.name), group.scope].filter(Boolean).join(' · ') : t('desktopDialogs.settings.nav.thisComputer');
  const orgPart = segment(page).startsWith('organization');
  const setup = workflowSetupDestination(base, orgPart ? search : '');
  // Keep the canonical href (including modified clicks). Plain activation in
  // the app goes through the router without ever exposing a fragment to native.
  const openSetup = useLinkClickHandler(setup.to, { state: setup.state, replace: page === 'workflow-setup' });
  const panelWidth = page === 'secrets' ? 'max-w-4xl'
    : page === 'daemon-capacity' || page === 'task-attributes' ? 'max-w-3xl' : 'max-w-2xl';

  useLayoutEffect(() => {
    const reveal = (): void => {
      const row = document.activeElement;
      const scroll = stacked() ? outer.current : rail.current;
      if (scroll && row instanceof HTMLAnchorElement && rail.current?.contains(row)) revealGroup(row, scroll);
    };
    window.addEventListener('resize', reveal);
    const observer = new ResizeObserver(reveal);
    if (rail.current) observer.observe(rail.current);
    return () => {
      observer.disconnect();
      window.removeEventListener('resize', reveal);
    };
  }, []);

  useLayoutEffect(() => {
    if (pane.current) pane.current.scrollTop = 0;
    const target = stacked() || !selected.current ? heading.current : selected.current;
    target?.focus({ preventScroll: true });
    if (target === heading.current) {
      const scroll = outer.current;
      if (!scroll || !target) return;
      const rect = target.getBoundingClientRect();
      const edge = scroll.getBoundingClientRect();
      if (page === 'daemon-capacity' || rect.bottom + 90 > edge.bottom || rect.top < edge.top + 4) {
        scroll.scrollTop += (pane.current?.getBoundingClientRect().top ?? rect.top) - edge.top;
      }
    } else if (target && rail.current) revealGroup(target, rail.current);
  }, [key, page, localUnavailable]);

  const panelHeading = (
    <h2 id="settings-heading" ref={heading} tabIndex={-1} aria-describedby="settings-scope"
      className={`settings-heading font-display text-text-primary w-fit max-w-full font-medium ${localTitle ? 'mb-3' : 'mb-2'}`}
      onKeyDown={event => {
        if (event.key === 'Tab' && event.shiftKey && selected.current) {
          event.preventDefault();
          selected.current.focus({ preventScroll: true });
        }
      }}>
      {t(page === 'secrets' ? 'settings.secrets.title' : PAGES[page][0])}
    </h2>
  );

  return (
    <div className="bg-surface-canvas h-full min-h-0" data-settings-page={page}>
      <ContentWrap scrollRef={outer} className="settings-wrap max-w-content-narrow">
        <PageTitle className="settings-title" title={t('settings.page.title')} />
        <div className="settings-split flex min-w-0" data-testid="settings-content">
          <aside role="navigation" aria-label={t('desktopDialogs.settings.nav.label')} ref={rail}
            className="settings-rail bg-surface-sunken border-border-default min-w-0 shrink-0">
            {groups.map(({ name, scope: context, pages }) => (
              <section key={name} aria-labelledby={name}>
                <div id={name} className="settings-group wrap-anywhere">
                  <h3 className="text-overline text-text-secondary tracking-wider uppercase">{t(name)}</h3>
                  {context && (
                    <span className="text-text-primary text-body-sm block font-medium leading-tight"
                      data-testid={name === 'desktopDialogs.settings.nav.thisComputer' ? 'local-scope-nav-note' : undefined}>
                      {context}
                    </span>
                  )}
                </div>
                <ul>
                  {pages.map(item => {
                    const [label, Icon] = PAGES[item];
                    const active = page === item;
                    const part = segment(item);
                    const [path, fragment] = part.split('#');
                    const inState = openConnection && (item === 'storage' || item === 'work-hours');
                    return (
                      <li key={item} className="min-w-0">
                        <Link
                          ref={active ? selected : undefined}
                          to={{ pathname: `${base}/${path}`, search: orgPart && path === 'organization' ? search : '', hash: inState ? '' : fragment }}
                          onClick={item === 'workflow-setup' && setup.state ? openSetup : undefined}
                          replace={setup.state && orgPart && path === 'organization' ? active : undefined}
                          state={inState ? { settingsPage: item } : undefined}
                          aria-current={active ? 'page' : undefined}
                          aria-describedby={name}
                          aria-controls="settings-pane"
                          onFocus={event => {
                            const scroll = stacked() ? outer.current : rail.current;
                            if (scroll && event.currentTarget.matches(':focus-visible')) revealGroup(event.currentTarget, scroll);
                          }}
                          className={`settings-row flex w-full min-w-0 items-center rounded-full text-left text-sm transition-colors ${
                            active ? 'bg-accent-soft text-accent-text font-semibold'
                              : 'text-text-secondary hover:bg-surface-hover hover:text-text-primary'
                          }`}
                        >
                          <Icon size={16} aria-hidden="true" className={item === 'workflow-setup' ? 'shrink-0 -rotate-90' : 'shrink-0'} />
                          <span className="min-w-0 wrap-anywhere">{t(label)}</span>
                        </Link>
                      </li>
                    );
                  })}
                </ul>
              </section>
            ))}
            {openConnection && slug && (
              <div className="border-border-default mt-3 border-t pt-3">
                <button type="button" onClick={e => openConnection(e.currentTarget)}
                  className="text-text-secondary hover:bg-surface-hover hover:text-text-primary focus-visible:ring-accent-default flex w-full items-center gap-2 rounded-full px-3 py-1 text-left text-sm focus-visible:ring-2 focus-visible:outline-none">
                  <Plug size={16} aria-hidden="true" className="shrink-0" />
                  {t('desktopDialogs.settings.openConnection')}
                </button>
              </div>
            )}
          </aside>
          <div id="settings-pane" ref={pane} role="region" aria-labelledby="settings-heading" className="settings-pane min-w-0">
            <div className={`settings-box min-w-0 wrap-anywhere ${panelWidth} ${localTitle ? 'settings-local' : ''}`}>
              {page === 'daemon-capacity' ? (
                <div className="capacity-heading">
                  {panelHeading}
                  <span id="settings-scope" className="border-border-default text-text-secondary inline-flex items-center gap-1.5 rounded-pill border px-2.5 py-1 text-xs font-medium">
                    <Users className="size-3.75" aria-hidden />{t('settings.nav.allOrgs')}
                  </span>
                </div>
              ) : (
                <>{panelHeading}<span id="settings-scope" className="settings-scope text-text-secondary font-medium">{scope}</span></>
              )}
              {page === 'local' ? (
                localUnavailable ? <p>{t('settings.local.notAvailable')}</p> : <LocalServicePage />
              ) : slug ? (
                <OwnerScope scope={openConnection ? 'settings' : 'main'} section={orgPart ? 'organization' : page}>
                  <SettingsPane page={page} slug={slug} />
                </OwnerScope>
              ) : page === 'preferences' ? <PreferencesPanel /> : (
                <p role="status" className="bg-surface-raised border-border-default rounded-md border p-4">{t('settings.nav.unavailable')}</p>
              )}
              {!slug && openConnection && (
                <footer className="mt-4 flex flex-wrap items-center gap-3">
                  <Button variant="outline" onClick={e => openConnection(e.currentTarget)}>{t('settings.nav.clientConnection')}</Button>
                  <Link className="text-accent-text underline" to="/">{t('settings.nav.recovery')}</Link>
                </footer>
              )}
            </div>
          </div>
        </div>
      </ContentWrap>
    </div>
  );
}

function SettingsPane({ page, slug }: { page: Page; slug: string }): JSX.Element {
  const settings = useSettings();
  const recovery = useNativeRecovery();
  const { t } = useTranslation();
  const remoteHost = useRemoteHost();

  if (page === 'preferences') return <PreferencesPanel />;
  if (page === 'task-attributes') return <NativeRecoveryFence><TaskAttributesSection /></NativeRecoveryFence>;
  if (page === 'secrets') return <NativeRecoveryFence><SecretsSection /></NativeRecoveryFence>;
  if (remoteHost && page === 'daemon-capacity') {
    return <RemoteUnavailablePage host={remoteHost} page={t('settings.nav.daemonCapacity')}
      scope={t('remotePolicy.capacityScope', { host: remoteHost })} />;
  }
  if (!recovery && settings.isLoading) return <p className="text-text-secondary text-sm">{t('settings.page.loading')}</p>;
  // Failed rereads must leave the original editors mounted.
  const data = settings.data;
  return (
    <NativeRecoveryFence>
      {!recovery && settings.isError && (
        <p className="text-feedback-danger text-sm">
          {t('settings.page.loadError')} {settings.error?.message}
        </p>
      )}
      {data && page === 'daemon-capacity' && <DaemonCapacitySection />}
      {data && page === 'executors' && (
        <div className="max-w-2xl">
          <p className="text-text-secondary mb-8 text-sm">{t('settings.panel.executors.description')}</p>
          <ExecutorsSection />
        </div>
      )}
      {data && (page === 'organization' || page === 'storage' || page === 'work-hours' || page === 'workflow-setup') && (
        <div className="max-w-2xl">
          {page === 'organization' && <p className="text-text-secondary mb-4 text-sm">{t('settings.panel.organization.description')}</p>}
          <OrganizationSection org={data.org} page={page} />
          {page === 'organization' && features.thread_guest_invite_ui && <GuestAppsSection slug={slug} />}
          {page === 'workflow-setup' && <WorkflowSetupSection slug={slug} />}
        </div>
      )}
    </NativeRecoveryFence>
  );
}

function WorkflowSetupSection({ slug }: { slug: string }): JSX.Element {
  const { t } = useTranslation();
  return (
    <section id="workflow-setup" aria-labelledby="settings-heading">
      <p className="text-text-secondary mb-3 text-sm">{t('settings.workflowSetup.description')}</p>
      <WorkflowSetupStatusCard key={slug} />
      <p className="bg-info-soft text-text-primary my-3 rounded-md px-3 py-2 text-sm">{t('seqwf.setup.note')}</p>
      <SequentialSetup key={slug} slug={slug} />
    </section>
  );
}

function PreferencesPanel(): JSX.Element {
  const { t, authority } = useI18n();
  return (
    <div className="max-w-2xl min-w-0 break-words">
      <p className="text-text-secondary mb-8 text-sm">
        {t(authority === 'native' ? 'settings.panel.preferences.native.description' : 'settings.panel.preferences.description')}
      </p>
      <PreferencesSection />
    </div>
  );
}
