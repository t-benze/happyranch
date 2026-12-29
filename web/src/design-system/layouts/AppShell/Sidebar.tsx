import { createContext, forwardRef, useContext, useRef, useState } from 'react';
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
  PanelLeftClose,
  PanelLeftOpen,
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
import { Button } from '@/design-system/primitives/Button';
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

import { useSidebarLayout } from './useSidebarLayout';

const IconRail = createContext(false);

function RailHint({ label, children, switcher }: { label: string; children: React.ReactElement; switcher?: boolean }): JSX.Element {
  // Radix dismisses a tooltip on ancestor scroll, including the scroll
  // caused by Tab bringing a link into view. Keep that keyboard hint open.
  const [focused, setFocused] = useState(false);
  const [open, setOpen] = useState(false);
  return (
    <Tooltip open={!!label && (focused || open)} onOpenChange={setOpen} delayDuration={0} disableHoverableContent>
      <TooltipTrigger
        asChild
        onFocus={(event) => setFocused(event.currentTarget.matches(':focus-visible'))}
        onBlur={() => setFocused(false)}
      >
        {children}
      </TooltipTrigger>
      {label && (
        <TooltipContent
          side="right"
          sideOffset={switcher ? 10 : 16}
          alignOffset={switcher ? 40 : 0}
          align={switcher ? 'start' : 'center'}
          hideWhenDetached
          onEscapeKeyDown={() => setFocused(false)}
          className="bg-text-primary text-surface-canvas shadow-pasture-sm pointer-events-none max-w-60 border-0 px-2.25 py-0.5 text-xs font-semibold break-words"
        >
          {label}
        </TooltipContent>
      )}
    </Tooltip>
  );
}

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
  const { rail, switcher, toggle, wide, expanded, flip } = useSidebarLayout();
  // Select suppresses outside pointers and restores focus on dismissal.
  // Only its adjacent toggle stays clickable and takes focus on that path.
  const [orgOpen, setOrgOpen] = useState(false);
  const togglingFromMenu = useRef(false);
  // These hints share space on the rail. Let the latest input choose the
  // label without taking keyboard focus away from the other control.
  const [headerHint, setHeaderHint] = useState<'org' | 'toggle' | null>(null);
  const hintEvents = (target: 'org' | 'toggle') => ({
    onFocus: (event: React.FocusEvent) => {
      if (event.currentTarget.matches(':focus-visible')) setHeaderHint(target);
    },
    onPointerMove: (event: React.PointerEvent) => {
      if (event.pointerType !== 'touch') setHeaderHint(target);
    },
    onPointerLeave: () => setHeaderHint(null),
  });
  const action = t(expanded ? 'shell.collapseSidebar' : 'shell.expandSidebar');
  const ToggleIcon = expanded ? PanelLeftClose : PanelLeftOpen;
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
      ref={rail}
      id="primary-sidebar"
      role="navigation"
      aria-label={t('shell.nav.primary')}
      className="border-border-default bg-surface-sunken w-rail-narrow md:w-rail flex h-full shrink-0 flex-col border-r"
    >
      {/* Context header — wordmark + org context line + caret, doubling as the
          org switcher (BUG-01/08). Keeps the existing org-switch route logic. */}
      <section aria-label={t('shell.orgSwitcher')} className="flex shrink-0 flex-col">
        <SelectPrimitive.Root
          onOpenChange={setOrgOpen}
          value={activeSlug ?? undefined}
          onValueChange={onOrgChange}
          disabled={!switchEnabled}
        >
          <RailHint switcher label={orgOpen || (wide && headerHint === 'toggle') ? '' : activeSlug ? `${t('shell.activeOrg')} · ${activeSlug}` : t('shell.noOrg')}>
            <SelectPrimitive.Trigger asChild aria-label={t('shell.activeOrg')}>
              <button
                ref={switcher}
                {...hintEvents('org')}
                type="button"
                className="hover:bg-surface-raised focus-visible:ring-accent-default group mx-1 mt-1 mb-2 flex items-center gap-2.5 rounded-md px-2 py-2 text-left transition-colors focus-visible:ring-2 focus-visible:outline-none disabled:cursor-not-allowed md:relative md:h-14 md:min-w-0 md:pr-8 md:pl-2.25"
              >
                <Brandmark />
                {/* TASK-5987: below md the rail collapses to icons only — the
                    wordmark + context line are hidden but stay in the DOM; the
                    combobox keeps its "Active org" label. */}
                <span className="min-w-0 flex-1 flex-col overflow-hidden whitespace-nowrap max-md:hidden md:flex md:opacity-(--sidebar-brand)">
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
                  className="text-text-muted hidden shrink-0 transition-transform duration-150 group-data-[state=open]:rotate-180 md:absolute md:right-4.5 md:block md:opacity-(--sidebar-brand)"
                />
              </button>
            </SelectPrimitive.Trigger>
          </RailHint>
          <OrgSelectContent
            wide={wide}
            expanded={expanded}
            onOutside={(target) => { togglingFromMenu.current = target === toggle.current; }}
            onClose={(event) => {
              if (togglingFromMenu.current) {
                event.preventDefault();
                toggle.current?.focus({ preventScroll: true });
                togglingFromMenu.current = false;
              }
            }}
          >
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

      {wide && (
        <div className="relative flex shrink-0 items-center gap-2.5 px-3 pb-2">
          <Button
            ref={toggle}
            {...hintEvents('toggle')}
            type="button"
            variant="outline"
            size="icon"
            aria-label={action}
            aria-expanded={expanded}
            aria-controls="primary-sidebar"
            onClick={flip}
            className={`peer relative after:absolute after:inset-0 border-border-strong bg-surface-raised text-text-secondary shadow-pasture-sm hover:bg-surface-raised hover:text-text-primary active:bg-accent-soft active:text-accent-text focus:ring-accent-text focus-visible:ring-accent-text shrink-0 p-0 focus:ring-2 focus:ring-offset-2 [&_svg]:size-5 ${orgOpen ? 'pointer-events-auto' : ''}`}
          >
            <ToggleIcon aria-hidden="true" strokeWidth={1.75} />
          </Button>
          <span className="bg-border-default h-px flex-1 opacity-(--sidebar-label)" />
          <span
            aria-hidden="true"
            className={`bg-text-primary text-surface-canvas shadow-pasture-sm pointer-events-none absolute -top-6 left-13.5 z-50 hidden w-max rounded-sm px-2.25 py-0.5 text-xs font-semibold ${headerHint === 'org' ? '' : 'peer-hover:block peer-focus-visible:block'} ${
              orgOpen ? 'translate-y-[calc(var(--sidebar-label)*var(--spacing)*6)]' : 'translate-y-[calc(var(--sidebar-label)*var(--spacing)*7.5)]'
            }`}
          >
            {action}
          </span>
        </div>
      )}

      <IconRail.Provider value={!wide || !expanded}>
        <nav
          aria-label={t('shell.nav.primaryItems')}
          // Pasture `.nav`: padding 4px 12px 12px, rows stacked with no gap.
          className="relative flex min-h-0 flex-1 scroll-py-1 flex-col overflow-x-hidden overflow-y-auto px-3 pt-1 pb-3 [scrollbar-width:none]"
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
      </IconRail.Provider>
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
  const iconRail = useContext(IconRail);
  const label = t('shell.account.label', { name, role: t('shell.account.founder') });
  // Keyboard reachable as account context after the footer-pinned Settings item.
  return (
    <RailHint label={iconRail ? label : ''}>
      <div
        role="group"
        tabIndex={0}
        aria-label={label}
        // Pasture `.founder`: padding 6px 8px from md up, radius-sm, hover --surface.
        className="hover:bg-surface-raised focus-visible:ring-accent-default flex items-center justify-center gap-2.5 rounded-sm px-0 py-1.5 transition-colors focus-visible:ring-2 focus-visible:outline-none md:justify-start md:gap-0 md:pl-0.75"
      >
        {/* Pasture `.avatar` is 26px; the primitive's md step is 30px. `!`
            wins over the primitive's own size class without changing it. */}
        <Avatar initials={identityInitials(name)} tone="founder" size="md" className="size-6.5!" />
        <span className="min-w-0 flex-col overflow-hidden whitespace-nowrap max-md:hidden md:ml-2.5 md:flex md:opacity-(--sidebar-label)">
          <span className="text-text-primary text-body-sm truncate font-semibold">{name}</span>
          <span className="text-text-muted truncate text-[0.6875rem] leading-normal">
            {t('shell.account.founder')}
          </span>
        </span>
      </div>
    </RailHint>
  );
}

/**
 * Sidebar-local org popover (Pasture `.org-pop`): --elevated fill, --border-2
 * border, radius 12, padding 5. Keep the button and its hint clear. Built on Radix Select directly so the shared `SelectContent` /
 * `SelectItem` (check on the left) stay unchanged for every other caller.
 */
function OrgSelectContent({ children, wide, expanded, onOutside, onClose }: {
  children: React.ReactNode;
  wide: boolean;
  expanded: boolean;
  onOutside: (target: EventTarget | null) => void;
  onClose: (event: Event) => void;
}): JSX.Element {
  return (
    <SelectPrimitive.Portal>
      <SelectPrimitive.Content
        position="popper"
        side="bottom"
        align="start"
        sideOffset={wide ? (expanded ? 32 : 13) : 4}
        alignOffset={wide ? 46 : 6}
        onPointerDownOutside={(event) => onOutside(event.target)}
        onCloseAutoFocus={onClose}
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
  const iconRail = useContext(IconRail);
  const hint = iconRail && typeof children === 'string' ? children : '';
  const content = (
    <>
      {/* Centre the glyph 16px into the row in either desktop layout. */}
      <span className="flex shrink-0 justify-center md:-ml-0.5 md:w-4">
        <Icon size={17} aria-hidden="true" className="shrink-0 opacity-85 group-aria-[current=page]:opacity-100" />
      </span>
      <span className="sr-only md:not-sr-only md:min-w-0 md:overflow-hidden md:whitespace-nowrap md:opacity-(--sidebar-label)">
        {children}
      </span>
    </>
  );
  if (!enabled) {
    const span = (
      <span
        className="text-text-muted text-nav flex shrink-0 cursor-not-allowed items-center justify-center gap-2.5 rounded-sm px-2 py-1.5 font-medium md:h-9 md:justify-start md:gap-2.75 md:px-2.5 md:py-2"
        aria-disabled="true"
      >
        {content}
      </span>
    );
    if (!tooltip) return <RailHint label={hint}>{span}</RailHint>;
    return (
      <Tooltip>
        <TooltipTrigger asChild>{span}</TooltipTrigger>
        <TooltipContent>{tooltip}</TooltipContent>
      </Tooltip>
    );
  }
  return (
    <RailHint label={hint}>
      <SidebarLink to={to} state={state}>
        {content}
      </SidebarLink>
    </RailHint>
  );
}

// Keep NavLink's class callback inside the trigger. Radix Slot otherwise
// merges it as a string and loses the route's active styling.
const SidebarLink = forwardRef<HTMLAnchorElement, React.ComponentPropsWithoutRef<typeof NavLink>>(
  function SidebarLink(props, ref) {
    return (
      <NavLink
        {...props}
        ref={ref}
        className={({ isActive }) =>
          `group text-nav flex shrink-0 items-center justify-center gap-2.5 rounded-sm px-2 py-1.5 transition-colors focus-visible:relative focus-visible:z-10 focus-visible:ring-2 focus-visible:outline-none focus-visible:ring-accent-default md:h-9 md:justify-start md:gap-2.75 md:px-2.5 md:py-2 ${
            isActive
              ? 'bg-accent-soft text-accent-text font-semibold'
              : 'text-text-secondary font-medium hover:bg-surface-raised hover:text-text-primary'
          }`
        }
      />
    );
  },
);
