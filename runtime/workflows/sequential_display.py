"""Display-only run numbers. Never use these labels as workflow identities."""
from __future__ import annotations

import sqlite3


def run_display(conn: sqlite3.Connection, run_id: str) -> dict:
    # The org DB must never be VACUUMed or workflow_seq_runs rebuilt: implicit
    # rowids are the readable number, allocated by the original run INSERT.
    row = conn.execute('SELECT rowid AS run_number FROM workflow_seq_runs WHERE id=?', (run_id,)).fetchone()
    return dict(run_number=row[0], display_id=f'RUN-{row[0]}')


def start_receipt(conn: sqlite3.Connection, *, task_id: str, principal: str, session_id: str) -> dict:
    # Called only after the completion route authenticates the original callback.
    # Presentation adds no durable effect/receipt bytes and works on exact replay.
    rows = conn.execute('SELECT id, rowid AS run_number FROM workflow_seq_runs '
        'WHERE source_task_id=? AND source_principal=? AND source_session_id=? ORDER BY rowid LIMIT 8',
        (task_id, principal, session_id))
    return dict(ok=True, workflow_runs=[dict(run_id=row[0], run_number=row[1], display_id=f'RUN-{row[1]}') for row in rows])
