/**
 * Mock implementation of `SettingsApi` for the designer/prototype sandbox.
 *
 * Consumed by `PrototypeProvider`, and therefore reachable from every
 * Storybook story that decorates with that provider (for example
 * `design-system/TasksList.stories.tsx`). Because this module ships to the
 * browser it must stay free of test-runner imports. The mutation hooks below
 * resolve ordinary typed fixture values. The fixture remains read-only and
 * makes no backend calls.
 */
import type { SettingsApi, QueryLike } from './DataContext';
import type { CapacityQueryLike } from './_capacity-ordering';
import type {
  DaemonCapacitySnapshot,
  DaemonCapacityWrite,
  NextWakesResponse,
  OrgSettingsPatch,
  SettingsSnapshot,
} from '@/lib/api/types';

function ok<T>(data: T): QueryLike<T> {
  return { data, isLoading: false, isError: false, error: null };
}

/**
 * Capacity mirror of `ok()`. The capacity slot is widened with
 * refresh/receipt/ordering members (TASK-8537 G1), so the mock must implement
 * the same surface or the provider contract stops type-checking. The receipt is
 * a fixed prototype value — this mock performs no network request, so advancing
 * a clock here would fabricate a receipt the design forbids (S5-R5).
 */
function okCapacity<T>(data: T, revision: string): CapacityQueryLike<T> {
  return {
    data,
    isLoading: false,
    isError: false,
    error: null,
    refetch: () => Promise.resolve(data),
    isFetching: false,
    observation: {
      issuedSeq: 1,
      settledSeq: 2,
      // The mock serves a fixture read, never a write result.
      origin: 'read' as const,
      outcome: 'usable' as const,
      receiptAt: 0,
      sourceRevision: revision,
    },
  };
}

const FIXTURE: SettingsSnapshot = {
  system: {
    claude_cli_path: { value: '/usr/local/bin/claude', restart_required: true },
    codex_cli_path: { value: '/usr/local/bin/codex', restart_required: true },
    opencode_cli_path: { value: '/usr/local/bin/opencode', restart_required: true },
    pi_cli_path: { value: '/usr/local/bin/pi', restart_required: true },
    session_timeout_seconds: { value: 1800, restart_required: false },
    queue_workers: { value: 3, restart_required: true },
    host_global_session_cap: { value: 13, restart_required: true },
    protocol_dir: { value: 'protocol', restart_required: true },
  },
  org: {
    session_timeout_seconds: null,
    reviewer_agents: ['code_reviewer'],
    reviewer_configuration: { state: 'configured', missing_agents: [] },
    dreaming: {
      enabled: true,
      schedule: { time: '02:00', timezone: 'UTC' },
      catch_up_on_startup: false,
      min_completed_tasks: 3,
      min_memory_writes: 2,
      daily_cap: 5,
      agents: { mode: 'all', include: ['dev_agent'], exclude: [] },
    },
    threads: {
      enabled: true,
      default_turn_cap: 500,
      invocation_timeout_seconds: null,
    },
    working_hours: {
      enabled: true,
      agents: { mode: 'all', include: [], exclude: [] },
      default: {
        mode: 'windowed',
        window: { start: '09:00', end: '17:00', timezone: 'UTC' },
        interval: '2h',
        days: ['mon', 'tue', 'wed', 'thu', 'fri'],
        catch_up_on_startup: false,
      },
      teams: {},
      overrides: {},
    },
    shared_artifacts: {
      automatic_cleanup: true,
      effective_status: 'on_waiting_for_safety_checks',
      visibility: { available: true, reason: null },
      safety_checks: { complete_preview_windows: 3, required_preview_windows: 7, refusal_reason: 'preview_seven_days_required' },
      first_effective_on_at: '2026-12-11T09:00:00+00:00',
      legacy_file_count: 7523,
      legacy_bytes: 123456,
      legacy_deadline: '2027-06-09T09:00:00+00:00',
      legacy_deadline_projected: false,
      earliest_possible_permanent_deletion_at: '2027-06-16T09:00:00+00:00',
    },
  },
};

const NEXT_WAKES_FIXTURE: NextWakesResponse = {
  agent: 'dev_agent',
  enabled: true,
  timezone: 'UTC',
  mode: 'windowed',
  next_wakes: [],
  error: null,
};

const DAEMON_CAPACITY_FIXTURE: DaemonCapacitySnapshot = {
  running_at_daemon_start: { queue_workers: 6, host_global_session_cap: 13 },
  running_provenance: 'Resolved when the HappyRanch service started',
  persisted_yaml: { queue_workers: null, host_global_session_cap: null },
  next_start: { queue_workers: 6, host_global_session_cap: 13 },
  environment_shadowed: [], environment_warning: null,
  producer_envelope: 13,
  producer_components: { task_workers: 6, thread_workers: 4, dream_workers: 1, wake_workers: 1, schedule_workers: 1 },
  effective_admission_cap: 13,
  effective_admission_reason: 'Prototype capability snapshot',
  warnings: [],
  revision: 'sha256:prototype', restart_required: false, restart_pending: false,
  guidance: {
    queue_workers: 'Suggested starting range: 4–6. Adjust based on task wait times. This is guidance, not a required range.',
    host_global_session_cap: 'Suggested starting range: 11–13. This applies to HappyRanch supervised sessions, not every process on the machine. The range is not enforced.',
    enforced: false,
  },
  authorization: 'Local operator; daemon bearer required. Bearer authorization cannot be attributed to a verified person.',
};

/** Browser-safe stand-in for the no-op mutation callbacks previously supplied by `vi.fn()`. */
function noop(): void {}

/** The mock performs no network write, so no request ever has a settlement. */
function noSettlement(): null {
  return null;
}

export const mockSettingsApi: SettingsApi = {
  useSettings: () => ok(FIXTURE),
  useUpdateOrgSettings: () => ({
    mutate: noop,
    mutateAsync: (_patch: OrgSettingsPatch) => Promise.resolve(FIXTURE),
    reset: noop,
    isPending: false,
    isSuccess: false,
    isError: false,
    error: null,
    data: undefined,
  }),
  useDaemonCapacity: () =>
    okCapacity(DAEMON_CAPACITY_FIXTURE, DAEMON_CAPACITY_FIXTURE.revision),
  useUpdateDaemonCapacity: () => ({
    mutateAsync: (_capacity: DaemonCapacityWrite) => Promise.resolve(DAEMON_CAPACITY_FIXTURE),
    isPending: false,
    settlementOf: noSettlement,
  }),
  useNextWakes: () => ok(NEXT_WAKES_FIXTURE),
};
