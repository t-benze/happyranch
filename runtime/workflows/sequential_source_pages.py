"""Own-current-source unfinished headers; a cursor never supplies authority."""
from __future__ import annotations

import asyncio
import base64
from contextlib import ExitStack
import json
import re
import time
from typing import Annotated, Any, Callable, Literal

from pydantic import Field

from runtime.workflows.sequential_contracts import Closed, Token
from runtime.workflows.sequential_history import _ReadBudget, _bytes, _decode, _require, _sql_budget
from runtime.workflows.sequential_views import ProjectionRefusal
from runtime.workflows.sequential_display import run_display


class SourceRunHeader(Closed):
    run_id: Token
    run_number: int
    display_id: str
    state: Literal['running', 'held', 'finished']
    progress: str | None
    cas: Annotated[int, Field(ge=0)]
    held_event_id: Token | None
    terminal_outcome: str | None


class SourceRunsPage(Closed):
    format: Literal['workflow-sequential-source-runs@2'] = 'workflow-sequential-source-runs@2'
    org_slug: str
    source_task_id: Token
    has_unfinished: bool
    runs: Annotated[tuple[SourceRunHeader, ...], Field(max_length=32)]
    next_cursor: str | None


def source_cursor(org: str, source: str, after: int) -> str:
    return base64.urlsafe_b64encode(_bytes(dict(v=1, kind='source', org=org,
        source=source, after=after))).decode('ascii').rstrip('=')


def source_after(cursor: str | None, org: str, source: str) -> int:
    if cursor is None:
        return 0
    try:
        if not re.fullmatch(r'[A-Za-z0-9_-]{1,2048}', cursor):
            raise ValueError('cursor')
        raw = base64.b64decode(cursor + '=' * (-len(cursor) % 4), altchars=b'-_', validate=True)
        value = json.loads(raw)
        if (type(value) is not dict or set(value) != {'v', 'kind', 'org', 'source', 'after'}
                or type(value['v']) is not int or value['v'] != 1 or value['kind'] != 'source'
                or value['org'] != org or value['source'] != source
                or type(value['after']) is not int or not 0 < value['after'] <= 9223372036854775807
                or cursor != source_cursor(org, source, value['after'])):
            raise ValueError('cursor')
        return value['after']
    except (ValueError, TypeError, KeyError, UnicodeError, RecursionError):
        raise ProjectionRefusal('sequential_cursor_invalid', 422) from None


def _page(conn: Any, org: Any, task_id: str, principal: str, session_id: str,
          after: int, budget: _ReadBudget) -> SourceRunsPage:
    from runtime.infrastructure.workflow_task_ownership import selected_owner
    from runtime.workflows.sequential_initiator import _audience, observe_dependencies
    from runtime.workflows.sequential_source_history import session_mode
    from runtime.workflows.sequential_source_questions import has_unfinished, unfinished_page
    runs, more, exists = [], None, False
    if selected_owner(conn, task_id, org.slug)[0] == 'seq_source_wait_set':
        _, narrow = session_mode(conn, budget)
        wait = _audience(conn, task_id, principal, session_id, budget, current=True, targeted=narrow)
        if narrow:
            _require(conn.execute('SELECT 1 FROM workflow_seq_source_memberships WHERE wait_set_id=? LIMIT 1',
                (wait['id'],)).fetchone() is not None, 'initiator_membership_missing')
            exists = has_unfinished(conn, task_id, budget)
            rows, more = unfinished_page(conn, task_id, wait['id'], budget, after=after)
            runs = [dict(run_id=row['id'], **{key: row[key] for key in
                ('state', 'progress', 'cas', 'held_event_id', 'terminal_outcome')}) for row in rows]
        else:
            # Positive compatibility choice: keep the complete source reader,
            # then page its authenticated headers. No error-driven fallback.
            state = observe_dependencies(conn, org.db, task_id)
            exists = state['has_unfinished']
            selected = []
            for row in state['runs']:
                budget.step()
                position = conn.execute('SELECT rowid FROM workflow_seq_runs WHERE id=?', (row['run_id'],)).fetchone()[0]
                if row['state'] != 'finished' and position > after:
                    selected.append((position, row))
            selected.sort(key=lambda item: item[0])
            runs = [row for _, row in selected[:32]]
            more = selected[31][0] if len(selected) > 32 else None
    runs = [dict(row, **run_display(conn, row['run_id'])) for row in runs]
    return SourceRunsPage(org_slug=org.slug, source_task_id=task_id, has_unfinished=exists,
        runs=tuple(SourceRunHeader.model_validate(row) for row in runs),
        next_cursor=source_cursor(org.slug, task_id, more) if more is not None else None)


async def read_source_runs(org: Any, *, task_id: str, principal: str, session_id: str,
                           cursor: str | None, revalidate: Callable[[], None]) -> SourceRunsPage:
    """Same native session, binding lease and authority fence as start-context/v2."""
    from runtime.workflows.sequential_coding_evidence import _current_authority
    from runtime.workflows.sequential_start_discovery import read_start_source_v2
    budget = _ReadBudget()
    after = source_after(cursor, org.slug, task_id)
    with org.db.coherent_read_view() as conn, _sql_budget(conn, budget):
        read_start_source_v2(conn, org, task_id=task_id, principal=principal,
            session_id=session_id, budget=budget)
    authority = org.workflow_authority
    capture = authority.capture_admission()
    budget.check()
    async with asyncio.timeout(max(0, budget.deadline - time.monotonic())), \
            authority._async_writer_lock, org.teams_lock, org.db_lock:
        with ExitStack() as fences:
            for name in capture.profile_names:
                budget.step()
                fences.enter_context(authority._profile_coordinator.profile_read(name))
            fences.enter_context(authority._publisher_lock)
            fences.enter_context(org.db._lock)
            fences.enter_context(org.sessions.binding_lease(task_id, principal))
            conn = org.db._conn
            if conn.in_transaction:
                raise ProjectionRefusal('sequential_reader_transaction')
            conn.execute('BEGIN')
            try:
                with _sql_budget(conn, budget):
                    revalidate()
                    source = read_start_source_v2(conn, org, task_id=task_id, principal=principal,
                        session_id=session_id, budget=budget)
                    _current_authority(conn, authority, capture, budget)
                    snapshot = _decode(capture.ready.snapshot_bytes, budget)
                    if not any(a['name'] == principal and a['role'] == 'manager' and a['status'] == 'active'
                            and a['executor'] and a['team'] == source['team'] for a in snapshot['agents']):
                        raise ProjectionRefusal('sequential_authority_denied', 403)
                    value = _page(conn, org, task_id, principal, session_id, after, budget)
                    raw = _bytes(value.model_dump(mode='json'))
                    budget.reserve(96 * len(raw) + 4096)
                    if len(raw) > 262144:
                        raise ProjectionRefusal('sequential_context_too_large')
                    _current_authority(conn, authority, capture, budget)
                    revalidate()
                    return value
            finally:
                conn.rollback()
