// The app bridge validates the document URI on every call, including the
// initial locale read. Only this Settings anchor has a legacy deep link.
const setup = 'workflow-setup';

export function consumeWorkflowSetupAnchor(): void {
  const { origin, pathname, search, hash } = window.location;
  if (origin !== 'happyranch-app://app' || hash !== '#' + setup ||
      !/^\/orgs\/[^/]+\/settings\/organization\/?$/.test(pathname)) return;

  // Before createBrowserRouter reads this entry, retain its index, key and
  // other user state. Browser history stores React Router location.state in usr.
  const entry = window.history.state;
  window.history.replaceState({
    ...entry, usr: { ...entry?.usr, settingsPage: setup },
  }, '', pathname + search);
}

export function workflowSetupDestination(base: string, search: string) {
  const app = window.location.origin === 'happyranch-app://app';
  const href = base + '/organization' + search;
  return {
    to: app ? href : href + '#' + setup,
    state: app ? { settingsPage: setup } : undefined,
  };
}
