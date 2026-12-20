/** Local founder routes only. The project helper has a separate transport. */
import { request, type ApiError } from './client';

export interface Registration {
  agent_id: string;
  name: string;
  label: string;
  setup_rev: number;
  state: 'pending' | 'claimed' | 'registered' | 'ended';
  ended_cause: 'cancelled' | 'setup_lapsed' | 'removed' | null;
  setup_expires_at: string;
  created_at: string;
  claimed_at: string | null;
  registered_at: string | null;
  ended_at: string | null;
  last_seen_at: string | null;
  live_grants: [];
}

export type RegistrationError = ApiError & (
  | { status: 404; detail: { code: 'not_seen' | 'not_found' | 'unknown_org' } }
  | { status: 409; detail: { code: 'name_taken' } | { code: 'setup_changed'; current: Registration } }
  | { status: 422; detail: { code: 'invalid_request' | 'invalid_name' | 'invalid_key' } }
  | { status: 503; detail: { code: 'try_again' } }
);

const root = (slug: string) => '/orgs/' + encodeURIComponent(slug) + '/external-agents';
const item = (slug: string, id: string) => root(slug) + '/' + encodeURIComponent(id);

export const listRegistrations = (slug: string, after?: number) =>
  request<{ agents: Registration[]; after: number | null }>(root(slug), { params: { after } });

export const getRegistration = (slug: string, id: string) =>
  request<Registration>(item(slug, id));

// A miss or conflict cannot settle another attempt that is still in flight.
export const getByCreateKey = (slug: string, key: string) =>
  request<Registration>(root(slug) + '/by-create-key/' + encodeURIComponent(key));

export const startRegistration = (slug: string, name: string, createKey: string) =>
  request<Registration & { prompt?: string }>(root(slug), {
    method: 'POST', body: { name, create_key: createKey },
  });

export const replaceCode = (slug: string, id: string, revision: number) =>
  request<Registration & { prompt: string }>(item(slug, id) + '/replace-code', {
    method: 'POST', body: { setup_rev: revision },
  });

export const cancelSetup = (slug: string, id: string, revision: number) =>
  request<Registration>(item(slug, id) + '/cancel', {
    method: 'POST', body: { setup_rev: revision },
  });
