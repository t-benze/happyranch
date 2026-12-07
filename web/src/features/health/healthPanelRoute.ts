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
import { matchPath, type Location } from 'react-router-dom';

export const HEALTH_PATH_PATTERN = '/orgs/:slug/health';

/** DOM id of the top-right "System health" button (focus return target). */
export const SYSTEM_HEALTH_BUTTON_ID = 'system-health-button';

/** `history.state` shape pushed when the button opens the panel. */
export interface HealthPanelState {
  healthBackground?: Location;
}

export function healthPath(slug: string): string {
  return `/orgs/${encodeURIComponent(slug)}/health`;
}

/** The org slug of a Health URL, or null when `pathname` is not Health. */
export function healthSlug(pathname: string): string | null {
  return matchPath(HEALTH_PATH_PATTERN, pathname)?.params.slug ?? null;
}

function savedBackground(state: unknown): Location | null {
  if (!state || typeof state !== 'object') return null;
  const bg = (state as HealthPanelState).healthBackground;
  if (!bg || typeof bg !== 'object' || typeof bg.pathname !== 'string') return null;
  // A background is never itself Health (that would stack panels).
  return healthSlug(bg.pathname) === null ? bg : null;
}

/**
 * The location the main routes render while the Health panel is open, or
 * null when the current URL is not Health. `direct` marks a Health URL
 * entered without a saved background (bookmark, reload, typed URL).
 */
export function resolveHealthBackground(location: Location): { background: Location; direct: boolean } | null {
  const slug = healthSlug(location.pathname);
  if (slug === null) return null;
  const saved = savedBackground(location.state);
  if (saved) return { background: saved, direct: false };
  return {
    background: {
      pathname: `/orgs/${encodeURIComponent(slug)}/dashboard`,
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
