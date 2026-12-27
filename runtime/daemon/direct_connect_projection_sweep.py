"""THR-160 daemon-owned periodic direct-connect projection recovery.

The receipt-only ``/connect`` boundary never invokes this module. Instead,
the daemon periodically projects unprojected receipts so browser closure cannot
leave a direct-connect operation permanently nonlaunchable.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import TYPE_CHECKING
from collections.abc import Callable

from runtime.daemon import direct_connect_projection
from runtime.daemon.org_state import _OrgBusyError
from runtime.org_secrets.content import admit_attached
from runtime.org_secrets.matching import Snapshot
from runtime.org_secrets.names import SecretError
from runtime.daemon.direct_connect_store import DirectConnectAuthorityStore

if TYPE_CHECKING:
    from runtime.daemon.state import DaemonState


logger = logging.getLogger("happyranch.daemon.direct_connect_projection_sweep")


def _sweep_once(
    store: DirectConnectAuthorityStore,
    profile_coordinator=None,
    *, content_snapshot: Callable[[], Snapshot],
    stopping: Callable[[], bool] | None = None,
) -> None:
    """Project only the latest accepted candidate per parent lifecycle."""
    for operation_id in store.list_latest_operations_pending_projection():
        try:
            snapshot = content_snapshot()
            if profile_coordinator is None:
                direct_connect_projection.project(store, operation_id, content_snapshot=snapshot)
            else:
                direct_connect_projection.project(
                    store,
                    operation_id,
                    profile_coordinator=profile_coordinator,
                    content_snapshot=snapshot,
                )
        except SecretError:
            # Retained authored input is refused before a plan/claim/probe.
            logger.warning("direct-connect content admission refused")
        except Exception:
            logger.exception("direct-connect projection sweep failed for operation %s", operation_id)
        # The reader admitted the first item. Check the shutdown fence
        # before taking another, even after a failed attempt.
        if stopping is not None and stopping():
            break


async def direct_connect_projection_sweep_loop(
    state: DaemonState, *, interval_seconds: int = 3,
) -> None:
    """Periodically project direct-connect receipts on the daemon's authority store."""
    def stopping() -> bool:
        with state._org_map_lock:
            return state._runner_shutdown

    while True:
        t0 = time.monotonic()
        try:
            with state.direct_connect_reader() as store:
                if store is None:
                    logger.error("direct-connect projection sweep skipped: authority store unavailable")
                else:
                    # Cancelling the loop does not stop a submitted thread. Keep
                    # its generation pinned until the original invocation exits.
                    work = asyncio.create_task(asyncio.to_thread(
                        _sweep_once, store, state.profile_coordinator,
                        content_snapshot=lambda: admit_attached(state),
                        stopping=stopping,
                    ))
                    cancellation = None
                    while not work.done():
                        try:
                            await asyncio.shield(work)
                        except asyncio.CancelledError as exc:
                            cancellation = cancellation or exc
                    work.result()
                    if cancellation is not None:
                        raise cancellation
        except _OrgBusyError:
            logger.warning("direct-connect projection sweep skipped: attachment retiring")
        duration = time.monotonic() - t0
        state.metrics_registry.record_loop_tick(
            "direct_connect_projection_sweep", interval_seconds, duration,
        )
        await asyncio.sleep(interval_seconds)
