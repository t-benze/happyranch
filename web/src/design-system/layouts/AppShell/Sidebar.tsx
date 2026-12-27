import { useState } from 'react';
import * as SelectPrimitive from '@radix-ui/react-select';
import {
  Book,
  Check,
  ChartLine,
  ChevronDown,
  Clock,
  FileText,
  GitFork,
  House,
  Lightbulb,
  ListTodo,
  type LucideIcon,
  type LucideProps,
  MessageSquare,
  Moon,
  Settings,
  SquareCheck,
  Terminal,
  Users,
} from 'lucide-react';
import { NavLink, useLocation, useNavigate, useParams } from 'react-router-dom';
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '@/design-system/primitives/Tooltip';
import { AddOrgDialog } from '@/features/orgs/AddOrgDialog';
import { useDashboardSummary } from '@/hooks/dashboard';
import { useTranslation } from '@/hooks/i18n';
import { identityInitials, useFounderName, useHasIdentityProvider } from '@/hooks/identities';
import { Avatar } from '@/design-system/primitives/Avatar';

import { useOrgsList } from '@/hooks/orgs';
import { useNativeRecovery } from '@/hooks/nativeRecovery';
import { useThreadRoutes } from '@/hooks/threads';
import { useOpenConnection } from '@/shared/connection/openConnection';
import { useOrgSlugOptional } from '@/lib/orgSlug';
import { features } from '@/config/features';

/**
 * IA-1: Grouped left sidebar + desktop window chrome, retiring the legacy tab bar.
 *
 * THR-030 chrome alignment (BUG-01..08):
 *  - Top: context header (wordmark + org context line + caret) doubling as the
 *    org switcher — restyled from the native footer `<select>` (BUG-01/08).
 *  - Primary navigation: one flat, usage-ordered list of Home, Threads, Tasks,
 *    Workflows, Jobs, Todos, Agents, Work Hours, Skills, Knowledge, Audit,
 *    Dreams, and Usage. Health is daemon-wide, so it is not an org item: it
 *    opens from the AppBar's global "System health" button as a panel
 *    (THR-408 seq65/seq68).
 *  - Footer: Settings is permanently pinned above the static avatar + identity
 *    account row (BUG-07), separated from the primary list by the footer divider.
 *
 * Global search and the theme toggle moved to the AppBar (BUG-04/05/06).
 *
 * Jobs is reinstated as the approval queue per founder ruling (THR-030 seq 91,
 * TASK-907).
 */

const ADD_ORG_VALUE = '__add_org__';

export function Sidebar(): JSX.Element {
  const { slug: urlSlug } = useParams<{ slug: string }>();
  const contextSlug = useOrgSlugOptional();
  const activeSlug = urlSlug ?? contextSlug ?? null;
  const navigate = useNavigate();
  const location = useLocation();
  const { t } = useTranslation();
  const isPrototype = location.pathname.startsWith('/__prototypes');
  const orgsQuery = useOrgsList();
  const [addOrgOpen, setAddOrgOpen] = useState(false);
  const routes = useThreadRoutes();
  // THR-387 S1b: a native recovery state met before any org is known (startup
  // on `/`) would leave Settings disabled. Only then, Settings opens the
  // org-less recovery Settings so client-only Preferences stays reachable.
  // Ordinary browser mode never has a recovery state, so it is unchanged.
  const recovery = useNativeRecovery();

  const desktop = useOpenConnection() !== null;
  const onSettings = /^(?:\/orgs\/[^/]+)?\/settings(?:\/|$)/.test(location.pathname);
  const settingsEntry = activeSlug ? `/orgs/${activeSlug}/settings/organization` : '/settings/preferences';

  // BUG-08: Day-N comes from the SAME dashboard-summary query DashboardPage
  // consumes — React Query dedupes by key, so this is not a new data path.
  // The hook self-gates on the active org slug, so non-org routes issue no
  // fetch.
  const summary = useDashboardSummary().data;
  const orgAgeDays = summary?.org_age_days;

  const switchEnabled = !orgsQuery.isLoading && (orgsQuery.data?.orgs.length ?? 0) > 0;

  const orgs = orgsQuery.data?.orgs ?? [];

  const sidebarLink = (path: string, enabled: boolean) => ({
    to: enabled && activeSlug ? `/orgs/${activeSlug}/${path}` : '#',
    enabled: enabled && !!activeSlug && !isPrototype,
  });

  const onOrgChange = (target: string): void => {
    if (target === ADD_ORG_VALUE) {
      setAddOrgOpen(true);
      return;
    }
    if (!target || target === activeSlug) return;
    // Stay on the same section; strip any detail suffix so we land on the
    // section inbox, not a stale detail route.
    const sectionMatch = activeSlug
      ? location.pathname.match(new RegExp(`^/orgs/${activeSlug}/([^/]+)`))
      : null;
    const section = sectionMatch?.[1];
    // Threads stays mounted for same-section org changes. Let its route-local
    // list capture the outgoing ready owner before this navigation can reuse
    // it for an uncached org's loading content.
    window.dispatchEvent(new Event('threads:before-org-change'));
    navigate(section ? `/orgs/${target}/${section === 'settings' ? 'settings/organization' : section}` : `/orgs/${target}/dashboard`);
  };

  return (
    <aside
      role="navigation"
      aria-label={t('shell.nav.primary')}
      className="border-border-default bg-surface-sunken w-rail-narrow md:w-rail flex h-full shrink-0 flex-col border-r"
    >
      {/* Context header — wordmark + org context line + caret, doubling as the
          org switcher (BUG-01/08). Keeps the existing org-switch route logic. */}
      <section aria-label={t('shell.orgSwitcher')} className="flex shrink-0 flex-col">
        <SelectPrimitive.Root
          value={activeSlug ?? undefined}
          onValueChange={onOrgChange}
          disabled={!switchEnabled}
        >
          <SelectPrimitive.Trigger asChild aria-label={t('shell.activeOrg')}>
            <button
              type="button"
              // THR-376 sidebar (TASK-18017): Pasture `.org` — an inset rounded
              // block (margin 4px 12px 8px, padding 8px 10px, radius 12px,
              // gap 10px, hover --surface). Below md the 56px icon rail keeps a
              // tighter inset so the 30px brandmark still fits.
              className="hover:bg-surface-raised focus-visible:ring-accent-default group mx-1 mt-1 mb-2 flex items-center gap-2.5 rounded-md px-2 py-2 text-left transition-colors focus-visible:ring-2 focus-visible:outline-none disabled:cursor-not-allowed md:mx-3 md:px-2.5"
            >
              <Brandmark />
              {/* TASK-5987: below md the rail collapses to icons only — the
                  wordmark + context line are hidden but stay in the DOM; the
                  combobox keeps its "Active org" label. */}
              <span className="min-w-0 flex-1 flex-col max-md:hidden md:flex">
                <span className="font-['Baloo_2',sans-serif] text-[1rem] leading-normal font-extrabold tracking-[-0.03em]">
                  <span className="text-brand-foreground">Happy</span>
                  <span className="text-text-primary">Ranch</span>
                </span>
                {/* Context line — "Day N · <team>" (BUG-08). Day-N is the real
                    org_age_days from the dashboard summary; the team is the active
                    org slug. On a brand-new org (org_age_days 0/undefined) the day
                    token degrades away, leaving the bare slug — never "Day 0". */}
                {/* Pasture `.org-sub`: 11px, one --ink-3 colour throughout. */}
                <span className="text-text-muted truncate text-[0.6875rem] leading-normal">
                  {activeSlug ? (
                    orgAgeDays && orgAgeDays > 0 ? (
                      <>
                        <span>{t('shell.dayCount', { count: orgAgeDays })}</span>{' '}
                        · <span>{activeSlug}</span>
                      </>
                    ) : (
                      <span>{activeSlug}</span>
                    )
                  ) : (
                    t('shell.noOrg')
                  )}
                </span>
              </span>
              {/* Pasture `.org .chev`: --ink-3, flips 180deg while the popover is open. */}
              <ChevronDown
                size={14}
                aria-hidden="true"
                className="text-text-muted hidden shrink-0 transition-transform duration-150 group-data-[state=open]:rotate-180 md:block"
              />
            </button>
          </SelectPrimitive.Trigger>
          <OrgSelectContent>
            {orgs.map((o) => (
              <OrgSelectItem key={o.slug} value={o.slug} badge={identityInitials(o.slug)}>
                {o.slug}
              </OrgSelectItem>
            ))}
            {!isPrototype && (
              <>
                <SelectPrimitive.Separator className="bg-border-default mx-0.5 my-1.25 h-px" />
                <OrgSelectItem value={ADD_ORG_VALUE} badge="+" muted>
                  {t('shell.addOrgOption')}
                </OrgSelectItem>
              </>
            )}
          </OrgSelectContent>
        </SelectPrimitive.Root>
      </section>

      <nav
        aria-label={t('shell.nav.primaryItems')}
        // Pasture `.nav`: padding 4px 12px 12px, rows stacked with no gap.
        className="relative flex min-h-0 flex-1 scroll-py-1 flex-col overflow-y-auto px-3 pt-1 pb-3"
      >
        <SidebarNavItem {...sidebarLink('dashboard', true)} icon={House}>
          {t('shell.nav.home')}
        </SidebarNavItem>
        <SidebarNavItem
          to={routes.inboxForOrg(activeSlug ?? '')}
          enabled={!!activeSlug}
          icon={MessageSquare}
        >
          {t('shell.nav.threads')}
        </SidebarNavItem>
        <SidebarNavItem {...sidebarLink('tasks', true)} icon={SquareCheck}>
          {t('shell.nav.tasks')}
        </SidebarNavItem>
        <SidebarNavItem {...sidebarLink('workflows', true)} icon={WorkflowsIcon}>
          {t('shell.nav.workflows')}
        </SidebarNavItem>
        <SidebarNavItem {...sidebarLink('jobs', true)} icon={Terminal}>
          {t('shell.nav.jobs')}
        </SidebarNavItem>
        <SidebarNavItem {...sidebarLink('todos', true)} icon={ListTodo}>
          {t('shell.nav.todos')}
        </SidebarNavItem>
        <SidebarNavItem {...sidebarLink('agents', true)} icon={Users}>
          {t('shell.nav.agents')}
        </SidebarNavItem>
        {features.work_hours_ui && (
          <SidebarNavItem {...sidebarLink('work-hours', true)} icon={Clock}>
            {t('shell.nav.workHours')}
          </SidebarNavItem>
        )}
        <SidebarNavItem {...sidebarLink('skills', true)} icon={Lightbulb}>
          {t('shell.nav.skills')}
        </SidebarNavItem>
        <SidebarNavItem {...sidebarLink('kb', true)} icon={Book}>
          {t('shell.nav.knowledge')}
        </SidebarNavItem>
        <SidebarNavItem {...sidebarLink('audit', true)} icon={FileText}>
          {t('shell.nav.audit')}
        </SidebarNavItem>
        <SidebarNavItem {...sidebarLink('dreams', true)} icon={Moon}>
          {t('shell.nav.dreams')}
        </SidebarNavItem>
        <SidebarNavItem {...sidebarLink('usage', true)} icon={ChartLine}>
          {t('shell.nav.usage')}
        </SidebarNavItem>
      </nav>

      {/* Footer — Settings + account row (BUG-07). */}
      {/* Keep the collapsed rail wide enough for the avatar at 200% text.
          Pasture `.side-foot`: 10px 12px padding from md up, gap 4px. */}
      <div className="border-border-default mt-auto flex shrink-0 flex-col gap-1 border-t px-0 py-2.5 md:px-3">
        <SidebarNavItem
          state={onSettings ? location.state : undefined}
          to={onSettings ? location.pathname + location.search + location.hash : settingsEntry}
          enabled={!isPrototype && (!!activeSlug || !!recovery || (desktop && onSettings))}
          icon={Settings}
        >
          {t('shell.nav.settings')}
        </SidebarNavItem>
        {/* Account row — avatar + the human Founder's current name. */}
        {(activeSlug || !desktop) && <AccountRow />}
      </div>

      {!isPrototype && <AddOrgDialog open={addOrgOpen} onOpenChange={setAddOrgOpen} />}
    </aside>
  );
}

/** The Founder's ready current name via the shared org-scoped identity query;
 * the canonical `founder` ID when unnamed, loading, unavailable or unbound. */
function AccountRow(): JSX.Element {
  return useHasIdentityProvider() ? <BoundAccountRow /> : <AccountRowView name="founder" />;
}
function BoundAccountRow(): JSX.Element {
  return <AccountRowView name={useFounderName()} />;
}
function AccountRowView({ name }: { name: string }): JSX.Element {
  const { t } = useTranslation();
  // Keyboard reachable as account context after the footer-pinned Settings item.
  return (
    <div
      tabIndex={0}
      aria-label={t('shell.account.label', { name, role: t('shell.account.founder') })}
      // Pasture `.founder`: padding 6px 8px from md up, radius-sm, hover --surface.
      className="hover:bg-surface-raised focus-visible:ring-accent-default flex items-center justify-center gap-2.5 rounded-sm px-0 py-1.5 transition-colors focus-visible:ring-2 focus-visible:outline-none md:justify-start md:px-2"
    >
      {/* Pasture `.avatar` is 26px; the primitive's md step is 30px. `!`
          wins over the primitive's own size class without changing it. */}
      <Avatar initials={identityInitials(name)} tone="founder" size="md" className="size-6.5!" />
      <span className="min-w-0 flex-col max-md:hidden md:flex">
        <span className="text-text-primary text-body-sm truncate font-semibold">{name}</span>
        <span className="text-text-muted truncate text-[0.6875rem] leading-normal">
          {t('shell.account.founder')}
        </span>
      </span>
    </div>
  );
}

/**
 * Sidebar-local org popover (Pasture `.org-pop`): --elevated fill, --border-2
 * border, radius 12, padding 5, 4px below the header and inset 6px on each
 * side. Built on Radix Select directly so the shared `SelectContent` /
 * `SelectItem` (check on the left) stay unchanged for every other caller.
 */
function OrgSelectContent({ children }: { children: React.ReactNode }): JSX.Element {
  return (
    <SelectPrimitive.Portal>
      <SelectPrimitive.Content
        position="popper"
        side="bottom"
        align="start"
        sideOffset={4}
        alignOffset={6}
        className="border-border-strong bg-surface-overlay text-text-primary shadow-pasture-lg data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 relative z-50 max-h-96 w-[calc(var(--radix-select-trigger-width)-(--spacing(3)))] min-w-48 overflow-hidden rounded-md border"
      >
        <SelectPrimitive.Viewport className="p-1.25">{children}</SelectPrimitive.Viewport>
      </SelectPrimitive.Content>
    </SelectPrimitive.Portal>
  );
}

/**
 * Pasture `.org-opt`: 24px initials badge (accent-soft / accent-text,
 * 10.5px/700), name 13px/600, accent-text check on the RIGHT for the current
 * org. `muted` is the "+ New organization" row's surface-2 / ink-3 badge.
 */
function OrgSelectItem({
  value,
  badge,
  muted = false,
  children,
}: {
  value: string;
  badge: string;
  muted?: boolean;
  children: React.ReactNode;
}): JSX.Element {
  return (
    <SelectPrimitive.Item
      value={value}
      className="data-[highlighted]:bg-surface-sunken relative flex w-full cursor-pointer items-center gap-2.5 rounded-sm px-2.25 py-2 outline-none select-none data-[disabled]:pointer-events-none data-[disabled]:opacity-50"
    >
      <span
        aria-hidden="true"
        className={`grid size-6 shrink-0 place-items-center rounded-sm text-[0.65625rem] leading-none font-bold ${
          muted ? 'bg-surface-sunken text-text-muted' : 'bg-accent-soft text-accent-text'
        }`}
      >
        {badge}
      </span>
      <span
        className={`text-body-sm min-w-0 truncate font-semibold ${muted ? 'text-text-secondary' : 'text-text-primary'}`}
      >
        <SelectPrimitive.ItemText>{children}</SelectPrimitive.ItemText>
      </span>
      <SelectPrimitive.ItemIndicator className="text-accent-text ml-auto shrink-0">
        <Check size={15} strokeWidth={2.4} aria-hidden="true" />
      </SelectPrimitive.ItemIndicator>
    </SelectPrimitive.Item>
  );
}

/**
 * Pasture's Workflows glyph is a three-node graph (two left nodes feeding one
 * right node). Lucide `GitFork` turned a quarter-turn is the same layout.
 */
function WorkflowsIcon(props: LucideProps): JSX.Element {
  return <GitFork {...props} className={`-rotate-90 ${props.className ?? ''}`} />;
}

function Brandmark(): JSX.Element {
  return (
    <svg
      viewBox="0 0 100 100"
      width="30"
      height="30"
      aria-hidden="true"
      className="text-brand-foreground shrink-0"
    >
      <g transform="rotate(-7 50 44)">
        <path
          d="M50 26 C68 26 78 34 78 44 C78 54 66 60 50 60 C34 60 22 54 22 44 C22 34 32 26 50 26 Z"
          fill="none"
          stroke="currentColor"
          strokeWidth="6.5"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </g>
      <ellipse cx="41" cy="59" rx="6.2" ry="5" fill="none" stroke="currentColor" strokeWidth="5" />
      <path
        d="M44 63 C50 78 70 82 80 71 C85 65 83 59 77 60"
        fill="none"
        stroke="currentColor"
        strokeWidth="6.5"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function SidebarNavItem({
  to,
  state,
  enabled,
  children,
  icon: Icon,
  tooltip,
}: {
  to: string;
  state?: unknown;
  enabled: boolean;
  children: React.ReactNode;
  icon: LucideIcon | React.ComponentType<LucideProps>;
  tooltip?: string;
}): JSX.Element {
  if (!enabled) {
    const span = (
      <span
        className="text-text-muted text-nav flex cursor-not-allowed items-center justify-center gap-2.5 rounded-sm px-2 py-1.5 font-medium md:justify-start md:gap-2.75 md:px-2.5 md:py-2"
        aria-disabled="true"
      >
        <Icon size={17} aria-hidden="true" className="shrink-0 opacity-85" />
        <span className="sr-only md:not-sr-only">{children}</span>
      </span>
    );
    if (!tooltip) return span;
    return (
      <Tooltip>
        <TooltipTrigger asChild>{span}</TooltipTrigger>
        <TooltipContent>{tooltip}</TooltipContent>
      </Tooltip>
    );
  }
  return (
    <NavLink
      to={to}
      state={state}
      className={({ isActive }) =>
        // THR-376 PR2: Pasture `[data-dir="a"] .nav-item.active` — accent-soft
        // fill, accent-text ink, weight 600, no left bar; rows 13.5px/500.
        // THR-376 PR12: `.nav-item` padding 8px 10px and gap 11px from md up.
        // Below md the 56px icon rail keeps the base py-1.5 px-2 gap-2.5 rows.
        `group flex items-center gap-2.5 rounded-sm px-2 py-1.5 md:gap-2.75 md:px-2.5 md:py-2 text-nav transition-colors focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-accent-default justify-center md:justify-start ${
          isActive
            ? 'bg-accent-soft text-accent-text font-semibold'
            : 'text-text-secondary font-medium hover:bg-surface-raised hover:text-text-primary'
        }`
      }
    >
      {/* Pasture `.nav-item .ico`: 17px at .85 opacity, full opacity when active. */}
      <Icon size={17} aria-hidden="true" className="shrink-0 opacity-85 group-aria-[current=page]:opacity-100" />
      {/* TASK-5987: sr-only below md keeps the accessible name when the rail
          collapses to icons; md+ restores the visible label. */}
      <span className="sr-only md:not-sr-only">{children}</span>
    </NavLink>
  );
}
