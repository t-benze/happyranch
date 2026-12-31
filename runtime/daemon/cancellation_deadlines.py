"""Independent, bounded rediscovery of committed sequential cancellations."""
from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from typing import Any, Callable, TypeVar

from runtime.daemon.coding_startup_validation import reason
from runtime.workflows.sequential_cancellation_tail import settle_cancellation
from runtime.workflows.sequential_history import _ReadBudget, _require, _sql_budget, read_sequential_layout
from runtime.workflows.sequential_refusals import observe_refusals

_LOG = logging.getLogger(__name__)
_PAGE = 32
_WORKERS = 2
_Cursor = tuple[int, int] | None


def _page(org: Any, cursor: _Cursor, *, cleanup: bool = False) -> tuple[list[str], _Cursor]:
    """Freeze an upper key per pass. No proof or native work under this reader."""
    with org.db.coherent_read_view() as conn:
        budget = _ReadBudget()
        with _sql_budget(conn, budget):
            layout = read_sequential_layout(conn)
            if not layout.sequential or layout.schema_version != 2:
                return [], None
            # The partial engine index carries rowid, so an invalid run
            # identity cannot strand the discovery cursor. Classic layouts
            # page physical keys, including finished rows, without a sort.
            source = ("workflow_seq_runs INDEXED BY workflow_seq_headroom_runs "
                      "WHERE engine_version=2 AND state IN ('running','held')"
                      if layout.pending and not cleanup else "workflow_seq_runs WHERE 1")
            if cursor is None:
                with closing(conn.execute(f'SELECT rowid FROM {source} ORDER BY rowid DESC LIMIT 1')) as rows:
                    budget.candidate()
                    budget.reserve(64)
                    row = rows.fetchone()
                if row is None:
                    return [], None
                after, upper = 0, row[0]
            else:
                after, upper = cursor
            ids = []
            # Finished runs are absent from the partial index. Filter within
            # the physical page, never by an unbounded search for 32 matches.
            target = ("state='finished' AND (terminal_outcome='failed' OR (terminal_outcome='cancelled' "
                      "AND EXISTS (SELECT 1 FROM workflow_seq_visits v WHERE v.run_id=workflow_seq_runs.id "
                      "AND v.ordinal=workflow_seq_runs.visit_count AND v.session_id IS NULL))) AND EXISTS ("
                      "SELECT 1 FROM workflow_seq_events e WHERE e.id=workflow_seq_runs.last_event_id "
                      "AND e.kind='cancellation_finished')" if cleanup else
                      "state='running' AND progress='cancelling'")
            query = (f"SELECT rowid, CASE WHEN engine_version=2 AND {target} "
                     "AND org_slug=? AND typeof(id)='text' AND length(CAST(id AS BLOB)) BETWEEN 1 AND 128 "
                     f"THEN CAST(id AS BLOB) END FROM {source} AND rowid>? AND rowid<=? ORDER BY rowid LIMIT ?")
            with closing(conn.execute(query, (org.slug, after, upper, _PAGE))) as rows:
                count = 0
                for position, raw in rows:
                    budget.candidate()
                    budget.reserve(1024)
                    _require(type(position) is int and after < position <= upper, 'cancellation_discovery_invalid')
                    after = position
                    count += 1
                    if raw is not None and raw.isascii() and b'\0' not in raw:
                        ids.append(raw.decode('ascii'))
            return ids, (after, upper) if count == _PAGE and after < upper else None


def _turn(org: Any, cursor: _Cursor) -> _Cursor:
    ids, following = _page(org, cursor)
    for run_id in ids:
        if org._runner_admission_closed:
            break
        try:
            with observe_refusals(org.db, 'cancellation_deadline', run_id=run_id):
                settle_cancellation(org, run_id, settlement=True)
        except Exception:
            # Already reported. A refused run cannot starve later keys.
            continue
    return following


def _cleanup_turn(org: Any, cursor: _Cursor) -> tuple[_Cursor, list[str]]:
    from runtime.workflows.sequential_cancel_cleanup import discover
    from runtime.workflows.sequential_cancel_clock import observe_drain
    due = []
    ids, following = _page(org, cursor, cleanup=True)
    for run_id in ids:
        if org._runner_admission_closed:
            break
        try:
            with observe_refusals(org.db, 'cancellation_cleanup', run_id=run_id):
                observe_drain(org, run_id)
                if discover(org, run_id):
                    due.append(run_id)
        except Exception:
            continue  # Retain unknown custody and advance to the next key.
    return following, due


_NoticeKey = tuple[str, str] | tuple[int]
_NoticeCursor = tuple[_NoticeKey, _NoticeKey] | None


def _notice_page(org: Any, cursor: _NoticeCursor) -> tuple[list[str], _NoticeCursor]:
    """Page pending keys, or physical inbox rows on classic storage.

    The event and run discriminate shutdown failures without decoding inbox
    bodies. This is only a hint. Normal source readiness and admission still
    own delivery, including when the notice is beyond the current page.
    """
    with org.db.coherent_read_view() as conn:
        budget = _ReadBudget()
        with _sql_budget(conn, budget):
            layout = read_sequential_layout(conn)
            if not layout.sequential or layout.schema_version != 2:
                return [], None
            source = ("CASE WHEN typeof(p.initiator_task_id)='text' AND "
                      "length(CAST(p.initiator_task_id AS BLOB)) BETWEEN 1 AND 128 THEN p.initiator_task_id END")
            if layout.pending:
                table = 'workflow_seq_pending'
                key = '(p.initiator_task_id,p.notification_id)'
                projection = (f"{source},CASE WHEN typeof(p.notification_id)='text' AND "
                              "length(CAST(p.notification_id AS BLOB)) BETWEEN 1 AND 128 THEN p.notification_id END")
                order = 'p.initiator_task_id,p.notification_id'
                reverse = 'p.initiator_task_id DESC,p.notification_id DESC'
                first = ('', '')
                bind = '(?,?)'
            else:
                table = 'workflow_seq_inbox'
                key = projection = order = 'p.rowid'
                reverse = 'p.rowid DESC'
                first = (0,)
                bind = '?'
            if cursor is None or len(cursor[0]) != len(first):
                with closing(conn.execute(f'SELECT {projection} FROM {table} p ORDER BY {reverse} LIMIT 1')) as rows:
                    budget.candidate()
                    budget.reserve(2048)
                    row = rows.fetchone()
                if row is None:
                    return [], None
                after, upper = first, tuple(row)
                _require(None not in upper, 'publication_discovery_invalid')
            else:
                after, upper = cursor
            query = f"""SELECT {projection}, CASE WHEN EXISTS (
                SELECT 1 FROM workflow_seq_inbox i
                CROSS JOIN workflow_seq_runs r ON r.id=i.run_id
                CROSS JOIN workflow_seq_events e ON e.id=i.event_id AND e.run_id=r.id
                WHERE i.initiator_task_id=p.initiator_task_id AND i.notification_id=p.notification_id
                AND r.org_slug=? AND r.engine_version=2 AND r.state='finished' AND r.terminal_outcome='failed'
                AND r.source_task_id=i.initiator_task_id AND r.source_principal=i.initiator_principal
                AND r.last_event_id=e.id AND e.kind='cancellation_finished'
                AND NOT EXISTS (SELECT 1 FROM workflow_seq_consumed_notifications c
                    WHERE c.initiator_task_id=i.initiator_task_id AND c.notification_id=i.notification_id)
                ) THEN {source} END
                FROM {table} p WHERE {key}>{bind} AND {key}<={bind} ORDER BY {order} LIMIT ?"""
            ids = {}
            with closing(conn.execute(query, (org.slug, *after, *upper, _PAGE))) as rows:
                count = 0
                while count < _PAGE:
                    budget.candidate()
                    budget.reserve(4096)
                    row = rows.fetchone()
                    if row is None:
                        break
                    position = tuple(row[:-1])
                    _require(None not in position and after < position <= upper, 'publication_discovery_invalid')
                    after = position
                    count += 1
                    if row[-1] is not None:
                        ids[row[-1]] = None
            return list(ids), (after, upper) if count == _PAGE and after < upper else None


def _notice_turn(org: Any, cursor: _NoticeCursor) -> _NoticeCursor:
    bridge = getattr(org.orchestrator, '_workflow_continuation', None)
    if bridge is None or getattr(org.orchestrator, '_queue', None) is None:
        return None
    ids, following = _notice_page(org, cursor)
    for task_id in ids:
        if org._runner_admission_closed:
            break
        try:
            bridge.publish_ready(task_id)
        except Exception as exc:
            _LOG.warning('cancellation_notice_deferred reason=%s', type(exc).__name__)
    return following


_Position = TypeVar('_Position')
_Result = TypeVar('_Result')


async def _owned_turn(org: Any, pool: ThreadPoolExecutor, cursor: _Position | None,
                      turn: Callable[[Any, _Position | None], _Result]) -> _Result | None:
    with org._runner_lifetime() as admitted:
        if not admitted or reason(org.db):
            return None
        work = asyncio.get_running_loop().run_in_executor(pool, turn, org, cursor)
        cancelled = None
        while not work.done():
            try:
                await asyncio.shield(work)
            except asyncio.CancelledError as exc:
                cancelled = cancelled or exc
            except Exception:
                break
        try:
            return work.result()
        finally:
            if cancelled is not None:
                raise cancelled


async def cancellation_deadlines(state: Any) -> None:
    """Queue publication must never occupy a deadline worker."""
    async with asyncio.TaskGroup() as lanes:
        lanes.create_task(_serve(state, 'deadline', _turn))
        lanes.create_task(_serve(state, 'notice', _notice_turn))
        lanes.create_task(_cleanup_service(state))


async def _cleanup_service(state: Any) -> None:
    """At most two active calls, no executor backlog. Overflow stays on disk."""
    from runtime.workflows.sequential_cancel_cleanup import retry

    active: dict[tuple[int, str], asyncio.Task] = {}
    with ThreadPoolExecutor(max_workers=_WORKERS, thread_name_prefix='cancel-control') as pool:
        def offer(org: Any, ids: list[str]) -> None:
            for key, task in list(active.items()):
                if task.done():
                    del active[key]
                    try:
                        task.result()
                    except (Exception, asyncio.CancelledError) as exc:
                        _LOG.warning('cancellation_retry_deferred reason=%s', type(exc).__name__)
            for run_id in ids:
                if len(active) == _WORKERS:
                    break
                key = (id(org), run_id)
                if key not in active:
                    active[key] = asyncio.create_task(_owned_turn(org, pool, run_id, retry))
        try:
            await _serve(state, 'cleanup', _cleanup_turn, offer=offer)
        finally:
            await _join(active)


async def _join(running: dict) -> None:
    join = asyncio.gather(*running.values(), return_exceptions=True)
    while not join.done():
        try:
            await asyncio.shield(join)
        except asyncio.CancelledError:
            continue


async def _serve(state: Any, name: str, turn: Callable[[Any, _Position | None], Any],
                 *, offer: Callable[[Any, list[str]], None] | None = None) -> None:
    """At most one page per attachment in flight in this pool."""
    loop = asyncio.get_running_loop()
    running: dict[int, asyncio.Task] = {}
    turns: dict[int, tuple[float, _Position | None]] = {}
    with ThreadPoolExecutor(max_workers=_WORKERS, thread_name_prefix=f'cancel-{name}') as pool:
        try:
            while True:
                attached = {id(org): org for org in state.orgs_snapshot().values()}
                for key, task in list(running.items()):
                    if task.done():
                        del running[key]
                        following = None
                        try:
                            following = task.result()
                            if offer is not None and following is not None:
                                following, ids = following
                                if key in attached:
                                    offer(attached[key], ids)
                        except (Exception, asyncio.CancelledError) as exc:
                            _LOG.warning('cancellation_%s_deferred reason=%s', name, type(exc).__name__)
                        turns[key] = (loop.time() + (0 if following else .5), following)
                for key in turns.keys() - attached.keys():
                    del turns[key]
                for key in attached:
                    turns.setdefault(key, (0, None))
                for key in sorted(turns, key=lambda item: turns[item][0]):
                    if len(running) == _WORKERS:
                        break
                    due, cursor = turns[key]
                    if key not in running and due <= loop.time():
                        running[key] = asyncio.create_task(_owned_turn(attached[key], pool, cursor, turn))
                await asyncio.sleep(.1)
        finally:
            # Keep org admission until the same futures retire, even when
            # shutdown also cancels the registered runner tasks directly.
            await _join(running)
