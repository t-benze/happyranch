"""Bounded advisory samples for Health; no cleanup or execution authority."""
from __future__ import annotations

import sys
import time
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock, Thread

from runtime.daemon.job_fence_observation import observe_job_fences


class JobLivenessCache:
    refresh_seconds = 30
    stale_after_seconds = 45

    def __init__(self) -> None:
        self._lock = Lock()
        self._key: tuple | None = None
        self._generation = 0
        self._samples: dict = {}
        self._worker: Thread | None = None
        self._last_attempt = float('-inf')

    def snapshot(self, populations: tuple | None) -> dict:
        """Never wait for a probe. Identities include root, DB object and running rows."""
        with self._lock:
            changed = populations != self._key
            if changed:
                self._generation += 1
                self._key = populations
                self._samples = {}
                self._last_attempt = float('-inf')
            now = time.monotonic()
            counts = Counter(live=0, unknown=0)
            reasons: Counter = Counter()
            observed = supported = population = 0
            times = []
            for identity in populations or ():
                root, db_identity, total, rows = identity
                population += total
                if total == 0:
                    continue
                if sys.platform != 'linux':
                    reasons['unsupported_platform'] += total
                elif total > 1024:
                    reasons['over_limit'] += total
                else:
                    supported += total
                    sample = self._samples.get(identity)
                    if sample is None:
                        reasons['invalidated' if changed else 'not_observed'] += total
                    else:
                        stamp, sampled, live, coverage, reason, conflicts = sample
                        age = max(0, now - sampled)
                        times.append((stamp, age))
                        observed += coverage
                        if age > self.stale_after_seconds:
                            reasons['stale'] += total
                        else:
                            counts['live'] += len(live)
                            reasons['conflicting_evidence'] += conflicts
                            reasons[reason] += total - len(live) - conflicts
            counts['unknown'] = population - counts['live']
            # Only a real completed observation publishes a timestamp. A worker
            # for an obsolete attachment/population cannot publish into this key.
            if (populations and supported and now - self._last_attempt >= self.refresh_seconds
                    and (self._worker is None or not self._worker.is_alive())):
                self._last_attempt = now
                self._worker = Thread(target=self._refresh, args=(populations, self._generation), daemon=True,
                                      name='health-job-observation')
                try:
                    self._worker.start()
                except RuntimeError:
                    self._worker = None
                    self._samples = {}
                    counts = Counter(live=0, unknown=population)
                    reasons = Counter({name: reasons[name] for name in ('unsupported_platform', 'over_limit')})
                    reasons['probe_failed'] += supported
                    observed, times = 0, []
            oldest = max(times, key=lambda item: item[1]) if times else (None, None)
            return {
                'population': population if populations is not None else None,
                'counts': dict(counts) if populations is not None else None,
                'reconciliation_delta': population - sum(counts.values()) if populations is not None else None,
                'unknown_reasons': {key: value for key, value in reasons.items() if value},
                'status': ('unavailable' if populations is None else 'empty' if not population else
                           'stale' if reasons['stale'] else 'partial' if observed < population else 'observed'),
                'observed_at': oldest[0], 'age_seconds': round(oldest[1], 3) if oldest[1] is not None else None,
                'coverage': {'observed': observed, 'unobserved': population - observed,
                             'supported': supported} if populations is not None else None,
                'method': 'linux_recorded_flock_holder',
                'platform': sys.platform,
                'refresh_seconds': self.refresh_seconds, 'stale_after_seconds': self.stale_after_seconds,
                'max_jobs_per_org': 1024, 'probe_budget_seconds': 1,
            }

    def _refresh(self, key: tuple, generation: int) -> None:
        from runtime.runtime import daemon_home

        deadline = time.monotonic() + 1
        samples = {}
        for identity in key:
            root, db_identity, total, rows = identity
            if not total or total > 1024 or sys.platform != 'linux':
                continue
            sampled = time.monotonic()
            stamp = datetime.now(timezone.utc).isoformat()
            live: set[str] = set()
            coverage = conflicts = 0
            reason = 'probe_failed'
            try:
                ids = {row[0] for row in rows}
                if len(ids) != total:
                    raise ValueError('inconsistent_job_population')
                observation = observe_job_fences(daemon_home(), Path(root), sorted(ids), deadline=deadline)
                if observation.status == 'observed':
                    holders = {holder.job_id for holder in observation.holders}
                    exhausted = set(observation.exhausted_jobs)
                    # Reject unexpected attribution instead of borrowing another
                    # job's evidence. Absence of a holder never establishes dead.
                    if (holders | exhausted) <= ids:
                        live = holders - exhausted
                        conflicts = len(holders & exhausted)
                        coverage = total
                        reason = 'no_current_holder'
                    else:
                        reason = 'conflicting_evidence'
                else:
                    reason = 'probe_unavailable'
            except Exception:
                # Deliberately no raw process IDs, paths or exception bodies.
                pass
            samples[identity] = (stamp, sampled, live, coverage, reason, conflicts)
        with self._lock:
            if self._key == key and self._generation == generation:
                self._samples = samples
