"""Call-local native journal data; no ownership or closure conclusions."""
from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any


@dataclass
class _Read:
    connection: sqlite3.Connection
    meter: Any
    enabled: bool = False
    versions: dict[str, str | None] = field(default_factory=dict)
    data: dict[tuple[str, str], dict] = field(default_factory=dict)


_reads: ContextVar[tuple[_Read, ...]] = ContextVar('native_journal_reads', default=())


@contextmanager
def journal_read_scope(conn: sqlite3.Connection, meter: Any) -> Iterator[None]:
    """The SQL meter owner also owns the lifetime of retained journal data."""
    scopes = _reads.get()
    if scopes and scopes[-1].connection is conn and scopes[-1].meter is meter:
        yield
        return
    inherited = any(scope.connection is conn and scope.enabled for scope in scopes)
    token = _reads.set((*scopes, _Read(conn, meter, enabled=inherited)))
    try:
        yield
    finally:
        _reads.reset(token)


def enable_journal_sharing(conn: sqlite3.Connection) -> None:
    """Only the recognized new-layout reader elects this data acquisition."""
    for scope in _reads.get():
        if scope.connection is conn:
            scope.enabled = True


def _scope(conn: sqlite3.Connection, meter: Any = None) -> _Read | None:
    if conn.in_transaction:
        return next((scope for scope in reversed(_reads.get()) if scope.connection is conn
            and scope.enabled and (meter is None or scope.meter is meter)), None)
    return None


def sharing_journal(conn: sqlite3.Connection, meter: Any = None) -> bool:
    return _scope(conn, meter) is not None


def invalidate_journal(conn: sqlite3.Connection) -> None:
    """Called by the native control-row SQL writer, before any mutation."""
    for scope in _reads.get():
        if scope.connection is conn:
            scope.versions.clear()
            scope.data.clear()


def read_journal(conn: sqlite3.Connection, root_id: str, meter: Any = None) -> tuple[str, dict] | None:
    """Acquire and charge one exact stored text on one open transaction/meter.

    Negative ancestors have the same lifetime and invalidation as positive rows.
    Callers must authenticate current native rows, ancestry and receipts afresh.
    The native writer invalidates all active copies, including nested meters.
    """
    from runtime.infrastructure.task_pause_controls import decode_journal
    from runtime.workflows.coding_authority_history import _bounded_rows
    from runtime.workflows._read_exhaustion import journal_charge

    scope = _scope(conn, meter)
    if scope is None:
        raise RuntimeError('journal_read_scope_required')
    if root_id not in scope.versions:
        budget = scope.meter
        budget.reserve(512 + 2 * len(root_id.encode('utf8')))
        columns = ('root_task_id', 'schema_version', 'held', 'generation', 'paused_at',
            'resumed_at', 'updated_at', 'actor', 'release_pending_generation', 'admission_journal_json')
        allowed = (('text',), ('integer',), ('integer',), ('integer',), ('text', 'null'),
            ('text', 'null'), ('text',), ('text',), ('integer', 'null'), ('text',))
        # Preserve the native engine reader's pre-fetch type/length and copy
        # gates for EVERY control cell, not just the journal column.
        with journal_charge(budget):
            rows = list(_bounded_rows(conn, 'task_pause_controls', columns, allowed, budget,
                where='root_task_id=?', args=(root_id,), maximum=1))
        if not rows:
            scope.versions[root_id] = None
        else:
            values = rows[0][:len(columns)]
            raw = values[-1]
            with journal_charge(budget):
                budget.reserve(512 + 128 * len(columns) + 2 * sum(
                    len(value.encode('utf8')) for value in values if type(value) is str))
                budget.reserve(24 * len(raw.encode('utf8')) + 512)
            # The stored text is retained together with its decoded data. No
            # independently obtained version, digest or validation is a key.
            scope.data[(root_id, raw)] = decode_journal(raw)
            scope.versions[root_id] = raw
    raw = scope.versions[root_id]
    return None if raw is None else (raw, scope.data[(root_id, raw)])
