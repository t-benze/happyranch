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
from runtime.daemon.launch_attempts import LaunchAttemptCache, read_launch_attempts
from runtime.daemon.metrics import source_freshness
from runtime.daemon.metrics_store import MetricsStore
from runtime.daemon.routes.metrics import router
from runtime.daemon.state import DaemonState
from runtime.infrastructure import launch_attempt_audit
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


@pytest.fixture
def audit_db(tmp_path):
    path = tmp_path / 'audit.db'
    with sqlite3.connect(path) as connection:
        connection.executescript('''CREATE TABLE audit_log(id INTEGER PRIMARY KEY,task_id TEXT,agent TEXT,action TEXT,payload TEXT);
            CREATE INDEX idx_audit_action ON audit_log(action);
            CREATE TABLE task_results(id INTEGER PRIMARY KEY,task_id TEXT,agent TEXT,session_id TEXT,status TEXT,created_at TEXT);''')
        for index in range(53):
            payload = dict(attempt_id=f'{index:032x}', invocation_kind='task', logical_id='TASK-SYNTHETIC',
                           session_id='synthetic-session', observed_at='2026-01-01T00:00:00+00:00')
            for action in ('eligible', 'started') if index < 52 else ('eligible', 'failed_before_start'):
                connection.execute('INSERT INTO audit_log(task_id,agent,action,payload) VALUES (?,?,?,?)',
                    ('TASK-SYNTHETIC', 'worker', 'native_launch_attempt_' + action, json.dumps(payload)))
        connection.execute("INSERT INTO task_results VALUES(1,'TASK-SYNTHETIC','worker','synthetic-session','failed','2026-01-02T00:00:00+00:00')")
    return path


def test_launch_counts_source_clock_unknown_and_cache_invalidation(audit_db):
    result = read_launch_attempts(audit_db, 'synthetic', include_counts=True)
    assert result['source_available'] is True
    assert result['counts'] == dict(eligible=53, started=52, failed_before_start=1, unresolved=52, failure_after_start=52)
    assert all(item['state'] == 'unresolved' for item in result['post_start_failure_evidence']['items'])
    assert result['observed_at'] == '2026-01-01T00:00:00+00:00'
    cache = LaunchAttemptCache()
    key = (('synthetic', audit_db, 1),)
    assert cache.snapshot(key)['counts'] is None
    cache._worker.join(2)
    first = cache.snapshot(key)
    assert first['counts'] == result['counts']
    assert cache.snapshot(key)['observed_at'] == first['observed_at']
    assert source_freshness(first['observed_at'], datetime(2026, 11, 1, tzinfo=timezone.utc))['status'] == 'stale'
    assert cache.snapshot((('synthetic', audit_db, 2),))['counts'] is None
    cache._worker.join(2)
    assert read_launch_attempts(audit_db.parent / 'absent.db', 'synthetic', include_counts=True)['counts'] is None


@pytest.mark.asyncio
async def test_metrics_routes_pinned_pagination_raw_and_validation(store, audit_db, monkeypatch):
    # Full route stack, existing bearer dependency, synthetic token read only.
    monkeypatch.setattr('runtime.daemon.paths.read_token', lambda: 'synthetic-health-token')
    state = DaemonState.idle(Settings())
    original_store = state.metrics_store
    state.metrics_store = store
    state.orgs['synthetic'] = SimpleNamespace(slug='synthetic', db=SimpleNamespace(db_path=audit_db))
    app = FastAPI()
    app.state.daemon = state
    app.include_router(router, prefix='/api/v1')
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://synthetic') as client:
            assert (await client.get('/api/v1/metrics/launch-attempts', params={'org': 'synthetic'})).status_code == 401
            client.headers['Authorization'] = 'Bearer synthetic-health-token'
            store.append_snapshot('2026-11-01T00:00:00Z', sample(7))
            body = (await client.get('/api/v1/metrics/history', params={'since': '2026-11-01T00:00:00Z', 'until': '2026-11-02T00:00:00Z'})).json()
            assert body['mode'] == 'bucketed' and len(body['buckets']) == 400
            raw = (await client.get('/api/v1/metrics/history', params={'mode': 'raw'})).json()
            assert len(raw['snapshots']) == 1 and 'snapshot_json' in raw['snapshots'][0]
            for params in ({'buckets': 401}, {'since': '2026-11-02', 'until': '2026-11-01'},
                           {'since': '2026-11-02T00:00:00Z', 'until': '2026-11-01T00:00:00Z'}):
                assert (await client.get('/api/v1/metrics/history', params=params)).status_code == 422
            query = {'org': 'synthetic', 'kind': 'unresolved', 'since': '2025-12-31T00:00:00Z'}
            first = (await client.get('/api/v1/metrics/launch-attempts', params=query)).json()
            assert len(first['items']) == 50 and first['more_results_available'] is True
            assert first['observed_at'] == '2026-01-01T00:00:00+00:00'
            # New events above the pinned watermark do not evict that window.
            with sqlite3.connect(audit_db) as connection:
                connection.execute('INSERT INTO audit_log(task_id,agent,action,payload) '
                    'SELECT task_id,agent,action,payload FROM audit_log WHERE id=1')
            second = (await client.get('/api/v1/metrics/launch-attempts', params={**query, 'cursor': first['next_cursor']})).json()
            assert len(second['items']) == 2 and second['more_results_available'] is False
            assert not ({item['attempt_id'] for item in first['items']} & {item['attempt_id'] for item in second['items']})
            assert 'total' not in first and 'total' not in second
            assert (await client.get('/api/v1/metrics/launch-attempts', params={**query, 'kind': 'failed_before_start', 'cursor': first['next_cursor']})).status_code == 422
            assert (await client.get('/api/v1/metrics/receipts', params={'cursor': 'malformed'})).status_code == 422
            current = (await client.get('/api/v1/metrics')).json()
            assert current['launch_attempts']['counts'] is None
            state.metrics_registry.launch_attempts._worker.join(2)
            current = (await client.get('/api/v1/metrics')).json()
            assert current['launch_attempts']['counts']['eligible'] == 53
            assert current['sources']['launch_attempts']['status'] == 'stale'
            assert current['launch_attempts']['observed_at'] == first['observed_at']
            # Evict part of the pinned source, then the whole retained window.
            # Neither loss may masquerade as a complete empty/later page.
            for deletion in ('DELETE FROM audit_log WHERE id=(SELECT MIN(id) FROM audit_log)',
                             'DELETE FROM audit_log'):
                with sqlite3.connect(audit_db) as connection:
                    connection.execute(deletion)
                expired = await client.get('/api/v1/metrics/launch-attempts',
                    params={**query, 'cursor': first['next_cursor']})
                assert expired.status_code == 409
            state.metrics_store = None
            assert (await client.get('/api/v1/metrics/history')).status_code == 503
    finally:
        state.orgs.clear()
        original_store.close()
        state.direct_connect_authority_store.close()


@pytest.mark.asyncio
@pytest.mark.parametrize('event_clock', ['empty', 'dated', 'unknown'])
async def test_launch_writer_counter_source_time(audit_db, monkeypatch, event_clock):
    monkeypatch.setattr('runtime.daemon.paths.read_token', lambda: 'synthetic-health-token')
    if event_clock == 'empty':
        with sqlite3.connect(audit_db) as connection:
            connection.execute('DELETE FROM audit_log')
    elif event_clock == 'unknown':
        with sqlite3.connect(audit_db) as connection:
            connection.execute("UPDATE audit_log SET payload=json_remove(payload,'$.observed_at')")
    state = DaemonState.idle(Settings())
    state.orgs['synthetic'] = SimpleNamespace(slug='synthetic', db=SimpleNamespace(db_path=audit_db))
    app = FastAPI()
    app.state.daemon = state
    app.include_router(router, prefix='/api/v1')
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://synthetic',
                headers={'Authorization': 'Bearer synthetic-health-token'}) as client:
            await client.get('/api/v1/metrics')
            state.metrics_registry.launch_attempts._worker.join(2)
            initial = (await client.get('/api/v1/metrics')).json()
            assert initial['launch_attempts']['source_available'] is True
            assert (initial['sources']['launch_attempts']['status'] == 'missing') == (event_clock == 'unknown')
            before = launch_attempt_audit.WRITER.not_measured
            started = datetime.now(timezone.utc)
            def failing_sink(action, payload):
                raise RuntimeError('synthetic audit sink failure')
            launch_attempt_audit.WRITER.submit(failing_sink, 'native_launch_attempt_eligible',
                                               {'attempt_id': '0' * 32})
            deadline = time.monotonic() + 2
            while launch_attempt_audit.WRITER.not_measured == before:
                assert time.monotonic() < deadline
                time.sleep(.005)
            body = (await client.get('/api/v1/metrics')).json()
            launch = body['launch_attempts']
            assert launch['not_measured'] == before + 1
            stamp = launch['not_measured_observed_at']
            assert started <= datetime.fromisoformat(stamp) <= datetime.now(timezone.utc)
            if event_clock == 'dated':
                assert launch['observed_at'] == '2026-01-01T00:00:00+00:00'
                assert body['sources']['launch_attempts']['status'] == 'stale'
            elif event_clock == 'empty':
                assert launch['counts'] == dict.fromkeys(launch['counts'], 0)
                assert launch['observed_at'] == stamp
                assert body['sources']['launch_attempts']['status'] == 'fresh'
            else:
                assert launch['counts']['eligible'] == 53
                assert launch['observed_at'] is None
                assert body['sources']['launch_attempts']['status'] == 'missing'
            # Repeating the request and refreshing the audit cache cannot
            # renew either the writer's counter evidence or old event clocks.
            state.metrics_registry.launch_attempts._last_attempt = float('-inf')
            await client.get('/api/v1/metrics')
            state.metrics_registry.launch_attempts._worker.join(2)
            again = (await client.get('/api/v1/metrics')).json()['launch_attempts']
            assert again['observed_at'] == launch['observed_at']
            assert again['not_measured_observed_at'] == stamp
    finally:
        state.orgs.clear()
        state.metrics_store.close()
        state.direct_connect_authority_store.close()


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
