"""Timer-driven THR-200 thread reply breaker half-open probe producer."""
from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from runtime.config import THREAD_REPLY_BREAKER_COOLDOWN_SECONDS
from runtime.daemon.thread_queue import ThreadJob
from runtime.daemon.thread_runner import _breaker_executor_key
from runtime.infrastructure.async_work import joined_thread
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.prompt_loader import load_agent

if TYPE_CHECKING:
    from runtime.infrastructure.database import Database
    from runtime.orchestrator.thread_move import ThreadMoveAdmission

logger = logging.getLogger(__name__)


def _held_uncommitted(
    db: Database, threads: ThreadMoveAdmission, agent_name: str,
) -> bool:
    with db._lock:
        return threads.held_uncommitted(agent_name) is not None


async def thread_breaker_scheduler_loop(state, *, interval_seconds: float = 5.0) -> None:
    while True:
        for org in list(state.orgs_snapshot().values()):
            try:
                from runtime.infrastructure.thread_archive import publish_thread_event

                async with org.db_lock:
                    guest_events = await joined_thread(org.db.sweep_thread_guests)
                for event in guest_events:
                    await publish_thread_event(org, org.slug, **event, speaker="daemon",
                                               kind="system", preview="guest ended")
            except Exception:
                logger.exception("thread guest expiry sweep failed for org %s", org.slug)
            try:
                # Existing native publishers retain generation, dedup, Pause and
                # original-owner eligibility. Unlock grants no new authority.
                from runtime.org_secrets.store import store_for
                secrets = store_for(org.root)
                await asyncio.to_thread(secrets.probe)
                if not await asyncio.to_thread(secrets.ready):
                    continue
                await asyncio.to_thread(org.orchestrator.redeliver_team_move_tasks)
                move = getattr(org.db, "_team_move_coordinator", None)
                if move is not None:
                    for token in await asyncio.to_thread(move.threads.runnable_tokens):
                        await org.thread_queue.put_once(ThreadJob(org_slug=org.slug, invocation_token=token))
                keys = {}
                deliveries = await asyncio.to_thread(org.db.list_reply_delivery_states)
                for delivery in deliveries:
                    if move is not None:
                        if await asyncio.to_thread(
                            _held_uncommitted, org.db, move.threads, delivery.agent_name,
                        ):
                            continue
                    agent = load_agent(OrgPaths(root=org.root), delivery.agent_name)
                    if agent is None:
                        continue
                    keys[(delivery.thread_id, delivery.agent_name)] = (
                        _breaker_executor_key(
                            agent.executor.lower(), agent.model, state.settings,
                        )
                    )
                entries = await asyncio.to_thread(
                    org.db.mint_due_thread_reply_breaker_probes,
                    no_episode_executor_keys=keys,
                    cooldown_seconds=THREAD_REPLY_BREAKER_COOLDOWN_SECONDS,
                )
                for entry in entries:
                    await org.thread_queue.put_once(ThreadJob(
                        org_slug=org.slug, invocation_token=entry.invocation_token,
                    ))
            except Exception:
                logger.exception("thread breaker probe sweep failed for org %s", org.slug)
        await asyncio.sleep(interval_seconds)
