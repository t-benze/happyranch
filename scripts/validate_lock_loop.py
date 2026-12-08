"""Synthetic lock/loop CLI contract using isolated sources, no runtime imports."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

CHECKER = Path(__file__).with_name("check_lock_loop.py")


def write(root: Path, path: str, content: str) -> None:
    target = root / path
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")


def expect(root: Path, label: str, code: int, *fragments: str) -> None:
    result = subprocess.run([sys.executable, str(CHECKER), "--root", str(root)], capture_output=True, text=True, timeout=30)
    output = result.stdout + result.stderr
    if result.returncode != code or any(part not in output for part in fragments):
        raise AssertionError(f"{label}: expected {code} {fragments}, got {result.returncode}\n{output}")
    print(f"{label}: exit {code} (expected)")


def main() -> None:
    with tempfile.TemporaryDirectory(prefix="lock-loop-") as temp:
        root = Path(temp)
        path = "runtime/daemon/probe.py"
        write(root, "scripts/lock_loop_allowlist.json", "{}")
        cases = (
            ("chained coroutine wait", "def bad(db, loop):\n    with db._lock:\n        asyncio.run_coroutine_threadsafe(work(), loop).result(timeout=1)\n", 1, "LOCK001"),
            ("assigned future/write_lock", "def bad(db, loop):\n    future = loop.create_future()\n    with db.write_lock():\n        future.result()\n", 1, "LOCK001"),
            ("explicit acquire and aliases", "def bad(db):\n    done = Future()\n    alias = done\n    lock = db._lock\n    lock.acquire()\n    alias.result()\n    lock.release()\n", 1, "LOCK001"),
            ("one-level holder helper", "class Owner:\n    def wait(self):\n        done = Future()\n        done.result()\n    def bad(self, db):\n        with db._lock:\n            self.wait()\n", 1, "LOCK001 Owner.wait"),
            ("decorated DB owner", "@_synchronized\ndef bad(self):\n    done = Future()\n    done.result()\n", 1, "LOCK001"),
            ("local helper future argument", "def bad(db):\n    def wait(future):\n        future.result()\n    done = Future()\n    with db._lock:\n        wait(done)\n", 1, "LOCK001 bad.wait"),
            ("attribute future", "def bad(self, db, loop):\n    self.future = loop.create_future()\n    with db._lock:\n        self.future.result()\n", 1, "LOCK001"),
            ("sync SQLite on loop", "async def bad(conn):\n    conn.execute('SELECT 1')\n", 1, "LOCK002"),
            ("sync cursor fetch on loop", "async def bad(cursor):\n    cursor.fetchall()\n", 1, "LOCK002"),
            ("sync SQLite connect", "async def bad():\n    sqlite3.connect(':memory:')\n", 1, "LOCK002"),
            ("sync helper on loop", "async def bad(db):\n    db.bounded_read_page()\n", 1, "LOCK002"),
            ("DB lock on loop (#2033 waiter)", "async def bad(org):\n    with org.db._lock:\n        pass\n", 1, "LOCK003"),
            ("nested sync owner is not async", "async def good():\n    def native(conn):\n        conn.execute('SELECT 1')\n    await asyncio.to_thread(native, conn)\n", 0, "PASS"),
            ("whole operation offload", "async def good(conn):\n    await asyncio.to_thread(conn.execute, 'SELECT 1')\n", 0, "PASS"),
            ("nonblocking native admission", "async def good(db):\n    if not db._lock.acquire(blocking=False):\n        return\n    db._lock.release()\n", 0, "PASS"),
            ("unrelated result method", "def good(db, invoice):\n    with db._lock:\n        invoice.result()\n", 0, "PASS"),
            ("wait outside ownership", "def good(db):\n    done = Future()\n    with db._lock:\n        pass\n    done.result()\n", 0, "PASS"),
        )
        for label, source, code, fragment in cases:
            write(root, path, "raise RuntimeError('must only parse')\n" + source)
            expect(root, label, code, fragment)
        write(root, path, "")
        write(root, "runtime/daemon/queue.py", "class TaskQueue:\n    def enqueue(self):\n        done = Future()\n        loop.call_soon_threadsafe(put)\n        done.result()\n")
        expect(root, "DB-held publication callback (#2033 holder)", 1, "queue.py:5", "LOCK001")
        write(root, "scripts/lock_loop_allowlist.json", json.dumps({"runtime/daemon/queue.py:TaskQueue.enqueue": "Synthetic reviewed legacy exception."}))
        expect(root, "function-key exception", 0)
        write(root, "runtime/daemon/queue.py", "\n\nclass TaskQueue:\n    def enqueue(self):\n        done = Future()\n        done.result()\n")
        expect(root, "exception stable across line shifts", 0)
        write(root, "scripts/lock_loop_allowlist.json", json.dumps({"runtime/daemon/queue.py:TaskQueue.enqueue": ""}))
        expect(root, "unjustified exception refused", 2, "scan incomplete")
        write(root, "scripts/lock_loop_allowlist.json", "{}")
        write(root, path, "def broken(\n")
        expect(root, "syntax failure closes scan", 2, "scan incomplete")
    print("Lock/loop synthetic validation PASS")


if __name__ == "__main__":
    main()
