#!/usr/bin/env bash
set -euo pipefail

repo_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$repo_root"
uv run --frozen --python 3.14 python - "$@" <<'PY'
import ast
import asyncio
import importlib.abc
import io
import json
import logging
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from types import SimpleNamespace
from unittest.mock import patch
from datetime import datetime, timedelta, timezone
from contextlib import ExitStack
import sqlite3


class ImportObservation(importlib.abc.MetaPathFinder):
    heavy_import_epoch = None

    def find_spec(self, fullname: str, path: object = None, target: object = None) -> None:
        if fullname == "uvicorn":
            self.heavy_import_epoch = time.time()


observer = ImportObservation()
sys.meta_path.insert(0, observer)
import runtime.daemon.__main__ as entry
import runtime.daemon as package
sys.meta_path.remove(observer)
assert hasattr(package, "_PROCESS_START_EPOCH"), "daemon has no pre-import process clock"
assert package._PROCESS_START_EPOCH <= observer.heavy_import_epoch
assert package._PROCESS_START_MONOTONIC <= time.monotonic()
print("PASS: process clocks precede heavy imports")

stream = io.StringIO()
handler = logging.StreamHandler(stream)
entry.logger.addHandler(handler)
entry.logger.setLevel(logging.INFO)

# P02: exercise the actual startup build without listeners, workers or providers.
# Observe workflow storage independently of the retired upgrade implementation.
from runtime.daemon.routes.orgs import _seed_skeleton
from runtime.daemon.org_state import OrgState
from runtime.infrastructure.database import Database
from runtime.infrastructure.workflow_schema import (
    initialize_complete_org_schema, initialize_fresh_org_database, install_sequential_schema,
    sequential_storage_inventory, _coding_org_identity, _schema_snapshot,
)
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.org_config import initialize_fresh_reviewer_agents
from runtime.platform.passthrough_backend import PassthroughBackend
from runtime.runtime import RuntimeDir


class NoStartupUpgrade(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname: str, path: object = None, target: object = None) -> None:
        if fullname == 'runtime.infrastructure.workflow_sequential_bootstrap':
            raise AssertionError('startup attempted retired workflow upgrade')


def workflow_snapshot(path: Path) -> tuple:
    with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as conn:
        objects = tuple(conn.execute("SELECT type,name,tbl_name,sql FROM sqlite_schema "
            "WHERE name LIKE 'workflow_%' ORDER BY type,name"))
        rows = {name: tuple(conn.execute('SELECT rowid,* FROM "' + name + '" ORDER BY rowid'))
                for kind, name, _, _ in objects if kind == 'table'}
        return objects, rows


for slug in ('bare', 'legacy', 'schemaone', 'current'):
    with tempfile.TemporaryDirectory(prefix='p02-no-upgrade-') as scratch:
        home = Path(scratch).resolve()
        runtime = RuntimeDir.init(home / 'runtime')
        (home / 'runtimes.yaml').write_text(json.dumps(dict(
            active=str(runtime.root), registered=[str(runtime.root)])))
        with ExitStack() as stack:
            stack.enter_context(patch.dict(os.environ, {'HAPPYRANCH_DAEMON_HOME': str(home)}))
            stack.enter_context(patch('runtime.platform.backend_factory.select_session_backend',
                                      return_value=PassthroughBackend()))
            root = runtime.orgs_dir / slug
            _seed_skeleton(root, from_example=None)
            db = (initialize_fresh_org_database(root / 'happyranch.db', expected_org_slug=slug)
                  if slug == 'current' else Database(root / 'happyranch.db'))
            try:
                if slug in ('legacy', 'schemaone'):
                    initialize_complete_org_schema(db, expected_org_slug=slug, layout='J')
                initialize_fresh_reviewer_agents(OrgPaths(root), db)
            finally:
                db.close()
            if slug != 'bare':
                # Normalize ordinary, retained startup extensions/registration.
                org = OrgState.load(slug=slug, root=root, settings=entry.Settings())
                if slug == 'schemaone':
                    with _schema_snapshot(org.db._conn):
                        identity = _coding_org_identity(org.db._conn, expected_org_slug=slug, expected_path=str(org.db.db_path))
                        inventory = sequential_storage_inventory(org.db._conn)
                    def offline() -> None:
                        assert _coding_org_identity(org.db._conn, expected_org_slug=slug, expected_path=str(org.db.db_path)) == identity
                    assert install_sequential_schema(org.db._conn, expected_org_slug=slug, expected_path=str(org.db.db_path),
                        source_identity=identity, source_inventory=inventory, offline_check=offline) == 'installed'
                org.close()
                if slug == 'schemaone':
                    org = OrgState.load(slug=slug, root=root, settings=entry.Settings())
                    org.close()
            before = workflow_snapshot(root / 'happyranch.db')
            guard = NoStartupUpgrade()
            sys.meta_path.insert(0, guard)
            state = None
            try:
                state = entry._build_state(entry.Settings())
                assert set(state.orgs) == (set() if slug == 'bare' else {slug}), state.broken_orgs
                assert set(state.broken_orgs) == ({slug} if slug == 'bare' else set()), state.broken_orgs
                assert workflow_snapshot(root / 'happyranch.db') == before, slug
                assert not (home / 'backups/workflow-sequential').exists()
                assert not list(home.rglob('hold.json'))
                print('PASS P02:', slug, 'real build; expected attachment/hold; workflow rows/schema unchanged; no upgrade/backup/hold')
            finally:
                sys.meta_path.remove(guard)
                if state is not None:
                    asyncio.run(state.close_all())

assert sys.argv[1:] in ([], ['--no-upgrade']), 'unknown startup-timing selection'
if sys.argv[1:] == ['--no-upgrade']:
    raise SystemExit(0)

from runtime.orchestrator.orchestrator import Orchestrator
from runtime.workflows import recovery

for org_slug in ('alpha', 'beta'):
    for failure in (None, 'coding', 'sequential'):
        stream.seek(0)
        stream.truncate()
        coding = SimpleNamespace()
        sequential = SimpleNamespace(org=SimpleNamespace(slug=org_slug))
        owner = SimpleNamespace(_slug=org_slug, _workflow_coding_dispatch=coding,
                                _workflow_sequential_dispatch=sequential)
        queue = object()
        calls = []

        def rediscover(dispatcher, *, queue, sequential=False):
            kind = 'sequential' if sequential else 'coding'
            calls.append((dispatcher, queue, sequential))
            if kind == failure:
                raise ValueError('synthetic reader refusal')

        totals = {phase: 0.0 for phase in entry._STARTUP_PHASES}
        totals.update(active=True, available=True)
        token = entry._STARTUP_PARTITION.set(totals)
        try:
            with patch.object(recovery, 'rediscover_returned', side_effect=rediscover), \
                    patch('runtime.orchestrator.orchestrator.logger'):
                Orchestrator._rediscover_returned(owner, queue=queue)
        finally:
            entry._STARTUP_PARTITION.reset(token)
        assert calls == [(coding, queue, False), (sequential, queue, True)], calls
        lines = stream.getvalue().splitlines()
        for kind in ('coding', 'sequential'):
            outcome = 'incomplete' if kind == failure else 'complete'
            prefix = f'startup_timing phase=org_rediscover_{kind} outcome={outcome} seconds='
            matching = [line for line in lines if line.startswith(prefix)]
            assert len(matching) == 1, (org_slug, failure, lines)
            seconds, suffix = matching[0][len(prefix):].split(' ', 1)
            assert float(seconds) >= 0 and suffix == f'org={org_slug}', matching
        assert len(lines) == 2, lines
        assert all(totals[phase] == 0.0 for phase in entry._STARTUP_PHASES), totals
        print('PASS: per-org rediscovery timing, original queue/order/error handling:', org_slug, failure)

app = SimpleNamespace(state=SimpleNamespace(daemon=SimpleNamespace(
    _cleanup_diagnostics=None, _thread_release_service=None,
    metrics_store=None, _metrics_serving=False,
)))


async def listener_return(server: entry.uvicorn.Server, sockets: object = None) -> None:
    # Isolate ASGI/listeners only; the shipping serving timing/logger runs.
    server.started = True
    server.lifespan = SimpleNamespace(should_exit=False)


cases = {
    "present": str(package._PROCESS_START_EPOCH - 2.5),
    "absent": None,
    "malformed": "not-a-timestamp",
    "empty": "",
    "nan": "nan",
    "infinite": "inf",
    "negative": "-1",
    "future": str(package._PROCESS_START_EPOCH + 60),
}
for name, value in cases.items():
    stream.seek(0)
    stream.truncate()
    with patch.dict(os.environ):
        os.environ.pop("HAPPYRANCH_LAUNCHER_START_EPOCH", None)
        if value is not None:
            os.environ["HAPPYRANCH_LAUNCHER_START_EPOCH"] = value
        spans = entry._startup_pre_backend(package._PROCESS_START_MONOTONIC + 4)
    assert spans["imports"] == 4.0, (name, spans)
    expected_launcher = 2.5 if name == "present" else None
    assert spans["launcher"] == expected_launcher, (name, spans)
    expected_outcome = "complete" if name == "present" else "unavailable"
    assert f"startup_timing phase=launcher outcome={expected_outcome} seconds={expected_launcher}" in stream.getvalue()
    assert "startup_timing phase=imports outcome=complete seconds=4.0" in stream.getvalue()

    totals = dict(zip(entry._STARTUP_PHASES, (1.0, 2.0, 0.5, 0.25)))
    totals.update(active=True, serving=False, available=True, **spans)
    token = entry._STARTUP_PARTITION.set(totals)
    server = entry._DiagnosticServer(entry.uvicorn.Config(app), app, startup_origin=40.0)
    try:
        with patch.object(entry.uvicorn.Server, "startup", listener_return), patch.object(entry, "_startup_clock", return_value=50.0):
            asyncio.run(server.startup())
    finally:
        entry._STARTUP_PARTITION.reset(token)
    lines = stream.getvalue().splitlines()
    assert "startup_timing phase=normal_startup outcome=serving seconds=10.0" in lines
    partition_line = next(line for line in lines if line.startswith("startup_partition outcome=serving seconds="))
    partition = ast.literal_eval(partition_line.split("seconds=", 1)[1])
    assert {key: partition[key] for key in (*entry._STARTUP_PHASES, "remaining_startup")} == {
        "org_load": 1.0, "authority_discovery": 2.0, "authority_exact": 0.5,
        "thread_recovery": 0.25, "remaining_startup": 6.25,
    }, (name, partition)
    assert partition["launcher"] == expected_launcher
    assert partition["imports"] == 4.0
    assert partition["launcher_to_serving"] == (16.5 if name == "present" else None)
    print(f"PASS: {name} launcher input; additive logs/partition; backend unchanged")
    if name == "present":
        print(f"Controlled-clock helper output: {partition_line}")

# Drive the real persistence/composer/store through the actual server endpoint.
# Only ASGI/listener creation is isolated; no daemon or worker is started.
from runtime.daemon.metrics_store import maybe_persist_metrics_snapshot
from runtime.daemon.routes.metrics import metrics, metrics_history
from runtime.models import JobInterpreter, JobRecord, JobStatus
state = entry.DaemonState.idle(entry.Settings())
metrics_app = SimpleNamespace(state=SimpleNamespace(daemon=state))
request = SimpleNamespace(app=metrics_app)
metrics_failures = []
def metrics_expect(condition, case):
    print('METRICS', case, 'PASS' if condition else 'FAIL')
    if not condition:
        metrics_failures.append(case)

async def snapshot_startup():
    now = datetime.now(timezone.utc)
    maybe_persist_metrics_snapshot(state, now)
    metrics_expect(state.metrics_store.row_count() == 0 and state._last_metrics_snapshot_at == 0,
                   'no-pre-serving-write')
    # Live route composes its own content; history supports an empty store.
    assert metrics(request)['tasks']['pending_and_in_flight'] == 0
    metrics_expect(metrics_history(request, since=None, until=None, limit=500, mode='raw')['snapshots'] == [],
                   'pre-serving-history-empty')
    refused = entry._DiagnosticServer(entry.uvicorn.Config(metrics_app), metrics_app)
    refused.should_exit = True
    with patch.object(entry.uvicorn.Server, 'startup', listener_return):
        await refused.startup()
    await asyncio.sleep(0)
    metrics_expect(state.metrics_store.row_count() == 0, 'incomplete-startup-keeps-persistence-dormant')
    server = entry._DiagnosticServer(entry.uvicorn.Config(metrics_app), metrics_app)
    with patch.object(entry.uvicorn.Server, 'startup', listener_return):
        await server.startup()
    metrics_expect(state.metrics_store.row_count() == 0, 'first-write-scheduled-after-startup-return')
    await asyncio.sleep(0)
    metrics_expect(state.metrics_store.row_count() == 1, 'first-write-after-serving')
    # Freeze source/composition clocks while comparing the two real consumers.
    cache = state.metrics_registry.job_liveness
    if cache._worker is not None:
        cache._worker.join(timeout=2)
        assert not cache._worker.is_alive()
    with patch('time.monotonic', return_value=state._last_metrics_snapshot_at + 56), \
            patch.object(cache, '_last_attempt', state._last_metrics_snapshot_at + 56), \
            patch('runtime.daemon.metrics.datetime', wraps=datetime) as registry_clock, \
            patch('runtime.daemon.metrics_store.datetime', wraps=datetime) as compose_clock, \
            patch('runtime.daemon.host_session_store.datetime', wraps=datetime) as host_clock:
        registry_clock.now.return_value = compose_clock.now.return_value = host_clock.now.return_value = now
        expected = metrics(request)
        maybe_persist_metrics_snapshot(state, now)
        rows = state.metrics_store.query(limit=500)
        assert len(rows) == 2
        persisted = json.loads(max(rows, key=lambda r: r['id'])['snapshot_json'])
        assert persisted['format_version'] == 3
        for field in ('tasks', 'jobs_in_flight', 'executor_sessions_active', 'run_step_queue_depth',
                      'boot_id', 'daemon_started_at', 'loops', 'sources', 'launch_attempts'):
            assert persisted[field] == expected[field], field
        assert 'recent' not in persisted['host_sessions']['receipts']
        assert 'survivors' not in persisted['host_sessions']['residue']
        assert persisted['http'] == ({'__all__': expected['http']['__all__']} if '__all__' in expected['http'] else {})
        assert type(expected['jobs_in_flight']) is int and expected['jobs_in_flight'] == 134, expected
        print('METRICS persisted aggregates/live exact-running-jobs=134 aggregate-parity PASS')
        maybe_persist_metrics_snapshot(state, now)
        assert state.metrics_store.row_count() == 2, '55-second throttle changed'
    print('METRICS unchanged-composer-and-throttle PASS')

try:
    assert metrics(request)['jobs_in_flight'] == 0
    with tempfile.TemporaryDirectory(prefix='metrics-job-count-') as scratch, ExitStack() as jobs:
        from runtime.daemon.job_fence_observation import JobFenceObservation
        # No observation of this machine: only the native fence seam is synthetic.
        jobs.enter_context(patch('runtime.daemon.job_liveness.observe_job_fences',
                                 return_value=JobFenceObservation()))
        running_total = 0
        for slug, running in (('alpha', 73), ('beta', 61)):
            db = Database(Path(scratch) / slug / 'happyranch.db')
            jobs.callback(db.close)
            for status in JobStatus:
                for i in range(running if status == JobStatus.RUNNING else 2):
                    db.insert_job(JobRecord(id=f'JOB-{status}-{i}', task_id='TASK-001',
                        agent_name='worker', title='Synthetic metrics population', rationale='',
                        script_text='true', interpreter=JobInterpreter.BASH, status=status,
                        created_at='2026-11-30T00:00:00Z'))
            state.orgs[slug] = SimpleNamespace(slug=slug, root=Path(scratch) / slug, db=db,
                sessions=SimpleNamespace(count_active=lambda: 0, iter_active=lambda: []))
            running_total += running
            actual = metrics(request)['jobs_in_flight']
            print(f'METRICS exact-running-jobs orgs={len(state.orgs)} expected={running_total} actual={actual}')
            assert type(actual) is int and actual == running_total, (slug, actual, running_total)
            for statuses, expected in ((None, running + 8), ('running', running), ('pending', 2),
                    (['running', 'pending'], running + 2), (['running', 'running'], running),
                    ([], 0), ('missing', 0), ('', 0)):
                assert db.count_jobs_db(status=statuses) == expected, (slug, statuses, expected)
            with sqlite3.connect(db.db_path) as independent:
                sql_count = independent.execute("SELECT COUNT(*) FROM jobs WHERE status='running'").fetchone()[0]
            helper_count = db.count_jobs_db(status='running')
            assert helper_count == sql_count == running, (slug, helper_count, sql_count, running)
            print(f'RECONCILE {slug}: count_jobs_db={helper_count} SQL_COUNT={sql_count} seeded_running={running} '
                  f'seeded_nonrunning=8 list_default={len(db.list_jobs_db(status="running"))} PASS')
        # Each case exercises the served dict, not only an internal helper.
        from runtime.daemon.metrics import MetricsRegistry
        import runtime.daemon.metrics_store as metrics_module

        def source_clocks():
            fixed = datetime(2026, 11, 30, tzinfo=timezone.utc)
            registry = state.metrics_registry
            with patch('runtime.daemon.metrics.datetime', wraps=datetime) as clock:
                clock.now.return_value = fixed
                registry.record_http_latency('GET /synthetic/{id}', .012)
                registry.record_loop_tick('dream_scheduler', 60, 200)
            with patch.object(metrics_module, 'datetime', wraps=datetime) as clock:
                clock.now.return_value = fixed
                before = metrics(request)
                clock.now.return_value = fixed + timedelta(seconds=45)
                assert metrics(request)['sources']['http']['status'] == 'fresh'
                clock.now.return_value = fixed + timedelta(seconds=200)
                after = metrics(request)
            assert after['as_of'] != before['as_of']
            assert after['sources']['http']['status'] == 'stale'
            for source in ('http', 'loops'):
                assert after['sources'][source]['observed_at'] == before['sources'][source]['observed_at']
            assert after['loops'] == before['loops']
            assert after['sources']['tasks']['observed_at'] != before['sources']['tasks']['observed_at']
            prior = after['sources']['jobs']['observed_at']
            db = state.orgs['alpha'].db
            with patch.object(db, 'count_jobs_db', side_effect=sqlite3.OperationalError('synthetic refusal')):
                failed = metrics(request)
            assert failed['jobs_in_flight'] is None
            assert failed['sources']['jobs'] == dict(status='unavailable', observed_at=prior)
            assert failed['tasks']['pending_and_in_flight'] == 0
            assert metrics(request)['jobs_in_flight'] == 134

        def loop_boundaries():
            registry = state.metrics_registry
            last = '2026-11-30T00:00:00+00:00'
            # Long work changes threshold from 180 to 460 seconds.
            registry._loops['dream_scheduler'] = dict(last_tick_iso=last,
                interval_seconds=60, last_duration_seconds=200)
            registry._loops['run_step_worker'] = dict(last_tick_iso=last,
                interval_seconds=0, last_duration_seconds=10000)
            for age, late in ((460, False), (460.001, True)):
                with patch.object(metrics_module, 'datetime', wraps=datetime) as clock:
                    clock.now.return_value = datetime.fromisoformat(last) + timedelta(seconds=age)
                    body = metrics(request)
                assert ('dream_scheduler' in body['loop_health']['late']) == late
                assert ('dream_scheduler' in body['loop_health']['healthy']) != late
                assert body['loop_health']['expected']['dream_scheduler']['late_after_seconds'] == 460
                assert body['loop_health']['expected']['thread_breaker_scheduler']['status'] == 'unknown'
                assert body['loop_health']['expected']['shared_artifacts_scheduler']['status'] == 'unknown'
                assert body['loop_health']['expected']['disk_sweeper']['status'] == 'unknown'
                assert body['loop_health']['expected']['dashboard_projection']['status'] == 'unknown'
                assert 'run_step_worker' not in body['loop_health']['late']
                assert body['loop_health']['expected']['run_step_worker']['status'] == 'not_periodic'

        def boot_epochs():
            body = metrics(request)
            assert datetime.fromisoformat(body['daemon_started_at']).tzinfo is not None
            import uuid
            uuid.UUID(body['boot_id'])
            state.metrics_registry = MetricsRegistry()
            try:
                same_process = metrics(request)
                assert same_process['sources']['http']['status'] == 'missing'
                assert same_process['sources']['loops']['status'] == 'missing'
                assert same_process['boot_id'] == body['boot_id']
                assert same_process['daemon_started_at'] == body['daemon_started_at']
                other = subprocess.check_output([sys.executable, '-c',
                    'from runtime.daemon.metrics import MetricsRegistry; import json; '
                    'print(json.dumps(MetricsRegistry().snapshot()))'], text=True)
                assert json.loads(other)['boot_id'] != body['boot_id']
            finally:
                state.metrics_registry = registry_for_cases

        def host_sources():
            from runtime.daemon.host_session_store import compose_host_sessions_block
            before = metrics(request)
            assert before['sources']['host_admission']['status'] == 'unavailable'
            live = dict(backend=dict(probed_at=time.monotonic()-120), admission=dict(active=3), residue={})
            state.host_supervisor = SimpleNamespace(health_snapshot=lambda: live)
            try:
                first = metrics(request)
                second = metrics(request)
                assert first['sources']['backend_probe']['status'] == 'stale'
                assert first['sources']['backend_probe']['observed_at'] == second['sources']['backend_probe']['observed_at']
                assert first['sources']['host_admission']['status'] == 'fresh'
                assert set(compose_host_sessions_block(state, public=True)) == {
                    'wired', 'backend', 'admission', 'residue', 'receipts'}
                prior = second['sources']['host_admission']['observed_at']
                with patch.object(state.host_supervisor, 'health_snapshot', side_effect=RuntimeError('synthetic')):
                    failed = metrics(request)
                assert failed['sources']['host_admission'] == dict(status='unavailable', observed_at=prior)
            finally:
                state.host_supervisor = None

        registry_for_cases = state.metrics_registry
        for case in (source_clocks, loop_boundaries, boot_epochs, host_sources):
            try:
                case()
                metrics_expect(True, case.__name__)
            except (AssertionError, KeyError) as exc:
                print('REGRESSION', case.__name__, type(exc).__name__, str(exc))
                metrics_expect(False, case.__name__)
        asyncio.run(snapshot_startup())

        def persistence_outcomes():
            first = metrics(request)
            assert first['persistence']['last_success_at'] is not None
            previous = first['persistence']['last_success_at']
            # Only collection stops; the live route keeps answering.
            state._metrics_serving = False
            with patch.object(metrics_module, 'datetime', wraps=datetime) as clock:
                clock.now.return_value = datetime.fromisoformat(previous) + timedelta(seconds=180)
                assert metrics(request)['persistence']['status'] == 'fresh'
                clock.now.return_value += timedelta(microseconds=1)
                body = metrics(request)
                assert body['persistence']['status'] == 'stale'
                assert body['persistence']['last_success_at'] == previous
                maybe_persist_metrics_snapshot(state, clock.now.return_value)
                assert metrics(request)['persistence']['last_success_at'] == previous
            state._metrics_serving = True
            state._last_metrics_snapshot_at = 0
            count = first['persistence']['failures_total']
            with patch.object(state.metrics_store, 'append_snapshot', side_effect=sqlite3.OperationalError('synthetic')):
                for attempt in range(2):
                    maybe_persist_metrics_snapshot(state, datetime.now(timezone.utc))
                    body = metrics(request)
                    assert body['persistence']['failures_total'] == count + attempt + 1
                    assert body['persistence']['last_success_at'] == previous
                    assert body['persistence']['status'] == 'unavailable'
            maybe_persist_metrics_snapshot(state, datetime.now(timezone.utc))
            recovered = metrics(request)['persistence']
            assert recovered['status'] == 'fresh' and recovered['failures_total'] == count + 2
            assert recovered['last_success_at'] != previous
            state._last_metrics_snapshot_at = 0
            with patch.object(state.metrics_store, 'prune', side_effect=sqlite3.OperationalError('synthetic')):
                maybe_persist_metrics_snapshot(state, datetime.now(timezone.utc))
            assert metrics(request)['persistence']['failures_total'] == count + 3
            with patch.object(state, 'metrics_store', None):
                assert metrics(request)['persistence']['status'] == 'unavailable'
            assert MetricsRegistry().persistence_status(datetime.now(timezone.utc), available=True)['status'] == 'missing'

        try:
            persistence_outcomes()
            metrics_expect(True, 'persistence_outcomes')
        except (AssertionError, KeyError) as exc:
            print('REGRESSION persistence_outcomes', type(exc).__name__, str(exc))
            metrics_expect(False, 'persistence_outcomes')

        # AC-H09/H11: observe the served projection, with independent SQLite totals.
        def exclusive_workload_states() -> None:
            from runtime.models import TaskRecord
            from runtime.daemon.sessions import SessionTracker
            from runtime.infrastructure.task_pause_controls import PAUSE_SCHEMA_SQL
            with tempfile.TemporaryDirectory(prefix='health-states-') as case_root:
                db = Database(Path(case_root) / 'happyranch.db')
                tracker = SessionTracker()
                original = dict(state.orgs)
                try:
                    state.orgs.clear()
                    state.orgs['states'] = SimpleNamespace(slug='states', root=Path(case_root), db=db, sessions=tracker)
                    cases = [
                        ('TASK-1', 'pending', None, None, 'internal_carrier'),
                        ('TASK-2', 'in_progress', None, None, 'executing'),
                        ('TASK-3', 'in_progress', 'delegated', None, 'parked_delegated'),
                        ('TASK-4', 'escalated', None, None, 'human_waiting'),
                        ('TASK-5', 'in_progress', 'blocked_on_job', None, 'waiting_on_jobs'),
                        ('TASK-6', 'pending', None, None, 'queued_eligible'),
                        ('TASK-7', 'in_progress', None, None, 'unknown'),
                        ('TASK-8', 'in_progress', 'delegated', None, 'unknown'),
                        ('TASK-9', 'pending', None, None, 'waiting_control'),
                        ('TASK-10', 'pending', None, 'TASK-9', 'waiting_control'),
                        ('TASK-SEQ-fake', 'in_progress', None, None, 'unknown'),
                        ('TASK-11', 'pending', None, None, 'unknown'),
                        ('TASK-12', 'in_progress', None, None, 'unknown'),
                        ('TASK-13', 'pending', None, 'TASK-missing', 'unknown'),
                        ('TASK-14', 'completed', None, None, None),
                        ('TASK-15', 'pending', None, None, 'internal_carrier'),
                        ('TASK-16', 'in_progress', None, None, 'internal_carrier'),
                        ('TASK-17', 'pending', None, 'TASK-18', 'unknown'),
                        ('TASK-18', 'pending', None, 'TASK-17', 'unknown'),
                        ('TASK-19', 'in_progress', None, None, 'unknown'),
                    ]
                    for tid, status, block, parent, _ in cases:
                        db.insert_task(TaskRecord(id=tid, brief='Synthetic', status=status,
                            block_kind=block, parent_task_id=parent, assigned_agent='worker'))
                    # Synthetic read-model tables, using the production Pause DDL.
                    db._conn.execute('CREATE TABLE workflow_task_ownership (task_id TEXT PRIMARY KEY, kind TEXT)')
                    db._conn.executemany('INSERT INTO workflow_task_ownership VALUES (?,?)',
                        [(tid, 'seq_carrier' if tid == 'TASK-1' else 'coding_carrier' if tid == 'TASK-16' else 'legacy')
                         for tid, *_ in cases if tid not in ('TASK-11', 'TASK-15', 'TASK-SEQ-fake')])
                    db._conn.execute('CREATE TABLE workflow_seq_runs (carrier_task_id TEXT PRIMARY KEY)')
                    db._conn.execute("INSERT INTO workflow_seq_runs VALUES ('TASK-15')")
                    db._conn.execute(PAUSE_SCHEMA_SQL)
                    db._conn.execute("INSERT INTO task_pause_controls VALUES ('TASK-9',1,1,1,NULL,NULL,'now','synthetic',NULL,'[]')")
                    for tid in ('TASK-2', 'TASK-8', 'TASK-12', 'TASK-SEQ-fake', 'TASK-19'):
                        db._conn.execute('UPDATE tasks SET current_session_id=? WHERE id=?', ('session-'+tid, tid))
                        tracker.set_active(tid, 'worker', 'wrong' if tid == 'TASK-12' else 'session-'+tid)
                    tracker.set_pid('TASK-2', 'worker', 'session-TASK-2', 100)
                    db._conn.commit()
                    body = metrics(request)
                    expected = {key: sum(row[4] == key for row in cases) for key in
                        ('internal_carrier','executing','parked_delegated','human_waiting',
                         'waiting_on_jobs','queued_eligible','waiting_control','unknown')}
                    projected = body['tasks'].get('states')
                    assert projected == expected, ('served exclusive task states', projected, expected)
                    with sqlite3.connect(db.db_path) as other:
                        total = other.execute("SELECT COUNT(*) FROM tasks WHERE status IN ('pending','in_progress','escalated')").fetchone()[0]
                    assert sum(projected.values()) == total == body['tasks']['pending_and_in_flight']
                    assert body['tasks']['reconciliation_delta'] == 0
                    assert body['tasks']['conflicting'] == 2
                    print('RECONCILE TASK STATES', projected, 'sum=', sum(projected.values()), 'SELECT_COUNT=', total)
                    # A real carrier with a current session is contradictory, not executing.
                    tracker.set_active('TASK-1', 'worker', 'carrier-session')
                    assert metrics(request)['tasks']['states']['internal_carrier'] == 2
                    assert metrics(request)['tasks']['conflicting'] == 3
                finally:
                    state.orgs.clear()
                    state.orgs.update(original)
                    db.close()

        try:
            exclusive_workload_states()
            metrics_expect(True, 'exclusive_workload_states')
        except AssertionError as exc:
            print('REGRESSION exclusive_workload_states', str(exc))
            metrics_expect(False, 'exclusive_workload_states')

        def cached_job_states() -> None:
            from threading import Event
            from runtime.daemon.job_fence_observation import JobFenceObservation, JobFenceHolder
            from runtime.daemon.job_liveness import JobLivenessCache
            import runtime.daemon.job_liveness as liveness
            with tempfile.TemporaryDirectory(prefix='health-job-cache-') as case_root:
                db = Database(Path(case_root) / 'happyranch.db')
                original, old_registry = dict(state.orgs), state.metrics_registry
                release, started = Event(), Event()
                clock, calls = [1000.0], []
                def observed(home: Path, root: Path, ids: list[str], *, deadline: float) -> JobFenceObservation:
                    calls.append((root, ids, deadline))
                    if len(calls) == 2:
                        started.set()
                        assert release.wait(2), 'synthetic observation not released'
                    return JobFenceObservation(status='observed', holders=[
                        JobFenceHolder(job_id='JOB-0', pid=100, pgid=100, age_seconds=1),
                        JobFenceHolder(job_id='JOB-1', pid=101, pgid=101, age_seconds=1)], exhausted_jobs=['JOB-1'])
                def finish() -> None:
                    worker = state.metrics_registry.job_liveness._worker
                    if worker is not None:
                        worker.join(timeout=2)
                        assert not worker.is_alive(), 'bounded observation worker did not finish'
                def read() -> dict:
                    body = metrics(request)
                    assert isinstance(body.get('jobs_liveness'), dict), 'served job liveness projection missing'
                    assert body['jobs_liveness']['population'] == body['jobs_in_flight'] == 73
                    return body['jobs_liveness']
                try:
                    for n in range(73):
                        db.insert_job(JobRecord(id=f'JOB-{n}', task_id='TASK-1', agent_name='worker',
                            title='Synthetic', rationale='', script_text='true', interpreter=JobInterpreter.BASH,
                            status=JobStatus.RUNNING, created_at='2026-11-30T00:00:00Z'))
                    state.orgs.clear()
                    state.orgs['jobs'] = SimpleNamespace(slug='jobs', root=Path(case_root), db=db,
                        sessions=SimpleNamespace(count_active=lambda: 0, iter_active=lambda: []))
                    state.metrics_registry = MetricsRegistry()
                    with patch.object(liveness.time, 'monotonic', side_effect=lambda: clock[0]), \
                            patch.object(liveness, 'observe_job_fences', side_effect=observed):
                        cold = read()
                        assert cold['counts'] == {'live': 0, 'unknown': 73} and cold['observed_at'] is None
                        finish()
                        fresh = read()
                        assert fresh['counts'] == {'live': 1, 'unknown': 72}, fresh
                        assert fresh['unknown_reasons'] == {'conflicting_evidence': 1, 'no_current_holder': 71}
                        assert fresh['coverage'] == {'observed': 73, 'unobserved': 0, 'supported': 73}
                        assert len(calls) == 1 and len(calls[0][1]) == 73
                        with sqlite3.connect(db.db_path) as independent:
                            total = independent.execute("SELECT COUNT(*) FROM jobs WHERE status='running'").fetchone()[0]
                        assert sum(fresh['counts'].values()) == total == 73 and fresh['reconciliation_delta'] == 0
                        print('RECONCILE JOB STATES live=1 unknown=72 sum=73 SELECT_COUNT=', total, 'list_default=50')
                        clock[0] = 1030
                        assert read()['age_seconds'] == 30
                        assert started.wait(2)
                        clock[0] = 1045
                        equal = read()
                        assert equal['counts']['live'] == 1 and equal['age_seconds'] == 45
                        clock[0] = 1045.001
                        aged = read()
                        assert aged['counts'] == {'live': 0, 'unknown': 73} and aged['unknown_reasons'] == {'stale': 73}, aged
                        assert aged['observed_at'] == fresh['observed_at'] == equal['observed_at']
                        print('CACHE AGING', json.dumps(dict(original=fresh['observed_at'], refreshed=aged['observed_at'],
                            equality_age=equal['age_seconds'], stale_age=aged['age_seconds'], counts=aged['counts'])))
                        # Invalidate while the old worker is blocked; even returning to
                        # the same population must not accept its old generation.
                        cache = state.metrics_registry.job_liveness
                        with patch.object(db, 'count_jobs_db', side_effect=sqlite3.OperationalError('synthetic')):
                            assert metrics(request)['jobs_liveness']['status'] == 'unavailable'
                        read()
                        release.set()
                        finish()
                        assert not cache._samples, 'obsolete worker published across invalidation'
                        read()
                        finish()
                        assert read()['counts']['live'] == 1
                        with patch.object(db, 'count_jobs_db', side_effect=sqlite3.OperationalError('synthetic')):
                            unavailable = metrics(request)
                        assert unavailable['jobs_in_flight'] is None
                        assert unavailable['jobs_liveness']['counts'] is None
                        assert unavailable['jobs_liveness']['status'] == 'unavailable'
                        # An attachment change invalidates a fresh sample too.
                        read()
                        finish()
                        state.orgs['jobs'].root = Path(case_root) / 'replacement'
                        assert read()['counts']['live'] == 0
                        finish()
                        assert read()['counts']['live'] == 1
                    # Failed/unavailable observations preserve the exact unknown population.
                    for result in (JobFenceObservation(), RuntimeError('synthetic')):
                        state.metrics_registry.job_liveness = JobLivenessCache()
                        with patch.object(liveness, 'observe_job_fences', side_effect=result if isinstance(result, Exception) else None,
                                          return_value=result):
                            read()
                            finish()
                            value = read()
                            assert value['counts'] == {'live': 0, 'unknown': 73}
                            assert value['coverage']['observed'] == 0
                    state.metrics_registry.job_liveness = JobLivenessCache()
                    with patch.object(liveness.Thread, 'start', side_effect=RuntimeError('synthetic')):
                        failed_start = read()
                        assert failed_start['counts'] == {'live': 0, 'unknown': 73}
                        assert failed_start['unknown_reasons'] == {'probe_failed': 73}
                    state.metrics_registry.job_liveness = JobLivenessCache()
                    with patch.object(liveness.sys, 'platform', 'darwin'), patch.object(liveness, 'observe_job_fences') as probe:
                        unsupported = read()
                        assert unsupported['unknown_reasons'] == {'unsupported_platform': 73} and not probe.called
                    for n in range(73, 1025):
                        db.insert_job(JobRecord(id=f'JOB-{n}', task_id='TASK-1', agent_name='worker',
                            title='Synthetic', rationale='', script_text='true', interpreter=JobInterpreter.BASH,
                            status=JobStatus.RUNNING, created_at='2026-11-30T00:00:00Z'))
                    with patch.object(liveness, 'observe_job_fences') as probe:
                        overflow = metrics(request)['jobs_liveness']
                        assert overflow['counts'] == {'live': 0, 'unknown': 1025}
                        assert overflow['unknown_reasons'] == {'over_limit': 1025} and not probe.called
                        assert overflow['reconciliation_delta'] == 0
                    print('PASS JOB CACHE cold/fresh/conflict/no-holder/failed/unavailable/unsupported/over-limit/invalidation')
                finally:
                    release.set()
                    finish()
                    state.orgs.clear()
                    state.orgs.update(original)
                    state.metrics_registry = old_registry
                    db.close()

        try:
            cached_job_states()
            metrics_expect(True, 'cached_job_states')
        except AssertionError as exc:
            print('REGRESSION cached_job_states', str(exc))
            metrics_expect(False, 'cached_job_states')

        # Disposable cost measurement: four additional real SQLite org databases, all app
        # route templates/methods and fallback labels, full HTTP sample rings,
        # 64 retained receipts, many tasks/jobs. No listeners or native probes.
        from runtime.daemon.app import create_app
        from runtime.daemon.metrics import route_template_label, error_label
        from runtime.models import TaskRecord
        from runtime.platform.session_backend import Receipt, CleanupStatus
        for index in range(4):
            slug = f'load-{index}'
            db = Database(Path(scratch) / slug / 'happyranch.db')
            jobs.callback(db.close)
            for n in range(2000):
                db.insert_task(TaskRecord(id=f'TASK-{n}', brief='Synthetic load'))
            for n in range(1000):
                db.insert_job(JobRecord(id=f'JOB-{n}', task_id='TASK-0', agent_name='worker',
                    title='Synthetic', rationale='', script_text='true', interpreter=JobInterpreter.BASH,
                    status=JobStatus.RUNNING, created_at='2026-11-30T00:00:00Z'))
            state.orgs[slug] = SimpleNamespace(slug=slug, root=Path(scratch) / slug, db=db,
                sessions=SimpleNamespace(count_active=lambda: 10, iter_active=lambda: []))
        for n in range(64):
            state.host_session_store.publish(Receipt(backend='synthetic', terminal_reason='success',
                cleanup_status=CleanupStatus.CLEAN, cleanup_duration_seconds=.012345,
                quiescent=True, wall_time_seconds=123.456789, invocation_kind='task'))
        from runtime.orchestrator.host_supervisor import HostSessionSupervisor, canary_policy
        state.host_supervisor = HostSessionSupervisor(backend=PassthroughBackend(),
            policy=canary_policy(), publisher=state.host_session_store.publish)
        # This real supervisor caches an inert passthrough capability report;
        # no prepare, launch, native probe or process inspection is performed.
        labels = set()
        for route in create_app(state).routes:
            for method in getattr(route, 'methods', ()):
                labels.add(route_template_label(method, route.path))
        for method in ('GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS'):
            labels.update((route_template_label(method, None), error_label(method)))
        labels.update(set(state.metrics_registry._http) - {"__all__"})
        # Main gained this route after P1's 323-label reference measurement.
        # Preserve that exact reference fixture, then measure the current inventory too.
        added_routes = {'PUT /api/v1/orgs/{slug}/custom-skills/{skill_id}/maintainer',
                        'GET /api/v1/metrics/launch-attempts', 'GET /api/v1/metrics/receipts'}
        assert added_routes <= labels
        for label in sorted(labels - added_routes):
            for n in range(1024):
                state.metrics_registry.record_http_latency(label, .00123456789 + n / 100000)
        from starlette.responses import JSONResponse
        for fixture, expected_labels in (('reference', 323), ('current', len(labels))):
            if fixture == 'current':
                for added_route in added_routes:
                    for n in range(1024):
                        state.metrics_registry.record_http_latency(added_route, .00123456789 + n / 100000)
            durations, sizes = [], []
            for n in range(105):
                started = time.perf_counter()
                body = metrics(request)
                duration = (time.perf_counter() - started) * 1000
                size = len(JSONResponse(body).body)
                if n >= 5:
                    durations.append(duration)
                    sizes.append(size)
            assert len(body['http']) - 1 == expected_labels
            assert body['tasks']['pending_and_in_flight'] == sum(body['tasks']['states'].values()) == 8000
            assert body['jobs_in_flight'] == sum(body['jobs_liveness']['counts'].values()) == 4134
            ordered = sorted(durations)
            p95 = ordered[94] * .95 + ordered[95] * .05
            print('METRICS COST', json.dumps(dict(fixture=fixture, orgs=len(state.orgs), tasks=8000, running_jobs=4134,
                route_labels=len(body["http"])-1, samples_per_route=1024, receipts=64, warmup=5, measurements=100,
                max_payload_bytes=max(sizes), collection_p95_ms=round(p95, 3),
                payload_target='PASS' if max(sizes) <= 131072 else 'MISS',
                collection_target='PASS' if p95 <= 100 else 'MISS')))
            state.metrics_store.append_snapshot(datetime.now(timezone.utc).isoformat(), body)
            stored_bytes = len(state.metrics_store.query(limit=1)[0]['snapshot_json'].encode())
            assert stored_bytes <= 16384
            print('METRICS SNAPSHOT BYTES', fixture, stored_bytes)

finally:
    state.orgs.clear()
    state.metrics_store.close()
    state.direct_connect_authority_store.close()
assert not metrics_failures, metrics_failures

with tempfile.TemporaryDirectory(prefix="happyranch-launcher-timing-") as scratch:
    root = Path(scratch)
    blocked_home = root / "blocked-home"
    blocked_home.write_text("refuse before daemon-home initialization or any listener")
    entry_env = dict(os.environ, HAPPYRANCH_DAEMON_HOME=str(blocked_home),
                     HAPPYRANCH_LAUNCHER_START_EPOCH=str(time.time()))
    result = subprocess.run([sys.executable, "-m", "runtime.daemon"], env=entry_env,
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 1, result
    assert "org_secret_diagnostic_unavailable" in result.stderr, result
    assert "startup_timing " not in result.stderr, result
    assert "startup_partition outcome=serving" not in result.stderr, result
    assert blocked_home.read_text() == "refuse before daemon-home initialization or any listener"
    print("PASS: actual entry keeps early diagnostics closed before secret-store publication")

    # Prepare a real empty store before module entry so the unchanged closed
    # formatter can expose timing logs. Isolate only the native keyring read;
    # daemon-home refusal, store publication and logging stay production code.
    setup = root / "startup-setup"
    (setup / "org").mkdir(parents=True)
    (setup / "sitecustomize.py").write_text('''from pathlib import Path
from unittest.mock import patch
from runtime.org_secrets.keyring import OSKeyring
from runtime.org_secrets.store import store_for
with patch.object(OSKeyring, "read", return_value=None):
    snapshot = store_for(Path(__file__).parent / "org").content_snapshot()
assert snapshot.availability == "available"
''')
    entry_env["PYTHONPATH"] = os.pathsep.join((str(setup), str(Path.cwd())))
    result = subprocess.run([sys.executable, "-m", "runtime.daemon"], env=entry_env,
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 1, result
    assert "startup_timing phase=launcher outcome=complete seconds=" in result.stderr, result
    assert "startup_timing phase=imports outcome=complete seconds=" in result.stderr, result
    assert "startup_timing phase=normal_startup outcome=incomplete seconds=" in result.stderr, result
    assert "startup_partition outcome=serving" not in result.stderr, result
    assert blocked_home.read_text() == "refuse before daemon-home initialization or any listener"
    print("PASS: actual python -m entry logs pre-backend spans before isolated home refusal")
    for line in result.stderr.splitlines():
        if "startup_timing " in line:
            print(line)

    stub = root / "uv"
    stub.write_text(f"#!{sys.executable}\n" + '''import json, os, sys, time
from pathlib import Path
args = sys.argv[1:]
if args == ["--version"]:
    Path(os.environ["PREFLIGHT_OBSERVATION"]).write_text(str(time.time()))
    print("uv 0.12.5")
elif args == ["run", "python", "--version"]:
    print("Python 3.14.4")
elif args[:3] == ["run", "python", "-c"]:
    print("127.0.0.1")
elif args[:4] == ["run", "python", "-m", "runtime.daemon"]:
    Path(os.environ["CHILD_OBSERVATION"]).write_text(json.dumps({
        "launcher_epoch": os.environ.get("HAPPYRANCH_LAUNCHER_START_EPOCH"),
    }))
    sys.exit(1)
else:
    raise AssertionError(args)
''')
    stub.chmod(0o700)
    for name, command in (
        ("default-clock", ["bash", "scripts/daemon.sh", "start"]),
        ("portable-fallback", ["bash", "-c", 'unset EPOCHREALTIME; source "$1" start', "bash", "scripts/daemon.sh"]),
    ):
        env = dict(os.environ, PATH=f"{root}:{os.environ['PATH']}",
                   HAPPYRANCH_DAEMON_HOME=str(root / name),
                   HAPPYRANCH_LAUNCHER_START_EPOCH="-1",
                   PREFLIGHT_OBSERVATION=str(root / "preflight"),
                   CHILD_OBSERVATION=str(root / "child"))
        before = time.time()
        result = subprocess.run(command, env=env, capture_output=True, text=True, timeout=10)
        assert result.returncode == 1, result
        child_env = json.loads((root / "child").read_text())
        launcher_epoch = float(child_env["launcher_epoch"])
        preflight_epoch = float((root / "preflight").read_text())
        assert int(before) <= launcher_epoch <= preflight_epoch <= time.time()
        assert "daemon exited during startup" in result.stderr, result
        print(f"PASS: actual daemon.sh {name} timestamps before uv preflight and passes fresh child env")
PY
