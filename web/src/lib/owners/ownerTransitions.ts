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
 * Owners a Main navigation affects: Main owners when the page (path or query)
 * changes; Settings owners only when the org changes (the Settings dialog
 * follows Main's org).
 *
 * Both sides compare the page Main actually shows: while a Health URL is
 * current that is the panel's background page (../healthPanelLocation.ts).
 * Opening or closing the Health panel over a page (button, Esc/close/overlay,
 * Back/Forward) and Health-only query replacements therefore leave every
 * owner alone; navigation that swaps the page under Main (a link out of the
 * panel, or Back/Forward to a different page) still affects them.
 */
export function navigationTransition(
  currentLocation: PathLike,
  nextLocation: PathLike,
): { effect: OwnerGateEffect; affects: (owner: OwnerRecord) => boolean } {
  const current = mainPageLocation(currentLocation);
  const next = mainPageLocation(nextLocation);
  const orgChange = orgOfPath(current.pathname) !== orgOfPath(next.pathname);
  const pageChange = current.pathname !== next.pathname || current.search !== next.search;
  return {
    effect: orgChange ? 'changeOrg' : 'leave',
    affects: (owner) => (owner.scope === 'main' ? pageChange : orgChange),
  };
}
