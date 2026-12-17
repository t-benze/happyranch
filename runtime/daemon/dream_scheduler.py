"""Nightly dream scheduling decisions."""
from __future__ import annotations

import asyncio
import logging
import time
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone, tzinfo
from typing import TYPE_CHECKING

from runtime.daemon.dream_queue import DreamJob
from runtime.daemon.lifetime_lock import LockProof
from runtime.infrastructure.async_work import joined_thread
from runtime.infrastructure.audit_logger import AuditLogger
from runtime.infrastructure.db.tasks import RepositoryPreparationError
from runtime.models import DreamRecord, DreamStatus
from runtime.orchestrator import prompt_loader
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.org_config import (
    DreamingConfig,
    OrgConfigError,
    _resolve_timezone,
    load_org_config,
    resolve_org_setting_dreaming,
    resolve_timezone_or_local,
)

from runtime.orchestrator.producer_move import native_writer, owner_for
from runtime.orchestrator.team_move import DeferredTeamMove

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from runtime.daemon.org_state import OrgState
    from runtime.infrastructure.database import Database
    from runtime.infrastructure.producer_admission import ProducerLifecycle


def select_dream_agents(
    available_agents: list[str],
    config: DreamingConfig,
) -> list[str]:
    if not config.enabled:
        return []

    available = list(dict.fromkeys(available_agents))
    available_set = set(available)

    # Spec "Org Configuration" rule 5: unknown include/exclude names fail config
    # validation so typos do not silently skip agents. Validated here (not at
    # org-config load) because this is the only point with the resolved candidate
    # agent list — approved agent files with existing workspaces.
    unknown = sorted(
        {name for name in (*config.include_agents, *config.exclude_agents)
         if name not in available_set}
    )
    if unknown:
        raise OrgConfigError(
            f"dreaming.agents references unknown agents: {unknown} "
            f"(candidates: {sorted(available_set)})"
        )

    if config.agent_mode == "whitelist":
        selected = [name for name in config.include_agents if name in available_set]
    else:
        selected = available

    excluded = set(config.exclude_agents)
    return [name for name in selected if name not in excluded]


@dataclass(frozen=True)
class DreamScheduleDecision:
    should_schedule: bool
    local_date: str
    scheduled_for: datetime
    reason: str | None = None


def _scheduled_datetime(
    now: datetime, config: DreamingConfig, tz: tzinfo | None = None,
) -> tuple[str, datetime]:
    # ``tz`` is the effective zone resolved by the caller (which has the full
    # OrgConfig for the org.timezone inheritance step). When absent, resolve
    # from this DreamingConfig's own timezone (a None there falls back to
    # machine-local -> UTC) so a None never reaches ``ZoneInfo`` directly.
    if tz is None:
        tz = resolve_timezone_or_local(config.timezone)
    local_now = now.astimezone(tz)
    hour, minute = [int(part) for part in config.schedule_time.split(":", 1)]
    scheduled = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return scheduled.date().isoformat(), scheduled


def should_schedule_for_agent(
    *,
    agent_name: str,
    now: datetime,
    config: DreamingConfig,
    existing_for_date: DreamRecord | None,
    tz: tzinfo | None = None,
) -> DreamScheduleDecision:
    local_date, scheduled = _scheduled_datetime(now, config, tz)
    if existing_for_date is not None:
        return DreamScheduleDecision(False, local_date, scheduled, "already_exists")
    if now.astimezone(scheduled.tzinfo) < scheduled:
        return DreamScheduleDecision(False, local_date, scheduled, "not_due")
    return DreamScheduleDecision(True, local_date, scheduled, None)


def _available_agents(org_state) -> list[str]:
    registry = getattr(org if 'org' in locals() else org_state, 'teams', None)
    if registry is not None:
        root = (org if 'org' in locals() else org_state).root
        return [agent for agent in registry.all_agents() if (root / 'workspaces' / agent).exists()]
    paths = OrgPaths(root=org_state.root)
    agents = []
    for agent in prompt_loader.list_agents(paths):
        if (org_state.root / "workspaces" / agent.name).exists():
            agents.append(agent.name)
    return agents


def _record_batch(org, now: datetime, cfg: DreamingConfig, day: str, slot: datetime,
                  candidates: set[str], startup_skips: set[str]) -> tuple[list[str], set[str]]:
    """Caller owns BEGIN IMMEDIATE. Only dated, non-inverted windows decide."""
    db = org.db
    undecided = {a for a in candidates if db.get_dream_for_agent_date(a, day) is None}
    if not undecided:
        return [], candidates
    activity = db.dream_activity(undecided, now)
    used = db.dream_admissions(day)
    available = max(0, cfg.daily_cap - used)
    scores = {}
    skips = {}
    for agent, (_, tasks, writes) in activity.items():
        if agent in startup_skips:
            skips[agent] = "startup_catch_up_disabled"
        elif not (cfg.min_completed_tasks or cfg.min_memory_writes):
            skips[agent] = "signals_disabled"
        elif ((cfg.min_completed_tasks and tasks >= cfg.min_completed_tasks)
              or (cfg.min_memory_writes and writes >= cfg.min_memory_writes)):
            scores[agent] = ((tasks if cfg.min_completed_tasks else 0)
                             + (writes if cfg.min_memory_writes else 0))
        else:
            skips[agent] = "idle"

    ranked = sorted(scores, key=lambda agent: (-scores[agent], agent))
    audit = AuditLogger(db)
    pending = []
    for index, agent in enumerate(ranked + sorted(skips), 1):
        start, tasks, writes = activity[agent]
        rank = index if agent in scores else None
        reason = skips.get(agent, "qualified" if index <= available else "daily_cap")
        did = db.next_dream_id()
        status = DreamStatus.PENDING if reason == "qualified" else DreamStatus.SKIPPED
        db.insert_dream_uncommitted(DreamRecord(
            id=did, agent_name=agent, status=status, local_date=day, scheduled_for=slot,
            window_start=start, window_end=now,
        ))
        audit.log_dream_decision_uncommitted(
            did, agent, reason=reason, local_date=day, window_start=start.isoformat(),
            window_end=now.isoformat(), completed_tasks=tasks, memory_writes=writes,
            min_completed_tasks=cfg.min_completed_tasks, min_memory_writes=cfg.min_memory_writes,
            daily_cap=cfg.daily_cap, used_before_batch=used, rank=rank,
        )
        if status == DreamStatus.PENDING:
            pending.append(did)
    return pending, (candidates - undecided) | activity.keys()


def _decide(org, now: datetime, startup: bool, admission) -> list[str]:
    db = org.db
    org_cfg = load_org_config(OrgPaths(root=org.root))
    cfg = resolve_org_setting_dreaming(db, code_default=DreamingConfig())
    tz = _resolve_timezone(cfg.timezone or org_cfg.timezone)[0]
    day, slot = _scheduled_datetime(now, cfg, tz)
    deferred = admission.startup_deferred if admission is not None else set()
    # Retain the startup disposition for these owners only, across rollback
    # or a success racing the sampled tick. Never carry it into another date.
    for key in deferred.copy():
        if key[0] == "dream_skip" and key[2] != day:
            deferred.discard(key)
    if not cfg.enabled:
        return []
    selected = set(select_dream_agents(_available_agents(org), cfg))
    candidates: set[str] = set()
    startup_skips: set[str] = set()
    with ExitStack() as reservations:
        for agent in sorted(selected):
            key = ("dream", agent)
            skip_key = ("dream_skip", agent, day)
            decision = should_schedule_for_agent(
                agent_name=agent, now=now, config=cfg, tz=tz,
                existing_for_date=db.get_dream_for_agent_date(agent, day),
            )
            if not decision.should_schedule:
                deferred.discard(key)
                deferred.discard(skip_key)
                continue
            if (startup or key in deferred) and not cfg.catch_up_on_startup:
                deferred.add(skip_key)
            if skip_key in deferred:
                startup_skips.add(agent)
            try:
                reservations.enter_context(native_writer(
                    db, publisher="dream_scheduler", agents=(agent,), durable=False,
                ))
            except DeferredTeamMove:
                if startup:
                    deferred.add(key)
                continue
            candidates.add(agent)
        if not candidates:
            return []
        with db._lock:
            # BEGIN outside the rollback scope: never roll back or commit a
            # transaction belonging to another caller on the shared connection.
            db._conn.execute("BEGIN IMMEDIATE")
            try:
                if resolve_org_setting_dreaming(db, code_default=DreamingConfig()) != cfg:
                    db._conn.rollback()
                    return []
                pending, settled = _record_batch(org, now, cfg, day, slot, candidates, startup_skips)
                db._conn.commit()
            except BaseException:
                db._conn.rollback()
                raise
        for agent in settled:
            deferred.discard(("dream", agent))
            deferred.discard(("dream_skip", agent, day))
        return pending


async def schedule_due_dreams(*, org, now: datetime, startup: bool = False) -> int:
    """Publish committed admissions only. Queue ownership stays on the loop."""
    with org._runner_lifetime() as attached:
        if not attached:
            return 0
        async with org.teams_lock, org.db_lock:
            admission = await joined_thread(owner_for, org.db)
            if admission is not None:
                try:
                    released = await joined_thread(admission._released_sources)
                except DeferredTeamMove:
                    pass
                else:
                    admission._publish_released_sources(org, released)
            pending = await joined_thread(_decide, org, now.astimezone(timezone.utc), startup, admission)
            for did in pending:
                org.dream_queue.put_nowait(DreamJob(org_slug=org.slug, dream_id=did))
            return len(pending)


def _preparations_closed(db: Database, state: ProducerLifecycle) -> bool:
    try:
        history = db.repository_preparation_history_uncommitted(state.source_id)
    except RepositoryPreparationError:
        return False
    # The strict reader verifies each stream, including the proof behind a
    # closed event. A complete prefix without that final event is still open.
    phases = {}
    for row in history:
        event = row["event"]
        owner = event["owner"]
        if (owner["org"], owner["kind"], owner["agent"], owner["native_id"],
                owner["session_id"], owner["invocation_id"]) != (
                state.org_slug, "dream", state.agent_id, state.occurrence_id,
                state.session_id, state.preparation_id):
            return False
        phases[event["obligation"]] = event["phase"]
    return all(phase == "closed" for phase in phases.values())


def recover_running_dreams(org: OrgState) -> int:
    db = org.db
    with db._lock:
        changed = 0
        dreams = db.execute("SELECT id, agent_name FROM dreams WHERE status='running'").fetchall()
        admission = owner_for(db) if dreams else None
        states = admission.history_uncommitted() if admission is not None else {}
        for did, agent in dreams:
            if admission is not None and ("dream", did) in admission.live:
                continue
            state = None
            if admission is not None and admission.preserve_uncommitted("dream", did, agent, states=states):
                # A dream has one native occurrence, keyed by its own ID.
                state = states.get(("dream", did, did))
                proof = org._dream_startup_proof
                if (type(proof) is not LockProof or proof.proven is not True
                        or state is None or state.agent_id != agent or state.task_id is not None
                        or state.producer_settled or state.deferred or state.unknown
                        or any(a.possible_launch for a in state.attempts)
                        or any(kind == "dream" and source == did and occurrence != did
                               for kind, source, occurrence in states)):
                    continue
            # update_dream commits. Stage the strict lifecycle append first so
            # neither half can survive a failed source update.
            db.execute("BEGIN IMMEDIATE")
            try:
                dream = db.get_dream(did)
                if dream is None or dream.status != DreamStatus.RUNNING or dream.agent_name != agent:
                    db.rollback()
                    continue
                if state is not None:
                    if not _preparations_closed(db, state):
                        db.rollback()
                        continue
                    admission.store.save_uncommitted(
                        state.model_copy(update={"producer_settled": True}), dream_restart_from=state)
                db.update_dream(did, status=DreamStatus.FAILED, error="daemon_restart",
                                ended_at=datetime.now(timezone.utc))
                changed += 1
            except BaseException:
                db.rollback()
                raise
        return changed


async def dream_scheduler_loop(state, *, interval_seconds: int = 60) -> None:
    # The first iteration runs after orgs are loaded and DB recovery has run;
    # it IS the startup catch-up check (gated by catch_up_on_startup). Every
    # subsequent iteration is steady-state on-time scheduling.
    startup = True
    while True:
        t0 = time.monotonic()
        now = datetime.now(timezone.utc)
        for org in list(state.orgs_snapshot().values()):
            if state.orgs_snapshot().get(org.slug) is not org:
                continue
            try:
                await schedule_due_dreams(org=org, now=now, startup=startup)
            except OrgConfigError:
                logger.error("dream scheduling skipped for org %s: invalid dreaming config", org.slug)
            except DeferredTeamMove:
                logger.warning("dream scheduling deferred for org %s", org.slug)
            except Exception:
                # No raw storage, config or audit error text in diagnostics.
                logger.error("dream scheduling failed for org %s", org.slug)
        startup = False
        duration = time.monotonic() - t0
        state.metrics_registry.record_loop_tick("dream_scheduler", interval_seconds, duration)
        await asyncio.sleep(interval_seconds)
