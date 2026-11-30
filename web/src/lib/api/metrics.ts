/**
 * Mirror of runtime/daemon/routes/metrics.py (THR-066).
 *
 * Bearer-authed daemon metrics; launch evidence selects its actual source org:
 *   - GET /api/v1/metrics          — live snapshot + pull-gauges
 *   - GET /api/v1/metrics/history  — bucketed by default; explicit raw compatibility
 *   - GET /api/v1/metrics/launch-attempts and /receipts — paged evidence
 *
 * Honesty fence: the shapes below mirror the EXACT server payloads
 * (compose_metrics_snapshot + MetricsRegistry.snapshot). No invented fields.
 */
import { request } from './client';

/** Per-route latency histogram summary. `p*`/`max` are SECONDS, null when
 *  the route has recorded zero samples. `count` is the sample count. */
export interface HttpRouteStats {
  count: number;
  p50: number | null;
  p95: number | null;
  max: number | null;
}

/** Per-loop tick record from the metrics registry. */
export interface LoopStats {
  last_tick_iso: string;
  interval_seconds: number;
  last_duration_seconds: number;
}

/** The full /metrics payload: registry snapshot + live pull-gauges.
 *  `http` includes a stable aggregate bucket keyed `"__all__"`.
 *  `format_version` is the snapshot-payload format marker: `2` = route-template
 *  labels (`METHOD <matched FastAPI template>`); `3` persists aggregates only.
 *  It is ABSENT on legacy rows
 *  (raw-URL-path labels), so it is optional to keep both shapes parseable.
 *  `host_sessions` (THR-207) is the bounded host-session observability block
 *  present on live snapshots and newer persisted rows; legacy rows may lack it. */
export interface MetricsSnapshot {
  uptime_seconds: number;
  loops: Record<string, LoopStats>;
  http: Record<string, HttpRouteStats>;
  /** These four gauges are null when their source was unavailable at this
   *  observation; see the per-source `sources` freshness block in /metrics. */
  tasks: TaskGauge;
  jobs_in_flight: number | null;
  executor_sessions_active: number | null;
  run_step_queue_depth: number | null;
  format_version?: number;
  http_route_label_count?: number;
  host_sessions?: HostSessionBlock;
  launch_attempts?: LaunchAttemptCounts;
  /* THR-408 P1 additive fields (compose_metrics_snapshot). Optional: older
   * daemons and legacy persisted rows omit them, which means unknown. */
  /** UTC server composition time. Never a source observation time. */
  as_of?: string;
  /** UTC pre-import process anchor and random per-process UUID. */
  daemon_started_at?: string;
  boot_id?: string;
  /** Per-source observation clocks (`runtime/daemon/metrics.py:source_freshness`). */
  sources?: Partial<Record<MetricsSourceName, SourceFreshness>>;
  persistence?: PersistenceStatus;
  loop_health?: LoopHealth;
  jobs_liveness?: JobsLiveness;
}

export type MetricsSourceName =
  | 'tasks' | 'jobs' | 'executor_sessions' | 'launch_attempts' | 'run_step_queue' | 'http' | 'loops'
  | 'host_receipts' | 'host_admission' | 'host_residue' | 'backend_probe';

/** `fresh`/`stale` (>45s at `as_of`), `missing` (never observed), `unavailable` (read failed/unwired). */
export interface SourceFreshness {
  status: 'fresh' | 'stale' | 'missing' | 'unavailable';
  observed_at: string | null;
}

/** Exclusive nonterminal task partition; `conflicting` is a subset of `unknown`. */
export type TaskStateName =
  | 'internal_carrier' | 'executing' | 'parked_delegated' | 'human_waiting'
  | 'waiting_on_jobs' | 'waiting_control' | 'queued_eligible' | 'unknown';

export interface TaskGauge {
  pending_and_in_flight: number | null;
  states?: Record<TaskStateName, number> | null;
  conflicting?: number | null;
  reconciliation_delta?: number | null;
}

/** Collection persistence: stale above 180s; `failures_total` is since boot. */
export interface PersistenceStatus {
  status: 'fresh' | 'stale' | 'missing' | 'unavailable';
  last_success_at: string | null;
  failures_total: number;
}

export interface LoopHealthEntry {
  interval_seconds: number | null;
  last_tick_iso: string | null;
  last_duration_seconds: number | null;
  age_seconds: number | null;
  late_after_seconds: number | null;
  status: 'late' | 'healthy' | 'unknown' | 'not_periodic';
}

export interface LoopHealth {
  expected: Record<string, LoopHealthEntry>;
  late: string[];
  healthy: string[];
  unknown: string[];
}

/** Advisory cached job liveness (`runtime/daemon/job_liveness.py`). */
export interface JobsLiveness {
  population: number | null;
  counts: { live: number; unknown: number } | null;
  reconciliation_delta: number | null;
  unknown_reasons: Record<string, number>;
  status: 'unavailable' | 'empty' | 'stale' | 'partial' | 'observed';
  /** Oldest actual cached probe attempt; independent of `as_of`. */
  observed_at: string | null;
  age_seconds: number | null;
  coverage: { observed: number; unobserved: number; supported: number } | null;
  method: string;
  platform: string;
  refresh_seconds: number;
  stale_after_seconds: number;
  max_jobs_per_org: number;
  probe_budget_seconds: number;
}

/* --------------------------------------------------------------------- */
/*  Bounded host-session observability block (THR-207).                    */
/*  Mirrors compose_host_sessions_block in runtime/daemon/host_session_store.py. */
/* --------------------------------------------------------------------- */

/** Backend capability probe summary (three-state capability levels). */
export interface HostSessionBackend {
  name: string | null;
  version: string | null;
  healthy: boolean;
  probed_at: number;
  capabilities: Record<string, string>;
  evidence?: string | null;
}

/** Live admission / backpressure state from the daemon-wide controller. */
export interface HostSessionAdmission {
  cap: number | null;
  active: number;
  queue_depth: number;
  oldest_wait_seconds: number;
  head_stall_reason: string | null;
  shutdown: boolean;
  admitted_total: number;
  released_total: number;
  cancelled_queued_total: number;
}

/** Live residue census/gate (survivor identities only on authed surfaces). */
export interface HostCleanupRecovery {
  state: 'idle' | 'checking' | 'retrying' | 'publishing_evidence' | 'unavailable';
  /** Null means this bounded observation could not obtain an exact count. */
  outstanding_count: number | null;
  cause_count: number | null;
  last_checked_at: string | null;
  next_check_at: string | null;
  reason: 'clear' | 'checking' | 'survivors_present' | 'evidence_pending' | 'unrelated_block' | 'coordinator_unavailable';
  host_cause: 'inotify_watch_pressure' | null;
}

export interface HostSessionResidue {
  admission_blocked: boolean;
  block_reason: string | null;
  survivors_count: number;
  /** Older daemons omit this: absence makes no automatic recovery claim. */
  cleanup_recovery?: HostCleanupRecovery;
  survivors?: Array<{
    pid: number;
    start_identity: string;
    backend: string;
    last_seen_at: number;
  }>;
}

/** Per-provenance peak aggregate (kernel values never blended with sampled). */
export interface HostSessionPeakBucket {
  kernel: { max: number | null; count: number };
  sampled: { max: number | null; count: number };
  unavailable_count: number;
}

/** Bounded receipt aggregates + newest-first recent window. */
export interface HostSessionReceipts {
  published_total: number;
  window_size: number;
  by_terminal_reason: Record<string, number>;
  by_cleanup_status: Record<string, number>;
  quiescent_count: number;
  with_residue_count: number;
  cleanup_duration_seconds: { max: number | null; last: number | null };
  peaks: {
    memory_peak_bytes: HostSessionPeakBucket;
    cpu_total_seconds: HostSessionPeakBucket;
    process_peak: HostSessionPeakBucket;
  };
  recent?: HostSessionReceiptSummary[];
  observed_at?: string | null;
  more_results_available?: boolean | null;
  next_cursor?: string | null;
}

/** One bounded per-receipt summary (measured values WITH provenance). */
export interface HostSessionReceiptSummary {
  backend: string;
  terminal_reason: string;
  cleanup_status: string;
  cleanup_duration_seconds: number;
  quiescent: boolean;
  wall_time_seconds: number;
  memory_peak_bytes: number | null;
  memory_peak_provenance: string;
  cpu_total_seconds: number | null;
  cpu_total_provenance: string;
  process_peak: number | null;
  process_peak_provenance: string;
  sample_gap_span_seconds: number;
  enforcement_events: string[];
  survivors_count: number;
}

/** The full `host_sessions` block on /metrics (authed). */
export interface HostSessionBlock {
  wired: boolean;
  backend: HostSessionBackend;
  admission: HostSessionAdmission;
  residue: HostSessionResidue;
  receipts: HostSessionReceipts;
}

/** One persisted history row. `snapshot_json` is a JSON-encoded
 *  MetricsSnapshot string (parse with {@link parseSnapshotRow}). */
export interface MetricsHistoryRow {
  id: number;
  captured_at: string;
  snapshot_json: string;
}

export interface MetricsHistoryResponse {
  snapshots: MetricsHistoryRow[];
}

/** A history row whose `snapshot_json` has been parsed, or null when the row
 *  is unparseable (defensive — never fabricate a shape). */
export interface ParsedHistoryRow {
  id: number;
  captured_at: string;
  snapshot: MetricsSnapshot | null;
}

export interface MetricsHistoryQuery {
  since?: string;
  until?: string;
  limit?: number;
}

export const getMetrics = (): Promise<MetricsSnapshot> => request('/metrics');

export const getMetricsHistory = (
  params: MetricsHistoryQuery = {},
): Promise<MetricsHistoryResponse> =>
  // Pass an inline literal (not the interface-typed value) so it satisfies the
  // client's Record<string, …> params index signature.
  request('/metrics/history', {
    // Preserve the existing charts until the bounded-history frontend PR.
    params: { since: params.since, until: params.until, limit: params.limit, mode: 'raw' },
  });

export interface BucketedMetricsHistory {
  mode: 'bucketed';
  definition_version: number;
  since: string;
  until: string;
  interval: '[since,until)';
  bucket_seconds: number;
  buckets: Array<{
    since: string;
    until: string;
    samples: number;
    expected_slots: number;
    observed_slots: number;
    invalid_samples: number;
    gap: boolean;
    restart: null | {
      epoch_count: number;
      unknown_samples: number;
      spans_restart: boolean;
      changed_since_previous: boolean;
      first_boot_id: string | null;
      last_boot_id: string | null;
      earliest_daemon_started_at: string | null;
      latest_daemon_started_at: string | null;
    };
  }>;
  series: Record<string, { max: Array<number | null>; mean: Array<number | null>; samples: number[] }>;
  coverage: {
    status: 'partial' | 'observed' | 'empty' | 'unavailable';
    legacy_rows_pending: number;
    converted_this_request: number;
    samples: number;
    invalid_samples: number;
    earliest_observed_at: string | null;
    latest_observed_at: string | null;
    expected_slots: number;
    observed_slots: number;
    missing_slots: number;
    widest_missing_slots: number;
    cadence_seconds: number;
    basis: string;
    gaps_may_include_unconverted_legacy: boolean;
  };
  limitations: string[];
}

export const getBucketedMetricsHistory = (
  params: { since?: string; until?: string; buckets?: number } = {},
): Promise<BucketedMetricsHistory> => request('/metrics/history', { params: { ...params, mode: 'bucketed' } });

export interface LaunchAttemptCounts {
  counts: null | Record<'eligible' | 'started' | 'failed_before_start' | 'unresolved' | 'failure_after_start', number>;
  source_available: boolean;
  observed_at: string | null;
  not_measured: number;
  not_measured_observed_at: string | null;
  counter_scope: 'process_lifetime';
  recording: 'forward_only_partial';
  scope: 'daemon_all_loaded_orgs_retained_audit';
  refresh_seconds: number;
  failure_after_start_basis: string;
}

export type LaunchAttemptKind = 'recent_attempts' | 'unresolved' | 'failed_before_start' | 'post_start_failure_evidence';
export interface HealthEvidencePage<T> {
  items: T[];
  more_results_available: boolean | null;
  next_cursor: string | null;
  observed_at: string | null;
  source_available: boolean;
  /** Launch pages echo their fixed org/kind/normalized since. */
  org?: string;
  kind?: LaunchAttemptKind;
  since?: string | null;
  recording?: 'forward_only_partial';
  unavailable_reason?: string;
  /** Receipt pages: 'retained receipt window only'. */
  coverage?: string;
}

export interface LaunchAttemptEvidence {
  attempt_id: string;
  audit_id: number;
  scope_id: string;
  agent: string;
  invocation_kind: string | null;
  logical_id: string | null;
  session_id: string | null;
  retry_ordinal: number | null;
  state: 'unresolved' | 'failed_before_start';
  first_observed_at: string;
  started_at: string | null;
  terminal_reason: string | null;
  links: Record<string, string>;
  evidence?: { source: 'task_results'; row_id: number; observed_at: string; correlation: 'session'; status: 'failed' };
}

export const getMetricsLaunchAttempts = (
  params: { org: string; kind?: LaunchAttemptKind; cursor?: string; since?: string },
): Promise<HealthEvidencePage<LaunchAttemptEvidence>> => request('/metrics/launch-attempts', { params: { ...params } });

export const getMetricsReceipts = (
  cursor?: string,
): Promise<HealthEvidencePage<HostSessionReceiptSummary>> => request('/metrics/receipts', { params: { cursor } });

/** Parse a raw history row's `snapshot_json`. Returns snapshot=null (never a
 *  guessed shape) if the JSON is malformed — the honest degrade path. */
export function parseSnapshotRow(row: MetricsHistoryRow): ParsedHistoryRow {
  let snapshot: MetricsSnapshot | null = null;
  try {
    snapshot = JSON.parse(row.snapshot_json) as MetricsSnapshot;
  } catch {
    snapshot = null;
  }
  return { id: row.id, captured_at: row.captured_at, snapshot };
}
