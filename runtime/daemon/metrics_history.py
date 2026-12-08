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
    # Presence means examined, even for unusable uptime. No watermark: older
    # writers may append already-projected rows at any recorded timestamp.
    connection.execute('''CREATE TABLE IF NOT EXISTS metrics_uptime_evidence (
        snapshot_id INTEGER PRIMARY KEY, uptime_seconds REAL)''')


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
    uptime = snapshot.get('uptime_seconds') if snapshot else None
    if type(uptime) not in (int, float) or not math.isfinite(uptime) or uptime < 0:
        uptime = None
    connection.execute('INSERT OR IGNORE INTO metrics_uptime_evidence VALUES (?,?)', (row_id, uptime))


def restart_evidence(connection: sqlite3.Connection, bounds: tuple[str, str],
                     lower: float, width: float) -> tuple[set[int], int, int, int, int]:
    """Fill the selected view first and prove capture adjacency before marking.

    Read only small metadata from the covering source index. Source joins exclude
    evidence orphaned by older writers. JSON is read at most once per examined
    row, sharing BACKFILL_ROWS with scalar conversion and predecessor work.
    Caller owns the store lock AND transaction (including failed partial fills).
    """
    rows = [dict(row) for row in connection.execute('''
        SELECT s.id,s.captured_at,h.snapshot_id AS projected,h.boot_id,
               e.snapshot_id AS examined,e.uptime_seconds
        FROM metrics_snapshots s INDEXED BY idx_metrics_snapshots_captured
        LEFT JOIN metrics_history_samples h ON h.snapshot_id=s.id
        LEFT JOIN metrics_uptime_evidence e ON e.snapshot_id=s.id ORDER BY s.id''')]
    selected = [i for i, row in enumerate(rows) if bounds[0] <= row['captured_at'] < bounds[1]]
    read_count = converted = 0

    def fill(index: int, encoded: str | None = None) -> bool:
        nonlocal read_count, converted
        row = rows[index]
        if read_count >= BACKFILL_ROWS:
            return False
        if encoded is None:
            encoded = connection.execute('SELECT snapshot_json FROM metrics_snapshots WHERE id=?',
                                         (row['id'],)).fetchone()[0]
        try:
            snapshot = json.loads(encoded)
            if not isinstance(snapshot, dict):
                snapshot = None
        except (ValueError, TypeError):
            snapshot = None
        project(connection, row['id'], row['captured_at'], snapshot)
        read_count += 1
        converted += int(row['projected'] is None)
        row.update(connection.execute('''SELECT h.snapshot_id AS projected,h.boot_id,
            e.snapshot_id AS examined,e.uptime_seconds FROM metrics_history_samples h
            JOIN metrics_uptime_evidence e ON e.snapshot_id=h.snapshot_id WHERE h.snapshot_id=?''',
                                      (row['id'],)).fetchone())
        return True

    def known_pair(index: int) -> bool:
        return bool(index and rows[index]['boot_id'] and rows[index - 1]['boot_id'])

    # Prioritize newest selected captures. A known boot/boot pair needs neither
    # uptime JSON nor pending evidence. A neighbouring legacy comparison may
    # still need that boot row as its predecessor.
    needed = [i for i in reversed(selected)
              if rows[i]['projected'] is None or (rows[i]['examined'] is None and not known_pair(i))]
    batch = needed[:BACKFILL_ROWS]
    if batch:
        by_id = {rows[i]['id']: i for i in batch}
        placeholders = ','.join('?' for _ in batch)
        payloads = connection.execute(f'''SELECT id,snapshot_json FROM metrics_snapshots
            WHERE id IN ({placeholders}) ORDER BY id DESC''', tuple(by_id)).fetchall()
        for payload in payloads:
            fill(by_id[payload['id']], payload['snapshot_json'])

    # Path compression skips examined unusable rows without quadratic walks.
    # Unexamined rows are barriers, never silently skipped to a sparse pair.
    skipped: dict[int, int] = {}

    def predecessor(index: int) -> int:
        path = []
        while index >= 0 and rows[index]['examined'] is not None and rows[index]['uptime_seconds'] is None:
            path.append(index)
            index = skipped.get(index, index - 1)
        for visited in path:
            skipped[visited] = index
        return index

    pending: set[int] = set()
    markers: set[int] = set()
    for index in reversed(selected):
        row = rows[index]
        if known_pair(index):
            continue
        if row['examined'] is None and not fill(index):
            pending.add(row['id'])
            continue
        if row['uptime_seconds'] is None:
            continue
        before = predecessor(index - 1)
        while before >= 0 and rows[before]['examined'] is None:
            if not fill(before):
                pending.add(rows[before]['id'])
                break
            before = predecessor(before)
        if before >= 0 and rows[before]['examined'] is not None:
            if row['uptime_seconds'] < rows[before]['uptime_seconds']:
                markers.add(int((utc(row['captured_at']).timestamp() - lower) / width))
    unavailable = sum(not rows[i]['boot_id'] and rows[i]['examined'] is not None
                      and rows[i]['uptime_seconds'] is None for i in selected)
    return markers, len(pending), unavailable, read_count, converted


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
    # Stability notices and identified scope blocks are live diagnostics, never history.
    host.pop('stability_notices', None)
    for name, omitted in (('receipts', ('recent', 'next_cursor')),
                          ('residue', ('survivors', 'scope_blocks')), ('backend', ('evidence',))):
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
    inferred, restart_pending, restart_unknown, examined, converted = restart_evidence(connection, bounds, lower, width)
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
                                 'inferred_from_uptime': index in inferred,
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
            'coverage': {'status': 'partial' if pending or restart_pending or invalid else 'observed' if observed else 'empty',
                         'legacy_rows_pending': pending, 'converted_this_request': converted,
                         'restart_evidence_pending': restart_pending,
                         'restart_evidence_unavailable': restart_unknown,
                         'legacy_json_rows_examined': examined,
                         'samples': observed, 'invalid_samples': invalid,
                         'earliest_observed_at': datetime.fromtimestamp(first, timezone.utc).isoformat() if first is not None else None,
                         'latest_observed_at': datetime.fromtimestamp(last, timezone.utc).isoformat() if last is not None else None,
                         'expected_slots': expected_slots, 'observed_slots': slots['n'],
                         'missing_slots': expected_slots - slots['n'], 'widest_missing_slots': widest_missing,
                         'cadence_seconds': 60, 'basis': 'sampled UTC minute slots; not uptime',
                         'gaps_may_include_unconverted_legacy': bool(pending)},
            'limitations': ['sampled peaks only', 'legacy epochs may be unknown',
                            'uptime drops compare retained capture IDs; inferred bucket is not an exact time or event count',
                            'partial conversion maxima are lower bounds']}
