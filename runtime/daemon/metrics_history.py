"""Scalar history projection; callers own the MetricsStore connection lock.

Legacy JSON is converted in bounded batches on demand, never during startup.
The original rows remain authoritative and untouched. Partial conversion is
disclosed, not presented as complete observations or zero-valued gaps.
"""
from __future__ import annotations

import json
import math
import sqlite3
from datetime import datetime, timezone
from typing import Any

MAX_BUCKETS = 400
BACKFILL_ROWS = 256
MAX_SNAPSHOT_BYTES = 16 * 1024
SERIES = {
    'tasks': ('tasks', 'pending_and_in_flight'),
    **{f'tasks_{name}': ('tasks', 'states', name) for name in (
        'internal_carrier', 'executing', 'parked_delegated', 'human_waiting',
        'waiting_on_jobs', 'waiting_control', 'queued_eligible', 'unknown')},
    'jobs': ('jobs_in_flight',),
    'jobs_live': ('jobs_liveness', 'counts', 'live'),
    'jobs_unknown': ('jobs_liveness', 'counts', 'unknown'),
    'executor_sessions': ('executor_sessions_active',),
    'run_step_queue': ('run_step_queue_depth',),
    'host_active': ('host_sessions', 'admission', 'active'),
    'host_cap': ('host_sessions', 'admission', 'cap'),
    'host_queue': ('host_sessions', 'admission', 'queue_depth'),
    'host_oldest_wait_seconds': ('host_sessions', 'admission', 'oldest_wait_seconds'),
    'receipts_published': ('host_sessions', 'receipts', 'published_total'),
    'receipts_with_residue': ('host_sessions', 'receipts', 'with_residue_count'),
}


def utc(value: str) -> datetime:
    stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if stamp.tzinfo is None:
        raise ValueError('timestamps must include a UTC offset')
    return stamp.astimezone(timezone.utc)


def initialize(connection: sqlite3.Connection) -> None:
    """Add empty projection/index only: no scan, ALTER or boot backfill."""
    columns = ', '.join(f'{name} REAL' for name in SERIES)
    connection.execute(f'''CREATE TABLE IF NOT EXISTS metrics_history_samples (
        snapshot_id INTEGER PRIMARY KEY, captured_epoch REAL NOT NULL,
        valid INTEGER NOT NULL, boot_id TEXT, daemon_started_at TEXT, {columns})''')
    connection.execute('''CREATE INDEX IF NOT EXISTS idx_metrics_history_epoch
                          ON metrics_history_samples(captured_epoch)''')


def project(connection: sqlite3.Connection, row_id: int, captured_at: str,
            snapshot: dict[str, Any] | None) -> None:
    values = []
    for name, path in SERIES.items():
        value: Any = snapshot
        for key in path:
            value = value.get(key) if isinstance(value, dict) else None
        source = ('tasks' if name.startswith('tasks') else 'jobs' if name.startswith('jobs') else
                  'host_admission' if name.startswith('host_') else 'host_receipts' if name.startswith('receipts_') else
                  'executor_sessions' if name == 'executor_sessions' else 'run_step_queue')
        sources = snapshot.get('sources', {}) if snapshot else {}
        observation = sources.get(source) if isinstance(sources, dict) else None
        if isinstance(observation, dict) and observation.get('status') == 'unavailable':
            value = None
        host = snapshot.get('host_sessions') if snapshot else None
        if source == 'host_admission' and isinstance(host, dict) and host.get('wired') is False:
            value = None
        values.append(value if type(value) in (int, float) and math.isfinite(value) else None)
    boot = snapshot.get('boot_id') if snapshot else None
    started = snapshot.get('daemon_started_at') if snapshot else None
    if not isinstance(boot, str) or len(boot) > 128:
        boot = None
    if not isinstance(started, str) or len(started) > 64:
        started = None
    placeholders = ','.join('?' for _ in range(5 + len(SERIES)))
    # Existing stores retain retired series columns. Explicit columns also
    # permit lazy projection of old snapshots without altering their tables.
    columns = ','.join(('snapshot_id', 'captured_epoch', 'valid', 'boot_id', 'daemon_started_at', *SERIES))
    connection.execute(f'INSERT OR IGNORE INTO metrics_history_samples ({columns}) VALUES ({placeholders})',
                       (row_id, utc(captured_at).timestamp(), int(snapshot is not None),
                        boot, started, *values))


def compact_snapshot(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Persist aggregates, never repeated receipt/evidence or route-label lists."""
    result = dict(snapshot)
    result.pop('launch_attempts', None)
    if isinstance(result.get('sources'), dict):
        result['sources'] = {key: value for key, value in result['sources'].items() if key != 'launch_attempts'}
    result['format_version'] = 3
    http = snapshot.get('http', {})
    result['http_route_label_count'] = snapshot.get('http_route_label_count', len(http) - int('__all__' in http))
    result['http'] = {'__all__': http['__all__']} if '__all__' in http else {}
    host = result['host_sessions'] = dict(snapshot.get('host_sessions', {}))
    for name, omitted in (('receipts', ('recent', 'next_cursor')),
                          ('residue', ('survivors',)), ('backend', ('evidence',))):
        host[name] = {key: value for key, value in host.get(name, {}).items() if key not in omitted}
    return result


def query(connection: sqlite3.Connection, since: str, until: str,
          buckets: int = MAX_BUCKETS) -> dict[str, Any]:
    start, end = utc(since), utc(until)
    if start >= end or not 1 <= buckets <= MAX_BUCKETS:
        raise ValueError('require since < until and 1..400 buckets')
    lower, upper = start.timestamp(), end.timestamp()
    width = (upper - lower) / buckets
    # Existing writers have always persisted UTC. The indexed TEXT range
    # selects legacy rows; their parsed instants enter the scalar UTC index.
    bounds = (start.isoformat(), end.isoformat())
    pending_sql = '''FROM metrics_snapshots s LEFT JOIN metrics_history_samples h
                     ON h.snapshot_id=s.id WHERE h.snapshot_id IS NULL
                     AND s.captured_at>=? AND s.captured_at<?'''
    rows = connection.execute('SELECT s.id,s.captured_at,s.snapshot_json ' + pending_sql +
                              ' ORDER BY s.captured_at,s.id LIMIT ?', (*bounds, BACKFILL_ROWS)).fetchall()
    for row in rows:
        try:
            snapshot = json.loads(row['snapshot_json'])
            if not isinstance(snapshot, dict):
                snapshot = None
        except (ValueError, TypeError):
            snapshot = None
        project(connection, row['id'], row['captured_at'], snapshot)
    connection.commit()
    pending = connection.execute('SELECT COUNT(*) ' + pending_sql, bounds).fetchone()[0]
    aggregates = ','.join(f'MAX({name}) AS {name}_max,AVG({name}) AS {name}_mean,'
                          f'COUNT({name}) AS {name}_n' for name in SERIES)
    # At most 400 rows leave SQLite regardless of retained sample population.
    grouped = connection.execute(f'''SELECT CAST((captured_epoch-?)/? AS INTEGER) AS bucket,
        SUM(valid) AS samples,COUNT(*)-SUM(valid) AS invalid,
        COUNT(DISTINCT CASE WHEN valid=1 THEN CAST(captured_epoch/60 AS INTEGER) END) AS slots,
        MIN(CASE WHEN valid=1 THEN captured_epoch END) AS first_at,
        MAX(CASE WHEN valid=1 THEN captured_epoch END) AS last_at,
        COUNT(DISTINCT boot_id) AS epochs,SUM(boot_id IS NULL) AS unknown_epochs,
        MIN(daemon_started_at) AS earliest_start,MAX(daemon_started_at) AS latest_start,
        MIN(CASE WHEN boot_id IS NOT NULL THEN printf('%020.6f',captured_epoch)||'|'||boot_id END) AS first_boot,
        MAX(CASE WHEN boot_id IS NOT NULL THEN printf('%020.6f',captured_epoch)||'|'||boot_id END) AS last_boot,
        {aggregates} FROM metrics_history_samples
        WHERE captured_epoch>=? AND captured_epoch<? GROUP BY bucket ORDER BY bucket''',
        (lower, width, lower, upper)).fetchall()
    series = {name: {'max': [None] * buckets, 'mean': [None] * buckets,
                     'samples': [0] * buckets} for name in SERIES}
    intervals = []
    for index in range(buckets):
        left, right = lower + index * width, lower + (index + 1) * width
        intervals.append({'since': datetime.fromtimestamp(left, timezone.utc).isoformat(),
                          'until': datetime.fromtimestamp(right, timezone.utc).isoformat(),
                          'samples': 0, 'observed_slots': 0, 'invalid_samples': 0,
                          'expected_slots': math.ceil(right / 60) - math.floor(left / 60),
                          'gap': True, 'restart': None})
    previous_boot = None
    for row in grouped:
        index = row['bucket']
        interval = intervals[index]
        first_boot = row['first_boot'].split('|', 1)[1] if row['first_boot'] else None
        last_boot = row['last_boot'].split('|', 1)[1] if row['last_boot'] else None
        interval.update(samples=row['samples'], observed_slots=row['slots'],
                        invalid_samples=row['invalid'], gap=not row['samples'],
                        restart={'epoch_count': row['epochs'],
                                 'unknown_samples': row['unknown_epochs'],
                                 'spans_restart': row['epochs'] > 1,
                                 'changed_since_previous': bool(previous_boot and first_boot and first_boot != previous_boot),
                                 'first_boot_id': first_boot, 'last_boot_id': last_boot,
                                 'earliest_daemon_started_at': row['earliest_start'],
                                 'latest_daemon_started_at': row['latest_start']})
        if last_boot:
            previous_boot = last_boot
        for name in SERIES:
            series[name]['max'][index] = row[name + '_max']
            series[name]['mean'][index] = row[name + '_mean']
            series[name]['samples'][index] = row[name + '_n']
    observed = sum(row['samples'] for row in grouped)
    invalid = sum(row['invalid'] for row in grouped)
    slots = connection.execute('''SELECT COUNT(*) AS n,MIN(slot) AS first,MAX(slot) AS last,
        MAX(slot-previous-1) AS widest FROM (
          SELECT slot,LAG(slot) OVER (ORDER BY slot) AS previous FROM (
            SELECT DISTINCT CAST(captured_epoch/60 AS INTEGER) AS slot
            FROM metrics_history_samples WHERE valid=1 AND captured_epoch>=? AND captured_epoch<?))''',
        (lower, upper)).fetchone()
    expected_slots = math.ceil(upper / 60) - math.floor(lower / 60)
    widest_missing = max(slots['widest'] or 0, (slots['first'] - math.floor(lower / 60)) if slots['n'] else expected_slots,
                         (math.ceil(upper / 60) - slots['last'] - 1) if slots['n'] else expected_slots)
    first = min((row['first_at'] for row in grouped if row['first_at'] is not None), default=None)
    last = max((row['last_at'] for row in grouped if row['last_at'] is not None), default=None)
    return {'mode': 'bucketed', 'definition_version': 1, 'since': start.isoformat(),
            'until': end.isoformat(), 'interval': '[since,until)', 'bucket_seconds': width,
            'buckets': intervals, 'series': series,
            'coverage': {'status': 'partial' if pending or invalid else 'observed' if observed else 'empty',
                         'legacy_rows_pending': pending, 'converted_this_request': len(rows),
                         'samples': observed, 'invalid_samples': invalid,
                         'earliest_observed_at': datetime.fromtimestamp(first, timezone.utc).isoformat() if first is not None else None,
                         'latest_observed_at': datetime.fromtimestamp(last, timezone.utc).isoformat() if last is not None else None,
                         'expected_slots': expected_slots, 'observed_slots': slots['n'],
                         'missing_slots': expected_slots - slots['n'], 'widest_missing_slots': widest_missing,
                         'cadence_seconds': 60, 'basis': 'sampled UTC minute slots; not uptime',
                         'gaps_may_include_unconverted_legacy': bool(pending)},
            'limitations': ['sampled peaks only', 'legacy epochs may be unknown',
                            'partial conversion maxima are lower bounds']}
