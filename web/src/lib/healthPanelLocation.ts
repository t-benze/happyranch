/**
 * Pure Health panel location rules (THR-408 seq65/seq68). No React/DOM, so
 * the owner gate's transition rules (`./owners/ownerTransitions.ts`, checked
 * by `web/scripts/owner-registry.test.mjs`) can use them too.
 *
 * Health opens as a panel over the current page with its own URL,
 * `/orgs/:slug/health` (react-router "background location" pattern; routing
 * owner: `features/health/healthPanelRoute.ts`). While that URL is current,
 * Main keeps rendering the page underneath: the background saved in
 * `history.state.healthBackground` when the button opened the panel, or, for
 * a direct load without one, that org's Home.
 */

interface PathLike {
  pathname: string;
  search: string;
}

/** Same match as react-router's `matchPath('/orgs/:slug/health')`. */
const HEALTH_PATH = /^\/orgs\/([^/]+)\/health\/?$/i;

/** The org slug of a Health URL, or null when `pathname` is not Health. */
export function healthSlug(pathname: string): string | null {
  const raw = HEALTH_PATH.exec(pathname)?.[1];
  if (raw === undefined) return null;
  try {
    return decodeURIComponent(raw);
  } catch {
    return raw;
  }
}

/** The background saved in `history.state`, or null (never itself Health). */
export function savedHealthBackground(state: unknown): PathLike | null {
  if (!state || typeof state !== 'object') return null;
  const bg = (state as { healthBackground?: unknown }).healthBackground;
  if (!bg || typeof bg !== 'object') return null;
  const { pathname, search } = bg as Partial<PathLike>;
  if (typeof pathname !== 'string') return null;
  // A background is never itself Health (that would stack panels).
  if (healthSlug(pathname) !== null) return null;
  return { pathname, search: typeof search === 'string' ? search : '' };
}

/** Org Home shown under a directly loaded Health URL. */
export function healthDirectBackgroundPath(slug: string): string {
  return `/orgs/${encodeURIComponent(slug)}/dashboard`;
}

/**
 * The page Main actually shows at `location`: the Health background while a
 * Health URL is current, else the location itself. Opening or closing the
 * panel, and Health-only query changes, keep this unchanged.
 */
export function mainPageLocation(location: PathLike & { state?: unknown }): PathLike {
  const slug = healthSlug(location.pathname);
  if (slug === null) return { pathname: location.pathname, search: location.search };
  return savedHealthBackground(location.state) ?? { pathname: healthDirectBackgroundPath(slug), search: '' };
}
