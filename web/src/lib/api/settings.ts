import { getAppStatus, isNativeTarget, isStaleTarget } from '../native/target';
import { NotSentError, request } from './client';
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
  generation?: string,
): Promise<RegistrationTokenMintResponse> => {
  if (generation !== undefined) requireLocalSettingsTarget(generation);
  return request('/auth/registration-token/runtime', {
    method: 'POST',
    body, pinnedTarget: generation, replayOnUnauthorized: generation === undefined ? undefined : false,
  });
};

export const getSettings = (slug: string, generation?: string): Promise<SettingsSnapshot> =>
  request(`/orgs/${slug}/settings`, { pinnedRead: generation });

/** Client-side admission for a Settings action bound to one target epoch. */
export function requireLocalSettingsTarget(generation: string | null): asserts generation is string {
  const app = getAppStatus();
  if (generation === null || isStaleTarget(generation)
    || (isNativeTarget() && (app?.target?.kind !== 'local' || app.state !== 'ready'))) {
    throw new NotSentError();
  }
}

export const putOrgSettings = async (
  slug: string,
  patch: OrgSettingsPatch,
  generation?: string | null,
): Promise<SettingsSnapshot> => {
  if (generation !== undefined) requireLocalSettingsTarget(generation);
  return request(`/orgs/${slug}/settings/org`, {
    method: 'PUT', body: patch, pinnedTarget: generation, replayOnUnauthorized: generation === undefined ? undefined : false,
  });
};

export const getDaemonCapacity = (slug: string, generation?: string): Promise<DaemonCapacitySnapshot> =>
  request(`/orgs/${slug}/settings/daemon-capacity`, { pinnedRead: generation });

export const putDaemonCapacity = async (
  slug: string,
  body: DaemonCapacityWrite,
  generation?: string | null,
): Promise<DaemonCapacitySnapshot> => {
  if (generation !== undefined) requireLocalSettingsTarget(generation);
  const { revision, ...payload } = body;
  return request(`/orgs/${slug}/settings/daemon-capacity`, {
    method: 'PUT',
    body: payload,
    pinnedTarget: generation,
    replayOnUnauthorized: false,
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
