"""Independent, bounded rediscovery of committed sequential cancellations."""
from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from typing import Any

from runtime.daemon.coding_startup_validation import reason
from runtime.workflows.sequential_cancellation_tail import settle_cancellation
from runtime.workflows.sequential_history import _ReadBudget, _require, _sql_budget, read_sequential_layout
from runtime.workflows.sequential_refusals import observe_refusals

_LOG = logging.getLogger(__name__)
_PAGE = 32
_WORKERS = 2
_Cursor = tuple[int, int] | None


def _page(org: Any, cursor: _Cursor) -> tuple[list[str], _Cursor]:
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
                      if layout.pending else "workflow_seq_runs WHERE 1")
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
            query = ("SELECT rowid, CASE WHEN engine_version=2 AND state='running' AND progress='cancelling' "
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


async def _owned_turn(org: Any, pool: ThreadPoolExecutor, cursor: _Cursor) -> _Cursor:
    with org._runner_lifetime() as admitted:
        if not admitted or reason(org.db):
            return None
        work = asyncio.get_running_loop().run_in_executor(pool, _turn, org, cursor)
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
    """At most one page per attachment in flight, independent of Stop and reaper."""
    loop = asyncio.get_running_loop()
    running: dict[int, asyncio.Task] = {}
    turns: dict[int, tuple[float, _Cursor]] = {}
    with ThreadPoolExecutor(max_workers=_WORKERS, thread_name_prefix='cancel-deadline') as pool:
        try:
            while True:
                attached = {id(org): org for org in state.orgs_snapshot().values()}
                for key, task in list(running.items()):
                    if task.done():
                        del running[key]
                        following = None
                        try:
                            following = task.result()
                        except (Exception, asyncio.CancelledError) as exc:
                            _LOG.warning('cancellation_deadline_deferred reason=%s', type(exc).__name__)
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
                        running[key] = asyncio.create_task(_owned_turn(attached[key], pool, cursor))
                await asyncio.sleep(.1)
        finally:
            # Keep org admission until the same futures retire, even when
            # shutdown also cancels the registered runner tasks directly.
            join = asyncio.gather(*running.values(), return_exceptions=True)
            while not join.done():
                try:
                    await asyncio.shield(join)
                except asyncio.CancelledError:
                    continue
