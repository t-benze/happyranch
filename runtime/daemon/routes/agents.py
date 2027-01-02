"""Agent inspection, init, and learnings callback endpoints."""
from __future__ import annotations

from runtime.org_secrets.content import admit, admit_async, fields, agent_definition, snapshot_for

import asyncio
import hashlib
import json as _json
import logging
import os
import re
import shutil
import tempfile
import time
from contextlib import ExitStack, asynccontextmanager, contextmanager, nullcontext
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from enum import StrEnum
from functools import partial
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Coroutine, Iterator, Literal, TypeVar

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, StrictStr, field_validator, model_validator
from sse_starlette.sse import EventSourceResponse

from runtime.adapters import describe_permission_posture
from runtime.identities.registry import (
    naming_writer, refresh_names, require_new_id, read_name_metadata, summary_name_metadata,
    prepare_initial_agent_name, create_initial_agent_name,
)
from runtime.identities.schema import NamingError

from runtime.daemon.agent_config import (
    load_agent_config,
)
from runtime.daemon.auth import _require_human, require_token
from runtime.daemon.org_state import OrgState
from runtime.daemon.selection import _selection_worker
from runtime.daemon.routes._org_dep import OrgDep
from runtime.infrastructure.audit_logger import AuditLogger
from runtime.infrastructure.kb_store import KBStore, InvalidSlug
from runtime.infrastructure.learnings_store import (
    InvalidLearningEntry,
    InvalidLearningId,
    LearningIdExists,
    LearningNotFound,
    LearningSearchHit,
    LearningSlugExists,
    MemoryCompactionPolicy,
    MemoryItem,
    MemoryStore,
    PromotedLocked,
)
from runtime.infrastructure.memory_migration import migrate_workspace
from runtime.models import (
    DreamStatus,
    ScheduleStatus,
    TaskStatus,
    ThreadInvocationStatus,
    WorkHourStatus,
)
from runtime.orchestrator import prompt_loader
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.org_config import load_org_config
from runtime.orchestrator.agent_def import AgentDef, AgentParseError, Executor, render_agent_text, validate_repo_key
from runtime.orchestrator.authority_policy_store import AuthorityPolicyStore
from runtime.orchestrator.context_builder import ContextBuilder
from runtime.orchestrator.repo_recovery import RecoveryConflict, RepoRecovery
from runtime.orchestrator.producer_move import RepoFailure
from runtime.orchestrator.repo_git import GitWork
from runtime.orchestrator.agent_setup import provision_active_agent
from runtime.orchestrator.workspace_adapters import (
    bash_allow_prefixes_for_agent,
    InstructionPairConflict,
    _workspace_skills_transaction,
    materialize_workspace_skills,
    validate_workspace_skills_integrity,
)

router = APIRouter(dependencies=[require_token()])
# Human dependency owns the 403 envelope, including missing/invalid bearer.
founder_router = APIRouter(dependencies=[Depends(_require_human)])


def _executor_switch_materialize(
    workspace: Path,
    org: OrgState,
    agent_name: str,
    provider: str,
) -> list[str]:
    """Materialize the six-context canonical skill union during executor switch.

    Runs under the process-local workspace RLock so a concurrent
    session-time task/thread spawn cannot interleave inside the
    materialization tree. Returns a list of materialization error
    messages (empty on success).

    This function does ONLY the union materialization. Bootstrap files
    (CLAUDE.md/AGENTS.md, .claude/settings.json, memory, task_history)
    are NOT written here — they are handled by the caller AFTER this
    function succeeds and before the new executor frontmatter is
    persisted. This ordering guarantees:

    1. Union failure → no bootstrap files, no config change, no audit.
    2. Union success + bootstrap failure → safe compensation cleans up
       any partial bootstrap files BEFORE any config/audit mutation.
    3. Union success + bootstrap success → config + audit proceed.
    """
    _logger = logging.getLogger(__name__)

    # Resolve agent team for the unified call
    try:
        agent_def = prompt_loader.load_agent(OrgPaths(root=org.root), agent_name)
        agent_team = agent_def.team if agent_def else "engineering"
    except Exception:
        agent_team = "engineering"

    skills_root = org.settings.project_root / "runtime" / "skills"

    with _workspace_skills_transaction(workspace):
        errors: list[str] = []
        try:
            from runtime.orchestrator.workspace_adapters import (
                materialize_workspace_skills_union,
            )
            expected_specs = materialize_workspace_skills_union(
                workspace, org.settings,
                slug=org.slug,
                contexts=["task", "thread", "wake", "dream",
                          "schedule", "bootstrap"],
                provider=provider,
                agent_name=agent_name,
                team=agent_team,
                skills_root=skills_root,
                org_root=org.root,
                db=org.db,
            )
        except Exception as e:
            errors.append(str(e))
            _logger.error(
                "Executor switch: materialization failed for "
                "context-union provider=%s agent=%s: %s",
                provider, agent_name, e,
            )
            return errors

        # ── Pre-switch integrity validation ───────────────────────
        # Validate the resolved union against the canonical store
        # BEFORE executor switch can report success. A mismatch
        # (same-owner mutation detected via hash, broken/malicious
        # link, unexpected entry) emits a durable audit event and
        # rejects the switch with the documented recovery command.
        try:
            validate_workspace_skills_integrity(
                workspace,
                expected_specs,
                settings=org.settings,
                db=org.db,
                agent_name=agent_name,
            )
        except Exception as e:
            errors.append(str(e))
            _logger.error(
                "Executor switch: integrity validation failed for "
                "provider=%s agent=%s: %s",
                provider, agent_name, e,
            )
            return errors

    return errors


def _bootstrap_readiness_marker(
    org: OrgState,
    workspace: Path,
    agent_name: str,
    agent_def: AgentDef | None,
    provider: str,
) -> None:
    """GH-709 Slice C: produce + verify the selected executor profile's marker.

    The bootstrap producers are the workspace adapters (``CLAUDE.md`` /
    ``AGENTS.md``) and the canonical skill materializer (which produces the
    claude profile marker ``.claude/skills/start-task/SKILL.md`` — otherwise
    only materialized at session spawn). Materializing at init time makes the
    regenerated workspace launch-ready immediately; ``context="bootstrap"``
    still materializes the full system-contract union (all ordinary contexts).

    Marker resolution follows the orchestrator's existing contract
    (``Orchestrator._readiness_marker``): ``get_profile(provider).
    readiness_marker_fragment``. An unregistered profile is a blocked agent
    (relocation runbook §7.1 step 1) — the marker cannot be verified, so init
    must not report ``done``.

    Raises an actionable error when the profile is unregistered or the exact
    marker is missing / not a regular file — the route converts it into a
    per-agent ``error`` event (no ``done``, no ``all_done``).
    """
    from runtime.orchestrator.executor_registry import get_registry

    skills_root = org.settings.project_root / "runtime" / "skills"
    materialize_workspace_skills(
        workspace, org.settings,
        slug=org.slug,
        context="bootstrap",
        provider=provider,
        agent_name=agent_name,
        team=agent_def.team if agent_def else "engineering",
        skills_root=skills_root,
        org_root=org.root,
        db=org.db,
    )

    from runtime.orchestrator.workspace_adapters import instruction_pair_refusal

    pair_refusal = instruction_pair_refusal(workspace)
    if pair_refusal is not None:
        raise RuntimeError(
            f"instruction pair for {agent_name!r} is not canonical: "
            f"{pair_refusal}. Run `happyranch init-agent {agent_name}` to "
            "complete it."
        )

    profile = get_registry().get_profile(provider)
    if profile is None:
        raise RuntimeError(
            f"executor profile {provider!r} is not registered on this machine; "
            "register it before initializing (readiness marker cannot be verified)"
        )
    marker = workspace / profile.readiness_marker_fragment
    if not marker.is_file():
        raise RuntimeError(
            f"readiness marker for executor profile {provider!r} is missing or not "
            f"a regular file: {profile.readiness_marker_fragment!r}"
        )


class InitBody(BaseModel):
    agent: str | None = None


class LearningBody(BaseModel):
    session_id: str
    task_id: str
    text: str


_ALLOW_RULES_FORBIDDEN = ("\n", "\r", ";", "|", "&", "`", "$(")


def _validate_allow_rules(values: list[str] | None) -> list[str] | None:
    """Shared validator for ``allow_rules`` arrays.

    Rejects entries containing shell metacharacters that could break the
    Claude/opencode permission matcher. Returns the original list (or None)
    unchanged on success; raises ``ValueError`` on the first bad entry.
    """
    if values is None:
        return values
    for entry in values:
        if not entry or not entry.strip():
            raise ValueError("allow_rules entries must be non-empty")
        if entry != entry.strip():
            raise ValueError("allow_rules entries must not have leading/trailing whitespace")
        for bad in _ALLOW_RULES_FORBIDDEN:
            if bad in entry:
                raise ValueError(f"allow_rules entries must not contain {bad!r}")
    return values


class RepoAction(StrEnum):
    add = "add"
    remove = "remove"
    update = "update"


class ManageRepoBody(BaseModel):
    action: RepoAction
    repo_name: str
    url: str | None = None


class ManageAgentAction(StrEnum):
    enroll = "enroll"
    update = "update"
    terminate = "terminate"


class ManageAgentBody(BaseModel):
    action: ManageAgentAction
    name: str
    task_id: str | None = None
    session_id: str | None = None
    description: str | None = None
    system_prompt: str | None = None
    repos: dict[str, str] | None = None
    executor: str | None = None
    model: str | None = None
    reasoning_effort: StrictStr | None = None
    model_provider: StrictStr | None = None
    allow_rules: list[str] | None = None
    target_team: str | None = None
    expected_revision: str | None = None

    @field_validator("allow_rules")
    @classmethod
    def _reject_unsafe_allow_rules(cls, v: list[str] | None) -> list[str] | None:
        return _validate_allow_rules(v)

    @model_validator(mode="after")
    def _exactly_one_auth_path(self) -> ManageAgentBody:
        task_path = self.task_id is not None and self.session_id is not None
        partial_task = (self.task_id is not None) != (self.session_id is not None)
        if partial_task:
            raise ValueError("task_id and session_id must be supplied together")
        if not task_path:
            raise ValueError("supply task_id and session_id")
        return self


class FounderCreateAgentBody(BaseModel):
    # Legacy explicit ID; new clients supply display_name instead.
    name: str | None = None
    display_name: str | None = None
    role: Literal["worker", "manager"]
    team: str | None = None
    new_team: str | None = None
    executor: str = "claude"
    model: str | None = None
    reasoning_effort: StrictStr | None = None
    model_provider: StrictStr | None = None
    description: str
    system_prompt: str
    allow_rules: list[str] | None = None
    repos: dict[str, str] | None = None

    @field_validator("allow_rules")
    @classmethod
    def _reject_unsafe_allow_rules(cls, v: list[str] | None) -> list[str] | None:
        return _validate_allow_rules(v)


class FounderCreateAgentReceipt(BaseModel):
    # name retains its legacy permanent-ID meaning.
    name: str
    canonical_id: str
    addressable_name: str
    team: str
    role: Literal["worker", "manager"]


_VALID_AGENT_NAME = re.compile(r"^[a-z][a-z0-9_]*$")
_VALID_NEW_TEAM_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


_TERMINATED_AGENTS_DIRNAME = "_terminated"
_TERMINATED_WORKSPACES_DIRNAME = "_terminated"


def _terminated_agents_dir(paths: OrgPaths) -> Path:
    return paths.agents_dir / _TERMINATED_AGENTS_DIRNAME


def _terminated_workspaces_dir(paths: OrgPaths) -> Path:
    return paths.workspaces_dir / _TERMINATED_WORKSPACES_DIRNAME


def _move_dir_atomically(src: Path, dst: Path) -> None:
    """Move a directory, preferring an atomic same-filesystem rename.

    ``dst`` must not already exist. Falls back to ``shutil.move`` only when
    the source and destination are on different filesystems.
    """
    if dst.exists():
        raise FileExistsError(f"destination already exists: {dst}")
    try:
        os.rename(src, dst)
    except OSError:
        shutil.move(str(src), str(dst))


def _require_team_manager_auth(body: ManageAgentBody, org: OrgState) -> tuple[str, str]:
    """Validate the caller is a team manager and return (manager_name, manager_team).

    Iterates all team managers, finds the one with a matching active
    (task_id, session_id) session.

    Returns (manager_name, manager_team) so callers can enforce team scoping.
    """
    if org.teams is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="manage-agent requires teams registry (no active runtime)",
        )

    # Find the team manager whose active session matches
    for candidate in org.teams.all_agents():
        if not org.teams.is_team_manager(candidate):
            continue
        active = org.sessions.get_active(body.task_id, candidate)
        if active is not None and active == body.session_id:
            if org.sessions.is_recovery_session(body.task_id, candidate, body.session_id):
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail={"code": "recovery_purpose_forbidden"})
            manager_team = org.teams.team_for_manager(candidate)
            assert manager_team is not None
            return candidate, manager_team

    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail="manage-agent requires an active team-manager session",
    )


def _collect_quiescence_conflicts(org: OrgState, agent_name: str) -> list[dict]:
    """Return stable IDs/kinds of live work that blocks termination.

    Non-terminal directly assigned tasks (including children assigned to this
    worker), already-started thread invocations, firing schedules, running
    work-hours wakes, running dreams, and pending/running jobs attributable to
    the worker are all conflicts. Each entry is ``{"kind": ..., "id": ...}``.
    """
    conflicts: list[dict] = []
    db = org.db

    # Non-terminal tasks assigned to this agent.
    # Filter live states in SQL BEFORE bounding diagnostics. Presentation lists
    # can hide an old blocker behind arbitrarily many completed history rows.
    tasks = db.execute(
        "SELECT id FROM tasks WHERE assigned_agent = ? "
        "AND status IN (?, ?, ?) ORDER BY created_at DESC, id DESC LIMIT 10000",
        (agent_name, TaskStatus.PENDING.value, TaskStatus.IN_PROGRESS.value, TaskStatus.ESCALATED.value),
    ).fetchall()
    conflicts.extend({"kind": "task", "id": row["id"]} for row in tasks)

    # Already-started (but not yet consumed/declined) thread invocations.
    for token, _thread_id in db.list_started_invocations_for_agent(agent_name):
        conflicts.append({"kind": "thread_invocation", "id": token})

    # Firing schedules.
    for sched in db.schedules.list(agent=agent_name, status=ScheduleStatus.FIRING, limit=500):
        conflicts.append({"kind": "schedule", "id": sched.id})

    # Running work-hours wakes.
    wakes = db.execute(
        "SELECT id FROM work_hours WHERE agent_name = ? AND status = ? "
        "ORDER BY scheduled_for DESC, id DESC LIMIT 500",
        (agent_name, WorkHourStatus.RUNNING.value),
    ).fetchall()
    conflicts.extend({"kind": "work_hour", "id": row["id"]} for row in wakes)

    # Running dreams.
    dreams = db.execute(
        "SELECT id FROM dreams WHERE agent_name = ? AND status = ? "
        "ORDER BY scheduled_for DESC, id DESC LIMIT 500",
        (agent_name, DreamStatus.RUNNING.value),
    ).fetchall()
    conflicts.extend({"kind": "dream", "id": row["id"]} for row in dreams)

    # Pending/running jobs attributable to the worker.
    for job in db.list_jobs_db(agent=agent_name, status=["pending", "running"], limit=500):
        conflicts.append({"kind": "job", "id": job.id})

    return conflicts


def _append_to_learnings_file(learnings_path: Path, agent_name: str, text: str) -> None:
    """Append a single learning line to learnings.md, creating the file+header if missing.

    Callers are responsible for serialization (e.g. holding org.db_lock) when
    concurrent writes are possible. The function itself performs no locking.
    """
    if not learnings_path.exists():
        learnings_path.parent.mkdir(parents=True, exist_ok=True)
        learnings_path.write_text(f"# Learnings: {agent_name}\n\n")
    existing = learnings_path.read_text()
    learnings_path.write_text(existing + f"- {text}\n")


def _resolve_agent_model(paths: OrgPaths, agent_name: str) -> str | None:
    """Resolve the per-agent model from org/agents/<name>.md frontmatter.

    THR-095: AgentDef.model is the SINGLE authoritative store.
    The agent.yaml ladder has been REMOVED per founder ruling (option B).
    """
    agent_def = prompt_loader.load_agent(paths, agent_name)
    return agent_def.model if agent_def else None


@router.get("/agents")
def list_agents(slug: str, org: OrgDep) -> dict:
    """Return the active agent roster.

    The canonical active roster is ``prompt_loader.list_agents(paths)`` — the
    set of active agent markdown files under ``org/agents/``. This excludes
    pending enrollments, terminated archives, and any stray workspace
    directories that do not correspond to an active AgentDef.

    Compatibility note: earlier implementations discovered agents by scanning
    ``workspaces/`` and would surface workspace-only directories. That behavior
    is not a documented requirement; the file-based roster is the supported
    source of truth.
    """
    paths = OrgPaths(root=org.root)
    rows = []
    name_metadata = read_name_metadata(org)
    for listed_agent in prompt_loader.list_agents(paths):
        loaded = prompt_loader.load_agent_with_revision(paths, listed_agent.name)
        if loaded is None:
            continue
        agent_def, revision = loaded
        name = agent_def.name
        # THR-095: repos are read from AgentDef.repos (org/agents/<name>.md).
        # agent.yaml is no longer the source for repos.
        repos = dict(agent_def.repos) if agent_def.repos else {}
        rows.append({
            "name": name,
            "team": agent_def.team,
            "role": agent_def.role,
            "executor": agent_def.executor,
            "model": agent_def.model,
            "reasoning_effort": agent_def.reasoning_effort,
            "model_provider": agent_def.model_provider,
            "description": agent_def.description,
            # Phase 2: additive read-only fields (D6 spec)
            "repos": repos,
            "system_prompt": agent_def.system_prompt,
            "revision": revision,
            **summary_name_metadata(name_metadata, name),
        })
    return {"agents": rows}


@router.get("/agents/{agent_name}/cleanup-activity")
def get_cleanup_activity(slug: str, agent_name: str, org: OrgDep) -> dict:
    """Read five newest scheduled or exact-marker manual cleanup reports."""
    paths = OrgPaths(root=org.root)
    if prompt_loader.load_agent(paths, agent_name) is None:
        raise HTTPException(status_code=404, detail=f"agent {agent_name!r} not found")
    return {"activities": org.db.list_workspace_cleanup_activity(agent_name)}


@router.post("/agents/init")
async def init_agents(slug: str, body: InitBody, org: OrgDep):
    """Initialize agent workspaces.

    With ``agent`` set, initializes exactly that agent (even a name without
    an AgentDef yet — the workspace bootstrap is provider-derived). With
    ``agent`` unset (bulk), targets are the canonical active AgentDef roster
    only — ``prompt_loader.list_agents(paths)`` — never workspace
    directories, team-registry members without an AgentDef, or
    ``_pending``/``_terminated`` enrollments (GH-709 Slice B).

    GH-709 Slice C: an agent is reported ``done`` only after the selected
    executor profile's **exact readiness marker** exists as a valid regular
    file produced by this bootstrap (workspace adapter + skill
    materialization). An unregistered profile, a missing/wrong-profile
    marker, a non-regular marker, or a bootstrap/materialization failure
    emits a per-agent ``error`` event, never ``done``; the stream stops at
    the first error (no ``all_done``) so the CLI exits nonzero.
    """
    paths = OrgPaths(root=org.root)

    if body.agent is None:
        # Bulk init derives targets from the canonical active AgentDef roster
        # only (org/agents/*.md). Workspace directories, the team registry, and
        # _pending/_terminated enrollments are never targets: bulk init must
        # not bootstrap material into archive/reserved/stray roots (GH-709).
        targets = sorted(a.name for a in prompt_loader.list_agents(paths))
    else:
        targets = [body.agent]

    content_snapshot = await asyncio.to_thread(snapshot_for, org.root)
    for name in targets:
        definition = prompt_loader.load_agent(paths, name)
        if definition is not None:
            await asyncio.to_thread(agent_definition, org.root, definition, snapshot=content_snapshot)
    previously_active = {name for name in targets if prompt_loader.load_agent(paths, name) is not None}

    async def gen():
        ctx = ContextBuilder(org.settings, paths, slug=org.slug)
        for agent_name in targets:
            try:
                async with _consumer_writer_interval(
                    org, publisher="init_agents", consumer=agent_name, preserve=True,
                ) as authority_change:
                    with authority_change.validation():
                        agent_def = prompt_loader.load_agent(paths, agent_name)
                        if agent_def is None and agent_name in previously_active:
                            raise RuntimeError(f"active agent {agent_name!r} disappeared")
                        if agent_def is not None:
                            await asyncio.to_thread(agent_definition, org.root, agent_def, snapshot=content_snapshot)
                    workspace = paths.workspaces_dir / agent_name
                    workspace.mkdir(parents=True, exist_ok=True)
                    yield {"data": _json.dumps({"agent": agent_name, "phase": "starting"})}
                    # THR-095: agent.yaml is no longer the source for
                    # executor/repos.  Read both from AgentDef (.md frontmatter).
                    provider = agent_def.executor if agent_def else "claude"
                    repos = dict(agent_def.repos) if agent_def else {}
                    for repo_name, url in repos.items():
                        yield {"data": _json.dumps({
                            "agent": agent_name, "phase": "repo_cloning",
                            "repo": repo_name,
                        })}
                        ok = await _finish_consumer_write(asyncio.to_thread(
                            ctx.clone_repo, workspace, repo_name, url,
                        ))
                        if not ok:
                            authority_change.native_disposition.uncertain = True
                        yield {"data": _json.dumps({
                            "agent": agent_name,
                            "phase": "repo_ready" if ok else "repo_failed",
                            "repo": repo_name,
                        })}
                    agent_def = prompt_loader.load_agent(paths, agent_name)
                    if agent_def is None and agent_name in previously_active:
                        raise RuntimeError(f"active agent {agent_name!r} disappeared")
                    if agent_def is not None:
                        await asyncio.to_thread(agent_definition, org.root, agent_def, snapshot=content_snapshot)
                    provider = agent_def.executor if agent_def else "claude"
                    sys_prompt = agent_def.system_prompt if agent_def else ""
                    await _finish_consumer_write(asyncio.to_thread(
                        ctx.ensure_workspace_ready, workspace, agent_name, sys_prompt,
                        provider=provider,
                    ))
                    await _finish_consumer_write(asyncio.to_thread(
                        ctx.create_agent_dirs, workspace, agent_name,
                    ))
                    # GH-709 Slice C: report done only after the selected executor
                    # profile's exact readiness marker exists as a valid regular
                    # file produced by this bootstrap.
                    await _finish_consumer_write(asyncio.to_thread(
                        _bootstrap_readiness_marker, org, workspace, agent_name,
                        agent_def, provider,
                    ))
            except Exception as exc:
                yield {"data": _json.dumps({
                    "agent": agent_name, "phase": "error", "detail": str(exc),
                })}
                return
            yield {"data": _json.dumps({"agent": agent_name, "phase": "done"})}
        yield {"data": _json.dumps({"phase": "all_done"})}

    return EventSourceResponse(gen())


@router.post("/agents/{agent_name}/repos")
async def manage_repo(
    slug: str, agent_name: str, body: ManageRepoBody, org: OrgDep,
) -> dict:
    try:
        validate_repo_key(body.repo_name)
    except AgentParseError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    paths = OrgPaths(root=org.root)
    workspace = paths.workspaces_dir / agent_name
    if not workspace.exists() and (body.action == RepoAction.add or not workspace.is_symlink()):
        raise HTTPException(status_code=404, detail=f"workspace {agent_name!r} not found")

    if body.action in (RepoAction.add, RepoAction.update) and not body.url:
        raise HTTPException(status_code=422, detail=f"url required for {body.action!r}")

    await admit_async(org.root, body.repo_name, body.url)
    recovery: RepoRecovery | None = None
    initial = None
    source = None
    active_path = paths.agents_dir / f"{agent_name}.md"
    key = body.repo_name
    inspection = (f"Inspect org/agents/{agent_name}.md and {workspace / 'repos' / key} "
                  "read-only before any further action")

    def refuse(reason: str) -> HTTPException:
        return HTTPException(409, f"repo {key!r}: {reason}. Settings unchanged by this request. {inspection}.")

    def validate_absence() -> RepoRecovery:
        try:
            return RepoRecovery(workspace, key)
        except RecoveryConflict as exc:
            raise refuse(str(exc)) from exc
        except OSError as exc:
            raise refuse("cannot establish checkout absence") from exc

    async with _consumer_writer_interval(
        org, publisher="manage_repo", consumer=agent_name, preserve=True,
    ) as authority_change:
        if body.action != RepoAction.add:
            with authority_change.validation():
                initial = prompt_loader.load_agent_with_revision(paths, agent_name)
                if initial is not None and key in initial[0].repos:
                    source = active_path.stat()
                    recovery = await _finish_consumer_write(asyncio.to_thread(validate_absence))
        async with org.teams_lock:
            with authority_change.validation():
                ctx = ContextBuilder(org.settings, paths, slug=org.slug)
                loaded = prompt_loader.load_agent_with_revision(paths, agent_name)
                if loaded is None:
                    raise HTTPException(status_code=404, detail=f"agent {agent_name!r} not found")
                agent_def, revision = loaded
                new_repos = dict(agent_def.repos)
                if body.action == RepoAction.add:
                    if key in new_repos:
                        raise HTTPException(status_code=409, detail=f"repo {key!r} already exists")
                    new_repos[key] = body.url
                else:
                    if key not in new_repos:
                        raise HTTPException(status_code=404, detail=f"repo {key!r} not found")
                    if recovery is None or initial != loaded:
                        raise refuse("agent definition changed during validation")
                    if body.action == RepoAction.remove:
                        del new_repos[key]
                    else:
                        new_repos[key] = body.url

                admit(org.root, new_repos)
                agent_definition(org.root, agent_def)
                rendered = render_agent_text(replace(agent_def, repos=new_repos))

            disposition = authority_change.native_disposition
            writer_id = disposition.writer_id
            staged = None
            if recovery is not None:
                from runtime.orchestrator.executor_registry import get_registry

                recovery.work = GitWork(writer_id)
                profile = get_registry().get_profile(agent_def.executor)
                requested = (body.action, key, body.url)

            def candidate(error: HTTPException, site: str, reason: str) -> HTTPException:
                # Only these two call sites know whether a product effect was
                # attempted. Confirmation runs after drain, naming and publication.
                journal = authority_change.fence_journal_id
                invocation = authority_change.publisher_invocation
                if (not writer_id or not journal or not invocation or not authority_change.fenced
                        or disposition.uncertain or disposition.repo_failure is not None):
                    disposition.uncertain = True
                    return error

                def verify() -> dict:
                    private = site == "private"
                    expected = replace(agent_def, repos=new_repos) if private else agent_def
                    expected_id = staged if private else source
                    expected_revision = hashlib.sha256(rendered.encode()).hexdigest() if private else revision
                    if (initial != loaded or authority_change.initial_bytes is None
                            or hashlib.sha256(authority_change.initial_bytes).hexdigest() != revision
                            or profile is None or get_registry().get_profile(agent_def.executor) != profile
                            or requested != (body.action, body.repo_name, body.url)
                            or authority_change.native_disposition is not disposition
                            or disposition.writer_id != writer_id or not authority_change.fenced
                            or recovery.work.writer != writer_id or agent_def.name != agent_name
                            or active_path.is_symlink() or active_path.stat().st_nlink != 1
                            or not os.path.samestat(expected_id, active_path.stat())
                            or prompt_loader.load_agent_with_revision(paths, agent_name) != (expected, expected_revision)):
                        raise RecoveryConflict("repository failure binding changed")
                    if private:
                        residue = recovery.verify_private()
                    elif staged is not None or recovery.work.started:
                        raise RecoveryConflict("unexpected repository effects")
                    else:
                        residue = None
                    return dict(action=body.action.value, key=key, site=site, reason=reason,
                                original_revision=revision, revision=expected_revision,
                                definition="saved" if private else "unchanged",
                                url_digest=hashlib.sha256(expected.repos[key].encode()).hexdigest(),
                                attempts=recovery.attempts, residue=residue,
                                refresh="complete" if private else "skipped")

                disposition.repo_failure = RepoFailure(error, writer_id, slug, agent_name, agent_def.team,
                                                        journal, invocation, verify)
                return error

            def check_revision() -> None:
                if (prompt_loader.agent_revision(paths, agent_name) != revision
                        or not os.path.samestat(source, active_path.stat())):
                    raise refuse("agent definition changed before save")

            with authority_change.canonical_change():
                if recovery is not None:
                    check_revision()
                    # The coordinator and profile checks can take time. This is the
                    # last physical lookup before the first file effect, not a lease.
                    try:
                        recovery.check_path()
                    except RecoveryConflict as exc:
                        raise candidate(refuse(str(exc)), "veto", str(exc)) from exc
                    except OSError as exc:
                        reason = "cannot establish checkout absence"
                        raise candidate(refuse(reason), "veto", reason) from exc
                fd, tmp = tempfile.mkstemp(
                    prefix=f".{agent_name}.", suffix=".md", dir=str(paths.agents_dir),
                )
                try:
                    with os.fdopen(fd, "w") as fh:
                        fh.write(rendered)
                        if recovery is not None:
                            staged = os.fstat(fh.fileno())
                    if recovery is not None:
                        check_revision()
                    os.replace(tmp, active_path)
                except Exception:
                    try:
                        os.unlink(tmp)
                    except FileNotFoundError:
                        pass
                    raise

        def current() -> AgentDef:
            fresh = prompt_loader.load_agent(paths, agent_name)
            if fresh is None:
                raise HTTPException(status_code=404, detail=f"agent {agent_name!r} not found")
            agent_definition(org.root, fresh)
            return fresh

        async def finish_write() -> dict:
            if body.action == RepoAction.add:
                cloned = await asyncio.to_thread(ctx.clone_repo, workspace, key, body.url)
                if not cloned:
                    authority_change.native_disposition.uncertain = True
                fresh = current()
                await asyncio.to_thread(
                    ctx.ensure_workspace_ready, workspace, agent_name, fresh.system_prompt,
                    provider=fresh.executor,
                )
                if not cloned:
                    raise HTTPException(
                        status_code=502,
                        detail=f"repo {key!r}: frontmatter entry WAS saved but "
                               "clone/pull failed; inspect canonical config and repos/<name>/.git "
                               "before acting again",
                    )
                return {"ok": True}

            assert recovery is not None
            saved = ("frontmatter entry WAS saved with the requested URL"
                     if body.action == RepoAction.update else "entry was dropped from frontmatter")

            def failure(reason: str, status: int = 409, *, verified: bool = False) -> HTTPException:
                if not verified:
                    disposition.uncertain = True
                if status == 409 and recovery.problem and not reason.startswith(recovery.problem):
                    reason = f"{recovery.problem}. {reason}"
                return HTTPException(status, f"repo {key!r}: {saved}. {reason}. "
                                     f"{recovery.delivery}. {recovery.refresh}. {inspection}.")

            def bound() -> AgentDef:
                fresh = current()
                if body.action == RepoAction.update and (
                    fresh != replace(agent_def, repos=new_repos)
                    or prompt_loader.agent_revision(paths, agent_name) != hashlib.sha256(rendered.encode()).hexdigest()
                    or not os.path.samestat(staged, active_path.stat())
                    or get_registry().get_profile(agent_def.executor) != profile
                ):
                    # A compatible fresh edit can still support normal success,
                    # but cannot prove this request's exact saved revision.
                    recovery.binding_changed = True
                if (fresh.repos.get(key) != new_repos.get(key)
                        or fresh.team != agent_def.team or fresh.role != agent_def.role
                        or fresh.enrolled_at != agent_def.enrolled_at):
                    raise failure("repository assignment changed after save")
                return fresh

            cloned = True
            with ExitStack() as pins:
                try:
                    if body.action == RepoAction.update:
                        try:
                            cloned = await asyncio.to_thread(recovery.provision, pins, body.url, bound)
                        except RecoveryConflict as exc:
                            recovery.problem = str(exc)
                            if exc is not recovery.private_error:
                                disposition.uncertain = True
                        if not cloned or not recovery.work.complete() or (recovery.problem and not recovery.eligible()):
                            disposition.uncertain = True
                    await asyncio.to_thread(recovery.observe)
                    refreshed = await asyncio.to_thread(recovery.refresh_inputs, ctx, bound)
                    if bound() != refreshed:
                        raise RecoveryConflict("definition changed after refresh, generated files may be stale")
                    await asyncio.to_thread(recovery.observe)
                except RecoveryConflict as exc:
                    raise failure(str(exc)) from exc
                except HTTPException as exc:
                    if exc.status_code == 404:
                        raise failure(str(exc.detail), 404) from exc
                    raise
                if recovery.problem:
                    if recovery.eligible() and not disposition.uncertain:
                        error = failure(recovery.problem, verified=True)
                        raise candidate(error, "private", recovery.problem) from recovery.private_error
                    reason = recovery.problem
                    if recovery.interference and recovery.interference != reason:
                        reason += f". {recovery.interference}"
                    raise failure(reason)
                if not cloned:
                    raise failure("clone/pull failed", 502)
                return {"ok": True}

        return await _finish_consumer_write(finish_write())


def _publish_active_agent(org: OrgState, paths: OrgPaths, agent: AgentDef,
                          authority_change: Any, *, display_name: str | None = None) -> None:
    """Shared creation owner; callers validate and hold the teams/writer gates."""
    active_path = paths.agents_dir / f"{agent.name}.md"
    active_landed = False
    membership_attempted = False
    tmp = None
    try:
        with authority_change.canonical_change():
            membership_attempted = True
            if agent.role == "worker":
                org.teams.add_worker(agent.team, agent.name)
            else:
                org.teams.add_team(agent.team, manager=agent.name)

            from runtime.orchestrator.agent_def import render_agent_text
            paths.agents_dir.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(
                prefix=f".{agent.name}.", suffix=".md", dir=str(paths.agents_dir),
            )
            with os.fdopen(fd, "w") as fh:
                fh.write(render_agent_text(agent))
            os.replace(tmp, active_path)
            active_landed = True
            if agent.role == "manager":
                AuthorityPolicyStore(org.db).ensure_authority_selector(agent.team)
        if display_name is not None:
            # No default-label owner is published and no rename is called.
            # Both owner and chosen claim first appear at this commit.
            create_initial_agent_name(org, agent.name, display_name)
    except BaseException as exc:
        with authority_change.canonical_change():
            if tmp is not None:
                try:
                    os.unlink(tmp)
                except FileNotFoundError:
                    pass
            if active_landed:
                try:
                    active_path.unlink()
                except FileNotFoundError:
                    pass
            if membership_attempted:
                if agent.role == "worker":
                    org.teams.remove_worker(agent.team, agent.name)
                else:
                    org.teams.remove_team(agent.team)
        if isinstance(exc, Exception) and not isinstance(exc, (HTTPException, NamingError)):
            raise HTTPException(status_code=500, detail={
                "code": "agent_creation_failed", "canonical_id": agent.name,
                "agent_created": active_path.exists(),
                "recovery": "Read the active roster before deliberately retrying creation.",
            }) from None
        raise


async def _finish_active_agent(org: OrgState, paths: OrgPaths, agent: AgentDef,
                               authority_change: Any, *, scope_id: str, source: str, actor: str) -> None:
    incomplete = {
        "code": "agent_setup_incomplete", "canonical_id": agent.name,
        "team": agent.team, "role": agent.role, "agent_created": True,
        "recovery": "Repair setup with init-agent; do not enroll this name again.",
    }
    try:
        cloned_all = await asyncio.to_thread(provision_active_agent, org.settings, paths, org.slug, agent)
    except Exception:
        authority_change.native_disposition.uncertain = True
        raise HTTPException(status_code=500, detail=incomplete) from None
    AuditLogger(org.db).log_agent_managed(
        scope_id=scope_id, action="enroll", name=agent.name, source=source, actor=actor,
    )
    if not cloned_all:
        authority_change.native_disposition.uncertain = True
        raise HTTPException(status_code=500, detail=incomplete)


class _DefinitionRefused(Exception):
    """The staging file was never created or was removed before replacement."""


def _replace_definition(path: Path, contents: bytes) -> None:
    try:
        fd, tmp = tempfile.mkstemp(prefix=f".{path.stem}.", suffix=".md", dir=path.parent)
    except OSError as exc:
        raise _DefinitionRefused from exc
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(contents)
        os.replace(tmp, path)
    except OSError as exc:
        # A missing source can mean replacement succeeded without a receipt.
        # Only successful removal of the still-staged file proves refusal.
        Path(tmp).unlink()
        if os.path.lexists(tmp):
            raise
        raise _DefinitionRefused from exc
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


@dataclass
class _SelectionWrite:
    """One serialized writer, including its physical work and publication."""

    org: OrgState
    name: str
    interval: Any
    admission: Any = None
    settled: asyncio.Event = field(default_factory=asyncio.Event)
    invalidated: bool = False
    committed: bool = False
    failure: Exception | None = None

    def check_pending(self) -> None:
        # Even an identical or sparse retry can replace the definition and
        # publish over an unresolved change. Check after caller preconditions.
        with self.org.db._lock:
            move = getattr(self.org.db, "_team_move_coordinator", None)
            if move is not None and self.name in move.threads.selection_changes:
                raise HTTPException(status_code=409, detail={"code": "executor_switch_conflict"})

    def begin(self) -> None:
        from runtime.infrastructure.team_move_store import TeamMoveStore
        from runtime.orchestrator.team_move import TeamMoveCoordinator

        admission = TeamMoveCoordinator.for_org(TeamMoveStore(self.org.db, self.org.slug)).threads
        with self.org.db._lock:
            if self.name in admission.selection_changes:
                raise HTTPException(status_code=409, detail={"code": "executor_switch_conflict"})
            admission.selection_changes[self.name] = self.settled
            self.admission = admission

    def entry_unchanged(self, path: Path, original: bytes, *, was_idle: bool, refused: bool = False) -> bool:
        """Prove a refused first segment left no publication or file effect."""
        if not was_idle or self.interval.fenced != refused or self.interval.native_disposition.uncertain:
            return False
        # Acquisition and journal preparation can commit before either receipt
        # reaches canonical_change. Readiness alone does not exclude a live lease.
        db = self.org.db
        authority = self.org.workflow_authority
        try:
            with db._lock:
                if db.in_transaction or db.execute(
                    "SELECT 1 FROM workflow_publication_leases WHERE namespace=?",
                    (authority.namespace,),
                ).fetchone() is not None:
                    return False
            if refused:
                # The exact staging exception crossed both context exits.
                # Its owned fence still needs publication on writer exit.
                profiles = getattr(self.interval, "profiles", None)
                if profiles is not None and (
                    profiles._dependency_mirror_snapshot(self.org) != self.interval.initial_mirror
                ):
                    return False
            else:
                authority.verify_admission_ready()
            return path.read_bytes() == original
        except Exception:
            return False

    def replace_definition(self, path: Path, original: bytes, proposed: bytes) -> bool:
        """Defer a proven no-effect refusal through normal writer settlement."""
        db = self.org.db
        idle = not db.in_transaction
        try:
            with self.interval.canonical_change():
                if path.read_bytes() != original:
                    raise RuntimeError("selection replacement ownership lost")
                _replace_definition(path, proposed)
        except _DefinitionRefused as exc:
            # Propagate through profile rollback and lease release first.
            # Any different exit error must retain the writer fence.
            if not isinstance(exc.__cause__, OSError) or not self.entry_unchanged(
                path, original, was_idle=idle, refused=True,
            ):
                raise
            self.failure = exc.__cause__
            return False
        except Exception as exc:
            if not self.entry_unchanged(path, original, was_idle=idle):
                raise
            from runtime.workflows.profile_coordinator import ProfileCoordinatorError
            if isinstance(exc, ProfileCoordinatorError):
                # Preserve the consumer interval's translation on deferred exit.
                self.failure = HTTPException(status_code=409, detail={"code": exc.code})
            else:
                self.failure = exc
            return False
        return True

    def restore(self, path: Path, original: bytes, proposed: bytes) -> None:
        if path.read_bytes() != proposed:
            raise RuntimeError("selection rollback ownership lost")
        with self.interval.canonical_change():
            if path.read_bytes() != proposed:
                raise RuntimeError("selection rollback ownership lost")
            _replace_definition(path, original)
        if path.read_bytes() != original:
            raise RuntimeError("selection restoration failed")

    def invalidate(self, scope: str, actor: str, reason: str) -> None:
        self.invalidated = True
        rows = self.org.db._reset_thread_sessions_for_agent_uncommitted(self.name)
        if rows:
            self.org.db.insert_audit_log_uncommitted(
                task_id=scope, agent=actor, action="thread_session_invalidated",
                payload={"reason": reason, "rows": rows, "name": self.name},
            )

    @contextmanager
    def transaction(self) -> Iterator[None]:
        """Prove failed acquisition or rollback under the same synchronous lock."""
        db = self.org.db
        with db._lock:
            safe = False
            try:
                if db.in_transaction:
                    raise RuntimeError("selection transaction already active")
                try:
                    db.execute("BEGIN IMMEDIATE")
                except BaseException:
                    safe = not db.in_transaction
                    raise
                if not db.in_transaction:
                    raise RuntimeError("selection transaction not acquired")
                try:
                    yield
                except BaseException:
                    if db.in_transaction:
                        db.rollback()
                        safe = not db.in_transaction
                    raise
                if not db.in_transaction:
                    raise RuntimeError("selection transaction ownership lost")
                try:
                    db.commit()
                except BaseException:
                    # A lost receipt is ambiguous even if SQLite now looks idle.
                    db.rollback()
                    raise
                self.committed = True
                safe = True
            finally:
                if not safe:
                    self.interval.native_disposition.uncertain = True

    def retire(self) -> None:
        """Called only after successful publication and native settlement."""
        if self.admission is None:
            return
        with self.org.db._lock:
            if self.admission.selection_changes.get(self.name) is not self.settled:
                raise RuntimeError("selection writer ownership lost")
            if self.committed and self.invalidated:
                for owner in self.admission.live.values():
                    if owner.inv.agent_name == self.name and owner.selection_started:
                        owner.selection_stale = True
            del self.admission.selection_changes[self.name]


async def _selection_writer(
    org: OrgState, write: Callable[[_SelectionWrite], dict], *, consumer: str,
    publisher: str, executor: str | None = None, preserve: bool = False, workspace: bool = False,
    after_settlement: Callable[[dict], None] | None = None,
) -> dict:
    """Keep async ownership through one synchronous batch and its original return."""
    from runtime.workflows.profile_coordinator import ProfileCoordinatorError

    settled = asyncio.Event()

    def apply() -> dict:
        from runtime.infrastructure.team_move_store import TeamMoveStore
        from runtime.orchestrator.team_move import DeferredTeamMove, TeamMoveCoordinator, selection_lock

        # Task workers cannot take teams_lock. Join them before any native
        # writer entry and retain exclusion through compensation and retirement.
        deadline = time.monotonic() + 5
        try:
            with selection_lock(org.db._lock, deadline):
                move = TeamMoveCoordinator.for_org(TeamMoveStore(org.db, org.slug))
            with move.selection_window(consumer, deadline):
                return publish()
        except DeferredTeamMove as exc:
            if exc.code != "agent_selection_busy":
                raise
            raise HTTPException(status_code=409, detail={"code": "executor_switch_conflict"}) from exc

    def publish() -> dict:
        coordinator = getattr(org, "_profile_coordinator", None)
        if coordinator is None:
            writer = org.workflow_authority.writer_interval(publisher=publisher)
        else:
            writer = coordinator.selection_writer(
                org=org, publisher=publisher, consumer=consumer,
                executor=executor, preserve=preserve,
            )
        change = None
        try:
            with writer as interval:
                change = _SelectionWrite(org, consumer, interval, settled=settled)
                # Same projection boundaries as naming_writer. No async
                # context or thread-affine publisher lock crosses a yield.
                refresh_names(org, writer=interval.native_disposition)
                try:
                    result = write(change)
                finally:
                    refresh_names(org, writer=interval.native_disposition)
            if not interval.native_disposition.uncertain:
                change.retire()
        except BaseException as exc:
            # Compensation may have deferred the operation error until
            # publication. Keep it if publication or retirement also fails.
            if isinstance(exc, ProfileCoordinatorError):
                error = HTTPException(status_code=409, detail={"code": exc.code})
                raise error from (change.failure if change is not None and change.failure is not None else exc)
            if change is not None and change.failure is not None:
                raise exc from change.failure
            raise
        if change.failure is not None:
            raise change.failure
        if change.admission is not None and interval.native_disposition.uncertain:
            raise RuntimeError("selection writer settlement uncertain")
        # Finish any separate success audit before the joined worker can
        # propagate cancellation. A failed audit leaves publication intact.
        if after_settlement is not None:
            after_settlement(result)
        return result

    async with org.workflow_authority._async_writer_lock, org.teams_lock:
        async with org.db_lock if workspace else nullcontext():
            try:
                return await _selection_worker(apply)
            finally:
                # A signalled entry still installed after failed exit is a
                # terminal fence. Waiters re-arbitrate even on a clean exit.
                settled.set()


def _finish_selection_update(
    change: _SelectionWrite, path: Path, original: bytes, proposed: bytes,
    workspace: Path, reconcile: Callable[[], None] | None,
    journal: _BootstrapRollbackJournal | None, scope: str, actor: str, reason: str | None,
) -> None:
    """Drain workspace writes and any compensation inside the selection fence."""
    org = change.org
    try:
        if reconcile is not None:
            reconcile()
        if path.read_bytes() != proposed:
            raise RuntimeError("selection changed during reconciliation")
        if reason is None:
            # Unchanged selection. The ordinary manager audit follows publication.
            change.committed = True
            return
        with change.transaction():
            change.invalidate(scope, actor, reason)
            AuditLogger(org.db).log_agent_managed(
                scope_id=scope, action="update", name=change.name, source="task",
                actor=actor, uncommitted=True,
            )
    except Exception as exc:
        # The manager retains both coroutine locks through compensation.
        change.restore(path, original, proposed)
        if reconcile is not None:
            if journal is None:
                raise  # No proof of workspace restoration on this legacy path.
            errors = journal.restore(workspace)
            if errors or path.read_bytes() != original:
                raise RuntimeError("selection workspace compensation failed") from exc
        change.failure = exc


@router.post("/agents/manage")
async def manage_agent(slug: str, body: ManageAgentBody, org: OrgDep) -> dict:
    paths = OrgPaths(root=org.root)

    # Any team manager may manage agents within their team.
    manager_name, manager_team = _require_team_manager_auth(body, org)

    await admit_async(org.root, *fields(body, 'name', 'system_prompt', 'description', 'repos', 'model', 'model_provider', 'executor'))
    scope_id = body.task_id
    assert scope_id is not None  # guaranteed by ManageAgentBody validation
    source = "task"
    audit = AuditLogger(org.db)

    if not _VALID_AGENT_NAME.match(body.name):
        raise HTTPException(status_code=422, detail=f"invalid agent name: {body.name!r}")

    if body.action == ManageAgentAction.enroll:
        if not body.description or not body.system_prompt:
            raise HTTPException(status_code=422, detail="description and system_prompt required for enroll")
        _validate_executor(body.executor or "claude")
        async with _consumer_writer_interval(
            org, publisher="manage_agent_enroll", consumer=body.name,
            executor=body.executor or "claude", teams=(body.target_team or manager_team,),
        ) as authority_change:
            async with org.teams_lock:
                with authority_change.validation():
                    _require_naming_id(org, body.name, interval=authority_change)
                    # Reserve active, legacy pending and terminated names under the
                    # same lock as publication; historical identity is never reused.
                    if prompt_loader.is_name_unavailable(paths, body.name):
                        detail = {"code": "agent_name_unavailable", "name": body.name}
                        if prompt_loader.is_terminated(paths, body.name):
                            detail["reason"] = "a terminated agent with this name exists"
                        raise HTTPException(status_code=409, detail=detail)
                    # Validate target_team BEFORE inserting — avoid zombie enrollment files.
                    target_team = body.target_team or manager_team
                    if target_team != manager_team:
                        raise HTTPException(
                            status_code=status.HTTP_403_FORBIDDEN,
                            detail={
                                "code": "cross_team_forbidden",
                                "caller_team": manager_team,
                                "requested_team": target_team,
                            },
                        )
                    _validate_reasoning_selection(body.executor or "claude", body.model, body.reasoning_effort, body.model_provider)
                    agent = AgentDef(
                        name=body.name,
                        team=target_team,
                        role="worker",
                        executor=body.executor or "claude",
                        allow_rules=tuple(body.allow_rules or []),
                        repos=body.repos or {},
                        enrolled_by=manager_name,
                        enrolled_at_task=body.task_id,
                        enrolled_at=datetime.now(timezone.utc),
                        system_prompt=body.system_prompt,
                        description=body.description,
                        model=body.model if body.model else None,
                        reasoning_effort=body.reasoning_effort,
                        model_provider=body.model_provider,
                    )
                with authority_change.validation():
                    agent_definition(org.root, agent)
                _publish_active_agent(org, paths, agent, authority_change)

            async def finish_enroll() -> dict:
                await _finish_active_agent(org, paths, agent, authority_change,
                                           scope_id=scope_id, source=source, actor=manager_name)
                return {"ok": True, "status": "active", "name": agent.name, "agent_created": True}

            return await _finish_consumer_write(finish_enroll())

    elif body.action == ManageAgentAction.update:
        if body.expected_revision is None or not re.fullmatch(r"[0-9a-f]{64}", body.expected_revision):
            raise HTTPException(status_code=422, detail={"code": "expected_revision_required", "message": "update requires a 64-character expected_revision"})

        def update(change: _SelectionWrite) -> dict:
            authority_change = change.interval
            with authority_change.validation():
                loaded = prompt_loader.load_agent_snapshot(paths, body.name)
                if loaded is None:
                    raise HTTPException(status_code=404, detail=f"agent {body.name!r} not found")
                existing, current_revision, original_bytes = loaded
                agent_team = org.teams.team_for_agent(body.name) if org.teams is not None else None
                if agent_team != manager_team:
                    raise HTTPException(
                        status_code=status.HTTP_403_FORBIDDEN,
                        detail={
                            "code": "cross_team_forbidden",
                            "caller_team": manager_team,
                            "agent_team": agent_team,
                        },
                    )
                if current_revision != body.expected_revision:
                    raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"code": "stale_agent_revision", "current_revision": current_revision})
                change.check_pending()
                if body.executor is not None:
                    _validate_executor(body.executor)
                # Build the updated AgentDef, preserving fields not being updated.
                # model: use Pydantic field-set detection to distinguish omitted
                # (preserve existing) vs explicit null (clear).
                model_is_set = "model" in body.model_fields_set
                executor_changed = (
                    body.executor is not None and body.executor.lower() != existing.executor.lower()
                )
                if model_is_set:
                    resolved_model = body.model if body.model else None
                elif executor_changed:
                    # A model override is executor-specific. Never carry an omitted
                    # value from the old executor into a newly selected executor.
                    resolved_model = None
                else:
                    resolved_model = existing.model
                resolved_effort = (body.reasoning_effort if "reasoning_effort" in body.model_fields_set
                                   else None if executor_changed else existing.reasoning_effort)
                resolved_provider = (body.model_provider if "model_provider" in body.model_fields_set
                                     else None if executor_changed else existing.model_provider)
                _validate_reasoning_selection(body.executor or existing.executor, resolved_model,
                                              resolved_effort, resolved_provider)
                session_changed = executor_changed or resolved_provider != existing.model_provider
                updated = AgentDef(
                    name=existing.name,
                    team=existing.team,
                    role=existing.role,
                    executor=body.executor or existing.executor,
                    allow_rules=tuple(body.allow_rules) if body.allow_rules is not None else existing.allow_rules,
                    repos=body.repos if body.repos is not None else existing.repos,
                    enrolled_by=existing.enrolled_by,
                    enrolled_at_task=existing.enrolled_at_task,
                    enrolled_at=existing.enrolled_at,
                    system_prompt=body.system_prompt if body.system_prompt is not None else existing.system_prompt,
                    description=body.description if body.description is not None else existing.description,
                    model=resolved_model,
                    reasoning_effort=resolved_effort,
                    model_provider=resolved_provider,
                )
                agent_definition(org.root, updated)
                if body.system_prompt is not None or body.executor is not None:
                    # Refuse a body the workspace reconcile below would reject
                    # BEFORE the canonical write, so the refusal is a no-effect
                    # validation failure, not partial mutation (UNKNOWN writer).
                    from runtime.orchestrator.workspace_adapters import (
                        _assert_no_reserved_headers_in_body,
                    )
                    try:
                        _assert_no_reserved_headers_in_body(body.name, updated.system_prompt)
                    except ValueError as exc:
                        raise HTTPException(status_code=422, detail=str(exc)) from None
                workspace = paths.workspaces_dir / body.name
                reconcile: Callable[[], None] | None = None
                journal = None
                if workspace.exists() and (body.system_prompt is not None or body.executor is not None):
                    ctx = ContextBuilder(org.settings, paths, slug=org.slug)
                    reconcile = partial(
                        ctx.ensure_workspace_ready, workspace, body.name,
                        updated.system_prompt, provider=updated.executor,
                    )
                elif workspace.exists() and updated.allow_rules != existing.allow_rules:
                    from runtime.orchestrator.executor_registry import get_registry
                    from runtime.orchestrator.workspace_adapters import OpencodeWorkspaceAdapter
                    profile = get_registry().get_profile(updated.executor)
                    if profile is not None and profile.workspace_adapter_id == "opencode":
                        adapter = OpencodeWorkspaceAdapter(org.settings, paths, slug=org.slug)

                        def update_config() -> None:
                            try:
                                adapter.write_opencode_json(workspace, agent_name=body.name, preserve_existing=True)
                            except Exception as exc:
                                raise HTTPException(status_code=400, detail={
                                    "code": "opencode_permission_update_failed",
                                    "message": "OpenCode permission regeneration failed; the existing config was preserved.",
                                }) from exc

                        reconcile = update_config

                if reconcile is not None:
                    # Keep the existing validation boundary for selection changes.
                    # Legacy unchanged writes can still run, but cannot certify
                    # compensation without a complete bounded snapshot.
                    if not (_bootstrap_legacy_migration_unsupported(workspace)
                            or _bootstrap_unsupported_owned_paths(workspace)):
                        journal = _BootstrapRollbackJournal.capture(workspace)
                        if journal.uncapturable():
                            journal = None
                    if session_changed and journal is None:
                        raise HTTPException(status_code=400, detail={"code": "executor_bootstrap_failed"})

                active_path = paths.agents_dir / f"{body.name}.md"
                from runtime.orchestrator.agent_def import render_agent_text
                updated_bytes = render_agent_text(updated).encode("utf-8")
                change.begin()
            if not change.replace_definition(active_path, original_bytes, updated_bytes):
                return {}  # _selection_writer raises after settlement

            if session_changed or reconcile is not None:
                reason = None
                if session_changed:
                    reason = "executor_switch" if executor_changed else "model_provider_change"
                _finish_selection_update(
                    change, active_path, original_bytes, updated_bytes, workspace, reconcile,
                    journal, scope_id, manager_name, reason,
                )
            return {"session_changed": session_changed}

        def audit_update(outcome: dict) -> None:
            if outcome["session_changed"]:
                return  # Already audited in the reset transaction.
            with org.db._lock:
                if org.db.in_transaction:
                    raise RuntimeError("manager audit transaction already active")
                try:
                    audit.log_agent_managed(
                        scope_id=scope_id, action="update", name=body.name, source=source, actor=manager_name,
                    )
                except BaseException:
                    if org.db.in_transaction:
                        org.db.rollback()
                    raise

        await _selection_writer(
            org, update, publisher="manage_agent_update", consumer=body.name,
            executor=body.executor, preserve=body.executor is None, workspace=True,
            after_settlement=audit_update,
        )
        return {"ok": True}

    elif body.action == ManageAgentAction.terminate:
        await _terminate_agent(
            org, body.name, scope_id=scope_id, source=source, actor=manager_name,
            manager_team=manager_team,
        )
        return {"ok": True, "status": "terminated"}

    raise HTTPException(status_code=422, detail=f"unknown action: {body.action}")


def _validate_founder_retirement(org: OrgState, agent: AgentDef) -> None:
    """Refuse manager removal before any archive/team/cleanup mutation."""
    if agent.role != "manager":
        return
    team = org.teams.team_for_manager(agent.name)
    if team is None or team != agent.team:
        raise HTTPException(status_code=409, detail={
            "code": "manager_team_incoherent", "name": agent.name, "team": agent.team,
        })
    manager = org.teams.manager_for_team(team)
    if manager.kind != "agent" or manager.name != agent.name:
        raise HTTPException(status_code=409, detail={"code": "manager_team_incoherent", "team": team})
    if manager.workers:
        raise HTTPException(status_code=409, detail={
            "code": "team_not_empty", "team": team, "members": list(manager.workers),
            "message": "Retire or resolve every worker, including pending enrollments, first.",
        })
    for pointer, code in (("default_team", "default_team_retire_forbidden"),
                          ("task_default_team", "task_default_team_retire_forbidden")):
        if getattr(org.teams, pointer) == team:
            raise HTTPException(status_code=409, detail={
                "code": code, "team": team,
                "message": f"Change {pointer} through supported org configuration before retiring this team.",
            })
    # Query by team, independently of assigned_agent: a task may belong to a
    # different executable owner. Limit only the diagnostic, never the predicate.
    tasks = org.db.execute(
        "SELECT id, status FROM tasks WHERE team = ? "
        "AND status IN ('pending', 'in_progress', 'escalated') ORDER BY id LIMIT 100",
        (team,),
    ).fetchall()
    if tasks:
        raise HTTPException(status_code=409, detail={
            "code": "team_has_open_tasks", "team": team,
            "conflicts": [{"kind": "task", "id": row["id"], "status": row["status"]} for row in tasks],
            "message": "Resolve this team's non-terminal tasks before retiring its manager.",
        })


async def _terminate_agent(
    org: OrgState, name: str, *, scope_id: str, source: str, actor: str,
    manager_team: str | None = None, founder: bool = False,
) -> tuple[AgentDef, bool]:
    """Shared preservation path; manager-session policy and audit stay unchanged."""
    paths = OrgPaths(root=org.root)
    existing = prompt_loader.load_agent(paths, name)
    if existing is None:
        raise HTTPException(status_code=404, detail=f"agent {name!r} not found")

    # Manager sessions retain the worker-only termination contract.
    if existing.role == "manager" and not founder:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "manager_terminate_forbidden",
                "name": name,
                "reason": "terminating a team manager is not allowed",
            },
        )

    # Enforce quiescence before any destructive archive step. Active work
    # is never killed, cancelled, reassigned, or silently mutated.
    if founder:
        _validate_founder_retirement(org, existing)
    conflicts = _collect_quiescence_conflicts(org, name)
    if conflicts:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "agent_not_quiescent",
                "name": name,
                "conflicts": conflicts,
            },
        )

    # Preflight archive collision and move feasibility BEFORE any state
    # mutation. If the active AgentDef or workspace cannot be archived, we
    # must return 409/500 with the agent still fully active: team
    # membership, armed schedules, pending wakes/dreams, and unstarted
    # invocations untouched.
    active_path = paths.agents_dir / f"{name}.md"
    terminated_agents_dir = _terminated_agents_dir(paths)
    terminated_agents_dir.mkdir(parents=True, exist_ok=True)
    terminated_agent_path = terminated_agents_dir / f"{name}.md"
    if terminated_agent_path.exists():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "archive_collision",
                "name": name,
                "reason": "a terminated agent file already exists",
            },
        )

    workspace = paths.workspaces_dir / name
    terminated_workspace_dir = _terminated_workspaces_dir(paths)
    terminated_workspace_dir.mkdir(parents=True, exist_ok=True)
    terminated_workspace = terminated_workspace_dir / name
    workspace_exists = workspace.exists()
    if workspace_exists and terminated_workspace.exists():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "archive_collision",
                "name": name,
                "reason": "a terminated workspace already exists",
            },
        )
    if workspace_exists and not workspace.is_dir():
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "workspace_archive_failed",
                "name": name,
                "reason": "workspace path is not a directory",
            },
        )
    if workspace_exists and not os.access(terminated_workspace_dir, os.W_OK):
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail={
                "code": "workspace_archive_failed",
                "name": name,
                "reason": "terminated workspace directory is not writable",
            },
        )

    async with (
        _consumer_writer_interval(
            org, publisher="founder_retire" if founder else "manage_agent_terminate", consumer=name,
        ) as authority_change,
        org.teams_lock,
    ):
        original_teams = None
        original_teams_bytes = None
        with authority_change.validation():
            # The outer checks make ordinary refusals cheap, but this await
            # permits another accepted writer to change the canonical file,
            # its role, or archive/workspace occupancy.  Refresh precisely
            # those facts before this synchronous archive/cleanup segment.
            loaded = prompt_loader.load_agent_snapshot(paths, name)
            if loaded is None:
                raise HTTPException(status_code=404, detail=f"agent {name!r} not found")
            existing, _current_revision, archived_agent_bytes = loaded
            if existing.role == "manager" and not founder:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "code": "manager_terminate_forbidden",
                        "name": name,
                        "reason": "terminating a team manager is not allowed",
                    },
                )
            agent_team = org.teams.team_for_agent(name) if org.teams is not None else None
            if not founder and agent_team != manager_team:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={
                        "code": "cross_team_forbidden",
                        "caller_team": manager_team,
                        "agent_team": agent_team,
                    },
                )

            if founder:
                from runtime.orchestrator.teams import TeamsRegistry
                original_teams_bytes = (org.root / "org" / "teams.yaml").read_bytes()
                original_teams = TeamsRegistry.from_bytes(original_teams_bytes, root=org.root)
                _validate_founder_retirement(org, existing)
                org.workflow_authority.capture_canonical_snapshot()
                manager_team = agent_team

            # Re-check quiescence under the lock: new live work may have been
            # assigned between the outer check and lock acquisition.
            conflicts = _collect_quiescence_conflicts(org, name)
            if conflicts:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "code": "agent_not_quiescent",
                        "name": name,
                        "conflicts": conflicts,
                    },
                )

            if terminated_agent_path.exists():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "code": "archive_collision",
                        "name": name,
                        "reason": "a terminated agent file already exists",
                    },
                )
            workspace_exists = workspace.exists()
            if workspace_exists and terminated_workspace.exists():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail={
                        "code": "archive_collision",
                        "name": name,
                        "reason": "a terminated workspace already exists",
                    },
                )
            if workspace_exists and not workspace.is_dir():
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail={
                        "code": "workspace_archive_failed",
                        "name": name,
                        "reason": "workspace path is not a directory",
                    },
                )
            if workspace_exists and not os.access(terminated_workspace_dir, os.W_OK):
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail={
                        "code": "workspace_archive_failed",
                        "name": name,
                        "reason": "terminated workspace directory is not writable",
                    },
                )

        # Archive the filesystem identity FIRST. If this fails, no DB or
        # team mutation has occurred yet, so the agent remains fully active.
        # POSIX rename overwrites an existing destination.  The preceding
        # final preflight is the supported daemon guarantee here: writers
        # that await use teams_lock, while synchronous no-await event-loop
        # writers cannot interleave this archive/cleanup segment. It does
        # not make a claim about external same-UID or multiprocess writers.
        team_retired = founder and existing.role == "manager"
        archive_complete = False
        try:
            with authority_change.canonical_change():
                if founder:
                    current = prompt_loader.load_agent_snapshot(paths, name)
                    if (current is None or current[2] != archived_agent_bytes
                            or (org.root / "org" / "teams.yaml").read_bytes() != original_teams_bytes
                            or [(team, org.teams.team_row(team)) for team in org.teams.teams()]
                            != [(team, original_teams.team_row(team)) for team in original_teams.teams()]
                            or org.teams.default_team != original_teams.default_team
                            or org.teams.task_default_team != original_teams.task_default_team):
                        raise HTTPException(status_code=409, detail={"code": "retirement_state_changed", "name": name})
                os.rename(active_path, terminated_agent_path)
                if workspace_exists:
                    try:
                        _move_dir_atomically(workspace, terminated_workspace)
                    except Exception:
                        try:
                            if (
                                not active_path.exists()
                                and terminated_agent_path.exists()
                                and terminated_agent_path.read_bytes()
                                == archived_agent_bytes
                            ):
                                os.rename(terminated_agent_path, active_path)
                            else:
                                logging.getLogger(__name__).warning(
                                    "terminate workspace rollback conflict for %s; "
                                    "canonical definition changed or disappeared",
                                    name,
                                )
                        except OSError:
                            logging.getLogger(__name__).exception(
                                "failed to roll back agent file archive for %s", name,
                            )
                        raise HTTPException(
                            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                            detail={
                                "code": "workspace_archive_failed",
                                "name": name,
                            },
                        )
                archive_complete = True
                if founder:
                    if team_retired:
                        org.teams.remove_team(manager_team)
                    else:
                        org.teams.remove_worker(manager_team, name)
                else:
                    org.teams.remove_worker(manager_team, name)
            # The async writer interval and teams lock still serialize the whole
            # operation. Never hold durable publication/profile leases over the
            # full-org scan. The publisher gate serializes discovery through SQL
            # cleanup; compensation takes its own short canonical segment.
            with org.workflow_authority._publisher_lock:
                if founder:
                    org.workflow_authority.capture_canonical_snapshot()
                org.db.terminate_agent_cleanups(
                    name,
                    audit_scope_id=scope_id,
                    audit_agent=actor,
                )
        except Exception:
            if not archive_complete:
                raise
            with authority_change.canonical_change():
                _logger = logging.getLogger(__name__)
                _logger.exception(
                    "terminate cleanup failed for %s; rolling back archive",
                    name,
                )
                # Roll back team membership first.
                try:
                    if original_teams is not None:
                        original_teams.save()
                        org.teams.adopt_canonical(original_teams)
                    else:
                        org.teams.add_worker(manager_team, name)
                except Exception:
                    _logger.exception(
                        "failed to roll back team membership for %s",
                        name,
                    )
                # Roll back the filesystem archive.
                try:
                    if workspace_exists and terminated_workspace.exists():
                        _move_dir_atomically(terminated_workspace, workspace)
                except Exception:
                    _logger.exception(
                        "failed to roll back workspace archive for %s",
                        name,
                    )
                try:
                    if (
                        not active_path.exists()
                        and terminated_agent_path.exists()
                        and terminated_agent_path.read_bytes()
                        == archived_agent_bytes
                    ):
                        os.rename(terminated_agent_path, active_path)
                    else:
                        _logger.warning(
                            "terminate cleanup rollback conflict for %s; "
                            "canonical definition changed or disappeared",
                            name,
                        )
                except OSError:
                    _logger.exception(
                        "failed to roll back agent file archive for %s",
                        name,
                    )
                raise HTTPException(
                    status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                    detail={
                        "code": "terminate_cleanup_failed",
                        "name": name,
                    },
                )

    AuditLogger(org.db).log_agent_managed(
        scope_id=scope_id,
        action="terminate",
        name=name,
        source=source,
        actor=actor,
    )
    return existing, team_retired



class RetireAgentReceipt(BaseModel):
    ok: Literal[True] = True
    status: Literal["terminated"] = "terminated"
    name: str
    role: Literal["worker", "manager"]
    team: str
    team_retired: bool


@founder_router.post("/agents/{agent_name}/retire", response_model=RetireAgentReceipt)
async def retire_agent(slug: str, agent_name: str, org: OrgDep) -> RetireAgentReceipt:
    """Archive an idle agent; an empty non-routing agent-managed team retires too."""
    if not _VALID_AGENT_NAME.fullmatch(agent_name):
        raise HTTPException(status_code=404, detail=f"agent {agent_name!r} not found")
    agent, team_retired = await _terminate_agent(
        org, agent_name, scope_id="founder", source="founder", actor="founder", founder=True,
    )
    return RetireAgentReceipt(
        name=agent.name, role=agent.role, team=agent.team, team_retired=team_retired,
    )


@router.post("/agents", response_model=FounderCreateAgentReceipt)
async def founder_create_agent(
    slug: str, body: FounderCreateAgentBody, org: OrgDep,
) -> dict:
    """Founder-driven enroll. Lands the agent ACTIVE immediately (no
    pending hop). Worker: assigned to an existing team. Manager: creates
    a new team in teams.yaml as part of the same call.

    If workspace bootstrap (clone_repo / ensure_workspace_ready /
    create_agent_dirs) fails mid-flight, the agent file and teams.yaml
    entry are RETAINED. The structured
    ``agent_setup_incomplete`` response identifies that retained enrollment;
    resolve its setup before attempting another creation.
    """
    paths = OrgPaths(root=org.root)

    await admit_async(org.root, *fields(body, 'name', 'display_name', 'new_team', 'system_prompt', 'description', 'repos', 'model', 'model_provider', 'executor'))
    # ---- validation ----
    if (body.name is None) == (body.display_name is None):
        raise HTTPException(status_code=422, detail={"code": "agent_name_source_required"})
    if body.name is not None and not _VALID_AGENT_NAME.fullmatch(body.name):
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_agent_name", "name": body.name},
        )
    if not body.description.strip() or not body.system_prompt.strip():
        raise HTTPException(
            status_code=422,
            detail={"code": "missing_required_field"},
        )
    _validate_executor(body.executor)
    _validate_reasoning_selection(body.executor, body.model, body.reasoning_effort, body.model_provider)
    if body.role == "worker":
        if not body.team or body.new_team:
            raise HTTPException(
                status_code=422,
                detail={"code": "role_team_mismatch"},
            )
    else:  # manager
        if body.new_team is None or body.team:
            raise HTTPException(
                status_code=422,
                detail={"code": "role_team_mismatch"},
            )
        if body.new_team.lower() == "default":
            raise HTTPException(
                status_code=409,
                detail={"code": "team_reserved", "team": body.new_team},
            )
        if not _VALID_NEW_TEAM_NAME.fullmatch(body.new_team):
            raise HTTPException(
                status_code=422,
                detail={"code": "invalid_team_name", "team": body.new_team},
            )

    # The profile/native writer must reserve the actual permanent ID. Propose
    # outside its gate, then recheck under validation. A competing enrollment
    # may take that proposal while this request awaits the writer lock.
    for _ in range(8):
        try:
            agent_name = (prepare_initial_agent_name(org, body.display_name)
                          if body.display_name is not None else body.name)
        except NamingError as exc:
            raise HTTPException(status_code=422 if exc.code == "invalid_identity_label" else 409,
                                detail={"code": exc.code}) from None
        assert agent_name is not None
        async with _consumer_writer_interval(
            org, publisher="founder_create_agent", consumer=agent_name, executor=body.executor,
            teams=(body.team or body.new_team,),
        ) as authority_change:
            async with org.teams_lock:
                with authority_change.validation():
                    if body.display_name is not None:
                        try:
                            current = prepare_initial_agent_name(org, body.display_name)
                        except NamingError as exc:
                            raise HTTPException(status_code=409, detail={"code": exc.code}) from None
                        if current != agent_name:
                            continue
                    _require_naming_id(org, agent_name, interval=authority_change)
                    # Historical/terminated IDs remain unavailable for legacy callers too.
                    if prompt_loader.is_name_unavailable(paths, agent_name):
                        detail = {"code": "agent_exists", "name": agent_name}
                        if prompt_loader.is_terminated(paths, agent_name):
                            detail["reason"] = "a terminated agent with this name exists"
                        raise HTTPException(status_code=409, detail=detail)

                    if body.role == "worker":
                        assert body.team is not None
                        if body.team not in org.teams.teams():
                            raise HTTPException(status_code=404,
                                                detail={"code": "unknown_team", "team": body.team})
                        team_name = body.team
                    else:
                        assert body.new_team is not None
                        if body.new_team in org.teams.teams():
                            raise HTTPException(status_code=409,
                                                detail={"code": "team_exists", "team": body.new_team})
                        team_name = body.new_team

                agent_def = AgentDef(
                    name=agent_name,
                    team=team_name,
                    role=body.role,
                    executor=body.executor,
                    allow_rules=tuple(body.allow_rules or []),
                    repos=body.repos or {},
                    enrolled_by="founder",
                    enrolled_at_task=None,
                    enrolled_at=datetime.now(timezone.utc),
                    system_prompt=body.system_prompt,
                    description=body.description,
                    model=body.model if body.model else None,
                    reasoning_effort=body.reasoning_effort,
                    model_provider=body.model_provider,
                )
                agent_definition(org.root, agent_def)
                _publish_active_agent(org, paths, agent_def, authority_change,
                                      display_name=body.display_name)

            async def finish_write() -> dict:
                await _finish_active_agent(org, paths, agent_def, authority_change,
                                           scope_id="founder", source="founder", actor="founder")
                return {"name": agent_name, "canonical_id": agent_name,
                        "addressable_name": body.display_name if body.display_name is not None else agent_name,
                        "team": team_name, "role": body.role}

            return await _finish_consumer_write(finish_write())
    raise HTTPException(status_code=409, detail={"code": "agent_id_exhausted"})

# ---------------------------------------------------------------------------
# Founder surface: switch an existing agent's executor end-to-end.
# ---------------------------------------------------------------------------

# Executor validation is now registry-driven (THR-052). The registry
# singleton is the single source of truth for which executors are valid.
# We derive _VALID_EXECUTORS lazily to avoid a module-level import cycle.
def _get_valid_executors() -> tuple[str, ...]:
    from runtime.orchestrator.executor_registry import get_registry as _gr
    return tuple(_gr().list_profile_names())

_VALID_EXECUTORS: tuple[str, ...] = ()  # populated lazily

# Claude-only workspace files that go stale when an agent switches AWAY from
# the Claude executor. The shared canonical instruction pair
# (``AGENTS.md`` + raw relative ``CLAUDE.md`` link) and ``.claude/skills`` are
# PRESERVED; only the Claude-only ``.claude/settings.json`` is stale.
_CLAUDE_ONLY_WORKSPACE_FILES: tuple[str, ...] = (".claude/settings.json",)


# ---------------------------------------------------------------------------
# THR-190: bounded declared-write rollback journal for executor switch.
# ---------------------------------------------------------------------------
# The executor-switch bootstrap writer chain is
# ``set_agent_executor -> ContextBuilder.ensure_workspace_ready -> provider
# adapter -> PersistentWorkspaceSetup.ensure + provider writers``. Its whole
# write surface is a small, explicit set of bootstrap-owned paths (listed
# below). ``_BootstrapRollbackJournal`` captures/restores exactly that set
# (absence/presence/type/content) and NEVER traverses the workspace,
# ``repos/``, or the canonical skill links materialized by the union.
#
# Four Step-0 checks make lossless compensation possible (all run before
# ``_executor_switch_materialize`` — the first mutation):
#  * ``_bootstrap_legacy_migration_unsupported`` — a structured legacy
#    ``learnings/`` (with ``memory/`` absent) would trigger the unbounded
#    ``learnings/ -> memory/`` migration during bootstrap, which a bounded
#    journal cannot reverse; the switch fails closed BEFORE materialization.
#  * ``_bootstrap_unsupported_owned_paths`` — a symlink or non-regular entry
#    at an owned path cannot be restored exactly after a write-through or
#    replace; the switch fails closed BEFORE materialization so the union
#    reconciler can never follow a symlinked owned directory either.
#  * ``_bootstrap_uncapturable_owned_files`` — a present regular owned file
#    whose ``read_bytes()`` raises ``OSError`` is materially distinct from an
#    absent file (rollback must never delete a file it could not capture);
#    the switch fails closed BEFORE materialization and never represents
#    the file as absent.
#  * ``_BootstrapRollbackJournal.capture`` — the AUTHORITATIVE rollback
#    capture runs in Step 0, before the first mutation, and the route fails
#    closed (400 ``executor_bootstrap_failed``) if the capture observes ANY
#    uncapturable declared file. This closes the second-read window where a
#    preflight read succeeds but a later capture read fails after
#    materialization has already mutated: materialization/bootstrap/
#    frontmatter/audit can never run unless every pre-existing
#    declared-write target has already been captured as rollback
#    bytes/state.
#
# The drift-tripwire test (tests/daemon/test_routes_agents.py) instruments
# the real adapter bootstrap call against these constants so future adapter
# evolution cannot silently outrun the journal.

# Bootstrap-owned regular-file paths (relative to the workspace root).
_BOOTSTRAP_OWNED_FILES: tuple[str, ...] = (
    "CLAUDE.md",             # claude provider writer
    "AGENTS.md",             # codex/opencode/pi provider writer
    ".claude/settings.json",  # claude provider writer
    "opencode.json",         # opencode provider writer
    "task_history.md",       # PersistentWorkspaceSetup.ensure
    "recent_tasks.md",       # legacy rename source (recent_tasks.md -> task_history.md)
    "memory/_index.md",      # MemoryStore index (create/regenerate)
)

# Directories bootstrap may create (removed only if empty and newly created).
_BOOTSTRAP_OWNED_DIRS: tuple[str, ...] = (".claude", "memory")


def _bootstrap_legacy_migration_unsupported(workspace: Path) -> bool:
    """True when bootstrap would run the legacy ``learnings/ -> memory/`` migration.

    ``migrate_workspace`` performs its (unbounded) structural move only when
    ``memory/`` is absent AND ``learnings/`` is present; in every other case
    it is a no-op. A bounded declared-write journal cannot reverse that move
    losslessly, so the executor switch fails closed BEFORE any materialization
    or bootstrap mutation when this gate fires.
    """
    return (workspace / "learnings").exists() and not (workspace / "memory").exists()


def _is_canonical_claude_instruction_link(workspace: Path) -> bool:
    """True when ``CLAUDE.md`` is the accepted raw relative ``AGENTS.md`` link.

    THR-262 Slice B: the canonical instruction pair admits exactly one symlink
    at an owned path — a same-directory relative ``CLAUDE.md -> AGENTS.md``
    whose target is a regular file. Every other symlink remains unsupported.
    """
    import stat as _stat

    link = workspace / "CLAUDE.md"
    target = workspace / "AGENTS.md"
    try:
        if os.readlink(link) != "AGENTS.md":
            return False
        if not _stat.S_ISREG(os.lstat(target).st_mode):
            return False
        return os.path.realpath(link) == os.path.realpath(target)
    except OSError:
        return False


def _bootstrap_unsupported_owned_paths(workspace: Path) -> list[str]:
    """Return owned paths bootstrap cannot safely mutate (symlink / non-regular).

    Bootstrap may write through an owned path (following a symlink) or
    atomically replace it. A pre-existing symlink (e.g. a symlinked
    ``AGENTS.md``) or a non-regular entry (directory, FIFO, socket, device)
    at an owned path cannot be losslessly compensated: writing through a
    symlink mutates its (arbitrary, possibly external) target, and replacing
    it discards the link. The caller must therefore reject the switch BEFORE
    any mutation — including union materialization, which reconciles the
    bootstrap-owned ``.claude`` directory.

    THR-262 Slice B admission: the single canonical instruction link
    ``CLAUDE.md -> AGENTS.md`` (regular same-directory target) is accepted;
    the journal now captures/restores its exact raw link text, so it is
    losslessly compensable. Every other symlink/non-regular entry is still
    rejected.

    Detection uses ``is_symlink`` first (an ``lstat`` that never follows the
    link), so a symlink is classified without reading or touching its
    target. ``exists``/``is_file``/``is_dir`` are only consulted after the
    path is known not to be a symlink.
    """
    unsupported: list[str] = []
    for rel in _BOOTSTRAP_OWNED_FILES:
        fp = workspace / rel
        if fp.is_symlink():
            if rel == "CLAUDE.md" and _is_canonical_claude_instruction_link(workspace):
                continue
            unsupported.append(rel)
        elif fp.exists() and not fp.is_file():
            unsupported.append(rel)
    for dirname in _BOOTSTRAP_OWNED_DIRS:
        d = workspace / dirname
        if d.is_symlink():
            unsupported.append(dirname)
        elif d.exists() and not d.is_dir():
            unsupported.append(dirname)
    return unsupported


def _bootstrap_uncapturable_owned_files(workspace: Path) -> list[str]:
    """Return owned regular files whose bytes cannot be captured.

    A present regular file whose ``read_bytes()`` raises ``OSError`` is
    materially distinct from an absent file: bootstrap may overwrite it (or
    fail after partial writes) and the journal cannot restore content it
    never read. ``_bootstrap_unsupported_owned_paths`` already rejects
    symlinks and non-regular types; this gate catches regular files that are
    present but unreadable so the switch fails closed BEFORE any mutation
    (including union materialization), never representing the file as absent.
    """
    uncapturable: list[str] = []
    for rel in _BOOTSTRAP_OWNED_FILES:
        fp = workspace / rel
        if fp.is_symlink():
            # THR-262 Slice B: the admitted canonical instruction link must
            # have readable raw link text, or capture cannot restore it.
            try:
                os.readlink(fp)
            except OSError:
                uncapturable.append(rel)
        elif fp.is_file():
            try:
                fp.read_bytes()
            except OSError:
                uncapturable.append(rel)
    return uncapturable


class _BootstrapCompensationOperation(StrEnum):
    """Closed caller-visible classifications for rollback operations."""

    UNCAPTURABLE_FILE = "Uncapturable owned file cannot be compensated"
    RESTORE_LINK = "Failed to restore link"
    REMOVE_NEW_FILE = "Failed to remove new file"
    RESTORE_FILE = "Failed to restore file"
    RESTORE_DIRECTORY = "Failed to restore directory"
    REMOVE_NEW_DIRECTORY = "Failed to remove new directory"


@dataclass(frozen=True)
class _BootstrapCompensationFailure:
    """Structured rollback failure with raw detail reserved for daemon logs."""

    operation: _BootstrapCompensationOperation
    owned_relative_path: str
    cause: OSError | None = None

    def caller_diagnostic(self) -> str:
        """Return only stable classification and declared relative name."""
        return f"{self.operation.value} {self.owned_relative_path}"

    def raw_diagnostic(self) -> str:
        """Return full operator detail, including the original exception."""
        diagnostic = self.caller_diagnostic()
        if self.cause is not None:
            diagnostic = f"{diagnostic}: {self.cause}"
        return diagnostic


class _BootstrapRollbackJournal:
    """Bounded record of bootstrap-owned filesystem state, captured pre-bootstrap.

    Records only ``_BOOTSTRAP_OWNED_FILES``/``_BOOTSTRAP_OWNED_DIRS``
    (absence/presence/type/content). ``restore`` returns a list of
    structured compensation failures (empty when clean). Files that did not
    exist before bootstrap are removed; files that existed are restored to
    their original type, bytes, mode, and UID; newly-created owned directories
    are removed when empty.
    Canonical skill links and all other workspace content are never touched.
    No broad workspace/repos traversal occurs on either the capture or the
    restore path.

    Capture is the AUTHORITATIVE rollback read and runs in Step-0 preflight,
    BEFORE ``_executor_switch_materialize`` (the first mutation) and before
    any adapter writer, frontmatter, or audit write — so
    materialization/bootstrap/frontmatter/audit can never mutate unless every
    pre-existing declared-write target that may need restoration has already
    been captured as rollback bytes/state. The route fails closed (400
    ``executor_bootstrap_failed``) if ``capture`` observes ANY uncapturable
    declared file.

    A present regular file whose bytes cannot be read is a THIRD state,
    distinct from both absence and captured content. It is recorded in
    ``_uncapturable`` — NEVER as ``None``/absent, because ``restore``
    interprets ``None`` as "absent before bootstrap" and would delete the
    file. ``_bootstrap_uncapturable_owned_files`` rejects this state during
    Step-0 preflight (before any mutation), so capture normally does not
    encounter it; the distinct state remains the fail-closed backstop: any
    restore around an uncapturable file reports an error instead of deleting
    it, and ``uncapturable()`` lets the route abort before the first
    mutation should capture ever observe one.
    """

    @dataclass(frozen=True)
    class _RegularFileState:
        data: bytes
        mode: int
        uid: int

    @dataclass(frozen=True)
    class _DirectoryState:
        mode: int
        uid: int

    __slots__ = ("_files", "_uncapturable", "_dirs", "_links")

    def __init__(self) -> None:
        self._files: dict[
            str, _BootstrapRollbackJournal._RegularFileState | None
        ] = {}
        self._uncapturable: set[str] = set()
        self._dirs: dict[str, _BootstrapRollbackJournal._DirectoryState] = {}
        # THR-262 Slice B: exact raw link text for admitted symlink owned
        # paths (the canonical CLAUDE.md -> AGENTS.md link), so restore can
        # recreate the link rather than collapsing it to absent.
        self._links: dict[str, str] = {}

    def uncapturable(self) -> list[str]:
        """Sorted declared files observed present-but-unreadable at capture.

        The route fails closed on this set during Step-0 preflight, before
        the first mutation — closing the second-read window where a preflight
        read succeeds but the authoritative capture read fails after
        materialization has already mutated.
        """
        return sorted(self._uncapturable)

    @classmethod
    def _capture_regular_file(cls, fp: Path) -> _RegularFileState:
        """Capture one regular file from a no-follow descriptor."""
        import stat as _stat

        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(fp, flags)
        try:
            st = os.fstat(fd)
            if not _stat.S_ISREG(st.st_mode):
                raise OSError("declared file changed type during capture")
            with os.fdopen(fd, "rb") as fh:
                fd = -1
                data = fh.read()
            return cls._RegularFileState(
                data=data,
                mode=st.st_mode & 0o7777,
                uid=st.st_uid,
            )
        finally:
            if fd >= 0:
                os.close(fd)

    @classmethod
    def _restore_regular_file(
        cls, fp: Path, original: _RegularFileState,
    ) -> None:
        """Atomically restore one regular file without opening the live path."""
        fd, staged_raw = tempfile.mkstemp(
            prefix=f".{fp.name}.happyranch-restore-",
            dir=fp.parent,
        )
        staged = Path(staged_raw)
        try:
            with os.fdopen(fd, "wb") as fh:
                fd = -1
                fh.write(original.data)
                fh.flush()
                if original.uid != os.geteuid():
                    os.fchown(fh.fileno(), original.uid, -1)
                # Apply mode after ownership: chown may clear set-id bits.
                os.fchmod(fh.fileno(), original.mode)
            os.replace(staged, fp)
            restored = cls._capture_regular_file(fp)
            if restored != original:
                raise OSError(
                    "regular-file metadata/content verification failed: "
                    f"expected {original!r}, got {restored!r}"
                )
        finally:
            if fd >= 0:
                os.close(fd)
            try:
                staged.unlink()
            except FileNotFoundError:
                pass

    @staticmethod
    def _restore_link(fp: Path, raw_link: str) -> None:
        """Atomically restore exact raw link text via a collision-safe sibling."""
        import stat as _stat

        staged: Path | None = None
        for counter in range(64):
            candidate = fp.parent / (
                f".{fp.name}.happyranch-restore-{os.getpid()}-{counter}.lnk"
            )
            try:
                os.symlink(raw_link, candidate)
            except FileExistsError:
                continue
            staged = candidate
            break
        if staged is None:
            raise OSError("could not reserve an owned link-restore name")
        try:
            os.replace(staged, fp)
            st = os.lstat(fp)
            if not _stat.S_ISLNK(st.st_mode) or os.readlink(fp) != raw_link:
                raise OSError("link restore verification failed")
        finally:
            try:
                staged.unlink()
            except FileNotFoundError:
                pass

    @classmethod
    def capture(cls, workspace: Path) -> "_BootstrapRollbackJournal":
        import stat as _stat

        journal = cls()
        for rel in _BOOTSTRAP_OWNED_FILES:
            fp = workspace / rel
            try:
                st = os.lstat(fp)
            except FileNotFoundError:
                journal._files[rel] = None
                continue
            except OSError:
                journal._uncapturable.add(rel)
                continue
            if _stat.S_ISLNK(st.st_mode):
                # Admitted canonical instruction link: record exact raw text.
                try:
                    journal._links[rel] = os.readlink(fp)
                except OSError:
                    journal._uncapturable.add(rel)
                continue
            if _stat.S_ISREG(st.st_mode):
                try:
                    journal._files[rel] = cls._capture_regular_file(fp)
                except OSError:
                    # Present regular file whose bytes cannot be captured.
                    # Never collapse this into the absent (None) state —
                    # restore() would delete a file it could not read.
                    journal._uncapturable.add(rel)
                continue
            # Step-0 preflight rejects a non-regular declared file before
            # capture. Preserve the same fail-closed distinction here in
            # case the path changes type between those two checks.
            journal._uncapturable.add(rel)
        for dirname in _BOOTSTRAP_OWNED_DIRS:
            d = workspace / dirname
            if d.is_dir() and not d.is_symlink():
                st = d.stat()
                journal._dirs[dirname] = cls._DirectoryState(st.st_mode & 0o7777, st.st_uid)
        return journal

    def restore(self, workspace: Path) -> list[_BootstrapCompensationFailure]:
        errors: list[_BootstrapCompensationFailure] = []
        # Stale-settings cleanup may remove an emptied pre-existing .claude.
        # Recreate only captured declared directories before restoring files.
        for rel, original_dir in self._dirs.items():
            directory = workspace / rel
            try:
                if not directory.exists():
                    directory.mkdir(mode=original_dir.mode)
                    if original_dir.uid != os.geteuid():
                        os.chown(directory, original_dir.uid, -1)
                    os.chmod(directory, original_dir.mode)
            except OSError as exc:
                errors.append(_BootstrapCompensationFailure(
                    _BootstrapCompensationOperation.RESTORE_DIRECTORY, rel, exc,
                ))
        for rel in sorted(self._uncapturable):
            # Never delete or overwrite a file whose original bytes were
            # never captured; compensation cannot be lossless, so surface
            # the failure instead of guessing.
            errors.append(
                _BootstrapCompensationFailure(
                    _BootstrapCompensationOperation.UNCAPTURABLE_FILE,
                    rel,
                )
            )
        for rel, raw_link in sorted(self._links.items()):
            # THR-262 Slice B: recreate the exact captured raw relative link
            # (never collapse an admitted canonical link to absent).
            fp = workspace / rel
            try:
                self._restore_link(fp, raw_link)
            except OSError as exc:
                errors.append(
                    _BootstrapCompensationFailure(
                        _BootstrapCompensationOperation.RESTORE_LINK,
                        rel,
                        exc,
                    )
                )
        for rel, original in self._files.items():
            fp = workspace / rel
            if original is None:
                # Absent before bootstrap — remove anything bootstrap created.
                try:
                    import stat as _stat
                    st = os.lstat(fp)
                    if _stat.S_ISLNK(st.st_mode) or _stat.S_ISREG(st.st_mode):
                        fp.unlink()
                    else:
                        raise OSError(
                            "refusing to remove unexpected non-regular path"
                        )
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    errors.append(
                        _BootstrapCompensationFailure(
                            _BootstrapCompensationOperation.REMOVE_NEW_FILE,
                            rel,
                            exc,
                        )
                    )
            else:
                try:
                    try:
                        current = self._capture_regular_file(fp)
                    except OSError:
                        current = None
                    if current != original:
                        self._restore_regular_file(fp, original)
                except OSError as exc:
                    errors.append(
                        _BootstrapCompensationFailure(
                            _BootstrapCompensationOperation.RESTORE_FILE,
                            rel,
                            exc,
                        )
                    )
        # Remove newly-created owned directories (only when empty).
        for dirname in _BOOTSTRAP_OWNED_DIRS:
            d = workspace / dirname
            if dirname not in self._dirs and d.is_dir() and not d.is_symlink():
                try:
                    if not any(d.iterdir()):
                        d.rmdir()
                except OSError as exc:
                    errors.append(
                        _BootstrapCompensationFailure(
                            _BootstrapCompensationOperation.REMOVE_NEW_DIRECTORY,
                            dirname,
                            exc,
                        )
                    )
        if not errors:
            # Verify the declared surface as a whole before certifying rollback.
            # New nonempty directories may contain separately owned skill links.
            actual = self.capture(workspace)
            operation = _BootstrapCompensationOperation
            for rel, original in self._files.items():
                if rel not in actual._files or actual._files[rel] != original:
                    failure = operation.REMOVE_NEW_FILE if original is None else operation.RESTORE_FILE
                    errors.append(_BootstrapCompensationFailure(failure, rel))
            for rel, link in self._links.items():
                if actual._links.get(rel) != link:
                    errors.append(_BootstrapCompensationFailure(operation.RESTORE_LINK, rel))
            for rel, directory_state in self._dirs.items():
                if actual._dirs.get(rel) != directory_state:
                    errors.append(_BootstrapCompensationFailure(operation.RESTORE_DIRECTORY, rel))
        return errors


class SetExecutorBody(BaseModel):
    executor: str
    clean: bool = False


_BOOTSTRAP_COMPENSATION_MAX_ERRORS = 4


def _bounded_bootstrap_compensation_diagnostics(
    errors: list[_BootstrapCompensationFailure],
) -> str:
    """Return caller-safe bounded prose for rollback compensation failures.

    Raw exceptions remain available to daemon logging only.  The HTTP surface
    is derived structurally from a closed operation classification and a
    declared bootstrap-owned relative path, never from exception text.
    """
    visible = errors[:_BOOTSTRAP_COMPENSATION_MAX_ERRORS]
    if len(errors) > _BOOTSTRAP_COMPENSATION_MAX_ERRORS:
        visible = errors[:_BOOTSTRAP_COMPENSATION_MAX_ERRORS - 1]
    diagnostics = [failure.caller_diagnostic() for failure in visible]
    omitted = len(errors) - len(visible)
    if omitted > 0:
        diagnostics.append(f"... and {omitted} more compensation failure(s)")
    return "; ".join(diagnostics)


def _validate_executor(executor: str) -> None:
    """Reject an unregistered executor with an actionable error.

    Raises HTTPException(422) listing the registered values. Kept as a standalone
    helper so the validation is unit-testable without an HTTP round trip.
    """
    from runtime.orchestrator.executor_registry import get_registry as _gr
    registry = _gr()
    if not registry.is_registered(executor):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_executor",
                "got": executor,
                "valid": registry.list_profile_names(),
            },
        )


_ConsumerResult = TypeVar("_ConsumerResult")


async def _finish_consumer_write(
    work: Coroutine[Any, Any, _ConsumerResult],
) -> _ConsumerResult:
    """Drain admitted work before its caller can release the writer interval.

    Request cancellation cannot stop a running thread. Keep a separate task
    alive through its physical writes AND the route's terminal reconciliation;
    repeated cancellation only delays propagation until that task terminates.
    The caller already owns the process gate; this takes no additional lease.
    """
    operation = asyncio.create_task(work)
    cancellation = None
    while not operation.done():
        try:
            await asyncio.shield(operation)
        except asyncio.CancelledError as exc:
            if operation.cancelled():
                raise
            cancellation = exc
        except Exception:
            # Retrieve the terminal error below, including during cancellation.
            break
    if cancellation is not None:
        try:
            operation.result()
        except Exception as exc:
            logging.getLogger(__name__).error(
                "Cancelled consumer write finished with an error",
                exc_info=True,
            )
            raise cancellation from exc
        raise cancellation
    return operation.result()


def _require_naming_id(org, name, *, interval):
    try:
        require_new_id(org, name, writer=interval.native_disposition)
    except NamingError as exc:
        raise HTTPException(status_code=409, detail={"code": exc.code, "name": name}) from None


@asynccontextmanager
async def _consumer_writer_interval(org, *, publisher, consumer, executor=None, preserve=False, teams=()):
    coordinator = getattr(org, "_profile_coordinator", None)
    if coordinator is None:
        async with org.workflow_authority.async_writer_interval(publisher=publisher) as interval:
            async with naming_writer(org, interval):
                yield interval
        return
    try:
        async with coordinator.consumer_writer(
            org=org, publisher=publisher, consumer=consumer,
            executor=executor, preserve=preserve, teams=teams,
        ) as interval:
            async with naming_writer(org, interval):
                yield interval
    except Exception as exc:
        from runtime.workflows.profile_coordinator import ProfileCoordinatorError
        if isinstance(exc, ProfileCoordinatorError):
            raise HTTPException(status_code=409, detail={"code": exc.code}) from None
        raise


class SystemPromptBody(BaseModel):
    # Runtime defaults let the handler retain the established missing/null
    # revision envelope; the published request contract still requires it.
    model_config = ConfigDict(extra="forbid", json_schema_extra={
        "required": ["system_prompt", "expected_revision"],
        "properties": {
            "system_prompt": {"type": "string"},
            "expected_revision": {"type": "string", "pattern": "^[0-9a-f]{64}$"},
        },
    })

    system_prompt: StrictStr
    expected_revision: StrictStr | None = None


class SystemPromptReceipt(BaseModel):
    agent: str
    system_prompt: str
    revision: str


class SystemPromptCompensation(BaseModel):
    canonical: Literal["restored", "not_owned", "failed", "not_required"]
    workspace: Literal["restored", "not_owned", "failed", "not_required"]


class SystemPromptReconciliationDetail(BaseModel):
    code: Literal["system_prompt_reconciliation_failed"]
    error: str
    compensation: SystemPromptCompensation


class SystemPromptReconciliationFailure(BaseModel):
    detail: SystemPromptReconciliationDetail


class SystemPromptAuditDetail(BaseModel):
    code: Literal["system_prompt_audit_failed"]
    commit_state: Literal["possibly_committed"]


class SystemPromptAuditFailure(BaseModel):
    detail: SystemPromptAuditDetail


class SystemPromptAdmissionDetail(BaseModel):
    code: Literal["expected_revision_required", "agent_not_found", "stale_agent_revision"]
    current_revision: str | None = None


class SystemPromptAdmissionFailure(BaseModel):
    detail: SystemPromptAdmissionDetail | list[dict] | str


def _prompt_replace_bytes(path: Path, contents: bytes) -> None:
    """Atomic canonical write, also used for exact original-byte compensation."""
    fd, temporary = tempfile.mkstemp(prefix=f".{path.stem}.", suffix=".md", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(contents)
        os.replace(temporary, path)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


def _prompt_pair_snapshot(workspace: Path) -> tuple:
    """Capture just the two raw instruction entries, never external targets."""
    from runtime.orchestrator.workspace_adapters import _classify_instruction_path

    if workspace.is_symlink() or not workspace.is_dir():
        raise OSError("workspace is not a literal directory")
    snapshot = tuple(_classify_instruction_path(workspace / name) for name in ("AGENTS.md", "CLAUDE.md"))
    for name, state in zip(("AGENTS.md", "CLAUDE.md"), snapshot):
        if state.kind == "unsupported":
            raise OSError(f"{name}: {state.detail}")
    return snapshot


@router.put(
    "/agents/{agent_name}/system-prompt", response_model=SystemPromptReceipt,
    responses={
        400: {"model": SystemPromptReconciliationFailure},
        404: {"model": SystemPromptAdmissionFailure},
        409: {"model": SystemPromptAdmissionFailure},
        422: {"model": SystemPromptAdmissionFailure},
        500: {"model": SystemPromptAuditFailure},
    },
)
async def set_agent_system_prompt(
    slug: str, agent_name: str, body: SystemPromptBody, org: OrgDep,
) -> SystemPromptReceipt:
    """Founder prompt-only CAS; receipt proves canonical persistence, not adoption."""
    from runtime.orchestrator.agent_def import parse_agent_text, render_agent_text
    from runtime.orchestrator.executor_registry import get_registry
    from runtime.orchestrator.workspace_adapters import (
        _assert_no_reserved_headers_in_body,
        _restore_instruction_pair,
    )

    if body.expected_revision is None or not re.fullmatch(r"[0-9a-f]{64}", body.expected_revision):
        raise HTTPException(status_code=422, detail={"code": "expected_revision_required"})
    await admit_async(org.root, body.system_prompt)
    paths = OrgPaths(root=org.root)
    active_path = paths.agents_dir / f"{agent_name}.md"
    workspace = paths.workspaces_dir / agent_name
    async with _consumer_writer_interval(
        org, publisher="set_agent_system_prompt", consumer=agent_name, preserve=True,
    ) as interval:
        async with org.teams_lock:
            with interval.validation():
                loaded = prompt_loader.load_agent_snapshot(paths, agent_name)
                if loaded is None:
                    raise HTTPException(status_code=404, detail={"code": "agent_not_found"})
                existing, revision, original = loaded
                if revision != body.expected_revision:
                    raise HTTPException(status_code=409, detail={
                        "code": "stale_agent_revision", "current_revision": revision,
                    })
                try:
                    # The same parser normalization used by canonical snapshot reads.
                    authored = body.system_prompt.replace("\r\n", "\n").replace("\r", "\n")
                    updated = parse_agent_text(
                        render_agent_text(replace(existing, system_prompt=authored)),
                        expected_name=agent_name,
                    )
                    # Includes the independent active-team-policy scanner, including
                    # individual markers; validate even when no workspace exists.
                    _assert_no_reserved_headers_in_body(agent_name, updated.system_prompt)
                except ValueError as exc:
                    raise HTTPException(status_code=422, detail=str(exc)) from None
                _validate_executor(existing.executor)
                agent_definition(org.root, updated)
                candidate = render_agent_text(updated).encode("utf-8")
                written_revision = hashlib.sha256(candidate).hexdigest()
                pair_before = None
                try:
                    if workspace.exists() or workspace.is_symlink():
                        pair_before = _prompt_pair_snapshot(workspace)
                except OSError as exc:
                    logging.getLogger(__name__).exception("Prompt pair capture refused for %s", agent_name)
                    raise HTTPException(status_code=400, detail={
                        "code": "system_prompt_reconciliation_failed", "error": str(exc)[:1000],
                        "compensation": {"canonical": "not_required", "workspace": "not_required"},
                    }) from None
            with interval.canonical_change():
                _prompt_replace_bytes(active_path, candidate)

        async def finish_write() -> SystemPromptReceipt:
            pair_written = None
            try:
                if pair_before is not None:
                    ctx = ContextBuilder(org.settings, paths, slug=org.slug)
                    profile = get_registry().get_profile(updated.executor)
                    assert profile is not None  # validated before the canonical mutation
                    # Pi shares Codex's text-only renderer. No settings, permission,
                    # skills, enrollment or workspace initialization on this route.
                    adapter_id = profile.workspace_adapter_id
                    writer = (
                        ctx.write_claude_md if adapter_id == "claude"
                        else ctx.write_agents_md if adapter_id in {"codex", "pi"}
                        else ctx._adapter(updated.executor).write_agents_md
                    )
                    await asyncio.to_thread(writer, workspace, agent_name, updated.system_prompt)
                    pair_written = _prompt_pair_snapshot(workspace)
                receipt_snapshot = prompt_loader.load_agent_snapshot(paths, agent_name)
                if receipt_snapshot is None or receipt_snapshot[1] != written_revision:
                    raise RuntimeError("canonical prompt changed during reconciliation")
                receipt = SystemPromptReceipt(
                    agent=agent_name, system_prompt=receipt_snapshot[0].system_prompt,
                    revision=receipt_snapshot[1],
                )
            except Exception as exc:
                logger = logging.getLogger(__name__)
                logger.exception("Prompt reconciliation failed for %s", agent_name)
                if isinstance(exc, InstructionPairConflict):
                    logger.error("Prompt pair diagnostic for %s: %s", agent_name, exc.raw_diagnostic())
                canonical = "not_owned"
                pair_status = "not_required" if pair_before is None else "not_owned"
                try:
                    async with org.teams_lock:
                        current = prompt_loader.load_agent_snapshot(paths, agent_name)
                        if current is not None and current[1] == written_revision:
                            with interval.canonical_change():
                                _prompt_replace_bytes(active_path, original)
                            canonical = "restored"
                            if pair_before is not None:
                                restored = prompt_loader.load_agent_snapshot(paths, agent_name)
                                current_pair = _prompt_pair_snapshot(workspace)
                                if restored is None or restored[1] != hashlib.sha256(original).hexdigest():
                                    pair_status = "not_owned"
                                elif current_pair == pair_before:
                                    pair_status = "restored"
                                elif pair_written is not None and current_pair == pair_written:
                                    failures = _restore_instruction_pair(
                                        workspace / "AGENTS.md", pair_before[0],
                                        workspace / "CLAUDE.md", pair_before[1],
                                    )
                                    pair_status = "failed" if failures else "restored"
                                    if failures:
                                        logger.error("Prompt pair compensation failed: %s", failures)
                                elif pair_written is None:
                                    # Inner pair compensation owns partial writes;
                                    # unknown residue is never replayed over a winner.
                                    pair_status = "failed"
                except Exception:
                    logger.exception("Prompt compensation failed for %s", agent_name)
                    if canonical != "restored":
                        canonical = "failed"
                    else:
                        pair_status = "failed"
                diagnostic = exc.caller_diagnostic() if isinstance(exc, InstructionPairConflict) else str(exc)[:1000]
                raise HTTPException(status_code=400, detail={
                    "code": "system_prompt_reconciliation_failed", "error": diagnostic,
                    "compensation": {"canonical": canonical, "workspace": pair_status},
                }) from None
            try:
                AuditLogger(org.db).log_agent_managed(
                    scope_id="founder", action="update", name=agent_name,
                    source="founder", actor="founder",
                )
            except Exception:
                logging.getLogger(__name__).exception("Prompt audit failed for %s", agent_name)
                raise HTTPException(status_code=500, detail={
                    "code": "system_prompt_audit_failed", "commit_state": "possibly_committed",
                }) from None
            return receipt

        return await _finish_consumer_write(finish_write())


@router.put("/agents/{agent_name}/executor")
async def set_agent_executor(
    slug: str, agent_name: str, body: SetExecutorBody, org: OrgDep,
) -> dict:
    """Founder action: switch an existing agent's executor end-to-end.

    **Atomicity contract:** The six-context canonical union materialization
    MUST complete successfully BEFORE any new executor frontmatter is
    persisted and BEFORE audit logging. On union/materialization failure,
    this route returns a named HTTP error, preserves the previous executor
    configuration and audit state, and prohibits subsequent launch.

    **Authority:** org/agents/<name>.md AgentDef frontmatter is
    authoritative for executor/repository declarations (THR-095).
    Dispatch resolves ``AgentDef.executor`` via
    ``orchestrator._resolve_executor_name`` — workspace agent.yaml is
    neither reconciled by this route nor read at dispatch. Workspace
    setup on this path is bootstrap/provisioning only, and session
    repository refresh is fail-open and existing-clone-only.

    Surfaces this route touches:
      1. org agent .md frontmatter (``executor:``) — atomic rebuild via
         render_agent_text + tempfile + os.replace (same pattern as the
         manage-agent update path). This is the single authoritative store.
      2. executor bootstrap — via ContextBuilder.ensure_workspace_ready with
         ``provider=<NEW executor>`` so every built-in adapter regenerates the
         common canonical ``AGENTS.md`` plus ``CLAUDE.md -> AGENTS.md`` pair,
         while provider-specific settings and skill-root handling remain
         adapter-owned.

    Stale-file handling (away-from-Claude only): the canonical regular
    ``AGENTS.md`` plus raw ``CLAUDE.md -> AGENTS.md`` pair and the managed
    ``.claude/skills`` union are preserved for cross-provider discovery.
    By default stale executor settings are warned about; ``clean=True``
    removes only the accepted stale executor settings. Never auto-deletes
    the canonical instruction pair or either managed skills root.
    """
    paths = OrgPaths(root=org.root)

    await admit_async(org.root, body.executor)
    _validate_executor(body.executor)

    def switch(change: _SelectionWrite) -> dict:
        authority_change = change.interval
        # Keep journal capture through bootstrap compensation in the memory
        # writer interval. Teams precedes DB, matching other dual-lock writers.
        with authority_change.validation():
            snapshot = prompt_loader.load_agent_snapshot(paths, agent_name)
            if snapshot is None:
                raise HTTPException(
                    status_code=404,
                    detail={"code": "agent_not_found", "agent": agent_name},
                )

            # A previous uncertain selection may still own the workspace.
            # Refuse before materialization as well as at canonical replacement.
            change.check_pending()

            workspace = paths.workspaces_dir / agent_name
            has_workspace = workspace.exists()

            existing, _, original_bytes = snapshot
            active_path = paths.agents_dir / f"{agent_name}.md"
            before_org = existing.executor
            agent_definition(org.root, existing)
            before_ws = load_agent_config(workspace).get("executor") if has_workspace else None

            # ── Step 0: Preflight — reject the switch before ANY mutation when the
            # bounded declared-write journal cannot compensate losslessly ──
            # 1. Structured legacy learnings/ state would trigger the unbounded
            #    learnings/ -> memory/ migration during bootstrap; fail closed.
            # 2. Symlinked / non-regular owned paths cannot be restored exactly;
            #    fail closed BEFORE materialization so the union reconciler can
            #    never follow a symlinked owned directory (e.g. workspace/.claude)
            #    into an arbitrary external target.
            # 3. A present regular owned file whose read_bytes() raises OSError is
            #    materially distinct from an absent file — the journal must never
            #    represent it as absent (rollback would delete it); fail closed
            #    BEFORE materialization and every mutation.
            # 4. AUTHORITATIVE rollback capture: every pre-existing declared-write
            #    target must be captured as rollback bytes/state HERE, before the
            #    first mutation, so materialization/bootstrap/frontmatter/audit can
            #    never mutate unless capture was lossless. If the capture read fails
            #    for any declared file (a second-read window after gate 3's read
            #    succeeded), the switch fails closed before the first mutation.
            # All gates and the capture run before _executor_switch_materialize and
            # before any adapter writer — no materialize/bootstrap/frontmatter/audit
            # mutation.
            if has_workspace:
                if _bootstrap_legacy_migration_unsupported(workspace):
                    raise HTTPException(
                        status_code=400,
                        detail={
                            "code": "executor_bootstrap_failed",
                            "error": (
                                "unsupported structured legacy learnings state: "
                                "workspace holds learnings/ without memory/, which "
                                "would require a learnings/ -> memory/ migration "
                                "during bootstrap"
                            ),
                            "message": (
                                "Executor workspace bootstrap was rejected before "
                                "any mutation because the workspace holds a "
                                "structured legacy learnings/ directory that would "
                                "require a learnings/ -> memory/ migration during "
                                "the switch. Executor switching does not perform "
                                "that migration; the previous executor has been "
                                "preserved. Migrate the workspace via the normal "
                                "init/session path before retrying."
                            ),
                        },
                    )
                unsupported = _bootstrap_unsupported_owned_paths(workspace)
                if unsupported:
                    raise HTTPException(
                        status_code=400,
                        detail={
                            "code": "executor_bootstrap_failed",
                            "error": (
                                "Bootstrap-owned path is a symlink or unsupported "
                                "non-regular type: " + ", ".join(sorted(unsupported))
                            ),
                            "message": (
                                "Executor workspace bootstrap was rejected before "
                                "any mutation because an owned path is a symlink or "
                                "unsupported non-regular type. The previous executor "
                                "has been preserved. Resolve the path conflict before "
                                "retrying."
                            ),
                        },
                    )
                uncapturable = _bootstrap_uncapturable_owned_files(workspace)
                if uncapturable:
                    raise HTTPException(
                        status_code=400,
                        detail={
                            "code": "executor_bootstrap_failed",
                            "error": (
                                "Bootstrap-owned file is present but cannot be "
                                "captured (read_bytes failed): "
                                + ", ".join(sorted(uncapturable))
                            ),
                            "message": (
                                "Executor workspace bootstrap was rejected before "
                                "any mutation because a bootstrap-owned file is "
                                "present but its contents could not be read, so the "
                                "switch cannot be compensated losslessly. The "
                                "previous executor has been preserved. Resolve the "
                                "file readability issue before retrying."
                            ),
                        },
                    )

                # ── Authoritative rollback capture (before the first mutation) ──
                # capture() is the single authoritative read of the declared write
                # surface. It runs BEFORE _executor_switch_materialize so the switch
                # can never mutate unless every pre-existing declared-write target
                # has already been captured as rollback type/content/metadata. A
                # declared file that gate 3 could read but capture cannot (TOCTOU)
                # fails closed here, before any materialize/bootstrap/frontmatter/
                # audit mutation.
                rollback_journal = _BootstrapRollbackJournal.capture(workspace)
                uncaptured = rollback_journal.uncapturable()
                if uncaptured:
                    raise HTTPException(
                        status_code=400,
                        detail={
                            "code": "executor_bootstrap_failed",
                            "error": (
                                "Bootstrap-owned file is present but cannot be "
                                "captured (no-follow content/metadata capture failed): "
                                + ", ".join(uncaptured)
                            ),
                            "message": (
                                "Executor workspace bootstrap was rejected before "
                                "any mutation because a bootstrap-owned file is "
                                "present but its contents could not be read, so the "
                                "switch cannot be compensated losslessly. The "
                                "previous executor has been preserved. Resolve the "
                                "file readability issue before retrying."
                            ),
                        },
                    )

            change.begin()

        bootstrapped = False

        def prepare() -> bytes:
            nonlocal bootstrapped
            # ── Step 1: Materialize the six-context canonical union FIRST ──
            # This MUST complete successfully before any frontmatter is persisted.
            # On failure, the previous executor is preserved and a named HTTP
            # error is returned — no partial state mutation.
            materialization_errors: list[str] = []
            if has_workspace:
                materialization_errors = _executor_switch_materialize(
                    workspace, org, agent_name, body.executor,
                )
                if materialization_errors:
                    raise HTTPException(
                        status_code=400,
                        detail={
                            "code": "executor_materialization_failed",
                            "errors": materialization_errors,
                            "message": (
                                "Canonical skill materialization for the new executor "
                                "failed. The previous executor has been preserved. "
                                "Resolve the materialization errors before retrying."
                            ),
                        },
                    )

            # Refresh after materialization as a final canonical-state check,
            # comparing the entire revision, including unrelated fields.
            fresh = prompt_loader.load_agent_snapshot(paths, agent_name)
            if fresh is None:
                raise HTTPException(status_code=404, detail={"code": "agent_not_found", "agent": agent_name})
            if fresh[2] != original_bytes:
                raise HTTPException(status_code=409, detail={"code": "executor_switch_conflict", "agent": agent_name})
            agent_definition(org.root, fresh[0])

            # ── Step 2: Bootstrap persistent workspace files ──
            # Run AFTER successful union but BEFORE frontmatter/audit persistence.
            # A bootstrap failure must clean up any partial files and refuse the
            # switch — no config change, no audit row. Only if this succeeds does
            # the switch become durable.
            if has_workspace:
                # ── Bounded declared-write rollback journal (THR-190) ──
                # The journal was captured losslessly in Step 0 (before the first
                # mutation). restore() compensates exactly the declared
                # bootstrap-owned write surface; never traverse or read repos/ or
                # other broad workspace content. The legacy learnings/ -> memory/
                # migration is rejected up front (Step 0), so no full-workspace
                # snapshot is ever taken on this path.
                ctx = ContextBuilder(org.settings, paths, slug=org.slug)
                try:
                    ctx.ensure_workspace_ready(
                        workspace,
                        agent_name,
                        existing.system_prompt,
                        provider=body.executor,
                    )
                except Exception as e:
                    _logger = logging.getLogger(__name__)
                    logged_error = (
                        e.raw_diagnostic()
                        if isinstance(e, InstructionPairConflict)
                        else str(e)
                    )
                    _logger.error(
                        "Executor switch: bootstrap failed after successful "
                        "union for provider=%s agent=%s: %s",
                        body.executor, agent_name, logged_error,
                    )
                    # ── Bounded rollback compensation ──
                    try:
                        if active_path.read_bytes() != original_bytes:
                            raise HTTPException(status_code=409, detail={"code": "executor_switch_conflict"}) from e
                        errors = rollback_journal.restore(workspace)
                    except Exception:
                        authority_change.native_disposition.uncertain = True
                        raise
                    if errors:
                        authority_change.native_disposition.uncertain = True
                        _logger.error(
                            "Executor switch bootstrap cleanup errors: %s",
                            "; ".join(error.raw_diagnostic() for error in errors),
                        )
                    response_error = (
                        e.caller_diagnostic(
                            max_compensation_failures=_BOOTSTRAP_COMPENSATION_MAX_ERRORS,
                        )
                        if isinstance(e, InstructionPairConflict)
                        else str(e)
                    )
                    message = (
                        "Executor workspace bootstrap failed after successful skill "
                        "materialization. The previous executor has been preserved. "
                        "Any partial bootstrap files have been cleaned up. Resolve "
                        "the bootstrap error before retrying."
                    )
                    if errors:
                        diagnostics = _bounded_bootstrap_compensation_diagnostics(errors)
                        response_error = (
                            f"{response_error}; rollback compensation incomplete: "
                            f"{diagnostics}"
                        )
                        message = (
                            "Executor workspace bootstrap failed after successful skill "
                            "materialization. The previous executor has been preserved. "
                            "Cleanup/restore was incomplete: "
                            f"{diagnostics}. Resolve the bootstrap error before retrying."
                        )
                    raise HTTPException(
                        status_code=400,
                        detail={
                            "code": "executor_bootstrap_failed",
                            "error": response_error,
                            "message": message,
                        },
                    )

                bootstrapped = True

            # Prepare the new frontmatter from the same canonical revision.
            snapshot = prompt_loader.load_agent_snapshot(paths, agent_name)
            if snapshot is None:
                raise HTTPException(status_code=404, detail={"code": "agent_not_found", "agent": agent_name})
            latest, _, current_bytes = snapshot
            if current_bytes != original_bytes:
                raise HTTPException(status_code=409, detail={"code": "executor_switch_conflict", "agent": agent_name})
            updated = AgentDef(
                name=latest.name, team=latest.team, role=latest.role,
                executor=body.executor, allow_rules=latest.allow_rules,
                repos=latest.repos, enrolled_by=latest.enrolled_by,
                enrolled_at_task=latest.enrolled_at_task, enrolled_at=latest.enrolled_at,
                system_prompt=latest.system_prompt, description=latest.description,
                model=None if body.executor.lower() != latest.executor.lower() else latest.model,
                reasoning_effort=None if body.executor.lower() != latest.executor.lower() else latest.reasoning_effort,
                model_provider=None if body.executor.lower() != latest.executor.lower() else latest.model_provider,
            )
            from runtime.orchestrator.agent_def import render_agent_text
            return render_agent_text(updated).encode("utf-8")

        def finish_write() -> dict:
            idle = not org.db.in_transaction
            try:
                proposed_bytes = prepare()
            except Exception as exc:
                # Preparation has no publication segment. A failed final read or
                # render still owns bootstrap effects, just like a failed write.
                if bootstrapped:
                    if active_path.read_bytes() != original_bytes:
                        raise
                    if rollback_journal.restore(workspace):
                        authority_change.native_disposition.uncertain = True
                if not change.entry_unchanged(active_path, original_bytes, was_idle=idle):
                    raise
                change.failure = exc
                return {}

            failure_code = "executor_switch_failed"
            replacing = False
            replaced = False
            try:
                with authority_change.canonical_change():
                    if active_path.read_bytes() != original_bytes:
                        raise HTTPException(status_code=409, detail={"code": "executor_switch_conflict"})
                    replacing = True
                    _replace_definition(active_path, proposed_bytes)
                replaced = True

                after_ws = before_ws
                stale_files: list[str] = []
                removed: list[str] = []
                cleaned = False

                if has_workspace:
                    # THR-095: agent.yaml is no longer the source — skip the
                    # agent.yaml reconcile.  The .md frontmatter is the single
                    # source of truth.
                    after_ws = before_ws

                    # 4. stale Claude-only files when switching AWAY from a Claude
                    #    adapter. Check the profile's canonical workspace_adapter_id (D6),
                    #    not the name — a custom profile might use the pi adapter but not
                    #    be named "pi".
                    from runtime.orchestrator.executor_registry import get_registry as _gr
                    profile = _gr().get_profile(body.executor)
                    if profile is not None and profile.workspace_adapter_id != "claude":
                        stale_files = [
                            name for name in _CLAUDE_ONLY_WORKSPACE_FILES
                            if (workspace / name).exists()
                        ]
                        if stale_files and body.clean:
                            for name in stale_files:
                                target = workspace / name
                                if target.is_dir():
                                    shutil.rmtree(target)
                                else:
                                    target.unlink()
                                removed.append(name)
                            cleaned = True
                            # THR-262 Slice B: the shared canonical instruction pair and
                            # ``.claude/skills`` are preserved. Remove ``.claude`` only
                            # when cleaning genuinely emptied it.
                            claude_dir = workspace / ".claude"
                            if claude_dir.is_dir() and not claude_dir.is_symlink():
                                try:
                                    if not any(claude_dir.iterdir()):
                                        claude_dir.rmdir()
                                except OSError:
                                    authority_change.native_disposition.uncertain = True

                # Keep the reset, both audit rows and response preparation in one
                # transaction. Hold the DB's thread lock with no await so a
                # threadpool writer cannot commit this route's pending work.
                with change.transaction():
                    if body.executor.lower() != before_org.lower():
                        failure_code = "executor_session_invalidation_failed"
                        change.invalidate("founder", "founder", "executor_switch")
                    failure_code = "executor_switch_failed"
                    AuditLogger(org.db).log_agent_managed(
                        scope_id="founder",
                        action="update",
                        name=agent_name,
                        source="founder",
                        actor="founder",
                        uncommitted=True,
                    )
                    result = {
                        "agent": agent_name,
                        "before": {"org_executor": before_org, "workspace_executor": before_ws},
                        "after": {"org_executor": body.executor, "workspace_executor": after_ws},
                        "stale_files": stale_files,
                        "cleaned": cleaned,
                        "removed": removed,
                        "permission_posture": describe_permission_posture(
                            body.executor,
                            allow_count=len(set(bash_allow_prefixes_for_agent(paths, agent_name))),
                            permission_mode=org.settings.permission_mode,
                            codex_sandbox_mode=org.settings.codex_sandbox_mode,
                        ),
                    }
                return result
            except Exception as exc:
                logging.getLogger(__name__).exception("Executor switch failed for %s", agent_name)
                current = active_path.read_bytes()
                if current != original_bytes and (not replacing or current != proposed_bytes):
                    authority_change.native_disposition.uncertain = True
                    raise HTTPException(status_code=409, detail={"code": "executor_switch_conflict"}) from exc
                if isinstance(exc, _DefinitionRefused):
                    if not change.entry_unchanged(active_path, original_bytes, was_idle=idle, refused=True):
                        authority_change.native_disposition.uncertain = True
                elif authority_change.fenced and not replaced:
                    # No normal segment exit and no proven staging refusal.
                    authority_change.native_disposition.uncertain = True
                if not isinstance(exc, _DefinitionRefused) and replacing and current == proposed_bytes:
                    change.restore(active_path, original_bytes, proposed_bytes)
                errors = rollback_journal.restore(workspace) if has_workspace else []
                # An entered segment publishes on consumer exit. A refused
                # entry has no such settlement step, even after bootstrap undo.
                if errors or (not authority_change.fenced and not change.entry_unchanged(
                    active_path, original_bytes, was_idle=idle,
                )):
                    authority_change.native_disposition.uncertain = True
                message = "Executor switch failed; the previous executor was restored."
                if errors:
                    message += " Bootstrap restore incomplete: " + _bounded_bootstrap_compensation_diagnostics(errors)
                error = HTTPException(status_code=400, detail={
                    "code": failure_code, "message": message,
                })
                if errors or authority_change.native_disposition.uncertain or active_path.read_bytes() != original_bytes:
                    raise error from exc
                error.__cause__ = exc
                change.failure = error
                return {}

        return finish_write()

    return await _selection_writer(
        org, switch, publisher="set_agent_executor", consumer=agent_name,
        executor=body.executor, workspace=True,
    )


# ---------------------------------------------------------------------------
# Founder surface: set an existing agent's model end-to-end.
# ---------------------------------------------------------------------------


class SetModelBody(BaseModel):
    model: StrictStr | None = None
    reasoning_effort: StrictStr | None = None
    model_provider: StrictStr | None = None
    expected_executor: StrictStr | None = None


@router.put("/agents/{agent_name}/model")
async def set_agent_model(
    slug: str, agent_name: str, body: SetModelBody, org: OrgDep,
) -> dict:
    """Founder action: set or clear an existing agent's model.

    THR-095: writes to org/agents/<name>.md frontmatter ONLY.
    agent.yaml is no longer the source — the .md is the single
    source of truth.
    """
    paths = OrgPaths(root=org.root)

    await admit_async(org.root, body.model, body.model_provider)

    def save(change: _SelectionWrite) -> dict:
        authority_change = change.interval
        with authority_change.validation():
            loaded = prompt_loader.load_agent_snapshot(paths, agent_name)
            if loaded is None:
                raise HTTPException(status_code=404, detail={"code": "agent_not_found", "agent": agent_name})
            existing, _, original_bytes = loaded
            if body.expected_executor is not None and body.expected_executor != existing.executor:
                raise HTTPException(status_code=409, detail={"code": "reasoning_executor_changed"})
            change.check_pending()
            selected_model = (body.model or None) if "model" in body.model_fields_set else existing.model
            selected_effort = body.reasoning_effort if "reasoning_effort" in body.model_fields_set else existing.reasoning_effort
            selected_provider = (body.model_provider if "model_provider" in body.model_fields_set
                                 else existing.model_provider)
            _validate_reasoning_selection(existing.executor, selected_model, selected_effort, selected_provider)
            before_model = existing.model
            agent_definition(org.root, existing)
            updated = replace(existing, model=selected_model, reasoning_effort=selected_effort,
                              model_provider=selected_provider)
            from runtime.orchestrator.agent_def import render_agent_text
            active_path = paths.agents_dir / f"{agent_name}.md"
            proposed_bytes = render_agent_text(updated).encode("utf-8")
            changed = existing.model_provider != selected_provider
            change.begin()
        if not change.replace_definition(active_path, original_bytes, proposed_bytes):
            return {}  # _selection_writer raises after settlement
        try:
            after_model = _resolve_agent_model(paths, agent_name)
            with change.transaction():
                if changed:
                    change.invalidate("founder", "founder", "model_provider_change")
                AuditLogger(org.db).log_agent_managed(
                    scope_id="founder", action="update", name=agent_name, source="founder",
                    actor="founder", uncommitted=True,
                )
        except Exception as exc:
            change.restore(active_path, original_bytes, proposed_bytes)
            change.failure = exc
            return {}
        return {
            "agent": agent_name,
            "before": before_model,
            "after": after_model,
            "reasoning_effort": updated.reasoning_effort,
            "model_provider": updated.model_provider,
        }

    return await _selection_writer(
        org, save, publisher="set_agent_model", consumer=agent_name, preserve=True,
    )


@router.get("/agents/enrollments")
def list_enrollments(
    slug: str,
    org: OrgDep,
    enrollment_status: str | None = Query(default=None, alias="status"),
    team: str | None = Query(default=None),
) -> dict:
    """List enrollments with optional ?status= and/or ?team= filters.

    File-based: active agents live in agents_dir/,
    and terminated/archived agents live in agents_dir/_terminated/.
    The ?team= filter is voluntary scoping — it does not authenticate the
    caller as a member of that team. Founders always get an unfiltered view
    when neither parameter is supplied. Terminated agents are surfaced only
    when ?status=terminated is explicitly requested.
    """
    paths = OrgPaths(root=org.root)
    name_metadata = read_name_metadata(org)

    # Collect all enrollments from files. `team` and `role` come from the
    # parsed AgentDef so the founder UI can render the same shape as the
    # active-agents table without a second roundtrip.
    all_enrollments: list[dict] = []

    if enrollment_status == "terminated":
        for agent in prompt_loader.list_terminated(paths):
            all_enrollments.append({
                "name": agent.name,
                **summary_name_metadata(name_metadata, agent.name),
                "team": agent.team,
                "role": agent.role,
                "executor": agent.executor,
                "description": agent.description or "",
                "status": "terminated",
                "enrolled_by": agent.enrolled_by,
                "created_at": agent.enrolled_at.isoformat() if agent.enrolled_at else None,
            })
        return {"enrollments": all_enrollments}

    for agent in prompt_loader.list_agents(paths):
        all_enrollments.append({
            "name": agent.name,
            **summary_name_metadata(name_metadata, agent.name),
            "team": agent.team,
            "role": agent.role,
            "executor": agent.executor,
            "description": agent.description or "",
            "status": "approved",
            "enrolled_by": agent.enrolled_by,
            "created_at": agent.enrolled_at.isoformat() if agent.enrolled_at else None,
        })

    # Apply status filter.
    if enrollment_status is not None:
        all_enrollments = [e for e in all_enrollments if e["status"] == enrollment_status]

    # Apply team filter.
    if team is not None and org.teams is not None:
        team_agents = {
            agent
            for agent in org.teams.all_agents()
            if org.teams.team_for_agent(agent) == team
        }
        all_enrollments = [e for e in all_enrollments if e["name"] in team_agents]

    return {"enrollments": all_enrollments}


# THR-032 Phase R: canonical path is /memory; /learnings is kept as a hidden
# forwarder for one rollout cycle so in-flight callers don't break.
@router.post("/agents/{agent_name}/memory")
@router.post("/agents/{agent_name}/learnings", include_in_schema=False)
async def append_learning(
    slug: str, agent_name: str, body: LearningBody, org: OrgDep,
) -> dict:
    workspace = org.root / "workspaces" / agent_name
    if (workspace / "memory").exists() or (workspace / "learnings").exists():
        raise HTTPException(
            status_code=410,
            detail={
                "error": "endpoint_deprecated_for_migrated_workspace",
                "migrate_to": f"POST /api/v1/orgs/{slug}/agents/{agent_name}/memory/entries",
            },
        )
    expected = org.sessions.get_active(body.task_id, agent_name)
    if expected is None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "unknown_session", "task_id": body.task_id, "agent": agent_name},
        )
    if expected != body.session_id:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "session_mismatch", "active": expected, "got": body.session_id},
        )
    if org.sessions.is_recovery_session(body.task_id, agent_name, body.session_id):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "recovery_purpose_forbidden"},
        )

    await admit_async(org.root, body.text)
    learnings_path = workspace / "learnings.md"

    # Hold the lock across exists/init/append so two concurrent posts can't both
    # see the file as missing and race the header write.
    async with org.db_lock:
        _append_to_learnings_file(learnings_path, agent_name, body.text)
    return {"ok": True}


# ---------------------------------------------------------------------------
# Memory read routes + 412 pre-migration guard
# ---------------------------------------------------------------------------


def _workspace_memory_store(org: OrgState, agent_name: str) -> MemoryStore:
    """Return the per-agent MemoryStore.

    Raises 404 if the agent workspace doesn't exist, 412 if it exists but
    hasn't been migrated to the structured per-entry layout. A legacy
    ``learnings/`` workspace is moved forward to ``memory/`` lazily here
    (idempotent + lossless, THR-032 Phase R) so first memory access migrates it.
    """
    workspace = org.root / "workspaces" / agent_name
    if not workspace.exists():
        raise HTTPException(
            status_code=404,
            detail={"error": "agent_not_found", "agent": agent_name},
        )
    migrate_workspace(workspace)
    memory_dir = workspace / "memory"
    if not memory_dir.exists():
        raise HTTPException(
            status_code=412,
            detail={"error": "workspace_not_migrated", "migrate_first": True},
        )
    org_cfg = load_org_config(OrgPaths(root=org.root))
    return MemoryStore(
        memory_dir, compaction_config=org_cfg.memory_compaction,
        on_auto_compaction=partial(AuditLogger(org.db).log_memory_compaction,
                                   agent=agent_name, reason="compaction (auto_trigger)"),
    )


def _entry_to_dict(entry: MemoryItem) -> dict:
    result = {
        "id": entry.id,
        "slug": entry.slug,
        "title": entry.title,
        "topic": entry.topic,
        "tags": entry.tags,
        "body": entry.body,
        "source_task": entry.source_task,
        "related_to": entry.related_to,
        "supersedes": entry.supersedes,
        "promoted_to": entry.promoted_to,
        "authored_by": entry.authored_by,
        "authored_at": entry.authored_at,
        "updated_by": entry.updated_by,
        "updated_at": entry.updated_at,
        "lifecycle": entry.lifecycle,
        "provenance": entry.provenance,
        "inherited_from": entry.inherited_from,
        "imported_at": entry.imported_at,
        "salience": entry.salience,
        "last_verified": entry.last_verified,
    }
    # THR-091: surface entry age at recall
    result.update(entry.age_summary())
    return result


@router.get("/agents/{agent_name}/memory/entries/")


@router.get("/agents/{agent_name}/learnings/entries/", include_in_schema=False)
async def list_learnings(
    slug: str,
    agent_name: str,
    org: OrgDep,
    topic: str | None = None,
    tag: str | None = None,
    promoted: bool | None = None,
) -> dict:
    store = _workspace_memory_store(org, agent_name)
    summaries = store.list_entries(topic=topic, tag=tag, promoted=promoted)
    return {
        "entries": [
            {
                "id": s.id,
                "slug": s.slug,
                "title": s.title,
                "topic": s.topic,
                "tags": s.tags,
                "promoted_to": s.promoted_to,
                "updated_at": s.updated_at,
                "provenance": s.provenance,
                "inherited_from": s.inherited_from,
                "imported_at": s.imported_at,
            }
            for s in summaries
        ],
    }


@router.get("/agents/{agent_name}/memory/entries/{id_or_slug}")


@router.get("/agents/{agent_name}/learnings/entries/{id_or_slug}", include_in_schema=False)
async def get_learning(
    slug: str,
    agent_name: str,
    id_or_slug: str,
    org: OrgDep,
    session_id: str | None = Query(None),
) -> dict:
    store = _workspace_memory_store(org, agent_name)

    try:
        entry, replacement = await asyncio.to_thread(store.read_with_replacement, id_or_slug)
    except InvalidLearningEntry as e:
        raise _invalid_entry_to_http(e)
    except LearningNotFound:
        raise HTTPException(
            status_code=404,
            detail={"error": "id_not_found", "id_or_slug": id_or_slug},
        )
    # THR-091 Slice 2: validate session_id via SessionTracker before
    # using it for correlation.  Only a server-side-verified
    # (org_slug, task_id, agent_name) tuple qualifies for same-session
    # attribution.  No validated context → source=explicit_or_other.
    validated_task_id: str | None = None
    validated_session_id: str | None = None
    if session_id is not None:
        ctx = org.sessions.get_context_by_session(session_id)
        if ctx is not None:
            ctx_org, task_id, ctx_agent = ctx
            if ctx_org == slug and ctx_agent == agent_name:
                validated_task_id = task_id
                validated_session_id = session_id
    AuditLogger(org.db).log_memory_read(
        agent=agent_name,
        id=entry.id,
        slug=entry.slug,
        session_id=validated_session_id,
        task_id=validated_task_id,
    )
    result = _entry_to_dict(entry)
    body = result.pop("body")
    guidance = []
    if entry.lifecycle in ("superseded", "evicted"):
        guidance.append("historical only, check current guidance before acting")
    if entry.promoted_to:
        guidance.append(f"pointer: read KB {entry.promoted_to} for current content")
    source = entry.source_task
    if not isinstance(source, str) or not re.fullmatch(r"(TASK|DREAM)-[0-9]{1,20}", source):
        source = None
    result.update(
        status=entry.read_status,
        guidance="\n".join(guidance) or None,
        reported_source=source,
        replacement=replacement,
        **entry.edit_summary(),
        body=body,
    )
    return result


class LearningSearchBody(BaseModel):
    query: str
    limit: int | None = None
    include_promoted: bool | None = None
    include_evicted: bool | None = None
    include_superseded: bool | None = None
    include_kb: bool | None = None


@router.post("/agents/{agent_name}/memory/entries/search")


@router.post("/agents/{agent_name}/learnings/entries/search", include_in_schema=False)
async def search_learnings(
    slug: str,
    agent_name: str,
    body: LearningSearchBody,
    org: OrgDep,
    session_id: str | None = Query(None),
) -> dict:
    org_cfg = load_org_config(OrgPaths(root=org.root))
    sc = org_cfg.memory_search
    store = _workspace_memory_store(org, agent_name)
    # Merge: explicit request fields override org config defaults
    limit = body.limit if body.limit is not None else sc.default_limit
    include_promoted = body.include_promoted if body.include_promoted is not None else False
    include_evicted = body.include_evicted if body.include_evicted is not None else sc.include_evicted_by_default
    include_superseded = body.include_superseded if body.include_superseded is not None else sc.include_superseded_by_default
    include_kb = body.include_kb if body.include_kb is not None else sc.include_kb_by_default
    hits = store.search(
        body.query,
        limit=limit,
        include_promoted=include_promoted,
        include_evicted=include_evicted,
        include_superseded=include_superseded,
    )
    warnings: list[str] = []
    # THR-032 P4b: opt-in read-only KB federation
    if include_kb:
        kb_store = KBStore(org.root / "kb")
        try:
            kb_hits = kb_store.search(body.query, limit=limit)
            for kh in kb_hits:
                hits.append(LearningSearchHit(
                    id=kh.slug, slug=kh.slug, title=kh.title,
                    snippet=kh.snippet, score=kh.score,
                    source="kb",
                    lifecycle="valid", provenance="experiential",
                    salience=50, updated_at=None,
                ))
        except Exception as exc:
            warnings.append("kb_search_unavailable")
    # THR-032 P4b: merge + sort combined memory+KB hits, then truncate
    store.sort_search_hits(hits)
    hits = hits[:limit]
    # THR-091 Slice 2: log privacy-preserving search telemetry.
    # Store only memory IDs (exclude KB hits), plus counts/correlation.
    # NEVER persist raw query text, snippets, titles, or bodies.
    # Validate session_id via SessionTracker before using it for
    # correlation — only a server-side-verified context qualifies.
    memory_hit_ids = [h.id for h in hits if h.source != "kb"]
    kb_hit_count = sum(1 for h in hits if h.source == "kb")
    validated_task_id: str | None = None
    validated_session_id: str | None = None
    if session_id is not None:
        ctx = org.sessions.get_context_by_session(session_id)
        if ctx is not None:
            ctx_org, task_id, ctx_agent = ctx
            if ctx_org == slug and ctx_agent == agent_name:
                validated_task_id = task_id
                validated_session_id = session_id
    AuditLogger(org.db).log_memory_search(
        agent=agent_name,
        session_id=validated_session_id,
        memory_ids=memory_hit_ids,
        hit_count=len(memory_hit_ids),
        kb_hit_count=kb_hit_count,
        task_id=validated_task_id,
    )
    result: dict = {
        "hits": [
            {
                "id": h.id,
                "slug": h.slug,
                "title": h.title,
                "snippet": h.snippet,
                "score": h.score,
                "source": h.source,
                "lifecycle": h.lifecycle,
                "provenance": h.provenance,
                "inherited_from": h.inherited_from,
                "imported_at": h.imported_at,
                "salience": h.salience,
                "updated_at": h.updated_at,
            }
            for h in hits
        ],
    }
    if warnings:
        result["warnings"] = warnings
    return result


# ---------------------------------------------------------------------------
# Learnings write routes — POST add + PUT update
# ---------------------------------------------------------------------------


class LearningAddBody(BaseModel):
    slug: str
    title: str
    topic: str
    body: str
    tags: list[str] = []
    source_task: str | None = None
    related_to: list[str] = []
    supersedes: str | None = None
    salience: int = 50


class LearningUpdateBody(BaseModel):
    slug: str
    title: str
    topic: str
    body: str
    tags: list[str] = []
    source_task: str | None = None
    related_to: list[str] = []
    supersedes: str | None = None
    salience: int | None = None


def _invalid_entry_to_http(err: InvalidLearningEntry) -> HTTPException:
    return HTTPException(status_code=400, detail={"error": err.code})


def _memory_workspace_write(
    store: MemoryStore, operation: Callable[..., _ConsumerResult], *args: Any, **kwargs: Any,
) -> _ConsumerResult:
    """Join bootstrap's workspace lock inside the worker, never across an await."""
    with _workspace_skills_transaction(store.root.parent):
        return operation(*args, **kwargs)


@router.post("/agents/{agent_name}/memory/entries/", status_code=201)


@router.post("/agents/{agent_name}/learnings/entries/", status_code=201, include_in_schema=False)
async def add_learning(
    slug: str, agent_name: str, body: LearningAddBody, org: OrgDep,
) -> dict:
    await admit_async(org.root, *fields(body, 'slug', 'title', 'topic', 'tags', 'body'))
    store = _workspace_memory_store(org, agent_name)

    async def write_and_audit() -> dict:
        new_id = store.next_id()
        entry = MemoryItem(
            id=new_id,
            slug=body.slug,
            title=body.title,
            topic=body.topic,
            body=body.body,
            tags=list(body.tags),
            source_task=body.source_task,
            related_to=list(body.related_to),
            supersedes=body.supersedes,
            salience=body.salience,
        )
        try:
            # write_entry can run the automatic compaction sweep.
            written = await asyncio.to_thread(_memory_workspace_write, store, store.write_entry, entry, agent=agent_name)
        except InvalidLearningEntry as e:
            raise _invalid_entry_to_http(e)
        except LearningIdExists as e:
            raise HTTPException(status_code=409, detail={"error": "id_exists", "id": e.id})
        except LearningSlugExists as e:
            raise HTTPException(status_code=409, detail={"error": "slug_exists", "slug": e.slug})
        # THR-032 P3b: audit supersede lifecycle transition if it occurred
        sup_target = getattr(written, '_superseded_target_id', None)
        await asyncio.to_thread(_memory_workspace_write, store, store.regenerate_index)
        if sup_target is not None:
            AuditLogger(org.db).log_memory_lifecycle_changed(
                agent=agent_name,
                id=sup_target,
                from_lifecycle="valid",
                to_lifecycle="superseded",
                reason=f"superseded by {written.id}",
                source="supersedes",
            )
        AuditLogger(org.db).log_memory_added(
            agent=agent_name,
            id=written.id,
            slug=written.slug,
            topic=written.topic,
            tags=written.tags,
            source_task=written.source_task,
        )
        rel_path = f"memory/{written.id}-{written.slug}.md"
        return {"id": written.id, "path": rel_path, "authored_at": written.authored_at}

    async with org.db_lock:
        # Cancellation must not release serialization before writes and audits.
        return await _finish_consumer_write(write_and_audit())


@router.put("/agents/{agent_name}/memory/entries/{id}")


@router.put("/agents/{agent_name}/learnings/entries/{id}", include_in_schema=False)
async def update_learning(
    slug: str, agent_name: str, id: str, body: LearningUpdateBody, org: OrgDep,
) -> dict:
    await admit_async(org.root, *fields(body, 'slug', 'title', 'topic', 'tags', 'body'))
    store = _workspace_memory_store(org, agent_name)
    entry = MemoryItem(
        id=id,
        slug=body.slug,
        title=body.title,
        topic=body.topic,
        body=body.body,
        tags=list(body.tags),
        source_task=body.source_task,
        related_to=list(body.related_to),
        supersedes=body.supersedes,
    )
    async with org.db_lock:
        try:
            prior_slug = store.read_entry(id).slug
        except InvalidLearningEntry as e:
            raise _invalid_entry_to_http(e)
        except LearningNotFound:
            prior_slug = None  # store.update_entry will raise its own LearningNotFound
        try:
            written = store.update_entry(
                id, entry, agent=agent_name, salience=body.salience, explicit_fields=body.model_fields_set,
            )
        except LearningNotFound:
            raise HTTPException(status_code=404, detail={"error": "id_not_found", "id": id})
        except PromotedLocked as e:
            raise HTTPException(status_code=409, detail={"error": "promoted_locked", "id": e.id, "kb_slug": e.kb_slug})
        except InvalidLearningId:
            raise HTTPException(status_code=400, detail={"error": "invalid_id", "id": id})
        except InvalidLearningEntry as e:
            raise _invalid_entry_to_http(e)
        except LearningSlugExists as e:
            raise HTTPException(status_code=409, detail={"error": "slug_exists", "slug": e.slug})
        # THR-032 P3b: audit supersede lifecycle transition if it occurred
        sup_target = getattr(written, '_superseded_target_id', None)
        store.regenerate_index()
        if sup_target is not None:
            AuditLogger(org.db).log_memory_lifecycle_changed(
                agent=agent_name,
                id=sup_target,
                from_lifecycle="valid",
                to_lifecycle="superseded",
                reason=f"superseded by {written.id}",
                source="supersedes",
            )
        AuditLogger(org.db).log_memory_updated(
            agent=agent_name,
            id=written.id,
            slug_changed=prior_slug is not None and prior_slug != written.slug,
        )
    return _entry_to_dict(written)


class LearningPromoteBody(BaseModel):
    kb_slug: str


@router.post("/agents/{agent_name}/memory/entries/reindex")


@router.post("/agents/{agent_name}/learnings/entries/reindex", include_in_schema=False)
async def reindex_learnings(slug: str, agent_name: str, org: OrgDep) -> dict:
    store = _workspace_memory_store(org, agent_name)
    async with org.db_lock:
        store.regenerate_index()
    return {"ok": True}


@router.post("/agents/{agent_name}/memory/entries/{id}/promote")


@router.post("/agents/{agent_name}/learnings/entries/{id}/promote", include_in_schema=False)
async def promote_learning(
    slug: str, agent_name: str, id: str, body: LearningPromoteBody, org: OrgDep,
) -> dict:
    if not body.kb_slug:
        raise HTTPException(status_code=400, detail={"error": "kb_slug_missing"})
    await admit_async(org.root, body.kb_slug)
    kb_store = KBStore(org.root / "kb")
    try:
        kb_store.validate_slug(body.kb_slug)
    except InvalidSlug:
        raise HTTPException(
            status_code=400, detail={"error": "invalid_kb_slug", "kb_slug": body.kb_slug},
        )
    async with org.db_lock, org.kb_lock:
        if not kb_store.path_for(body.kb_slug).exists():
            raise HTTPException(
                status_code=404,
                detail={"error": "kb_slug_not_found", "kb_slug": body.kb_slug},
            )
        # Opening the store may migrate a legacy workspace.
        store = _workspace_memory_store(org, agent_name)
        try:
            written = store.promote(id, kb_slug=body.kb_slug, agent=agent_name)
        except InvalidLearningId:
            raise HTTPException(status_code=400, detail={"error": "invalid_id", "id": id})
        except LearningNotFound:
            raise HTTPException(status_code=404, detail={"error": "id_not_found", "id": id})
        except PromotedLocked as e:
            raise HTTPException(status_code=409, detail={"error": "promoted_locked", "id": e.id, "kb_slug": e.kb_slug})
        except InvalidLearningEntry as e:
            raise _invalid_entry_to_http(e)
        store.regenerate_index()
        AuditLogger(org.db).log_memory_promoted(
            agent=agent_name,
            id=written.id,
            kb_slug=body.kb_slug,
        )
    return _entry_to_dict(written)


class LifecyclePatchBody(BaseModel):
    lifecycle: str
    reason: str | None = None


@router.patch("/agents/{agent_name}/memory/entries/{id}/lifecycle")
@router.patch(
    "/agents/{agent_name}/learnings/entries/{id}/lifecycle",
    include_in_schema=False,
)
async def patch_lifecycle(
    slug: str, agent_name: str, id: str, body: LifecyclePatchBody, org: OrgDep,
) -> dict:
    if not body.reason or not body.reason.strip():
        raise HTTPException(
            status_code=400,
            detail={"error": "reason_required", "message": "reason must be non-empty"},
        )
    await admit_async(org.root, body.reason)
    store = _workspace_memory_store(org, agent_name)
    async with org.db_lock:
        try:
            updated, prior = store.set_lifecycle(
                id, body.lifecycle, agent=agent_name, reason=body.reason.strip(),
            )
        except InvalidLearningId:
            raise HTTPException(status_code=400, detail={"error": "invalid_id", "id": id})
        except LearningNotFound:
            raise HTTPException(status_code=404, detail={"error": "id_not_found", "id": id})
        except PromotedLocked as e:
            raise HTTPException(
                status_code=409,
                detail={"error": "promoted_locked", "id": e.id, "kb_slug": e.kb_slug},
            )
        except InvalidLearningEntry as e:
            raise _invalid_entry_to_http(e)
        store.regenerate_index()
        AuditLogger(org.db).log_memory_lifecycle_changed(
            agent=agent_name,
            id=updated.id,
            from_lifecycle=prior,
            to_lifecycle=updated.lifecycle,
            reason=body.reason.strip(),
            source="manual",
        )
    result = _entry_to_dict(updated)
    result["previous_lifecycle"] = prior
    return result


class CompactBody(BaseModel):
    dry_run: bool = True
    # Optional per-request overrides for compaction policy knobs.
    # When absent, org config defaults apply.
    salience_floor: int | None = None
    stale_days: int | None = None
    superseded_grace_days: int | None = None
    max_evictions_per_run: int | None = None


@router.post("/agents/{agent_name}/memory/entries/compact")
async def compact_memory(
    slug: str, agent_name: str, body: CompactBody, org: OrgDep,
) -> dict:
    org_cfg = load_org_config(OrgPaths(root=org.root))
    cc = org_cfg.memory_compaction
    # Dry-runs are always allowed (read-only). Apply requires config enablement.
    if not body.dry_run and not cc.enabled:
        raise HTTPException(
            status_code=403,
            detail={"error": "compaction_disabled",
                    "message": "memory compaction apply is disabled in org config"},
        )
    # Build policy: org config defaults, with explicit request-field overrides
    policy = MemoryCompactionPolicy(
        salience_floor=body.salience_floor if body.salience_floor is not None else cc.salience_floor,
        stale_days=body.stale_days if body.stale_days is not None else cc.stale_days,
        superseded_grace_days=body.superseded_grace_days if body.superseded_grace_days is not None else cc.superseded_grace_days,
        max_evictions_per_run=body.max_evictions_per_run if body.max_evictions_per_run is not None else cc.max_evictions_per_run,
    )
    store = _workspace_memory_store(org, agent_name)

    async def compact_and_audit() -> dict:
        result = await asyncio.to_thread(_memory_workspace_write, store, store.compact, dry_run=body.dry_run, policy=policy)
        # Audit each eviction
        if not body.dry_run:
            AuditLogger(org.db).log_memory_compaction(
                agent=agent_name, result=result, reason=f"compaction (dry_run={body.dry_run})",
            )
        return {
            "dry_run": result.dry_run,
            "candidates": [
                {"id": c.id, "title": c.title, "reason": c.reason, "current_lifecycle": c.current_lifecycle}
                for c in result.candidates
            ],
            "evicted": result.evicted,
            "skipped": result.skipped,
            "errors": result.errors,
        }

    async with org.db_lock:
        return await _finish_consumer_write(compact_and_audit())


def _validate_reasoning_selection(
    executor: str, model: str | None, effort: str | None, model_provider: str | None,
) -> None:
    from runtime.adapters.model_provider import ModelProviderError
    from runtime.orchestrator.executor_registry import validate_reasoning_selection
    if model and not model.strip():
        raise HTTPException(status_code=422, detail={"code": "blank_model"})
    try:
        validate_reasoning_selection(executor, model, effort, model_provider)
    except ModelProviderError as exc:
        raise HTTPException(status_code=422, detail={
            "code": "invalid_model_provider", "reason": exc.reason, "error": str(exc),
        }) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail={"code": "invalid_reasoning_effort", "error": str(exc)}) from exc
