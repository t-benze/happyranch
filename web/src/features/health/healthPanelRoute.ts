/**
 * Health panel routing (THR-408 seq65/seq68).
 *
 * Health is daemon-wide, so it is no longer an org sidebar page: a global
 * top-right "System health" button opens it as a near-full-screen panel over
 * the current page. It keeps its own URL, `/orgs/:slug/health`, using the
 * react-router "background location" pattern:
 *
 *  - Opening pushes the Health URL with the current location saved in
 *    `history.state` (`healthBackground`). The app's main routes keep
 *    rendering that background location, so the underlying page stays
 *    mounted (scroll position and unsent drafts survive); a second route tree
 *    renders the panel. Browser Back pops to the background and closes it.
 *  - A direct load or bookmark of a Health URL has no saved background: the
 *    panel opens over that org's Home (dashboard), and closing replaces the
 *    Health entry with Home.
 *
 * `background` is computed from the real location in `AppRoutes`, which also
 * provides it to the shell through `HealthPanelContext` (the shell itself
 * renders under the background location, so it cannot see the real one).
 */
import { createContext, useContext } from 'react';
import type { Location } from 'react-router-dom';
import { healthDirectBackgroundPath, healthSlug, savedHealthBackground } from '@/lib/healthPanelLocation';

/** DOM id of the top-right "System health" button (focus return target). */
export const SYSTEM_HEALTH_BUTTON_ID = 'system-health-button';

/** `history.state` shape pushed when the button opens the panel. */
export interface HealthPanelState {
  healthBackground?: Location;
}

export function healthPath(slug: string): string {
  return `/orgs/${encodeURIComponent(slug)}/health`;
}

/**
 * The location the main routes render while the Health panel is open, or
 * null when the current URL is not Health. `direct` marks a Health URL
 * entered without a saved background (bookmark, reload, typed URL). The same
 * rules (`@/lib/healthPanelLocation`) tell the owner gate which page Main
 * shows, so opening/closing the panel never counts as leaving that page.
 */
export function resolveHealthBackground(location: Location): { background: Location; direct: boolean } | null {
  const slug = healthSlug(location.pathname);
  if (slug === null) return null;
  if (savedHealthBackground(location.state)) {
    return { background: (location.state as Required<HealthPanelState>).healthBackground, direct: false };
  }
  return {
    background: {
      pathname: healthDirectBackgroundPath(slug),
      search: '',
      hash: '',
      state: null,
      key: 'health-direct-background',
    },
    direct: true,
  };
}

export interface HealthPanelRouteState {
  /** True while the real URL is a Health URL (panel open). */
  open: boolean;
}

export const HealthPanelContext = createContext<HealthPanelRouteState>({ open: false });

export function useHealthPanelRoute(): HealthPanelRouteState {
  return useContext(HealthPanelContext);
}
