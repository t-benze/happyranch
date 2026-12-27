/**
 * Pure transition rules for the contextual owner gate (THR-387 S6-W2a).
 * No React/DOM: checked by `web/scripts/owner-registry.test.mjs`.
 */
import { mainPageLocation } from '../healthPanelLocation.ts';
import type { OwnerRecord } from './ownerRegistry';

/**
 * What the requested transition does, named in the Discard action. `quit` and
 * `relaunch` (with `close`) are native lifecycle requests (S6-W2b);
 * `switchTarget` and `disconnect` are the Connection dialog's target commits
 * (S6-W3), which affect every owner.
 */
export type OwnerGateEffect =
  | 'close'
  | 'openConnection'
  | 'changePage'
  | 'changeOrg'
  | 'leave'
  | 'quit'
  | 'relaunch'
  | 'switchTarget'
  | 'disconnect';

interface PathLike {
  pathname: string;
  search: string;
  /** `history.state`; carries the Health panel's background page. */
  state?: unknown;
}

const ORG_PATH = /^\/orgs\/([^/]+)(?:\/|$)/;

/** Org slug a Main path shows, or null. */
export function orgOfPath(pathname: string): string | null {
  return ORG_PATH.exec(pathname)?.[1] ?? null;
}

/**
 * Whether a navigation changes the page Main actually shows (path or query),
 * comparing Health URLs by their background page (../healthPanelLocation.ts).
 * Opening or closing the Health panel, Back/Forward over the same background
 * and Health-only query replacements return false. Every router blocker uses
 * this: the shared one below and the editors' own leave guards
 * (`useOwnNavigationBlocker`), so neither prompts for the panel.
 */
export function mainPageChanged(currentLocation: PathLike, nextLocation: PathLike): boolean {
  const current = mainPageLocation(currentLocation);
  const next = mainPageLocation(nextLocation);
  return current.pathname !== next.pathname || current.search !== next.search;
}

/**
 * Desktop may keep the previous same-org Main editor mounted under Settings.
 * Compare exits to that editor, not to the Settings URL. Browser editors are
 * Main owners and follow ordinary navigation. Health resolves on both sides.
 */
export function navigationTransition(
  currentLocation: PathLike,
  nextLocation: PathLike,
  desktopMain?: PathLike | null,
): { effect: OwnerGateEffect; affects: (owner: OwnerRecord) => boolean } {
  const current = mainPageLocation(currentLocation);
  const next = mainPageLocation(nextLocation);
  const orgChange = orgOfPath(current.pathname) !== orgOfPath(next.pathname);
  const pageChange = mainPageChanged(currentLocation, nextLocation);
  const settings = (path: string) => /^\/(?:orgs\/[^/]+\/)?settings(?:\/|$)/.test(path)
    || /^\/orgs\/[^/]+\/workflows\/setup\/?$/.test(path);
  const fromSettings = desktopMain !== undefined && settings(current.pathname);
  const toSettings = desktopMain !== undefined && settings(next.pathname);
  const leaveMain = !toSettings && (!fromSettings || !desktopMain || mainPageChanged(desktopMain, next));
  return {
    effect: orgChange ? 'changeOrg' : fromSettings && toSettings ? 'changePage' : 'leave',
    affects: (owner) => orgChange || (pageChange && (owner.scope === 'main' ? leaveMain : fromSettings)),
  };
}
