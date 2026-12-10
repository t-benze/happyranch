/**
 * Mock agent roster. Used by the prototype Composer (mention popup) and
 * the Agents page prototype.
 */
import type { AgentSummary, AgentEnrollment } from '@/lib/api/agents';

export const MOCK_AGENTS: (
  AgentSummary & Pick<AgentEnrollment, 'team' | 'role' | 'executor' | 'description'>
)[] = [
  {
    name: 'engineering_head',
    team: 'engineering',
    role: 'manager',
    executor: 'claude',
    model: 'claude-sonnet-4-20250514',
    description: 'Owns the engineering team.',
    repos: { happyranch: 'https://github.com/org/happyranch' },
    system_prompt: 'You are the engineering head.',
  },
  {
    name: 'content_writer',
    team: 'content',
    role: 'worker',
    executor: 'claude',
    description: 'Drafts posts and marketing copy.',
    repos: {},
    system_prompt: '',
  },
  {
    name: 'support_agent',
    team: 'cx',
    role: 'worker',
    executor: 'codex',
    description: 'Handles first-line customer support.',
    repos: {},
    system_prompt: '',
  },
];

export const MOCK_ENROLLMENTS: AgentEnrollment[] = MOCK_AGENTS.map((agent) => ({
  name: agent.name,
  team: agent.team,
  role: agent.role,
  executor: agent.executor,
  description: agent.description,
  status: 'approved',
  enrolled_by: 'founder',
  created_at: '2026-05-18T19:00:00Z',
}));
