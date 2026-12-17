import type { DreamRecord, DreamKbCandidate } from '@/lib/api/dreams';
import type {
  DreamsApi,
  DreamsRoutes,
  QueryLike,
} from './DataContext';

/* ------------------------------------------------------------------ */
/*  Mock data                                                          */
/* ------------------------------------------------------------------ */

const MOCK_DREAMS: DreamRecord[] = [
  {
    dream_id: 'DREAM-0012',
    agent_name: 'engineering_manager',
    local_date: '2026-06-18',
    scheduled_for: '2026-06-18T03:00:00Z',
    window_start: '2026-06-18T02:55:00Z',
    window_end: '2026-06-18T03:10:00Z',
    started_at: '2026-06-18T03:00:05Z',
    ended_at: '2026-06-18T03:03:42Z',
    status: 'completed',
    summary: 'Routine nightly reflection. Reviewed task throughput and token costs. No escalations needed.',
    transcript_path: null,
    new_learnings_count: 2,
    kb_candidate_count: 0,
    founder_thread_id: null,
    error: null,
  },
  {
    dream_id: 'DREAM-0011',
    agent_name: 'product_lead',
    local_date: '2026-06-18',
    scheduled_for: '2026-06-18T03:00:00Z',
    window_start: '2026-06-18T02:55:00Z',
    window_end: '2026-06-18T03:10:00Z',
    started_at: '2026-06-18T03:00:02Z',
    ended_at: '2026-06-18T03:05:11Z',
    status: 'completed',
    summary: 'Identified a recurring pattern in Spanish walk-in handling. Proposed adding a routing guide as a KB entry.',
    transcript_path: null,
    new_learnings_count: 1,
    kb_candidate_count: 3,
    founder_thread_id: 'THR-010',
    error: null,
  },
  {
    dream_id: 'DREAM-0010',
    agent_name: 'qa_engineer',
    local_date: '2026-06-17',
    scheduled_for: '2026-06-17T03:00:00Z',
    window_start: '2026-06-17T02:55:00Z',
    window_end: '2026-06-17T03:10:00Z',
    started_at: '2026-06-17T03:00:10Z',
    ended_at: '2026-06-17T03:04:30Z',
    status: 'completed',
    summary: 'Reviewed recent test runs. Two flaky tests noted — added a learning about PTY echo race.',
    transcript_path: null,
    new_learnings_count: 1,
    kb_candidate_count: 0,
    founder_thread_id: null,
    error: null,
  },
  {
    dream_id: 'DREAM-0009',
    agent_name: 'dev_agent',
    local_date: '2026-06-17',
    scheduled_for: '2026-06-17T03:00:00Z',
    window_start: '2026-06-17T02:55:00Z',
    window_end: '2026-06-17T03:10:00Z',
    started_at: '2026-06-17T03:00:07Z',
    ended_at: null,
    status: 'failed',
    summary: null,
    transcript_path: null,
    new_learnings_count: 0,
    kb_candidate_count: 0,
    founder_thread_id: null,
    error: 'Executor API returned 503 — temporary outage',
  },
  {
    dream_id: 'DREAM-0008',
    agent_name: 'engineering_manager',
    local_date: '2026-06-17',
    scheduled_for: '2026-06-17T03:00:00Z',
    window_start: '2026-06-17T02:55:00Z',
    window_end: '2026-06-17T03:10:00Z',
    started_at: null,
    ended_at: null,
    status: 'missed',
    summary: null,
    transcript_path: null,
    new_learnings_count: 0,
    kb_candidate_count: 0,
    founder_thread_id: null,
    error: null,
  },
];

const MOCK_CANDIDATES: DreamKbCandidate[] = [
  {
    id: 1,
    dream_id: 'DREAM-0011',
    agent_name: 'product_lead',
    slug: 'routing/spanish-after-hours',
    title: 'Spanish after-hours routing pattern',
    topic: 'routing',
    rationale: 'Recurring pattern observed over 3 weeks. Formalizing as a KB entry will save coordination time.',
    status: 'pending',
    publication: 'historical_unpublished',
    promoted_kb_slug: null,
  },
  {
    id: 2,
    dream_id: 'DREAM-0011',
    agent_name: 'product_lead',
    slug: 'policy/macau-booking-deposit',
    title: 'Macau booking deposit policy',
    topic: 'finance',
    rationale: 'Multiple threads this week discussed deposit amounts. Standardizing avoids re-discussion.',
    status: 'pending',
    publication: 'historical_unpublished',
    promoted_kb_slug: null,
  },
  {
    id: 3,
    dream_id: 'DREAM-0011',
    agent_name: 'product_lead',
    slug: 'intake/macau-after-hours',
    title: 'Macau after-hours intake SOP',
    topic: 'intake',
    rationale: 'Documenting the current practice. Already in use informally.',
    status: 'rejected',
    promoted_kb_slug: null,
  },
];

/* ------------------------------------------------------------------ */
/*  Helpers                                                            */
/* ------------------------------------------------------------------ */

function ok<T>(data: T): QueryLike<T> {
  return { data, isLoading: false, isError: false, error: null };
}

/* ------------------------------------------------------------------ */
/*  API object                                                         */
/* ------------------------------------------------------------------ */

export const mockDreamsApi: DreamsApi = {
  useDreamsList: (params) =>
    ok({
      dreams: (params?.agent
        ? MOCK_DREAMS.filter((d) => d.agent_name === params.agent)
        : MOCK_DREAMS).slice(0, params?.limit ?? 50).map((dream) => {
          return {
            ...dream,
            pending_kb_candidate_count: 0,
            ...(params?.include_candidates === 'pending' ? { pending_kb_candidates: [] } : {}),
          };
        }),
    }),
  useDream: (dreamId) =>
    ok({
      ...(MOCK_DREAMS.find((d) => d.dream_id === dreamId) ?? MOCK_DREAMS[0]),
      transcript: dreamId === 'DREAM-0011'
        ? '## Reflection\n\nIdentified a recurring pattern in Spanish walk-in handling after hours. The intake team has been handling this ad-hoc; formalizing as a KB entry will save coordination time and reduce errors.\n\nProposed: a routing guide entry + a Spanish after-hours SOP.'
        : dreamId === 'DREAM-0012'
          ? '## Reflection\n\nRoutine review of task throughput. Token costs are within normal range. No escalations or new patterns identified.'
          : undefined,
      kb_candidates: dreamId === 'DREAM-0011'
        ? MOCK_CANDIDATES
        : dreamId
          ? MOCK_CANDIDATES.filter((c) => c.dream_id === dreamId)
          : [],
    }),
};

export function useMockDreamsRoutes(): DreamsRoutes {
  return {
    inbox: () => '/__prototypes/dreams',
    detail: (dreamId: string) => `/__prototypes/dreams/${dreamId}`,
    inboxForOrg: () => '/__prototypes/dreams',
  };
}
