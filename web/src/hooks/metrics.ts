/**
 * Read hooks for the Runtime Health surface (Slice 10, THR-061 / #302;
 * THR-408 W1 freshness/window contract).
 *
 * The metrics routes are daemon-GLOBAL (not org-scoped), so these hooks take
 * no slug. Compositions import from here — never from `@/lib/api/*` directly
 * (the cross-boundary lint forbids it).
 *
 * Founder D3 (THR-408): current reads every 15s, source evidence stale when
 * its age is >45s (equality fresh); history reads every 60s, collection stale
 * when >180s; immediate refresh on tab return and on window change. A browser
 * fetch success never renews evidence: ages derive from SOURCE timestamps.
 */
import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { metrics as metricsApi } from '@/lib/api';
import { ApiError } from '@/lib/api/client';
import type {
  BucketedMetricsHistory,
  HealthEvidencePage,
  HostSessionReceiptSummary,
  LaunchAttemptEvidence,
  LaunchAttemptKind,
  MetricsSnapshot,
} from '@/lib/api/metrics';

export type {
  MetricsSnapshot,
  LoopStats,
  HttpRouteStats,
  BucketedMetricsHistory,
  SourceFreshness,
  MetricsSourceName,
  TaskStateName,
  JobsLiveness,
  PersistenceStatus,
  LaunchAttemptCounts,
  HostSessionBlock,
  LoopHealthEntry,
  LaunchAttemptKind,
  LaunchAttemptEvidence,
  HealthEvidencePage,
  HostSessionReceiptSummary,
} from '@/lib/api/metrics';

export const CURRENT_REFRESH_MS = 15_000;
export const CURRENT_STALE_AFTER_S = 45;
export const HISTORY_REFRESH_MS = 60_000;
export const HISTORY_STALE_AFTER_S = 180;

/** Query state the Health page needs, including browser transport clocks. */
export interface MetricsQuery<T> {
  data: T | undefined;
  isLoading: boolean;
  isError: boolean;
  isFetching: boolean;
  error: Error | null;
  /** Browser receipt time of the shown data (0 = none). Not evidence time. */
  dataUpdatedAt: number;
  /** Browser time of the latest failed request (0 = none). */
  errorUpdatedAt: number;
}

/** Live daemon snapshot. 15s poll plus an immediate read on tab return. */
export function useMetrics(): MetricsQuery<MetricsSnapshot> {
  return useQuery({
    queryKey: ['metrics', 'live'],
    queryFn: () => metricsApi.getMetrics(),
    refetchInterval: CURRENT_REFRESH_MS,
    refetchOnWindowFocus: 'always',
    staleTime: 0,
  });
}

export type HistoryWindow = '1h' | '24h' | '7d';

/** Proposed bucket sizes: 1-minute / 5-minute / 30-minute (≤400 per series). */
export const HISTORY_WINDOWS: Record<HistoryWindow, { ms: number; buckets: number }> = {
  '1h': { ms: 60 * 60 * 1000, buckets: 60 },
  '24h': { ms: 24 * 60 * 60 * 1000, buckets: 288 },
  '7d': { ms: 7 * 24 * 60 * 60 * 1000, buckets: 336 },
};

/**
 * Bounded rolling history for the selected window. The key holds only the
 * window token, so each refetch advances [now−W, now) and a late response for
 * an older selection lands in that selection's own cache entry — it can never
 * overwrite the newer selection's data (S08). No placeholder data: a pending
 * selection renders as pending, never as the previous window's values.
 */
export function useMetricsHistory(selected: HistoryWindow): MetricsQuery<BucketedMetricsHistory> {
  return useQuery({
    queryKey: ['metrics', 'history', 'bucketed', selected],
    queryFn: () => {
      const { ms, buckets } = HISTORY_WINDOWS[selected];
      const until = new Date();
      const since = new Date(until.getTime() - ms);
      return metricsApi.getBucketedMetricsHistory({ since: since.toISOString(), until: until.toISOString(), buckets });
    },
    refetchInterval: HISTORY_REFRESH_MS,
    refetchOnWindowFocus: 'always',
    staleTime: 0,
  });
}

/** Re-render on a fixed cadence so ages/staleness advance on an idle view. */
export function useNow(intervalMs = 1_000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(id);
  }, [intervalMs]);
  return now;
}

/**
 * Age in seconds of a source observation at browser time `now`.
 * `(as_of − observed_at)` is measured on the daemon clock, then the browser
 * time elapsed since that response arrived is added. Refetching only replaces
 * `as_of`/`receivedAt`; it cannot make an unchanged `observed_at` younger.
 * Returns null when either clock is unknown.
 */
export function sourceAgeSeconds(
  observedAt: string | null | undefined,
  asOf: string | null | undefined,
  receivedAt: number,
  now: number,
): number | null {
  if (!observedAt) return null;
  const observed = Date.parse(observedAt);
  if (Number.isNaN(observed)) return null;
  const anchor = asOf ? Date.parse(asOf) : Number.NaN;
  if (Number.isNaN(anchor) || receivedAt <= 0) return Math.max(0, (now - observed) / 1000);
  return Math.max(0, (anchor - observed) / 1000 + Math.max(0, now - receivedAt) / 1000);
}

export type Freshness = 'fresh' | 'stale' | 'missing' | 'unavailable' | 'unknown';

/**
 * Current freshness of a source. Server `unavailable`/`missing` stay as is;
 * otherwise staleness is re-derived from the source age so an idle view
 * expires on its own. Equality with the threshold is fresh. A source the
 * daemon did not report at all (older daemon) is `unknown`, never fresh.
 */
export function deriveFreshness(
  status: string | null | undefined,
  ageSeconds: number | null,
  staleAfterSeconds: number,
): Freshness {
  if (status === 'unavailable' || status === 'missing') return status;
  if (status == null) return 'unknown';
  if (ageSeconds === null) return 'missing';
  return ageSeconds > staleAfterSeconds ? 'stale' : 'fresh';
}

/**
 * HTTP status of a failed evidence read, or null for a transport failure.
 * The evidence drawer maps 401/403/404/409 to distinct destination limits.
 */
export function evidenceErrorStatus(error: unknown): number | null {
  return error instanceof ApiError ? error.status : null;
}

/** A refused/expired/missing read never succeeds on retry; transport may. */
function retryEvidence(count: number, error: unknown): boolean {
  return evidenceErrorStatus(error) === null && count < 2;
}

/**
 * One 50-item launch-evidence page (THR-408 W3, S16). `org`/`kind`/`since`
 * stay fixed for every cursor of a list; the cursor pins the audit watermark
 * and retained source window, so a cached page stays the same page; `epoch`
 * separates list generations, so a restart is a fresh first-page read. There is
 * no polling or focus refetch: a refresh restarts from the first page and
 * never renews an older page's evidence. `params` null = drawer closed.
 */
export function useLaunchEvidencePage(
  params: { org: string; kind: LaunchAttemptKind; since: string | null; cursor: string | null; epoch: number } | null,
): MetricsQuery<HealthEvidencePage<LaunchAttemptEvidence>> {
  return useQuery<HealthEvidencePage<LaunchAttemptEvidence>, Error>({
    queryKey: ['metrics', 'evidence', 'launch', params?.org, params?.kind, params?.since, params?.cursor, params?.epoch],
    queryFn: () => metricsApi.getMetricsLaunchAttempts({
      org: params!.org,
      kind: params!.kind,
      ...(params!.since ? { since: params!.since } : {}),
      ...(params!.cursor ? { cursor: params!.cursor } : {}),
    }),
    enabled: params !== null,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    retry: retryEvidence,
  });
}

/** One page of the process-local retained receipt window (≤64, 50/page).
 *  `epoch` separates list generations, so a restart re-reads page one. */
export function useReceiptEvidencePage(
  cursor: string | null,
  epoch: number,
): MetricsQuery<HealthEvidencePage<HostSessionReceiptSummary>> {
  return useQuery<HealthEvidencePage<HostSessionReceiptSummary>, Error>({
    queryKey: ['metrics', 'evidence', 'receipts', cursor, epoch],
    queryFn: () => metricsApi.getMetricsReceipts(cursor ?? undefined),
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    retry: retryEvidence,
  });
}
