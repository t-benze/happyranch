/**
 * Global top-right "System health" button (THR-408 seq65/seq68).
 *
 * Opens the Health panel by pushing the Health URL with the current page as
 * its background (./healthPanelRoute.ts). Health is daemon-wide; the URL
 * carries the active org slug (else the first org) only because Health URLs
 * are org-shaped. With no known org (onboarding, startup) there is no Health
 * URL to open, so the button is not shown.
 *
 * Attention dot: shown only when the live snapshot is stale or needs
 * attention — exactly the snapshot-derived warnings the panel lists
 * (`liveWarnings`). It reuses the existing `/metrics` read at its existing
 * 15s cadence (no new request type); while the panel is open this observer
 * stops its own timer and reads the panel's poll. The dot is never colour
 * alone: the accessible name and tooltip say "needs attention".
 */
import { Activity } from 'lucide-react';
import { useLocation, useNavigate, useParams } from 'react-router-dom';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/design-system/primitives/Tooltip';
import { useMetrics, useNow } from '@/hooks/metrics';
import { useOrgsList } from '@/hooks/orgs';
import { useTranslation } from '@/hooks/i18n';
import { useOrgSlugOptional } from '@/lib/orgSlug';
import { liveWarnings } from './HealthPanels';
import { healthPath, SYSTEM_HEALTH_BUTTON_ID, useHealthPanelRoute, type HealthPanelState } from './healthPanelRoute';

export function SystemHealthButton(): JSX.Element | null {
  const { slug: urlSlug } = useParams<{ slug: string }>();
  const contextSlug = useOrgSlugOptional();
  const orgsQuery = useOrgsList();
  const slug = urlSlug ?? contextSlug ?? orgsQuery.data?.orgs[0]?.slug ?? null;
  if (!slug) return null;
  return <SystemHealthButtonView slug={slug} />;
}

function SystemHealthButtonView({ slug }: { slug: string }): JSX.Element {
  const { t } = useTranslation();
  // The shell renders under the background location while the panel is open.
  const location = useLocation();
  const navigate = useNavigate();
  const { open } = useHealthPanelRoute();
  const live = useMetrics({ poll: !open });
  const now = useNow();
  const attention = live.data !== undefined || live.isError
    ? liveWarnings(live, { asOf: live.data?.as_of, receivedAt: live.dataUpdatedAt, now }, t).length > 0
    : false;
  const label = attention ? t('shell.systemHealth.labelAttention') : t('shell.systemHealth.label');

  const onOpen = (): void => {
    if (open) return;
    const state: HealthPanelState = { healthBackground: location };
    navigate(healthPath(slug), { state });
  };

  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button
          id={SYSTEM_HEALTH_BUTTON_ID}
          type="button"
          aria-label={label}
          aria-haspopup="dialog"
          aria-expanded={open}
          data-attention={attention ? 'true' : 'false'}
          onClick={onOpen}
          className="text-text-secondary hover:bg-surface-raised hover:text-text-primary focus-visible:ring-border-default relative inline-flex h-button-icon-size w-button-icon-size items-center justify-center rounded-sm transition-colors focus-visible:ring-1 focus-visible:outline-none"
        >
          <Activity size={16} aria-hidden="true" />
          {attention && (
            <span
              aria-hidden="true"
              data-testid="system-health-dot"
              className="bg-attention border-surface-canvas absolute top-1 right-1 size-2.5 rounded-full border-2"
            />
          )}
        </button>
      </TooltipTrigger>
      <TooltipContent>{label}</TooltipContent>
    </Tooltip>
  );
}
