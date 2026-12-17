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
