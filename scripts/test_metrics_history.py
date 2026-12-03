"""Disposable SQLite/ASGI Health observations, outside retired unit/integration suites."""
from __future__ import annotations

import json
import hashlib
import os
import shutil
import sqlite3
import subprocess
import sys
import threading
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

BASE_SHA = '3a53667c49946c7600c08f013afe0fa8badf9a3d'
START = datetime(2026, 10, 1, tzinfo=timezone.utc)


def base_operation(path: Path, action: dict) -> None:
    """Sequential old-writer reuse, in a fresh process with pinned real owners."""
    source = path.parent / 'base-source'
    source.mkdir(exist_ok=True)
    for name in ('metrics_history', 'metrics_store'):
        target = source / f'{name}.py'
        if not target.exists():
            target.write_bytes(subprocess.check_output(['git', 'show', f'{BASE_SHA}:runtime/daemon/{name}.py']))
    code = '''import importlib.util,json,sys
from pathlib import Path
import runtime.daemon
source=Path(sys.argv[1])
for name in ('metrics_history','metrics_store'):
    full='runtime.daemon.'+name
    spec=importlib.util.spec_from_file_location(full,source/(name+'.py'))
    module=importlib.util.module_from_spec(spec)
    sys.modules[full]=module
    setattr(runtime.daemon,name,module)
    spec.loader.exec_module(module)
store=module.MetricsStore(sys.argv[2])
action=json.load(sys.stdin)
try:
    for stamp,payload in action.get('append',[]): store.append_snapshot(stamp,payload)
    if 'history' in action:
        since,until=action['history']
        for _ in range(action.get('reads',1)): store.history(since,until)
    if 'prune' in action: store.prune(action['prune'])
finally: store.close()
'''
    subprocess.run([sys.executable, '-c', code, str(source), str(path)], input=json.dumps(action),
                   check=True, capture_output=True, text=True)


def legacy_uptime_database(path: Path, values: list, *, preconvert: bool = True,
                           minutes: list[int] | None = None) -> tuple[str, str]:
    base_operation(path, {})
    minutes = minutes if minutes is not None else list(range(len(values)))
    with sqlite3.connect(path) as connection:
        for minute, value in zip(minutes, values, strict=True):
            payload = {'tasks': {'pending_and_in_flight': 17}}
            if isinstance(value, dict):
                payload.update(value)
            elif value != 'absent':
                payload['uptime_seconds'] = value
            encoded = value if value in ('broken-json', '[]') else json.dumps(payload)
            connection.execute('INSERT INTO metrics_snapshots(captured_at,snapshot_json) VALUES (?,?)',
                               ((START + timedelta(minutes=minute)).isoformat(), encoded))
    since = (START + timedelta(minutes=min(minutes))).isoformat()
    until = (START + timedelta(minutes=max(minutes) + 1)).isoformat()
    if preconvert:
        base_operation(path, {'history': [since, until], 'reads': (len(values) + 255) // 256})
    return since, until


def source_digest(store: MetricsStore) -> str:
    digest = hashlib.sha256()
    for row in store._conn.execute('SELECT id,captured_at,snapshot_json FROM metrics_snapshots ORDER BY id'):
        digest.update(json.dumps(tuple(row)).encode())
    return digest.hexdigest()


def inferred_buckets(body: dict) -> list[int]:
    return [i for i, bucket in enumerate(body['buckets'])
            if bucket['restart'] and bucket['restart'].get('inferred_from_uptime')]


def settle(store: MetricsStore, since: str, until: str, buckets: int = 400) -> tuple[dict, list[dict]]:
    reads = []
    for _ in range(512):
        body = store.history(since, until, buckets)
        reads.append(body['coverage'])
        assert body['coverage']['legacy_json_rows_examined'] <= 256
        if not body['coverage']['restart_evidence_pending'] and not body['coverage']['legacy_rows_pending']:
            return body, reads
    raise AssertionError('bounded evidence fill failed to converge')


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
    assert store._conn.execute('SELECT COUNT(*) FROM metrics_uptime_evidence').fetchone()[0] == 1
    assert store._conn.execute('SELECT host_active FROM metrics_history_samples').fetchone()[0] is None
    with pytest.raises(ValueError, match='16 KiB'):
        store.append_snapshot('2026-11-01T00:01:00Z', dict(sample(2), unexpected='x' * 17000))
    assert store.row_count() == 1
    store.prune('2026-11-01T00:00:01+00:00')
    assert store.row_count() == 0
    assert store._conn.execute('SELECT COUNT(*) FROM metrics_history_samples').fetchone()[0] == 0
    assert store._conn.execute('SELECT COUNT(*) FROM metrics_uptime_evidence').fetchone()[0] == 0


def legacy_database(path: Path, count: int) -> tuple[str, str, int]:
    start = datetime(2026, 10, 1, tzinfo=timezone.utc)
    base_operation(path, {})
    connection = sqlite3.connect(path)
    legacy = dict(sample(17), legacy_padding='x' * 4100, uptime_seconds=10000)
    legacy.pop('boot_id')
    legacy.pop('daemon_started_at')
    encoded = json.dumps(legacy)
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
        connection.execute("UPDATE metrics_snapshots SET snapshot_json='broken-json' WHERE id=599")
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
        assert second._conn.execute('SELECT snapshot_json FROM metrics_snapshots WHERE id=599').fetchone()[0] == 'broken-json'
        assert second.row_count() == 600
    finally:
        second.close()


@pytest.mark.parametrize('preconvert', [False, True], ids=['unprojected', 'already-projected'])
@pytest.mark.parametrize('values,minutes,buckets,expected', [
    ([10000, 2], [0, 1], 1, [0]),  # R2 same bucket
    ([10000, 2], [0, 1], 2, [1]),  # R3 adjacent buckets
    ([10000, 2], [0, 10], 11, [10]),  # R4 actual gap
    ([10000, {'uptime_seconds': 2, 'boot_id': 'new'}], [0, 1], 2, [1]),  # R5 upgrade
    ([10000, {'uptime_seconds': 11000, 'boot_id': 'new'}], [0, 1], 2, []),
    ([10000, 0], [0, 1], 2, [1]),  # R7b zero is valid
    ([2, 2, 3], [0, 1, 2], 3, []),
    ([10000, 2], [1, 1], 1, [0]),  # R13 equal timestamps
    ([10000, 10060], [1, 0], 2, []),  # clock rollback, rising uptime
    ([10000, 2], [1, 0], 2, [0]),  # clock rollback, true drop
], ids=['same', 'adjacent', 'gap', 'upgrade-drop', 'upgrade-rising', 'zero', 'rising',
        'equal-time', 'rollback-rising', 'rollback-drop'])
def test_legacy_uptime_markers(tmp_path, preconvert, values, minutes, buckets, expected):
    path = tmp_path / 'uptime.db'
    since, until = legacy_uptime_database(path, values, preconvert=preconvert, minutes=minutes)
    store = MetricsStore(str(path))
    try:
        digest = source_digest(store)
        body = store.history(since, until, buckets)
        assert inferred_buckets(body) == expected, 'R2-R5/R7b/R13 legacy uptime marker placement'
        assert body['coverage']['restart_evidence_pending'] == 0
        assert source_digest(store) == digest
    finally:
        store.close()
    reopened = MetricsStore(str(path))
    try:
        assert inferred_buckets(reopened.history(since, until, buckets)) == expected
        assert reopened.history(since, until, buckets)['coverage']['legacy_json_rows_examined'] == 0
    finally:
        reopened.close()


@pytest.mark.parametrize('invalid', ['absent', None, 'text', True, -1, float('nan'),
                                    float('inf'), 'broken-json', '[]'])
@pytest.mark.parametrize('last,expected', [(2, [2]), (11000, [])])
def test_legacy_uptime_skips_examined_invalid(tmp_path, invalid, last, expected):
    # R7a: invalid rows are remembered and skipped, never substituted for zero.
    path = tmp_path / 'invalid.db'
    since, until = legacy_uptime_database(path, [10000, invalid, last])
    store = MetricsStore(str(path))
    try:
        body, _ = settle(store, since, until, 3)
        assert inferred_buckets(body) == expected
        assert body['coverage']['restart_evidence_unavailable'] == 1
        assert store.history(since, until, 3)['coverage']['legacy_json_rows_examined'] == 0
    finally:
        store.close()


@pytest.mark.parametrize('values,unknown', [(['absent', None, True, 2], 3), (['absent', None, True, None], 4)])
def test_legacy_uptime_unknown_endpoints_and_explicit_precedence(tmp_path, values, unknown):
    path = tmp_path / 'unknown.db'
    since, until = legacy_uptime_database(path, values)
    store = MetricsStore(str(path))
    try:
        body, _ = settle(store, since, until, 4)
        assert inferred_buckets(body) == []
        assert body['coverage']['restart_evidence_unavailable'] == unknown
        store.append_snapshot(until, {'boot_id': 'a', 'uptime_seconds': 1})
        store.append_snapshot((START + timedelta(minutes=5)).isoformat(), {'boot_id': 'b', 'uptime_seconds': 0})
        body = store.history(since, (START + timedelta(minutes=6)).isoformat(), 1)
        assert body['buckets'][0]['restart']['spans_restart'] is True  # R6 remains explicit in the UI
        assert body['buckets'][0]['restart']['inferred_from_uptime'] is (unknown == 3)
    finally:
        store.close()


def test_restart_range_predecessor_budget_and_retention(tmp_path):
    # R11: 300 invalid predecessors cannot become an invented zero/drop.
    path = tmp_path / 'predecessor.db'
    since, until = legacy_uptime_database(path, [10000] + [None] * 300 + [2, 3, 0])
    since = (START + timedelta(minutes=301)).isoformat()
    until = (START + timedelta(minutes=303)).isoformat()
    store = MetricsStore(str(path))
    try:
        body = store.history(since, until, 2)
        assert body['coverage']['restart_evidence_pending'] > 0
        assert body['coverage']['legacy_json_rows_examined'] == 256
        assert inferred_buckets(body) == []
        body, _ = settle(store, since, until, 2)
        assert inferred_buckets(body) == [0]
        assert body['coverage']['samples'] == 2 and body['coverage']['observed_slots'] == 2
        assert inferred_buckets(store.history(since, until, 1)) == [0]
        empty = store.history('2027-01-01T00:00:00Z', '2027-01-02T00:00:00Z')
        assert empty['coverage']['status'] == 'empty' and empty['coverage']['legacy_json_rows_examined'] == 0
        store.prune(since)
        assert inferred_buckets(store.history(since, until, 2)) == []
        assert store._conn.execute('SELECT COUNT(*) FROM metrics_uptime_evidence e LEFT JOIN metrics_snapshots s '
                                   'ON s.id=e.snapshot_id WHERE s.id IS NULL').fetchone()[0] == 0
    finally:
        store.close()


@pytest.mark.parametrize('middle,expected', [(1, [1]), (None, [301])])
def test_sparse_restart_evidence_never_moves_marker(tmp_path, middle, expected):
    # R12: sparse A/B evidence arises from real candidate -> old -> candidate writes.
    path = tmp_path / 'sparse.db'
    since, _ = legacy_uptime_database(path, [10000])
    store = MetricsStore(str(path))
    store.history(since, (START + timedelta(minutes=1)).isoformat(), 1)
    store.close()
    base_operation(path, {'append': [((START + timedelta(minutes=i)).isoformat(),
                                    {'uptime_seconds': middle if i == 1 else None}) for i in range(1, 301)]})
    store = MetricsStore(str(path))
    try:
        store.append_snapshot((START + timedelta(minutes=301)).isoformat(), {'uptime_seconds': 2})
        until = (START + timedelta(minutes=302)).isoformat()
        digest = source_digest(store)
        body = store.history(since, until, 302)
        assert body['coverage']['restart_evidence_pending'] > 0
        assert inferred_buckets(body) == [], 'R12 no marker across unresolved intervening captures'
        body, _ = settle(store, since, until, 302)
        assert inferred_buckets(body) == expected
        assert source_digest(store) == digest
        assert inferred_buckets(store.history(since, until, 302)) == expected
    finally:
        store.close()


def test_restart_older_writer_reuse_and_boot_pair_authority(tmp_path, monkeypatch):
    # R14: old appends include projected rows earlier than a previous time frontier.
    path = tmp_path / 'reuse.db'
    since, until = legacy_uptime_database(path, list(range(10000, 10600)))
    store = MetricsStore(str(path))
    first = store.history(since, until)
    assert first['coverage']['restart_evidence_pending'] > 0
    store.close()
    base_operation(path, {'append': [((START + timedelta(minutes=590)).isoformat(), {'uptime_seconds': 2})],
                          'history': [since, until], 'prune': (START + timedelta(minutes=5)).isoformat()})
    store = MetricsStore(str(path))
    try:
        body, _ = settle(store, since, until)
        assert inferred_buckets(body) == [393]  # ID 601 is recorded at minute 590 / 1.5-min bucket.
        store.prune(since)
        assert store._conn.execute('SELECT COUNT(*) FROM metrics_uptime_evidence e WHERE NOT EXISTS '
                                   '(SELECT 1 FROM metrics_snapshots s WHERE s.id=e.snapshot_id)').fetchone()[0] == 0
    finally:
        store.close()
    known = tmp_path / 'known.db'
    base_operation(known, {'append': [((START + timedelta(minutes=i)).isoformat(), sample(1, 'a' if i < 300 else 'b'))
                                     for i in range(600)]})
    from runtime.daemon import metrics_history
    parsed = []
    loads = json.loads
    monkeypatch.setattr(metrics_history.json, 'loads', lambda value: (parsed.append(value), loads(value))[1])
    store = MetricsStore(str(known))
    try:
        # All selected pairs are boot/boot; do not read their old JSON or call them pending.
        body = store.history((START + timedelta(minutes=1)).isoformat(), until)
        assert body['coverage']['legacy_json_rows_examined'] == 0
        assert body['coverage']['restart_evidence_pending'] == 0
        assert parsed == [], 'boot/boot pairs and startup must not parse old JSON'
        assert any(b['restart'] and (b['restart']['spans_restart'] or b['restart']['changed_since_previous']) for b in body['buckets'])
    finally:
        store.close()


def test_restart_concurrent_fill_append_and_prune(tmp_path, monkeypatch):
    # R15a: shared shipping RLock, real SQL and transactions, bounded thread joins.
    from runtime.daemon import metrics_history
    path = tmp_path / 'concurrent.db'
    since, until = legacy_uptime_database(path, list(range(10000, 10400)) + list(range(200)))
    store = MetricsStore(str(path))
    parsed = []
    parsed_by_thread = {}
    loads = json.loads

    def observe_load(value):
        parsed.append(value)
        parsed_by_thread.setdefault(threading.get_ident(), []).append(value)
        return loads(value)

    monkeypatch.setattr(metrics_history.json, 'loads', observe_load)
    barrier = threading.Barrier(4)
    errors, responses = [], []

    def operation(action):
        try:
            barrier.wait(3)
            value = action()
            if isinstance(value, dict):
                responses.append(value)
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=operation, args=(action,)) for action in (
        lambda: store.history(since, until),
        lambda: store.history((START + timedelta(minutes=10)).isoformat(), until),
        lambda: store.append_snapshot(until, {'uptime_seconds': 200}),
        lambda: store.prune((START + timedelta(minutes=10)).isoformat()),
    )]
    try:
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(10)
            assert not thread.is_alive()
        assert not errors, errors
        assert len(responses) == 2
        assert len(parsed_by_thread) == 2
        assert all(len(values) <= 256 for values in parsed_by_thread.values()), 'independent per-caller JSON read budget'
        assert all(r['coverage']['legacy_json_rows_examined'] <= 256 for r in responses)
        assert all(r['coverage']['restart_evidence_pending'] > 0 for r in responses)
        body, _ = settle(store, since, until)
        assert inferred_buckets(body) == [266]
        assert len(parsed) == len(set(parsed)), 'committed examined rows must not be parsed again by competing reads'
        assert store._conn.execute('SELECT uptime_seconds FROM metrics_uptime_evidence ORDER BY snapshot_id DESC LIMIT 1').fetchone()[0] == 200
    finally:
        store.close()
    store = MetricsStore(str(path))
    try:
        assert inferred_buckets(store.history(since, until)) == [266]
    finally:
        store.close()


def test_restart_evidence_failure_rolls_back_fill_and_append(tmp_path):
    # R15b: fail a real side write after an earlier row has been projected.
    path = tmp_path / 'rollback.db'
    since, until = legacy_uptime_database(path, [10000, 2, 3], preconvert=False)
    store = MetricsStore(str(path))
    try:
        digest = source_digest(store)
        store._conn.execute("CREATE TRIGGER fail_evidence BEFORE INSERT ON metrics_uptime_evidence WHEN NEW.snapshot_id=2 BEGIN SELECT RAISE(ABORT,'synthetic evidence failure'); END")
        with pytest.raises(sqlite3.IntegrityError, match='synthetic evidence failure'):
            store.history(since, until, 3)
        assert store._conn.execute('SELECT COUNT(*) FROM metrics_uptime_evidence').fetchone()[0] == 0
        assert store._conn.execute('SELECT COUNT(*) FROM metrics_history_samples').fetchone()[0] == 0
        assert source_digest(store) == digest
        store._conn.execute('DROP TRIGGER fail_evidence')
    finally:
        store.close()

    store = MetricsStore(str(path))
    try:
        body, _ = settle(store, since, until, 3)
        assert inferred_buckets(body) == [1]
        store._conn.execute("CREATE TRIGGER fail_append BEFORE INSERT ON metrics_uptime_evidence WHEN NEW.snapshot_id>3 BEGIN SELECT RAISE(ABORT,'synthetic append failure'); END")
        with pytest.raises(sqlite3.IntegrityError, match='synthetic append failure'):
            store.append_snapshot(until, {'uptime_seconds': 0})
        assert store.row_count() == 3
        assert store._conn.execute('SELECT COUNT(*) FROM metrics_history_samples').fetchone()[0] == 3
        store._conn.execute('DROP TRIGGER fail_append')
        store.append_snapshot(until, {'uptime_seconds': 0})
        assert inferred_buckets(store.history(since, (START + timedelta(minutes=4)).isoformat(), 4)) == [1, 3]
    finally:
        store.close()

def test_restart_selected_range_priority_and_progress(tmp_path):
    # R16: independent fresh evidence populations, fixed 30d minute fixture.
    path = tmp_path / 'range-template.db'
    values = [10000] + [i % 50 for i in range(43200)]
    since, until = legacy_uptime_database(path, values, minutes=list(range(-1, 43200)))
    for minutes, maximum_reads in ((60, 1), (1440, 6), (43200, 169)):
        selected_path = tmp_path / f'range-{minutes}.db'
        shutil.copyfile(path, selected_path)
        store = MetricsStore(str(selected_path))
        try:
            lower = (START + timedelta(minutes=43200 - minutes)).isoformat()
            body, reads = settle(store, lower, until)
            assert len(reads) <= maximum_reads, (minutes, len(reads))
            assert sum(r['legacy_json_rows_examined'] for r in reads) == minutes + 1
            assert body['coverage']['samples'] == minutes
            assert inferred_buckets(body), 'known in-range drops must survive range-scoped filling'
            assert store.history(lower, until)['coverage']['legacy_json_rows_examined'] == 0
            assert store._conn.execute('SELECT COUNT(*) FROM metrics_uptime_evidence').fetchone()[0] == minutes + 1
            if minutes == 43200:
                break
            # Unrelated older missing evidence does not keep this short view pending.
            store.append_snapshot(until, {'uptime_seconds': 50})
            advancing_until = (START + timedelta(minutes=43201)).isoformat()
            rolling = store.history(lower, advancing_until)
            assert rolling['coverage']['restart_evidence_pending'] == 0
        finally:
            store.close()
    # Switching long -> short -> long does not reset persisted progress.
    mixed = tmp_path / 'mixed-range.db'
    since, until = legacy_uptime_database(mixed, values, preconvert=False, minutes=list(range(-1, 43200)))
    base_operation(mixed, {'history': [since, until]})  # 256 old scalar rows; all evidence is missing.
    store = MetricsStore(str(mixed))
    try:
        partial = store.history(since, until)
        assert partial['coverage']['restart_evidence_pending'] > 0
        recent = (START + timedelta(minutes=43140)).isoformat()
        short = store.history(recent, until)
        assert short['coverage']['restart_evidence_pending'] == 0
        assert short['coverage']['legacy_rows_pending'] == 0
        resumed = store.history(since, until)
        assert resumed['coverage']['restart_evidence_pending'] < partial['coverage']['restart_evidence_pending']
        assert resumed['coverage']['restart_evidence_pending'] > 0
    finally:
        store.close()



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
            store.append_snapshot('2026-11-01T00:00:00Z', dict(sample(7), uptime_seconds=10000))
            store.append_snapshot('2026-11-01T00:01:00Z', {'uptime_seconds': 2})
            body = (await client.get('/api/v1/metrics/history', params={'since': '2026-11-01T00:00:00Z', 'until': '2026-11-02T00:00:00Z'})).json()
            assert body['mode'] == 'bucketed' and len(body['buckets']) == 400
            assert inferred_buckets(body) == [0]
            assert body['coverage']['restart_evidence_pending'] == 0
            assert len(JSONResponse(body).body) <= 1048576
            raw = (await client.get('/api/v1/metrics/history', params={'mode': 'raw'})).json()
            assert len(raw['snapshots']) == 2 and 'snapshot_json' in raw['snapshots'][0]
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


def test_history_legacy_cost(tmp_path, monkeypatch):
    # F8 replaces P1/P2: measure filling and settled distributions separately.
    count = int(os.environ.get('HEALTH_LEGACY_ROWS', '600'))
    free = shutil.disk_usage(tmp_path).free
    assert free >= count * 50_000 * 2 + 1024 ** 3, f'insufficient task scratch: {free} free bytes'
    path = tmp_path / 'cost.db'
    store = None
    try:
        since, until, _ = legacy_database(path, count)
        midpoint = (START + timedelta(minutes=count // 2)).isoformat()
        base_operation(path, {'history': [since, midpoint], 'reads': (count // 2 + 255) // 256})
        started = time.perf_counter()
        store = MetricsStore(str(path))
        startup_ms = (time.perf_counter() - started) * 1000
        assert store._conn.execute('SELECT COUNT(*) FROM metrics_uptime_evidence').fetchone()[0] == 0
        before = source_digest(store)
        minimum, maximum, payload_bytes = store._conn.execute(
            'SELECT MIN(length(CAST(snapshot_json AS BLOB))),MAX(length(CAST(snapshot_json AS BLOB))),'
            'SUM(length(CAST(snapshot_json AS BLOB))) FROM metrics_snapshots').fetchone()
        converted = store._conn.execute('SELECT COUNT(*) FROM metrics_history_samples').fetchone()[0]
        filling, settled = [], []
        load_before = os.getloadavg()
        from runtime.daemon import metrics_history
        parsed = [0]
        loads = json.loads

        def observe_load(value):
            parsed[0] += 1
            return loads(value)

        monkeypatch.setattr(metrics_history.json, 'loads', observe_load)

        def measure():
            started = time.perf_counter()
            parsed_before = parsed[0]
            body = store.history(since, until)
            size = len(JSONResponse(body).body)
            elapsed = (time.perf_counter() - started) * 1000
            coverage = body['coverage']
            record = dict(ms=elapsed, bytes=size, examined=parsed[0]-parsed_before,
                          reported_examined=coverage['legacy_json_rows_examined'],
                          pending=coverage['restart_evidence_pending'], scalar_pending=coverage['legacy_rows_pending'])
            assert record['examined'] == record['reported_examined']
            assert record['examined'] <= 256
            assert all(len(item['max']) <= 400 for item in body['series'].values())
            return body, record

        for _ in range((count + 255) // 256 + 1):
            body, record = measure()
            filling.append(record)  # Includes first AND final filling requests, serialization included.
            if not record['pending'] and not record['scalar_pending']:
                break
        else:
            raise AssertionError('cost fixture evidence did not settle within the shared read budget')
        for _ in range(100):
            body, record = measure()
            settled.append(record)
            assert record['examined'] == 0

        def distribution(records):
            ordered = sorted(record['ms'] for record in records)
            index = (len(ordered) - 1) * .95
            lower = int(index)
            p95 = ordered[lower] + (ordered[min(lower + 1, len(ordered) - 1)] - ordered[lower]) * (index - lower)
            max_bytes = max(record['bytes'] for record in records)
            return dict(requests=len(records), p95_ms=p95, max_ms=max(ordered), max_bytes=max_bytes,
                        time_target='PASS' if p95 <= 500 else 'MISS',
                        size_target='PASS' if max_bytes <= 1048576 else 'MISS', records=records)

        result = dict(rows=count, source_sha=BASE_SHA, python=sys.version, sqlite=sqlite3.sqlite_version,
                      min_row_bytes=minimum, max_row_bytes=maximum, payload_bytes=payload_bytes,
                      preconverted_rows=converted, unconverted_rows=count-converted, startup_ms=startup_ms,
                      free_disk_before=free, db_bytes=path.stat().st_size, load_before=load_before,
                      load_after=os.getloadavg(), filling=distribution(filling), settled=distribution(settled),
                      includes_serialization=True, cache='cold evidence/projection; warm OS page cache',
                      p95_definition='linear interpolation at (n-1)*0.95', buckets=400, series=len(body['series']))
        destination = os.environ.get('HEALTH_COST_REPORT')
        if destination:
            Path(destination).write_text(json.dumps(result, indent=2) + '\n')
        print('HEALTH HISTORY COST', json.dumps(result, sort_keys=True))
        assert source_digest(store) == before
        assert body['coverage']['samples'] == count
        assert result['filling']['p95_ms'] <= 500 and result['settled']['p95_ms'] <= 500, result
        assert max(result['filling']['max_bytes'], result['settled']['max_bytes']) <= 1048576, result
    finally:
        if store is not None:
            store.close()
        # Only this disposable cost fixture and its own SQLite sidecars.
        for suffix in ('', '-wal', '-shm'):
            Path(str(path) + suffix).unlink(missing_ok=True)
