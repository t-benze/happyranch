"""Join blocking native work without releasing coroutine gates on cancellation."""
from __future__ import annotations

import asyncio
from typing import Any, Callable


async def joined_thread(operation: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """Keep the caller's async ownership until the SAME worker actually exits.

    Cancelling to_thread alone abandons its still-running transaction. Callers
    may hold coroutine gates, so defer cancellation until native retirement.
    """
    work = asyncio.create_task(asyncio.to_thread(operation, *args, **kwargs))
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
