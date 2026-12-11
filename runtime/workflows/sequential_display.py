"""Display-only run numbers. Never use these labels as workflow identities."""
from __future__ import annotations

import sqlite3


def run_display(conn: sqlite3.Connection, run_id: str) -> dict:
    # The org DB must never be VACUUMed or workflow_seq_runs rebuilt: implicit
    # rowids are the readable number, allocated by the original run INSERT.
    row = conn.execute('SELECT rowid AS run_number FROM workflow_seq_runs WHERE id=?', (run_id,)).fetchone()
    return dict(run_number=row[0], display_id=f'RUN-{row[0]}')


def start_receipt(conn: sqlite3.Connection, *, org_slug: str, task_id: str, principal: str,
                  session_id: str, operation_keys: tuple[str, ...]) -> dict:
    # Called only after the completion route authenticates the original callback.
    # Point reads use the existing unique operation index, independent of source
    # history size. Presentation never changes durable effect/receipt bytes.
    runs = []
    for key in operation_keys:
        row = conn.execute('SELECT id, rowid AS run_number FROM workflow_seq_runs '
            'WHERE org_slug=? AND source_principal=? AND source_task_id=? AND start_operation_key=? '
            'AND source_session_id=?', (org_slug, principal, task_id, key, session_id)).fetchone()
        if row is not None:
            runs.append(dict(run_id=row[0], run_number=row[1], display_id=f'RUN-{row[1]}'))
    return dict(ok=True, workflow_runs=runs)
