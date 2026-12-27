import { ApiError, request } from './client';
import type { SettingsSnapshot, OrgSettingsPatch, NextWakesResponse, DaemonCapacitySnapshot, DaemonCapacityWrite } from './types';

// ── Registration token mint (THR-052 PR-3) ──

export interface RegistrationTokenMintRequest {
  org: string;
  name: string;
}

export interface RegistrationTokenMintResponse {
  token: string;
  expires_at: number;
}

export const mintRegistrationToken = (
  body: RegistrationTokenMintRequest,
): Promise<RegistrationTokenMintResponse> =>
  request('/auth/registration-token', {
    method: 'POST',
    body,
  });

// ── Runtime-level registration token mint (THR-088 F-Step1) ──
// Machine-global mint for built-in binary registration or custom-adapter
// submission. Purpose is mandatory so retired profile registration cannot be
// selected through omission.

export interface RuntimeRegistrationTokenMintRequest {
  name: string;
  /** Explicit registration flow; legacy profile registration is retired. */
  purpose: 'binary' | 'adapter';
  /** For 'adapter' purpose: the profile name this adapter is bound to. */
  intended_profile_name?: string;
  /** Optional Slice-1A direct-authority workspace adapter for adapter mints. */
  workspace_adapter_id?: 'claude' | 'codex' | 'opencode' | 'pi';
}

export const mintRuntimeRegistrationToken = (
  body: RuntimeRegistrationTokenMintRequest,
): Promise<RegistrationTokenMintResponse> =>
  request('/auth/registration-token/runtime', {
    method: 'POST',
    body,
  });

export const getSettings = (slug: string): Promise<SettingsSnapshot> =>
  request(`/orgs/${slug}/settings`);

// Model IDs share a prefix with Tailwind text utilities. Keep the exact wire
// names in the type without declaring utility class literals.
type TextEmbedding<Variant extends string> = `${'text'}-embedding-${Variant}`;

type MemoryDestination = (
  | { provider: 'openai'; model: TextEmbedding<'3-small' | '3-large'> }
  | { provider: 'qwen'; model: TextEmbedding<'v4'>; region: 'beijing' | 'singapore' | 'hong-kong' }
  | { provider: 'custom'; base_url: string; model: string }
);

export type MemoryConnectionTest = { api_key: string } & MemoryDestination;
export type MemoryConnectionStatus = {
  revision: string;
  enabled: boolean;
  agents: string[];
  connection: (MemoryDestination & { dimensions: number; version: number }) | null;
  issue: 'storage_unavailable' | null;
};

const localMemory = { redirect: 'error', replayOnUnauthorized: false } as const;

export const getMemoryConnection = (slug: string): Promise<MemoryConnectionStatus> =>
  request(`/orgs/${encodeURIComponent(slug)}/settings/memory/status`, localMemory);

// Only an explicit owner action may send this request. Never cache or replay the body.
export const testMemoryConnection = async (
  slug: string,
  body: MemoryConnectionTest,
  signal?: AbortSignal,
  revision?: string,
): Promise<{ dimensions: number; proof?: string }> => {
  const result = await request<{ dimensions: number; proof?: string }>(`/orgs/${encodeURIComponent(slug)}/settings/memory/test`, {
    method: 'POST',
    // Both desktop adapters forward JSON and filter nonstandard headers.
    body: revision === undefined ? body : { ...body, revision },
    signal,
    ...localMemory,
  });
  if (revision !== undefined && !result.proof) {
    throw new ApiError(409, 'stale_review', { code: 'stale_review' });
  }
  return result;
};

export const confirmMemoryConnection = (
  slug: string,
  body: { revision: string; proof: string; dimensions: number; selection: MemoryConnectionTest; agents: string[] },
): Promise<MemoryConnectionStatus> =>
  request(`/orgs/${encodeURIComponent(slug)}/settings/memory/confirm`, { ...localMemory, method: 'POST', body });

export const changeMemoryAgents = (
  slug: string, body: { revision: string; agents: string[] },
): Promise<MemoryConnectionStatus> =>
  request(`/orgs/${encodeURIComponent(slug)}/settings/memory/change`, { ...localMemory, method: 'POST', body });

export const removeMemoryAgent = (
  slug: string, body: { revision: string; agent: string },
): Promise<MemoryConnectionStatus> =>
  request(`/orgs/${encodeURIComponent(slug)}/settings/memory/remove`, { ...localMemory, method: 'POST', body });

export const disableMemoryConnection = (
  slug: string, body: { revision: string },
): Promise<MemoryConnectionStatus> =>
  request(`/orgs/${encodeURIComponent(slug)}/settings/memory/disable`, { ...localMemory, method: 'POST', body });

export type MemoryIndexProgress = {
  agent: string;
  connection: NonNullable<MemoryConnectionStatus['connection']>;
  usable: number;
  failed: number;
  pending: number;
  unfinished: number;
  stale: number;
  stopped: boolean;
  issue: string | null;
  eligible: number;
  skipped: number;
  charge_warning: boolean;
  proof: string | null;
  retry_proof: string | null;
};

type MemoryAgent = { revision: string; agent: string };
type MemoryPreview = MemoryAgent & { mode?: 'history' | 'reindex' };

export const previewMemoryIndex = (slug: string, body: MemoryPreview): Promise<MemoryIndexProgress> =>
  request(`/orgs/${encodeURIComponent(slug)}/settings/memory/preview`, { ...localMemory, method: 'POST', body });

export const cancelMemoryIndex = (slug: string, body: MemoryAgent): Promise<MemoryIndexProgress> =>
  request(`/orgs/${encodeURIComponent(slug)}/settings/memory/cancel`, { ...localMemory, method: 'POST', body });

export const startMemoryIndex = (
  slug: string, body: MemoryPreview & { proof: string },
): Promise<MemoryIndexProgress> =>
  request(`/orgs/${encodeURIComponent(slug)}/settings/memory/start`, { ...localMemory, method: 'POST', body });

export const getMemoryIndexProgress = (slug: string, body: MemoryAgent): Promise<MemoryIndexProgress> =>
  request(`/orgs/${encodeURIComponent(slug)}/settings/memory/progress`, { ...localMemory, method: 'POST', body });

export const stopMemoryIndex = (slug: string, body: MemoryAgent): Promise<MemoryIndexProgress> =>
  request(`/orgs/${encodeURIComponent(slug)}/settings/memory/stop`, { ...localMemory, method: 'POST', body });

export const retryMemoryIndex = (
  slug: string, body: MemoryAgent & { proof: string },
): Promise<MemoryIndexProgress> =>
  request(`/orgs/${encodeURIComponent(slug)}/settings/memory/retry`, { ...localMemory, method: 'POST', body });

export const putOrgSettings = (
  slug: string,
  patch: OrgSettingsPatch,
): Promise<SettingsSnapshot> =>
  request(`/orgs/${slug}/settings/org`, { method: 'PUT', body: patch });

export const getDaemonCapacity = (slug: string): Promise<DaemonCapacitySnapshot> =>
  request(`/orgs/${slug}/settings/daemon-capacity`);

export const putDaemonCapacity = (
  slug: string,
  body: DaemonCapacityWrite,
): Promise<DaemonCapacitySnapshot> => {
  const { revision, ...payload } = body;
  return request(`/orgs/${slug}/settings/daemon-capacity`, {
    method: 'PUT',
    body: payload,
    headers: { 'If-Match': `"${revision}"` },
  });
};

/** Preview the next N wake timestamps for an agent's resolved effective
 * schedule. Read-only; an incomplete/invalid schedule returns 200 with
 * `error` set and `next_wakes: []`. */
export const getNextWakes = (
  slug: string,
  agent: string,
  count = 5,
): Promise<NextWakesResponse> =>
  request(`/orgs/${slug}/work-hours/next-wakes`, { params: { agent, count } });

export interface TeamsPatchBody {
  team: string;
  add_workers?: string[];
  remove_workers?: string[];
}

export interface TeamRow {
  name: string;
  manager: string | null;
  manager_kind?: 'agent' | 'human';
  human_manager?: 'founder' | null;
  is_default?: boolean;
  workers: string[];
}

export const putTeams = (
  slug: string,
  patch: TeamsPatchBody,
): Promise<{ teams: TeamRow[] }> =>
  request(`/orgs/${slug}/settings/teams`, { method: 'PUT', body: patch });
