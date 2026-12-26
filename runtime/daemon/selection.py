"""Joined definition reads and settings writes under the org teams gate."""
from __future__ import annotations

import asyncio
import time
from concurrent.futures import Future
from contextvars import copy_context
from typing import Any, Callable, TypeVar

import anyio

from runtime.infrastructure.team_move_store import TeamMoveError
from runtime.orchestrator.canonical_roster import canonical_roster
from runtime.orchestrator.team_move import DeferredTeamMove, selection_lock

_T = TypeVar("_T")


async def _selection_worker(operation: Callable[[], _T]) -> _T:
    """Join the callable itself, including cancellation during submission."""
    receipt: Future[_T] = Future()

    def run() -> None:
        # Submission can enqueue and then raise. Revoke only an unclaimed
        # operation. A claimed operation alone can complete this receipt.
        if not receipt.set_running_or_notify_cancel():
            return
        try:
            receipt.set_result(operation())
        except BaseException as exc:
            receipt.set_exception(exc)

    interrupted = None
    try:
        asyncio.get_running_loop().run_in_executor(None, copy_context().run, run)
    except BaseException as exc:
        if receipt.cancel():
            raise
        interrupted = exc
    done = asyncio.wrap_future(receipt)
    # Once interrupted, an enclosing ASGI cancel scope can cancel every
    # checkpoint and starve the SQLite worker. Keep the first interruption
    # for propagation and shield its join. Direct Task.cancel still arrives.
    with anyio.CancelScope() as scope:
        while not done.done():
            try:
                await asyncio.shield(done)
            except asyncio.CancelledError as exc:
                interrupted = interrupted or exc
                scope.shield = True
            except BaseException:
                break
    try:
        result = done.result()
    except BaseException as exc:
        if interrupted is not None:
            raise interrupted from exc
        raise
    if interrupted is not None:
        raise interrupted
    return result


async def select_producer(org: Any, owner: Any, agent: str, load: Callable[[], _T]) -> _T:
    """Caller holds teams_lock through the read and lifecycle decision."""
    def capture() -> _T:
        deadline = time.monotonic() + 5
        with selection_lock(org.db._lock, deadline):
            move = getattr(org.db, "_team_move_coordinator", None)
            if move is not None and agent in move.threads.selection_changes:
                raise DeferredTeamMove("producer_selection_unsettled")
        try:
            with canonical_roster(org.root, deadline=deadline):
                return load()
        except TeamMoveError as exc:
            raise DeferredTeamMove(exc.code) from exc
        finally:
            # Also validate before settling a missing or malformed definition.
            if owner is not None:
                with selection_lock(owner.admission.move.gate, deadline), selection_lock(org.db._lock, deadline):
                    owner.before_fifo()

    return await _selection_worker(capture)
