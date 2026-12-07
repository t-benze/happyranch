"""Synthetic history SQL CLI contract, with source-only schema/index fixtures."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

CHECKER = Path(__file__).with_name("check_bounded_history.py")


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
    with tempfile.TemporaryDirectory(prefix="bounded-history-") as temp:
        root = Path(temp)
        path = "runtime/daemon/probe_recovery.py"
        write(root, "scripts/bounded_history_allowlist.json", "{}")
        schema = ('CREATE TABLE audit_log (id INTEGER PRIMARY KEY, action TEXT, payload TEXT); '
                  'CREATE INDEX idx_action ON audit_log(action); '
                  'CREATE INDEX idx_composite ON task_results(task_id,id);')
        write(root, "runtime/infrastructure/db/schema.py", "raise RuntimeError('schema must not execute')\nSCHEMA = " + repr(schema))

        # TASK-20855 F1: each full page advances a local keyset cursor, but the
        # page length says nothing about the total number of matching pages.
        paging = ('def recover(conn):\n'
                  '    after = 0\n'
                  '    rows = [None] * 1024\n'
                  '    while len(rows) == 1024:\n'
                  '        rows = conn.execute("SELECT id FROM audit_log WHERE action=? AND id>? ORDER BY id LIMIT 1024", ("task_native_launch_boundary", after)).fetchall()\n'
                  '        if rows:\n'
                  '            after = rows[-1][0]\n')
        write(root, path, paging)
        expect(root, "page-size comparison (review F1)", 1, "probe_recovery.py:5", "HISTORY003")
        for condition in ("len(rows) >= 1024", "len(rows) > 0", "len(rows) != 1", "rows", "remaining < 10"):
            write(root, path, paging.replace("len(rows) == 1024", condition))
            expect(root, f"data-dependent paging: {condition}", 1, "HISTORY003")
        write(root, path, paging.replace("while len(rows) == 1024:", "for page in range(10):"))
        expect(root, "finite page loop (review control)", 0)
        write(root, path, paging.replace("while len(rows) == 1024:", "for page in rows:"))
        expect(root, "data-dependent page iterator", 1, "HISTORY003")
        write(root, path, paging.replace("def recover(conn):", "def recover(conn, range):")
              .replace("while len(rows) == 1024:", "for page in range(10):"))
        expect(root, "shadowed range is not a bound", 1, "HISTORY003")
        counter = paging.replace("    while len(rows) == 1024:", "    pages = 0\n    while pages < 10:") + "        pages += 1\n"
        write(root, path, counter)
        expect(root, "finite explicit page counter", 0)
        write(root, path, counter.replace("pages < 10", "pages <= 10"))
        expect(root, "finite inclusive page counter", 0)
        write(root, path, "def recover(conn):\n    while True:\n" +
              "".join("    " + line + "\n" for line in counter.splitlines()[1:]))
        expect(root, "finite counter inside unbounded outer loop", 1, "HISTORY003")
        for label, source in (
            ("counter without initialization", counter.replace("    pages = 0\n", "")),
            ("data-derived counter", counter.replace("pages = 0", "pages = len(rows)")),
            ("counter without increment", counter.replace("        pages += 1\n", "")),
            ("nonprogressing counter", counter.replace("pages += 1", "pages += 0")),
            ("reset counter", counter.replace("        pages += 1", "        pages = 0\n        pages += 1")),
            ("pattern resets counter", counter.replace("        pages += 1", "        match rows:\n            case [pages]:\n                pass\n        pages += 1")),
            ("continue bypasses increment", counter.replace("        pages += 1", "        if rows:\n            continue\n        pages += 1")),
            ("conditional increment", counter.replace("        pages += 1", "        if rows:\n            pages += 1")),
            ("shared counter", counter.replace("    after = 0", "    global pages\n    after = 0")),
        ):
            write(root, path, source)
            expect(root, label, 1, "HISTORY003")

        def query(sql: str) -> None:
            write(root, path, "raise RuntimeError('source must not execute')\ndef recover(conn):\n    return conn.execute(" + repr(sql) + ")\n")

        query("SELECT payload FROM audit_log WHERE action=?")
        expect(root, "unbounded audit read (#2027 shape)", 1, "probe_recovery.py:3", "HISTORY001")
        query("SELECT payload FROM audit_log WHERE action=? LIMIT 100")
        expect(root, "limited indexed action", 0)
        query("SELECT payload FROM audit_log LIMIT 100")
        expect(root, "LIMIT without index filter", 1, "HISTORY002")
        query("SELECT payload FROM audit_log WHERE payload=? LIMIT 100")
        expect(root, "unindexed filter", 1, "HISTORY002")
        query("SELECT payload FROM audit_log WHERE id=? LIMIT 1")
        expect(root, "schema primary key", 0)
        query("SELECT payload FROM audit_log WHERE action=? -- LIMIT 100\n")
        expect(root, "comment cannot supply LIMIT", 1, "HISTORY001")
        query("SELECT 'LIMIT 10' FROM audit_log WHERE action=?")
        expect(root, "quoted value cannot supply LIMIT", 1, "HISTORY001")
        query("SELECT payload FROM audit_log WHERE action=? /* LIMIT 1 */")
        expect(root, "block comment cannot supply LIMIT", 1, "HISTORY001")
        query("SELECT id FROM task_results WHERE id=? LIMIT 1")
        expect(root, "composite trailing column is insufficient", 1, "HISTORY002")
        query("SELECT id FROM task_results WHERE task_id=? LIMIT 1")
        expect(root, "composite leading column", 0)
        write(root, path, "def recover(conn):\n    sql = 'SELECT payload FROM audit_log ' + 'WHERE action=? LIMIT ?'\n    return conn.execute(sql)\n")
        expect(root, "concatenated literal SQL", 0)
        write(root, path, 'def recover(conn, count):\n    return conn.execute(f"SELECT payload FROM audit_log WHERE action=? LIMIT {count}")\n')
        expect(root, "static f-string SQL shape", 0)
        write(root, path, "class Publisher:\n    def previous(self, conn):\n        rows = conn.execute('SELECT id FROM audit_log WHERE action=? AND id>? LIMIT 1024')\n        for row in rows:\n            self._after = row[0]\n        return None\n")
        expect(root, "cross-turn paging (#2034)", 1, "HISTORY003")
        write(root, path, "def recover(conn):\n    after = 0\n    while True:\n        rows = conn.execute('SELECT id FROM audit_log WHERE action=? AND id>? LIMIT 10')\n        after = rows[-1][0]\n")
        expect(root, "unbounded paging loop", 1, "HISTORY003")
        write(root, path, "def recover(conn):\n    offset = 0\n    while rows:\n        rows = conn.execute('SELECT id FROM audit_log WHERE action=? LIMIT 10 OFFSET ?')\n        offset += 10\n")
        expect(root, "unbounded OFFSET paging", 1, "HISTORY003")
        query("SELECT payload FROM audit_log WHERE action=? LIMIT 100")
        write(root, "runtime/infrastructure/db/schema.py", "SCHEMA = 'CREATE TABLE audit_log (id INTEGER PRIMARY KEY, action TEXT);'")
        expect(root, "removed index is detected", 1, "HISTORY002")
        write(root, "runtime/infrastructure/db/schema.py", "SCHEMA = " + repr(schema))
        query("SELECT payload FROM audit_log WHERE action=?")
        write(root, "scripts/bounded_history_allowlist.json", json.dumps({"runtime/daemon/probe_recovery.py:recover": "Synthetic reviewed legacy owner."}))
        expect(root, "stable justified function exception", 0)
        write(root, "scripts/bounded_history_allowlist.json", "{}")
        expect(root, "removing exception reveals debt", 1, "HISTORY001")
        write(root, path, "def broken(\n")
        expect(root, "syntax failure closes scan", 2, "scan incomplete")
    print("Bounded history synthetic validation PASS")


if __name__ == "__main__":
    main()
