"""Periodic thread maintenance, including reply breaker half-open probes."""
from __future__ import annotations

import asyncio
import json
import logging
from typing import TYPE_CHECKING

from runtime.config import THREAD_REPLY_BREAKER_COOLDOWN_SECONDS
from runtime.daemon.thread_queue import ThreadJob
from runtime.daemon.thread_runner import _breaker_executor_key
from runtime.infrastructure.async_work import joined_thread
from runtime.infrastructure.db.task_discussions import settle_task_discussion
from runtime.infrastructure.thread_archive import publish_thread_event
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.prompt_loader import load_agent

if TYPE_CHECKING:
    from sqlite3 import Row

    from runtime.daemon.org_state import OrgState
    from runtime.infrastructure.database import Database
    from runtime.orchestrator.thread_move import ThreadMoveAdmission

logger = logging.getLogger(__name__)


def _held_uncommitted(
    db: Database, threads: ThreadMoveAdmission, agent_name: str,
) -> bool:
    with db._lock:
        return threads.held_uncommitted(agent_name) is not None


def _settle_if_active(org: OrgState, root_id: str) -> tuple[str, int] | None:
    # teams_lock spans this read through settlement. Materialize before
    # loading files so the canonical roster read never owns Database._lock.
    row = org.db.execute(
        "SELECT state, thread_id, audience_json FROM task_thread_links WHERE root_task_id=?", (root_id,),
    ).fetchone()
    if row is None:
        return None
    if row["state"] != "pending":
        return settle_task_discussion(org.db, root_id)
    # Only skip retirements proven at confirmation. Older snapshots had
    # exclusively active readers. Never infer retirement from a missing file.
    audience = json.loads(row["audience_json"])
    inactive = set(audience.get("inactive_agents", ()))
    paths = OrgPaths(root=org.root)
    thread_id = row["thread_id"]
    for agent in org.db.list_thread_participant_names_for_threads([thread_id])[thread_id]:
        if agent not in inactive and load_agent(paths, agent) is None:
            logger.warning("Deferring task discussion %s/%s: no active definition for %s",
                           org.slug, root_id, agent)
            return None
    # Membership writes permanently withhold pending links. The writer
    # rechecks the claim and audience even if the roster changed meanwhile.
    return settle_task_discussion(org.db, root_id)


async def deliver_task_discussion(org: OrgState, root_id: str) -> None:
    try:
        with org._runner_lifetime() as admitted:
            if not admitted:
                return
            # Serialize one result with archive, SQL cleanup and compensation.
            async with org.teams_lock, org.db_lock:
                event = await joined_thread(_settle_if_active, org, root_id)
            if event is not None:
                thread_id, seq = event
                await publish_thread_event(org, org.slug, thread_id=thread_id, seq=seq,
                                           speaker="daemon", kind="system")
    except Exception:
        logger.exception("Task discussion delivery failed for %s/%s", org.slug, root_id)


def _pending_page(db: Database, after: str) -> list[Row]:
    # Bound even a backlog of unfinished roots. Filtering by terminal
    # status before LIMIT could scan every pending link on every tick.
    return db.execute(
        """SELECT l.root_task_id, t.status FROM task_thread_links l INDEXED BY idx_task_thread_links_pending
           LEFT JOIN tasks t ON t.id=l.root_task_id
           WHERE l.state='pending' AND l.root_task_id>?
           ORDER BY l.root_task_id LIMIT 16""", (after,),
    ).fetchall()


async def drain_task_discussions(org: OrgState, after: str) -> str:
    with org._runner_lifetime() as admitted:
        if not admitted:
            return after
        async with org.db_lock:
            page = await joined_thread(_pending_page, org.db, after)
    for row in page:
        if row["status"] in ("completed", "failed", "cancelled", "superseded"):
            await deliver_task_discussion(org, row["root_task_id"])
    return page[-1]["root_task_id"] if page else ""


async def thread_breaker_scheduler_loop(state, *, interval_seconds: float = 5.0) -> None:
    cursors: dict[str, str] = {}
    registration_cursors: dict[str, int] = {}
    while True:
        for org in list(state.orgs_snapshot().values()):
            try:
                cursors[org.slug] = await drain_task_discussions(org, cursors.get(org.slug, ""))
            except Exception:
                logger.exception("Task discussion sweep failed for org %s", org.slug)
            try:
                async with org.db_lock:
                    guest_events = await joined_thread(org.db.sweep_thread_guests)
                for event in guest_events:
                    await publish_thread_event(org, org.slug, **event, speaker="daemon",
                                               kind="system", preview="guest ended")
            except Exception:
                logger.exception("thread guest expiry sweep failed for org %s", org.slug)
            try:
                with org._runner_lifetime() as admitted:
                    if admitted:
                        async with org.db_lock:
                            registration_cursors[org.slug] = await joined_thread(
                                org.db.sweep_external_agents, registration_cursors.get(org.slug, 0),
                            )
            except Exception:
                logger.exception("external registration sweep failed for org %s", org.slug)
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
