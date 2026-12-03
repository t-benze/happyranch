"""Disposable SQLite/ASGI Health observations, outside retired unit/integration suites."""
from __future__ import annotations

import json
import os
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from starlette.responses import JSONResponse

from runtime.config import Settings
from runtime.daemon.host_session_store import HostSessionStore
from runtime.daemon.metrics_store import MetricsStore
from runtime.daemon.routes.metrics import router
from runtime.daemon.state import DaemonState
from runtime.platform.session_backend import CleanupStatus, Receipt


@pytest.fixture
def store(tmp_path):
    value = MetricsStore(str(tmp_path / 'metrics.db'))
    yield value
    value.close()


def sample(value: int, boot: str = 'boot-a') -> dict:
    return {'boot_id': boot, 'daemon_started_at': '2026-11-01T00:00:00+00:00',
            'tasks': {'pending_and_in_flight': value}, 'jobs_in_flight': 0,
            'host_sessions': {'receipts': {'published_total': 64, 'recent': [{'detail': 'x' * 700}] * 64}},
            'http': {'__all__': {'count': 1, 'max': .1}, 'GET /synthetic': {'count': 1}}}


def test_history_peaks_gaps_restart_dst_and_half_open_bounds(store):
    # New York's fall-back repeats 01:30, but these instants are an hour apart.
    store.append_snapshot('2026-11-01T01:30:00-04:00', sample(2))
    store.append_snapshot('2026-11-01T05:45:00Z', dict(sample(99, 'boot-b'), daemon_started_at='2026-11-01T05:40:00+00:00'))
    store.append_snapshot('2026-11-01T01:30:00-05:00', dict(sample(4, 'boot-c'), daemon_started_at='2026-11-01T06:29:00+00:00'))
    store.append_snapshot('2026-11-01T08:30:00Z', sample(1000, 'boot-b'))
    body = store.history('2026-11-01T01:30:00-04:00', '2026-11-01T03:30:00-05:00', 3)
    assert body['since'] == '2026-11-01T05:30:00+00:00'
    assert body['until'] == '2026-11-01T08:30:00+00:00'
    assert body['bucket_seconds'] == 3600
    assert body['series']['tasks']['max'] == [99, 4, None]
    assert body['series']['tasks']['mean'] == [50.5, 4, None]
    assert body['series']['jobs']['max'] == [0, 0, None]
    assert [bucket['gap'] for bucket in body['buckets']] == [False, False, True]
    assert body['buckets'][0]['restart']['spans_restart'] is True
    assert body['buckets'][0]['restart']['first_boot_id'] == 'boot-a'
    assert body['buckets'][0]['restart']['last_boot_id'] == 'boot-b'
    assert body['buckets'][0]['restart']['latest_daemon_started_at'] == '2026-11-01T05:40:00+00:00'
    assert body['buckets'][1]['restart']['changed_since_previous'] is True
    assert body['coverage']['samples'] == 3  # upper boundary is excluded
    assert body['coverage']['expected_slots'] == 180
    assert body['coverage']['observed_slots'] == 3
    assert body['coverage']['missing_slots'] == 177
    assert body['coverage']['widest_missing_slots'] == 119


def test_aggregate_persistence_and_atomic_size_limit(store):
    original = sample(1)
    original['sources'] = {'host_admission': {'status': 'unavailable'}}
    original['host_sessions']['admission'] = {'active': 0}
    store.append_snapshot('2026-11-01T00:00:00Z', original)
    row = store.query()[0]
    payload = json.loads(row['snapshot_json'])
    assert payload['tasks'] == {'pending_and_in_flight': 1}
    assert payload['host_sessions']['receipts']['published_total'] == 64
    assert payload['http']['__all__'] == {'count': 1, 'max': .1}
    assert payload['format_version'] == 3
    assert len(row['snapshot_json'].encode()) <= 16384
    assert 'recent' not in payload['host_sessions']['receipts']
    assert list(payload['http']) == ['__all__']
    assert store._conn.execute('SELECT tasks FROM metrics_history_samples').fetchone()[0] == 1
    assert store._conn.execute('SELECT host_active FROM metrics_history_samples').fetchone()[0] is None
    with pytest.raises(ValueError, match='16 KiB'):
        store.append_snapshot('2026-11-01T00:01:00Z', dict(sample(2), unexpected='x' * 17000))
    assert store.row_count() == 1
    store.prune('2026-11-01T00:00:01+00:00')
    assert store.row_count() == 0
    assert store._conn.execute('SELECT COUNT(*) FROM metrics_history_samples').fetchone()[0] == 0


def legacy_database(path: Path, count: int) -> tuple[str, str, int]:
    start = datetime(2026, 10, 1, tzinfo=timezone.utc)
    connection = sqlite3.connect(path)
    connection.execute('CREATE TABLE metrics_snapshots(id INTEGER PRIMARY KEY AUTOINCREMENT,captured_at TEXT NOT NULL,snapshot_json TEXT NOT NULL)')
    connection.execute('CREATE INDEX idx_metrics_snapshots_captured ON metrics_snapshots(captured_at)')
    encoded = json.dumps(dict(sample(17), legacy_padding='x' * 2700))
    # 64 realistic repeated receipt summaries dominate these old ~48KiB rows.
    connection.executemany('INSERT INTO metrics_snapshots(captured_at,snapshot_json) VALUES (?,?)',
        (((start + timedelta(minutes=index)).isoformat(), encoded) for index in range(count)))
    connection.commit()
    connection.close()
    return start.isoformat(), (start + timedelta(minutes=count)).isoformat(), len(encoded.encode())


def test_migration_lazy_idempotent_invalid_and_legacy_unchanged(tmp_path):
    path = tmp_path / 'legacy.db'
    since, until, _ = legacy_database(path, 600)
    with sqlite3.connect(path) as connection:
        connection.execute("UPDATE metrics_snapshots SET snapshot_json='broken-json' WHERE id=2")
    first = MetricsStore(str(path))
    assert first._conn.execute('SELECT COUNT(*) FROM metrics_history_samples').fetchone()[0] == 0
    body = first.history(since, until, 400)
    assert body['coverage']['converted_this_request'] == 256
    assert body['coverage']['legacy_rows_pending'] == 344
    assert body['coverage']['status'] == 'partial'
    assert body['coverage']['invalid_samples'] == 1
    assert body['coverage']['gaps_may_include_unconverted_legacy'] is True
    first.close()
    second = MetricsStore(str(path))
    try:
        second.history(since, until)
        body = second.history(since, until)
        assert body['coverage']['legacy_rows_pending'] == 0
        assert body['coverage']['samples'] == 599
        assert len(body['buckets']) == 400
        assert all(len(series['max']) <= 400 for series in body['series'].values())
        assert second._conn.execute('SELECT snapshot_json FROM metrics_snapshots WHERE id=2').fetchone()[0] == 'broken-json'
        assert second.row_count() == 600
    finally:
        second.close()


@pytest.mark.asyncio
async def test_receipt_page_publication_clock_and_eviction(monkeypatch):
    monkeypatch.setattr('runtime.daemon.paths.read_token', lambda: 'synthetic-health-token')
    store = HostSessionStore()
    receipt = Receipt(backend='synthetic', terminal_reason='success', cleanup_status=CleanupStatus.CLEAN,
                      cleanup_duration_seconds=0, quiescent=True, wall_time_seconds=1)
    for _ in range(64):
        store.publish(receipt)
    snapshot = store.snapshot()
    app = FastAPI()
    app.state.daemon = SimpleNamespace(host_session_store=store)
    app.include_router(router, prefix='/api/v1')
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://synthetic',
                                headers={'Authorization': 'Bearer synthetic-health-token'}) as client:
        first = (await client.get('/api/v1/metrics/receipts')).json()
        assert len(first['items']) == 50 and first['more_results_available'] is True
        assert store.snapshot()['observed_at'] == snapshot['observed_at']
        second = (await client.get('/api/v1/metrics/receipts', params={'cursor': first['next_cursor']})).json()
        assert len(second['items']) == 14 and second['more_results_available'] is False
        assert second['observed_at'] == first['observed_at']
        store.publish(receipt)
        assert (await client.get('/api/v1/metrics/receipts', params={'cursor': first['next_cursor']})).status_code == 409


@pytest.mark.asyncio
async def test_metrics_routes_raw_and_validation(store, monkeypatch):
    # Full route stack, existing bearer dependency, synthetic token read only.
    monkeypatch.setattr('runtime.daemon.paths.read_token', lambda: 'synthetic-health-token')
    state = DaemonState.idle(Settings())
    original_store = state.metrics_store
    state.metrics_store = store
    app = FastAPI()
    app.state.daemon = state
    app.include_router(router, prefix='/api/v1')
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://synthetic') as client:
            assert (await client.get('/api/v1/metrics/history')).status_code == 401
            client.headers['Authorization'] = 'Bearer synthetic-health-token'
            store.append_snapshot('2026-11-01T00:00:00Z', sample(7))
            body = (await client.get('/api/v1/metrics/history', params={'since': '2026-11-01T00:00:00Z', 'until': '2026-11-02T00:00:00Z'})).json()
            assert body['mode'] == 'bucketed' and len(body['buckets']) == 400
            raw = (await client.get('/api/v1/metrics/history', params={'mode': 'raw'})).json()
            assert len(raw['snapshots']) == 1 and 'snapshot_json' in raw['snapshots'][0]
            for params in ({'buckets': 401}, {'since': '2026-11-02', 'until': '2026-11-01'},
                           {'since': '2026-11-02T00:00:00Z', 'until': '2026-11-01T00:00:00Z'}):
                assert (await client.get('/api/v1/metrics/history', params=params)).status_code == 422
            assert (await client.get('/api/v1/metrics/receipts', params={'cursor': 'malformed'})).status_code == 422
            current = (await client.get('/api/v1/metrics')).json()
            assert 'launch_attempts' not in current
            assert 'launch_attempts' not in current['sources']
            assert not any(name.startswith('launch_') for name in body['series'])
            state.metrics_store = None
            assert (await client.get('/api/v1/metrics/history')).status_code == 503
    finally:
        state.orgs.clear()
        original_store.close()
        state.direct_connect_authority_store.close()


def test_upgrade_with_retired_projection_columns(tmp_path):
    path = tmp_path / 'upgrade.db'
    # Actual pre-removal CREATE TABLE shape, including the five retired columns.
    schema = 'CREATE TABLE metrics_history_samples (\n        snapshot_id INTEGER PRIMARY KEY, captured_epoch REAL NOT NULL,\n        valid INTEGER NOT NULL, boot_id TEXT, daemon_started_at TEXT, tasks REAL, tasks_internal_carrier REAL, tasks_executing REAL, tasks_parked_delegated REAL, tasks_human_waiting REAL, tasks_waiting_on_jobs REAL, tasks_waiting_control REAL, tasks_queued_eligible REAL, tasks_unknown REAL, jobs REAL, jobs_live REAL, jobs_unknown REAL, executor_sessions REAL, run_step_queue REAL, host_active REAL, host_cap REAL, host_queue REAL, host_oldest_wait_seconds REAL, receipts_published REAL, receipts_with_residue REAL, launch_eligible REAL, launch_started REAL, launch_failed_before_start REAL, launch_unresolved REAL, launch_failure_after_start REAL)'
    old = dict(sample(9), launch_attempts={'counts': {'eligible': 7}})
    old['sources'] = {'launch_attempts': {'status': 'fresh', 'observed_at': '2026-11-01T00:00:00Z'}}
    encoded = json.dumps(old)
    with sqlite3.connect(path) as connection:
        connection.execute(schema)
        connection.execute('CREATE TABLE metrics_snapshots(id INTEGER PRIMARY KEY AUTOINCREMENT,captured_at TEXT NOT NULL,snapshot_json TEXT NOT NULL)')
        connection.execute('INSERT INTO metrics_snapshots VALUES(1,?,?)', ('2026-11-01T00:00:00+00:00', encoded))
        connection.execute('INSERT INTO metrics_history_samples(snapshot_id,captured_epoch,valid,tasks,launch_eligible) VALUES(1,?,1,9,7)',
                           (datetime(2026, 11, 1, tzinfo=timezone.utc).timestamp(),))
        # An unprojected old row exercises lazy conversion too.
        connection.execute('INSERT INTO metrics_snapshots VALUES(2,?,?)', ('2026-11-01T00:01:00+00:00', encoded))
    value = MetricsStore(str(path))
    try:
        value.append_snapshot('2026-11-01T00:02:00Z', sample(11))
        history = value.history('2026-11-01T00:00:00Z', '2026-11-01T00:03:00Z', 3)
        assert history['series']['tasks']['max'] == [9, 9, 11]
        assert not any(name.startswith('launch_') for name in history['series'])
        assert len(value.query()) == 3
        assert value._conn.execute('SELECT snapshot_json FROM metrics_snapshots WHERE id=1').fetchone()[0] == encoded
        assert value._conn.execute('SELECT launch_eligible FROM metrics_history_samples WHERE snapshot_id=1').fetchone()[0] == 7
        assert value._conn.execute('SELECT launch_eligible FROM metrics_history_samples WHERE snapshot_id=3').fetchone()[0] is None
    finally:
        value.close()


@pytest.mark.asyncio
async def test_raw_history_omits_retired_fields_without_rewriting_store(store, monkeypatch):
    monkeypatch.setattr('runtime.daemon.paths.read_token', lambda: 'synthetic-health-token')
    legacy = dict(sample(8), launch_attempts={'counts': {'eligible': 7}})
    legacy['sources'] = {'tasks': {'status': 'fresh'}, 'launch_attempts': {'status': 'fresh'}}
    encoded = json.dumps(legacy)
    with store._conn:
        store._conn.execute('INSERT INTO metrics_snapshots(captured_at,snapshot_json) VALUES(?,?)',
                            ('2026-11-01T00:00:00+00:00', encoded))
    app = FastAPI()
    app.state.daemon = SimpleNamespace(metrics_store=store)
    app.include_router(router, prefix='/api/v1')
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://synthetic',
            headers={'Authorization': 'Bearer synthetic-health-token'}) as client:
        response = await client.get('/api/v1/metrics/history', params={'mode': 'raw'})
        assert response.status_code == 200
        raw = json.loads(response.json()['snapshots'][0]['snapshot_json'])
        assert 'launch_attempts' not in raw and 'launch_attempts' not in raw['sources']
        assert raw['tasks']['pending_and_in_flight'] == 8 and raw['sources']['tasks']['status'] == 'fresh'
    assert store.query()[0]['snapshot_json'] == encoded
    store.append_snapshot('2026-11-01T00:01:00Z', legacy)
    new = json.loads(store.query()[0]['snapshot_json'])
    assert 'launch_attempts' not in new and 'launch_attempts' not in new['sources']
    assert legacy['launch_attempts']['counts']['eligible'] == 7


def test_history_legacy_cost(tmp_path):
    count = int(os.environ.get('HEALTH_LEGACY_ROWS', '600'))
    path = tmp_path / 'cost.db'
    since, until, row_bytes = legacy_database(path, count)
    started = time.perf_counter()
    store = MetricsStore(str(path))
    startup_ms = (time.perf_counter() - started) * 1000
    try:
        started = time.perf_counter()
        cold = store.history(since, until)
        cold_ms = (time.perf_counter() - started) * 1000
        migration_times = [cold_ms]
        while cold['coverage']['legacy_rows_pending']:
            started = time.perf_counter()
            cold = store.history(since, until)
            migration_times.append((time.perf_counter() - started) * 1000)
        durations, sizes = [], []
        for _ in range(100):
            started = time.perf_counter()
            body = store.history(since, until)
            sizes.append(len(JSONResponse(body).body))
            durations.append((time.perf_counter() - started) * 1000)
        ordered = sorted(durations)
        p95 = ordered[94] * .95 + ordered[95] * .05
        result = dict(rows=count, legacy_row_bytes=row_bytes, legacy_payload_bytes=count * row_bytes,
                      db_bytes=path.stat().st_size, startup_ms=round(startup_ms, 3), cold_ms=round(cold_ms, 3),
                      migration_requests=len(migration_times), migration_max_ms=round(max(migration_times), 3),
                      history_p95_ms=round(p95, 3), response_bytes=max(sizes), measurements=100,
                      includes_serialization=True, buckets=400, series=len(body['series']),
                      history_target='PASS' if p95 <= 500 else 'MISS',
                      response_target='PASS' if max(sizes) <= 1048576 else 'MISS')
        print('HEALTH HISTORY COST', json.dumps(result, sort_keys=True))
        assert body['coverage']['samples'] == count
        assert all(max(value for value in item['max'] if value is not None) == 17
                   for name, item in body['series'].items() if name == 'tasks')
        assert p95 <= 500 and max(sizes) <= 1048576
    finally:
        store.close()
