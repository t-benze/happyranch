/** Mirror of src/daemon/routes/agents.py — founder-facing read + enrollment subset.
 *
 * Agent-subprocess-only routes (task_id/session_id auth) excluded:
 * POST /agents/manage (enroll/update/terminate via team-manager session),
 * POST /agents/{a}/memory (legacy + entries add/update/promote, reindex).
 *
 * Founder-facing write routes included for the Agents surface reshape:
 * PUT /agents/{name}/executor, POST /agents/{name}/repos.
 *
 * Type definitions live in `./types.ts` so feature compositions can import
 * them without violating the no-restricted-imports rule that forbids
 * `@/lib/api/<X>` deep imports from `src/features/`.
 */
import { request } from './client';
import type {
  AgentEnrollment,
  AgentSummary,
  RetireAgentReceipt,
  CleanupActivity,
  MemoryEntry,
  MemoryEntrySummary,
  MemorySearchHit,
  SystemPromptBody,
  SystemPromptReceipt,
} from './types';

// Re-export for callers that import from this module by name (the
// providers layer; never feature compositions).
export type {
  AgentEnrollment,
  AgentSummary,
  MemoryEntry,
  MemoryEntrySummary,
  MemorySearchHit,
} from './types';

export const listAgents = (
  slug: string,
  fresh = false,
): Promise<{ agents: AgentSummary[] }> =>
  request(`/orgs/${slug}/agents`, fresh ? {
    headers: { 'Cache-Control': 'no-cache, no-store' },
    params: { _prompt_readback: crypto.randomUUID() },
  } : undefined);

export const getCleanupActivity = (slug: string, agentName: string): Promise<{ activities: CleanupActivity[] }> =>
  request(`/orgs/${slug}/agents/${agentName}/cleanup-activity`);

export interface CreateAgentBody {
  /** Legacy explicit permanent ID. Supply display_name instead for server generation. */
  name?: string;
  display_name?: string;
  role: 'worker' | 'manager';
  team?: string;
  new_team?: string;
  /** Registered executor profile name (built-in or custom). */
  executor: string;
  description: string;
  system_prompt: string;
  allow_rules?: string[];
  repos?: Record<string, string>;
}

export const createAgent = (
  slug: string,
  body: CreateAgentBody,
): Promise<{ name: string; canonical_id: string; addressable_name: string; team: string; role: 'worker' | 'manager' }> =>
  // THR-402 A8: one POST per Create. A master-bearer 401 renews the bearer but
  // is NOT re-sent (the next explicit Create uses the fresh bearer).
  request(`/orgs/${slug}/agents`, { method: 'POST', body, replayOnUnauthorized: false });

export const initAgents = (
  slug: string,
  body?: { agent?: string },
): Promise<{ initialized: string[] }> =>
  request(`/orgs/${slug}/agents/init`, { method: 'POST', body });

export const listEnrollments = (
  slug: string,
  params?: { status?: 'pending' | 'approved'; team?: string },
): Promise<{ enrollments: AgentEnrollment[] }> =>
  request(`/orgs/${slug}/agents/enrollments`, { params });

export const approveAgent = (
  slug: string,
  agentName: string,
): Promise<{ name: string }> =>
  request(`/orgs/${slug}/agents/${agentName}/approve`, { method: 'POST' });

export const rejectAgent = (
  slug: string,
  agentName: string,
  body?: { reason?: string },
): Promise<{ name: string }> =>
  request(`/orgs/${slug}/agents/${agentName}/reject`, { method: 'POST', body });

// ---------------------------------------------------------------------------
// Per-agent memory — READ ONLY (writes are agent-subprocess only)
// ---------------------------------------------------------------------------

export const listMemory = (
  slug: string,
  agentName: string,
  params?: {
    topic?: string;
    tag?: string;
    promoted?: boolean;
  },
): Promise<{ entries: MemoryEntrySummary[] }> =>
  request(`/orgs/${slug}/agents/${agentName}/memory/entries/`, { params });

export const getMemory = (
  slug: string,
  agentName: string,
  idOrSlug: string,
  sessionId?: string,
): Promise<MemoryEntry> =>
  request(`/orgs/${slug}/agents/${agentName}/memory/entries/${idOrSlug}`, {
    params: sessionId ? { session_id: sessionId } : undefined,
  });

export const searchMemory = (
  slug: string,
  agentName: string,
  body: { query: string; limit?: number; include_promoted?: boolean },
  sessionId?: string,
): Promise<{ hits: MemorySearchHit[]; warnings?: string[] }> =>
  request(`/orgs/${slug}/agents/${agentName}/memory/entries/search`, {
    method: 'POST',
    body,
    params: sessionId ? { session_id: sessionId } : undefined,
  });

// ---------------------------------------------------------------------------
// Founder-facing agent write routes (Agents surface reshape, design-overhaul)
// ---------------------------------------------------------------------------

/** Switch an agent's executor end-to-end (org .md frontmatter + executor workspace bootstrap). */
export const setAgentExecutor = (
  slug: string,
  agentName: string,
  body: { executor: string; clean?: boolean },
): Promise<{
  agent: string;
  before: { org_executor: string | null; workspace_executor: string | null };
  after: { org_executor: string; workspace_executor: string };
  stale_files: string[];
  permission_posture?: string;
}> =>
  request(`/orgs/${slug}/agents/${agentName}/executor`, {
    method: 'PUT',
    body,
  });

/** Set or clear the per-agent model (THR-067). Mirrors setAgentExecutor shape. */
export const setAgentModel = (
  slug: string,
  agentName: string,
  body: { model?: string | null; reasoning_effort?: string | null; expected_executor?: string },
): Promise<{
  agent: string;
  before: string | null;
  after: string | null;
}> =>
  request(`/orgs/${slug}/agents/${agentName}/model`, {
    method: 'PUT',
    body,
  });

/** Add, remove, or update an agent's repo binding. */
export interface ManageAgentRepoBody {
  action: 'add' | 'remove' | 'update';
  repo_name: string;
  url?: string;
}

export const manageAgentRepo = (
  slug: string,
  agentName: string,
  body: ManageAgentRepoBody,
): Promise<{ ok: true }> =>
  request(`/orgs/${slug}/agents/${agentName}/repos`, {
    method: 'POST',
    body,
  });

/** Prompt-only founder CAS. Description and other definition fields are excluded. */
export const setAgentSystemPrompt = (
  slug: string,
  agentName: string,
  body: SystemPromptBody,
): Promise<SystemPromptReceipt> =>
  request(`/orgs/${slug}/agents/${agentName}/system-prompt`, { method: 'PUT', body });

/** Founder-only preservation retirement, including an eligible empty manager team. */
export const retireAgent = (
  slug: string,
  agentName: string,
): Promise<RetireAgentReceipt> =>
  request(`/orgs/${slug}/agents/${agentName}/retire`, { method: 'POST' });
