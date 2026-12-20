"""Private SQLite regressions for #2190. No daemon or live org required."""
from __future__ import annotations

import faulthandler
import sqlite3
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest

from runtime.infrastructure.database import Database


def _race(path: Path) -> None:
    with closing(Database(path)) as db:
        with db._lock:
            db._conn.execute("CREATE TABLE big(i INTEGER, s TEXT)")
            db._conn.executemany("INSERT INTO big VALUES (?, ?)", ((i, "x" * 50) for i in range(20000)))
            db._conn.commit()

        # The Python watchdog can't run if SQLite and the GIL deadlock.
        faulthandler.dump_traceback_later(20, exit=True)
        start = threading.Barrier(2)
        deadline = time.monotonic() + 8

        def dream() -> int:
            start.wait()
            count = 0
            while time.monotonic() < deadline:
                rows = db.execute("SELECT i, s FROM big WHERE i % 3 = 0").fetchall()
                assert len(rows) == 6667
                count += 1
            return count

        def settlement() -> int:
            start.wait()
            count = 0
            while time.monotonic() < deadline:
                with db.coherent_read_view() as conn:
                    conn.set_progress_handler(lambda: 0, 1000)
                    try:
                        row = conn.execute("SELECT count(*), sum(i) FROM big").fetchone()
                        assert tuple(row) == (20000, 199990000)
                    finally:
                        conn.set_progress_handler(None, 0)
                count += 1
            return count

        with ThreadPoolExecutor(max_workers=2) as pool:
            workers = [pool.submit(worker) for worker in (dream, settlement)]
            counts = [worker.result() for worker in workers]
        faulthandler.cancel_dump_traceback_later()
        assert min(counts) > 0
        print("dream, settlement iterations", counts)


def test_shared_connection_progress(tmp_path: Path) -> None:
    subprocess.run([sys.executable, __file__, str(tmp_path / "org.db")], timeout=35, check=True)


def test_detached_rows(tmp_path: Path) -> None:
    with closing(Database(tmp_path / "org.db")) as db:
        db.execute("CREATE TABLE sample(i INTEGER PRIMARY KEY)")
        write = db.execute("INSERT INTO sample VALUES (1), (2), (3), (4), (5)")
        result = db.execute("SELECT i FROM sample ORDER BY i")
    assert (write.rowcount, write.lastrowid, write.description) == (5, 5, None)
    assert result.description[0][0] == "i"
    assert result.fetchone()["i"] == 1
    assert [row[0] for row in result.fetchmany(2)] == [2, 3]
    assert next(iter(result))[0] == 4
    assert [row[0] for row in result.fetchall()] == [5]
    assert result.fetchone() is None and not result.fetchmany() and not list(result)


@pytest.mark.parametrize("failure", ["preparation", "lineage", "text", "usage", "metered", "registration"])
def test_refused_read_releases_snapshot(tmp_path: Path, failure: str) -> None:
    import asyncio
    from types import SimpleNamespace

    from fastapi import HTTPException, Request

    from runtime.daemon.routes.tasks import preparation_recovery
    from runtime.daemon.routes.tokens import list_tokens
    from runtime.infrastructure.db.tasks import TaskThreadOriginUnavailable

    async def receive() -> dict:
        return {"type": "http.request", "body": b""}

    with closing(Database(tmp_path / "org.db")) as db, ThreadPoolExecutor(max_workers=1) as pool:
        org = SimpleNamespace(db=db, slug="fixture")
        with closing(sqlite3.connect(db.db_path)) as writer:
            count = 21 if failure == "lineage" else 3
            writer.executemany(
                "INSERT INTO tasks(id,brief,created_at,updated_at) VALUES(?, 'old', ?, ?)",
                [(f"TASK-{i}", "2026-01-01T00:00:00Z", "2026-01-01T00:00:00Z") for i in range(1, count + 1)],
            )
            if failure == "lineage":
                # Cross the existing 16 MiB projection bound before the last row.
                writer.execute("UPDATE tasks SET dispatched_from_thread_id='THR-1', "
                               "revisit_of_task_id=zeroblob(850000)")
            elif failure == "registration":
                writer.executemany(
                    "INSERT INTO external_agents(agent_id,name,create_key,state,created_by,created_at) "
                    "VALUES(?,?,?,'ended','founder','2026-01-01T00:00:00Z')",
                    [(f"EA-{i}", "old", str(i)) for i in range(1, 4)],
                )
                writer.execute("INSERT INTO org_settings(section,value_json,updated_at,updated_by) "
                               "VALUES('external_agent_counter','3','2026-01-01T00:00:00Z','daemon')")
                writer.execute("UPDATE external_agents SET name=CAST(x'ff' AS TEXT) WHERE agent_id='EA-2'")
            elif failure == "text":
                writer.execute("UPDATE tasks SET brief=CAST(x'ff' AS TEXT) WHERE id='TASK-3'")
            elif failure == "metered":
                # Leave unread rows when the nested audit fetch crosses 100,000.
                writer.execute(
                    "WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<100005) "
                    "INSERT INTO audit_log(task_id,agent,action,payload,timestamp) "
                    "SELECT 'TASK-1','fixture','test','{}','2026-01-01T00:00:00Z' FROM n"
                )
            writer.commit()
            if failure == "preparation":
                for i in range(3):
                    db.insert_audit_log("TASK-1", "fixture", "repository_preparation", {"invalid": i})

            # Register first so the next borrower must replace the SQLite function.
            assert pool.submit(list_tokens, org.slug, org).result(timeout=5) == {"rows": []}
            if failure == "preparation":
                request = Request({"type": "http", "query_string": b""}, receive)
                with pytest.raises(HTTPException) as held:
                    asyncio.run(preparation_recovery("TASK-1", request, org, None))
                assert held.value.status_code == 409
                assert held.value.detail == {"code": "conflicting_history", "committed": False}
            elif failure == "metered":
                from runtime.daemon.routes.audit import list_audit
                from runtime.infrastructure.memory_collection import CensusReadUnavailable

                with pytest.raises(HTTPException) as held:
                    list_audit(org.slug, org, include_thread_origin=False)
                assert held.value.status_code == 503
                assert held.value.detail == "census_database_size_limit"
                assert isinstance(held.value.__cause__, CensusReadUnavailable)
            elif failure == "lineage":
                with pytest.raises(TaskThreadOriginUnavailable, match="task_thread_origin_unavailable") as held:
                    db.list_tasks_by_thread("THR-1")
            elif failure == "registration":
                with pytest.raises(sqlite3.OperationalError, match="decode") as held:
                    db.list_external_agents()
                assert not db.in_transaction
            elif failure == "usage":
                from runtime.infrastructure.thread_file_capacity import (
                    ThreadFileCapacity, UploadCode, UploadConfiguration, UploadError,
                )
                from runtime.infrastructure.thread_file_operations import install_thread_file_schema

                root = tmp_path / "orgs" / org.slug
                (root / "threads").mkdir(parents=True)
                for name in ("first", "second"):
                    (root / "threads" / name).write_bytes(b"x")
                install_thread_file_schema(db)
                capacity = ThreadFileCapacity(tmp_path, root, db)
                with pytest.raises(UploadError) as pending:
                    capacity.inventory()  # Walk now, verify on the next call.
                assert pending.value.code == UploadCode.USAGE_UNAVAILABLE
                assert capacity.inventory().used_bytes == 2
                # Decode fails on the reservation side while object rows remain.
                writer.execute(
                    "INSERT INTO thread_file_usage_v1(usage_id,kind,epoch,reserved_bytes,"
                    "materialized_bytes,held_bytes,complete,released,updated_at) "
                    "VALUES('bad','reservation',0,CAST(x'ff' AS TEXT),0,0,0,0,0)"
                )
                writer.commit()
                with pytest.raises(UploadError) as held:
                    capacity.usage(UploadConfiguration())
                assert held.value.code == UploadCode.USAGE_UNAVAILABLE
                assert isinstance(held.value.__context__, sqlite3.OperationalError)
            else:
                with pytest.raises(sqlite3.OperationalError, match="decode") as held:
                    db.list_tasks()

            writer.execute("UPDATE tasks SET brief='new' WHERE id='TASK-1'")
            writer.commit()

            def borrow() -> tuple:
                brief = db.execute("SELECT brief FROM tasks WHERE id='TASK-1'").fetchone()[0]
                if failure == "registration":
                    db.start_external_agent("new", "Next")
                    assert db.external_agent_by_key("new")["name"] == "Next"
                return brief, list_tokens(org.slug, org)

            assert pool.submit(borrow).result(timeout=5) == ("new", {"rows": []})
            assert held.value.__traceback__ is not None


def test_failed_final_does_not_meter_next_read() -> None:
    from runtime.workflows.sequential_coding_final_history import validate_final_publication
    from runtime.workflows.sequential_history import _ReadBudget

    with closing(sqlite3.connect(":memory:")) as conn:
        budget = _ReadBudget()
        with pytest.raises(ValueError, match="mixed_history_requires_snapshot"):
            validate_final_publication(conn, org_slug="fixture", run_id="r", visit_id="v",
                task_id="t", result_id=1, terminal_edge=False, compiled=None, authority=None,
                capture=None, bound={}, budget=budget)
        before = budget.sql_steps
        conn.execute("WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<1000) "
                     "SELECT sum(i) FROM n").fetchall()
        assert budget.sql_steps == before


@pytest.mark.parametrize("site", ["skills", "attachment", "startup"])
def test_shared_sql_ownership(tmp_path: Path, site: str) -> None:
    from types import SimpleNamespace

    with closing(Database(tmp_path / "org.db")) as db:
        observed = []
        org = SimpleNamespace(db=db, slug="scratch")
        # Observe actual native statements without acquiring the lock for the caller.
        with db._lock:
            db._conn.set_trace_callback(lambda sql: observed.append((sql, db._lock._is_owned())))
        try:
            if site == "skills":
                from runtime.daemon.routes.custom_skills import catalog
                assert catalog(org.slug, org, view=None) == {"skills": []}
            elif site == "attachment":
                from runtime.orchestrator.run_step import _attachment_stop_owner_current
                stopped = SimpleNamespace(claim=SimpleNamespace(task_id="missing"))
                assert not _attachment_stop_owner_current(SimpleNamespace(_db=db), stopped)
            else:
                from runtime.daemon.__main__ import _initialize_runnable_startup
                # Stop at the real per-org hold before any sweep or launch.
                def refuse():
                    raise ValueError("synthetic hold")

                db._team_move_coordinator = SimpleNamespace(threads=SimpleNamespace(
                    capture_no_launch_drains=lambda proof: ()))
                org.orchestrator = None
                org.bind_authority_v2_owner = refuse
                held = []
                state = SimpleNamespace(orgs_snapshot=lambda: {org.slug: org}, profile_coordinator=None,
                                        _hold_startup_orgs=held.append)
                _initialize_runnable_startup(state)
                assert held == [{"scratch": "org_load_refused"}]
                assert [sql for sql, _ in observed] == [
                    "PRAGMA busy_timeout=0", "PRAGMA busy_timeout=0", "PRAGMA busy_timeout=5000"]
        finally:
            with db._lock:
                db._conn.set_trace_callback(None)
        assert observed and all(owned for _, owned in observed), observed


def test_trace_excludes_foreign_owner(tmp_path: Path) -> None:
    with closing(Database(tmp_path / "org.db")) as db, ThreadPoolExecutor(max_workers=1) as pool:
        traced = []

        def probe():
            if db._lock.acquire(blocking=False):
                try:
                    db.execute("SELECT 2")
                finally:
                    db._lock.release()

        with db.observe_trace(traced.append):
            db.execute("SELECT 1")
            pool.submit(probe).result(timeout=2)
        pool.submit(probe).result(timeout=2)
        assert traced == ["SELECT 1"]


def test_heartbeat_requires_transaction_owner(tmp_path: Path) -> None:
    from runtime.workflows.coding_saved_records import CodingSavedRecordError

    with closing(Database(tmp_path / "org.db")) as db:
        values = dict(task_id="example", before={"id": "example"},
                      after={"id": "example", "updated_at": "now", "last_heartbeat": "now"},
                      payload={"observed_at": "now"})
        db.execute("BEGIN")
        with pytest.raises(CodingSavedRecordError):
            db.record_coding_heartbeat_uncommitted(**values)
        with db._lock:
            db.record_coding_heartbeat_uncommitted(**values)
            assert db.execute("SELECT count(*) FROM audit_log WHERE task_id='example'").fetchone()[0] == 1
            db.rollback()
        assert db.execute("SELECT count(*) FROM audit_log WHERE task_id='example'").fetchone()[0] == 0


@pytest.mark.parametrize("site", ["refusal", "registration", "begin_unpin", "step_unpin"])
def test_transaction_probe_ownership(tmp_path: Path, site: str) -> None:
    from types import SimpleNamespace
    from runtime.workflows.coding_builtin import _Deferred, _RegistrationPhase
    from runtime.workflows.sequential_refusals import HistoryRefusal, RolledBackRefusal, rollback_refusals
    from runtime.infrastructure.thread_file_upload_service import ThreadFileUploads, UploadError

    class ObservedDatabase(Database):
        def __getattribute__(self, name):
            if name == "_conn":
                ownership.append(self._lock._is_owned())
            return super().__getattribute__(name)

    ownership = []
    with closing(ObservedDatabase(tmp_path / "org.db")) as db:
        ownership.clear()
        if site == "refusal":
            with pytest.raises(RolledBackRefusal), rollback_refusals(db, db.coherent_read_view()):
                raise HistoryRefusal("invalid")
        elif site == "registration":
            phase = _RegistrationPhase(SimpleNamespace(_publisher_lock=threading.RLock()), db)
            with pytest.raises(_Deferred) as caught, phase.publisher, phase.database:
                phase.capture(db)
                with phase.transaction:
                    phase.refusal = _Deferred("cutover_in_progress")
                    raise phase.refusal
            assert phase.rolled_back(db, caught.value)
        else:
            from runtime.infrastructure.thread_file_capacity import UploadCode, UploadConfiguration
            from runtime.infrastructure.thread_file_operations import install_thread_file_schema
            root = tmp_path / "orgs" / "test"
            root.mkdir(parents=True)
            install_thread_file_schema(db)
            with closing(ThreadFileUploads(tmp_path, root, db, UploadConfiguration())) as uploads:
                db.execute("BEGIN")
                ownership.clear()
                with pytest.raises(UploadError) as refused:
                    if site == "begin_unpin":
                        uploads.begin_unpin("unused", "unused")
                    else:
                        uploads.step_unpin(None)
                assert refused.value.code == UploadCode.CONFLICT
        assert ownership and all(ownership), ownership


def test_partial_budget_install_restores_owner() -> None:
    from runtime.workflows.sequential_history import _ReadBudget, _sql_budget

    class InterruptedInstall(sqlite3.Connection):
        def set_progress_handler(self, callback, steps):
            super().set_progress_handler(callback, steps)
            if callback == inner.progress:
                raise RuntimeError("interrupted installation")

    outer, inner = _ReadBudget(), _ReadBudget()
    with closing(sqlite3.connect(":memory:", factory=InterruptedInstall)) as conn:
        with _sql_budget(conn, outer):
            with pytest.raises(RuntimeError, match="interrupted installation"), _sql_budget(conn, inner):
                pytest.fail("setup should have failed")
            conn.execute("WITH RECURSIVE n(i) AS (VALUES(1) UNION ALL SELECT i+1 FROM n WHERE i<1000) "
                         "SELECT sum(i) FROM n").fetchall()
            assert outer.sql_steps > 0 and inner.sql_steps == 0


@pytest.mark.parametrize("site", ["sequential", "census", "diagnostic", "delivery", "trace"])
def test_failed_hook_clear_disables_connection(tmp_path: Path, site: str, monkeypatch) -> None:
    from runtime.infrastructure.database import _CleanupReadBudget, _CleanupReadRefused
    from runtime.infrastructure.thread_delivery_release import Budget, ReleaseUnavailable, native_read
    from runtime.workflows.sequential_history import _ReadBudget, _sql_budget

    class ClearFailure(sqlite3.Connection):
        failed = False

        def set_progress_handler(self, callback, steps):
            if callback is None:
                self.failed = True
                raise RuntimeError("synthetic removal failure")
            return super().set_progress_handler(callback, steps)

        def set_trace_callback(self, callback):
            if callback is None:
                self.failed = True
                raise RuntimeError("synthetic removal failure")
            return super().set_trace_callback(callback)

    connect = sqlite3.connect
    path = tmp_path / "org.db"

    def open_private(database, *args, **kwargs):
        if database == str(path):
            kwargs["factory"] = ClearFailure
        return connect(database, *args, **kwargs)

    monkeypatch.setattr(sqlite3, "connect", open_private)
    with closing(Database(path)) as db:
        with db._lock:
            conn = db._conn
        with pytest.raises((RuntimeError, _CleanupReadRefused, ReleaseUnavailable)):
            if site == "diagnostic":
                db._cleanup_diagnostic_batch("task", ("missing",), None,
                    budget=_CleanupReadBudget(time.monotonic() + 2), revoked=threading.Event())
            elif site == "delivery":
                with native_read(db, Budget()):
                    db.execute("SELECT 1")
            elif site == "trace":
                with db.observe_trace(lambda sql: None):
                    db.execute("SELECT 1")
            elif site == "census":
                with db._memory_collection_read_budget():
                    db.execute("SELECT 1")
            else:
                with db._lock, _sql_budget(conn, _ReadBudget()):
                    db.execute("SELECT 1")
        assert conn.failed
        assert not db._lock._is_owned()
        with pytest.raises(sqlite3.ProgrammingError, match="closed"):
            db.execute("SELECT 2")


_SCOPE = "with org.db.coherent_read_view() as c:\n        "
_VIEW = _SCOPE + 'rows = c.execute("SELECT 1")\n'
_CLOSING = _SCOPE + "with closing(c.execute(q)) as rows:\n            "
_RAW = 'other._conn.execute("SELECT 1")\n'
_SITE = "cli/probe.py:read 462c2208ec43e9f8\n"


@pytest.mark.parametrize(("body", "baseline", "pinned", "expected"), [
    pytest.param("from runtime.skills.custom.service import _conn as unwrap\n"
                 '    unwrap(org.db).execute("SELECT 1").fetchone()', "", "", "DB001", id="alias"),
    pytest.param("from runtime.skills.custom import service\n"
                 '    service._conn(org.db).execute("SELECT 1")', "", "", "DB001", id="module"),
    *[pytest.param(_VIEW + "    " + use, "", "", "DB001", id=case) for case, use in [
        ("fetchall", "return rows.fetchall()"), ("fetchone", "rows.fetchone()"),
        ("fetchmany", "rows.fetchmany(2)"), ("iterate", "for row in rows: pass"),
        ("return", "return rows"), ("yield", "yield rows"), ("pass", "save(rows)"),
        ("store", "org.saved = rows"), ("outer", "saved = rows"),
        ("connection", 'c.execute("SELECT 2")'),
        ("return-live", "    return rows"), ("store-live", "    org.saved = rows"),
        ("pass-live", "    save(rows)"),
    ]],
    # Even a subsequent fetch cannot make the cursor assignment legal.
    pytest.param(_VIEW + "        rows = rows.fetchall()\n    return rows", "", "", "DB001", id="consumed"),
    pytest.param(_SCOPE + 'rows = c.execute(q) if flag else c.execute("SELECT 0")\n    return rows.fetchall()',
                 "", "", "DB001", id="conditional"),
    pytest.param("for i in range(2):\n        if i: return rows.fetchall()\n"
                 "        with org.db.coherent_read_view() as c:\n            rows = c.execute(q)",
                 "", "", "DB001", id="loop"),
    pytest.param(_VIEW + "        return (r[0] for r in rows)", "", "", "DB001", id="generator"),
    pytest.param(_VIEW + "        return rows, rows.description", "", "", "DB001", id="tuple-description"),
    pytest.param("for i in range(2):\n        if i: return c.execute(q).fetchall()\n"
                 "        with org.db.coherent_read_view() as c: pass", "", "", "DB001", id="loop-view"),
    pytest.param("if flag: return rows.fetchall()\n    " + _CLOSING + "pass", "", "", "DB001", id="early-rows"),
    pytest.param("with other.coherent_read_view() as c:\n"
                 "        with org.db.coherent_read_view() as c:\n"
                 '            c.execute("SELECT 1").fetchone()\n'
                 "        return c.execute(q).fetchall()", "", "", "DB001", id="nested-views"),
    pytest.param('with closing(sqlite3.connect(":memory:")) as c:\n'
                 "        with org.db.coherent_read_view() as c:\n"
                 '            c.execute("SELECT 1").fetchone()\n'
                 "        return c.execute(q)", "", "", "DB001", id="nested-view-escape"),
    pytest.param(_CLOSING + "with other as rows: pass", "", "", "DB001", id="nested-rows"),
    pytest.param("with org.db.coherent_read_view() as c, other as c: pass",
                 "", "", "DB001", id="compound-rebind"),
    pytest.param('with other.coherent_read_view() as c:\n        c.execute("SELECT 1").fetchone()\n'
                 "    " + _SCOPE + "return c.execute(q).fetchall()", "", "", "", id="sibling-views"),
    pytest.param("with org.db.coherent_read_view() as c, closing(c.execute(q)) as rows:\n"
                 "        return rows.fetchall()", "", "", "", id="compound-closing"),
    pytest.param(_SCOPE + "def read_more():\n            with other.coherent_read_view() as c:\n"
                 "                return c.execute(q).fetchall()", "", "", "", id="separate-function"),
    *[pytest.param(_SCOPE + use, "", "", "DB001", id=case) for case, use in [
        ("assign", "rows = c.execute(q)"), ("cursor", "return c.cursor()"),
        ("many", "yield c.executemany(q, values)"), ("script", "save(c.executescript(q))"),
        ("display", "return [c.execute(q)]"), ("mapping", "return {0: c.execute(q)}"),
        ("deferred", "return (r for r in c.execute(q))"),
        ("nested", "def later(): return c.execute(q).fetchone()"),
        ("lambda", "return lambda: c.execute(q).fetchall()"),
        ("class", "class Later: rows = list(c.execute(q))"),
        ("method", "return c.execute(q).fetchall"),
        ("extra-arg", "return next(c.execute(q), None)"),
        ("bad-branch", "for r in (c.execute(q) if flag else saved): pass"),
        ("late-view", "pass\n    return c.execute(q).fetchone()"),
    ]],
    *[pytest.param(_CLOSING + use, "", "", "DB001", id=case) for case, use in [
        ("late-rows", "pass\n        return rows.fetchall()"),
        ("save-rows", "return rows, rows.description"),
        ("defer-rows", "return (r for r in rows)"),
        ("capture-rows", "return lambda: rows.fetchone()"),
        ("alias-rows", "saved = rows"),
    ]],
    *[pytest.param(_SCOPE + use, "", "", "", id=case) for case, use in [
        ("detached", "rows = c.execute(q).fetchall()\n    return rows"),
        ("fetch", "return c.execute(q).fetchone(), c.execute(q).fetchmany(2)"),
        ("for", "for row in c.execute(q): pass"),
        ("eager", "return [r for r in c.execute(q)], {r for r in c.execute(q)}, {k:v for k,v in c.execute(q)}"),
        ("if-iter", "for r in (c.execute(q) if c.execute(check).fetchone() else []): pass"),
        ("if-fetch", "return (c.execute(q) if flag else c.execute(other)).fetchall()"),
        ("helper", "return read_now(c)"),
        *((name, f"return {name}(c.execute(q))") for name in ("list", "tuple", "set", "sorted", "dict", "next")),
    ]],
    *[pytest.param(_CLOSING + use, "", "", "", id=case) for case, use in [
        ("closing", "return rows.fetchall()"),
        ("metadata", "info = rows.description, rows.rowcount, rows.lastrowid\n            rows.close()"),
        ("iterate-rows", "for r in rows: pass\n            return list(rows), [r for r in rows]"),
    ]],
    pytest.param(_RAW, _SITE, "", "DB003", id="addition"),
    pytest.param(_RAW, _SITE, _SITE.replace("read", "write"), "DB003", id="substitution"),
    pytest.param(_RAW + "    " + _RAW, _SITE * 2, _SITE, "DB003", id="extra-copy"),
    pytest.param(_RAW, _SITE, _SITE * 2, "", id="removal"),
])
def test_shared_connection_lint(tmp_path: Path, request: pytest.FixtureRequest,
                                body: str, baseline: str, pinned: str, expected: str) -> None:
    scripts = Path(__file__).parent
    facade = Path("runtime/infrastructure/database.py")
    (tmp_path / facade.parent).mkdir(parents=True)
    (tmp_path / facade).write_bytes((scripts.parent / facade).read_bytes())
    (tmp_path / "cli").mkdir()
    (tmp_path / "cli/probe.py").write_text("def read(org, other):\n    " + body + "\n")
    config = tmp_path / "scripts"
    config.mkdir()
    (config / "shared_connection_baseline.pin").write_text(pinned)
    (config / "shared_connection_baseline.txt").write_text(baseline)
    # Copy only the reviewed sites belonging to the real facade above.
    allowlist = "shared_connection_allowlist.txt"
    (config / allowlist).write_text("".join(
        line for line in (scripts / allowlist).read_text().splitlines(keepends=True)
        if line.startswith(f"{facade}:")
    ))
    result = subprocess.run([sys.executable, scripts / "check_shared_connection.py", "--root", tmp_path],
                            capture_output=True, text=True, timeout=10)
    print(request.node.callspec.id, "exit", result.returncode, result.stdout.strip())
    assert result.returncode == int(bool(expected)), result.stderr or result.stdout
    if expected:
        assert result.stdout.startswith("cli/probe.py:") and f": {expected} " in result.stdout
    else:
        assert result.stdout.strip() == "Shared connection PASS"


if __name__ == "__main__":
    _race(Path(sys.argv[1]))
