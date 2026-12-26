/** Mirror of src/daemon/routes/orgs.py */
import { request } from './client';

export interface OrgSummary {
  slug: string;
  root: string;
}

export interface BrokenOrg {
  slug: string;
  error: string;
}

export const listOrgs = (): Promise<{ orgs: OrgSummary[]; broken: BrokenOrg[] }> =>
  request('/orgs');

export const listOrgsAtTarget = (generation: string, signal: AbortSignal): ReturnType<typeof listOrgs> =>
  request('/orgs', { pinnedRead: generation, signal });

export const createOrg = (body: {
  slug: string;
  from_example?: string;
}): Promise<{ slug: string }> =>
  request('/orgs', { method: 'POST', body });

export const unloadOrg = (slug: string): Promise<{ slug: string }> =>
  request(`/orgs/${slug}`, { method: 'DELETE' });
