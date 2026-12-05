"""Join blocking native work without releasing coroutine gates on cancellation."""
from __future__ import annotations

import asyncio
from concurrent.futures import Future
from contextvars import ContextVar, copy_context
from functools import partial
from queue import Empty, SimpleQueue
import threading
from typing import Any, Callable


class _WorkerBridge:
    """Return joined native calls to the worker already waiting on this loop."""

    def __init__(self) -> None:
        self.calls: SimpleQueue = SimpleQueue()
        self.gate = threading.Lock()
        self.active = True

    def submit(self, operation: Callable[[], Any]) -> Future | None:
        with self.gate:
            if not self.active:
                return None
            result: Future = Future()
            self.calls.put((copy_context(), operation, result))
            return result

    @staticmethod
    def run(call: tuple) -> None:
        context, operation, result = call
        if not result.set_running_or_notify_cancel():
            return
        try:
            value = context.run(operation)
        except BaseException as exc:
            result.set_exception(exc)
        else:
            result.set_result(value)

    def close(self) -> None:
        with self.gate:
            self.active = False
        # Retire every accepted call. Context inherited by detached work must
        # fall back to ordinary offload after this original worker returns.
        while True:
            try:
                call = self.calls.get_nowait()
            except Empty:
                return
            self.run(call)


_worker_bridge: ContextVar[_WorkerBridge | None] = ContextVar('joined_native_worker', default=None)


def run_coroutine_on_worker(coroutine: Any, loop: asyncio.AbstractEventLoop) -> Any:
    """Wait without occupying a pool slot needed by the coroutine's native work.

    The caller must leave Database locks/writers before crossing to the loop.
    Native calls keep this original worker and the coroutine's captured context;
    no extra executor, worker capacity or admission limit is introduced.
    """
    bridge = _WorkerBridge()
    token = _worker_bridge.set(bridge)
    try:
        result = asyncio.run_coroutine_threadsafe(coroutine, loop)
        while not result.done():
            try:
                call = bridge.calls.get(timeout=0.05)
            except Empty:
                continue
            bridge.run(call)
        return result.result()
    finally:
        try:
            bridge.close()
        finally:
            _worker_bridge.reset(token)


async def joined_thread(operation: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Keep the caller's async ownership until the SAME worker actually exits.

    Cancelling to_thread alone abandons its still-running transaction. Callers
    may hold coroutine gates, so defer cancellation until native retirement.
    """
    bridge = _worker_bridge.get()
    submitted = bridge.submit(partial(operation, *args, **kwargs)) if bridge is not None else None
    work = (asyncio.wrap_future(submitted) if submitted is not None else
        asyncio.create_task(asyncio.to_thread(operation, *args, **kwargs)))
    cancellation = None
    while not work.done():
        try:
            await asyncio.shield(work)
        except asyncio.CancelledError as exc:
            cancellation = cancellation or exc
        except BaseException:
            # Consume the SAME worker's outcome below; its failure must not
            # replace a cancellation already delivered to this caller.
            break
    try:
        result = work.result()
    except BaseException as exc:
        if cancellation is not None:
            raise cancellation from exc
        raise
    if cancellation is not None:
        raise cancellation
    return result
