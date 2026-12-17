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


if __name__ == "__main__":
    _race(Path(sys.argv[1]))
