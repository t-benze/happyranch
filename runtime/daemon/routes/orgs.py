"""Cross-org endpoints: list, init, unload."""
from __future__ import annotations

from runtime.org_secrets.content import admit_attached

import logging
import re
import shutil
import sqlite3
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel

from runtime.daemon.auth import require_token
from runtime.daemon.org_state import OrgState, _OrgBusyError
from runtime.daemon.state import DaemonState
from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
from runtime.orchestrator._paths import OrgPaths

logger = logging.getLogger(__name__)

router = APIRouter(dependencies=[require_token()])

_SLUG_RE = re.compile(r"^[a-z0-9-]{1,40}$")
_RESERVED = frozenset({"_pending", "_archive"})


class InitOrgBody(BaseModel):
    slug: str
    from_example: str | None = None  # path to examples/orgs/<name> tree


def _require_runtime(state: DaemonState) -> None:
    if state.is_idle:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": "no_active_runtime"},
        )


def _seed_skeleton(org_root: Path, *, from_example: Path | None) -> None:
    org_root.mkdir(parents=True, exist_ok=False)
    if from_example is not None:
        # Copy examples/orgs/<name>/org/ verbatim into <org_root>/org/.
        src_org = from_example / "org"
        if not src_org.is_dir():
            raise HTTPException(
                status_code=400,
                detail={"code": "example_missing_org_dir", "path": str(src_org)},
            )
        shutil.copytree(src_org, org_root / "org")
    else:
        (org_root / "org").mkdir()
        (org_root / "org" / "agents").mkdir()
        (org_root / "org" / "agents" / "_pending").mkdir()
        (org_root / "org" / "teams.yaml").write_text("teams: {}\n")
    from runtime.orchestrator.org_config import initialize_fresh_thread_file_policy
    initialize_fresh_thread_file_policy(OrgPaths(org_root))
    # Fresh creation only; existing org attachment never seeds or moves rosters.
    from runtime.orchestrator.teams import TeamsRegistry
    registry = TeamsRegistry.load(org_root)
    if "default" in registry.teams():
        manager = registry.manager_for_team("default")
        if manager.kind != "human" or manager.principal != "founder":
            raise ValueError("example Default conflicts with founder-managed Default")
    else:
        from runtime.orchestrator.teams import TeamManager
        registry._teams["default"] = TeamManager(name=None, team="default", workers=(), kind="human", principal="founder")
    registry._metadata.update(default_team="default", task_default_team="default")
    registry.save()
    (org_root / "workspaces").mkdir(exist_ok=True)
    (org_root / "kb").mkdir(exist_ok=True)
    OrgPaths(org_root).artifacts_dir.mkdir(exist_ok=True)


@router.get("/orgs")
async def list_orgs(request: Request) -> dict:
    state: DaemonState = request.app.state.daemon
    _require_runtime(state)
    return {
        "orgs": [
            {"slug": slug, "root": str(org.root)}
            for slug, org in sorted(state.orgs_snapshot().items())
        ],
        "broken": [
            {"slug": slug, "error": error}
            for slug, error in sorted(state.broken_orgs.items())
        ],
    }


def _is_reclaimable_partial(org_root: Path, *, access_owner: dict | None = None) -> bool:
    from runtime.infrastructure.org_access_fence import org_access
    try:
        with org_access(org_root):
            return _is_reclaimable_partial_fenced(org_root, access_owner=access_owner)
    except (OSError, ValueError):
        return False


def _is_reclaimable_partial_fenced(org_root: Path, *, access_owner: dict | None = None) -> bool:
    """Return True ONLY when `org_root` is a pristine runtime-seeded skeleton
    with zero real org data — safe to `rmtree` without dataloss risk.

    DEFAULT TO FALSE ON ANY DOUBT.
    """
    if not org_root.is_dir():
        return False
    # 1) happyranch.db must be empty across ALL durable data tables.
    #    A single row in any table (audit_log, task_results, jobs, threads,
    #    kb_views, dreams, memory, etc.) means the dir has real data and
    #    must NEVER be auto-removed. Default-to-protect: any read error or
    #    any non-zero row count -> non-reclaimable.
    db_path = org_root / "happyranch.db"
    if db_path.exists():
        try:
            if access_owner is not None:
                access_owner["resources_started"] = True
            conn = sqlite3.connect(str(db_path))
            tables = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
            for (table_name,) in tables:
                # sqlite_master returns only user-defined tables; internal
                # tables (sqlite_sequence, etc.) are excluded automatically.
                # Every durable-data table must have zero rows.
                cursor = conn.execute(
                    f'SELECT COUNT(*) FROM "{table_name}"'
                )
                if cursor.fetchone()[0] > 0:
                    conn.close()
                    if access_owner is not None:
                        access_owner["resources_started"] = False
                    return False
            conn.close()
            if access_owner is not None:
                access_owner["resources_started"] = False
        except Exception:
            # Can't read the DB — assume it holds data, do NOT touch.
            return False
    # 2) agents/ dir holds nothing beyond the seeded _pending skeleton.
    agents_dir = org_root / "org" / "agents"
    if agents_dir.is_dir():
        entries = {p.name for p in agents_dir.iterdir()}
        extra = entries - {"_pending", ".DS_Store"}
        if extra:
            return False
    # 3) kb/ and artifacts/ are empty (no user content).
    for sub in ["kb", "artifacts"]:
        p = org_root / sub
        if p.is_dir():
            entries = [e for e in p.iterdir() if e.name != ".DS_Store"]
            if entries:
                return False
    # 4) workspaces/ is empty (no agent workspace data).
    wsp = org_root / "workspaces"
    if wsp.is_dir():
        entries = [e for e in wsp.iterdir() if e.name != ".DS_Store"]
        if entries:
            return False
    return True


@router.post("/orgs")
async def init_org(body: InitOrgBody, request: Request) -> dict:
    from runtime.infrastructure.org_access_fence import org_access, OrgAccessHeld
    state: DaemonState = request.app.state.daemon
    _require_runtime(state)
    admit_attached(state, body.slug)
    if body.from_example is not None:
        source = Path(body.from_example).expanduser() / 'org'
        if source.is_dir():
            for path in source.rglob('*'):
                if path.is_file():
                    admit_attached(state, path.relative_to(source).as_posix(), path.read_bytes())
    if (not _SLUG_RE.match(body.slug) or body.slug in _RESERVED
            or body.slug in state.orgs):
        return await _init_org_fenced(body, request)
    try:
        with org_access(state.runtime.orgs_dir / body.slug) as fence:
            access_owner = {"resources_started": False}
            try:
                return await _init_org_fenced(body, request, access_owner=access_owner)
            except BaseException:
                if not access_owner["resources_started"]:
                    # No SQL/native owner began, or the original probe positively closed.
                    fence.close()
                raise
    except OrgAccessHeld as exc:
        raise HTTPException(status_code=409, detail={'code': str(exc)}) from None


async def _init_org_fenced(body: InitOrgBody, request: Request, *,
                           access_owner: dict | None = None) -> dict:
    state: DaemonState = request.app.state.daemon
    _require_runtime(state)
    if not _SLUG_RE.match(body.slug) or body.slug in _RESERVED:
        raise HTTPException(
            status_code=400,
            detail={"code": "invalid_slug", "slug": body.slug},
        )
    # Healthy loaded org → org_exists (fast path, no dir probe).
    if body.slug in state.orgs:
        raise HTTPException(
            status_code=409,
            detail={"code": "org_exists", "slug": body.slug},
        )
    org_root = state.runtime.orgs_dir / body.slug
    if org_root.exists():
        # The org is not loaded. Two paths:
        #  a) Pristine skeleton (no real data) → reclaim silently.
        #  b) Data-bearing dir → protective 409, do NOT touch.
        if _is_reclaimable_partial(org_root, access_owner=access_owner):
            logger.warning(
                "init_org: reclaiming stale pristine skeleton for slug %r",
                body.slug,
            )
            shutil.rmtree(org_root)
        else:
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "org_dir_has_data",
                    "slug": body.slug,
                    "path": str(org_root),
                    "message": (
                        "A directory already exists for slug '%s' and contains "
                        "data that cannot be safely removed. The org may be "
                        "listed under 'broken' on GET /orgs. Remove the "
                        "directory manually or fix the org configuration "
                        "before recreating." % body.slug
                    ),
                },
            )
    from_example = Path(body.from_example).expanduser() if body.from_example else None
    try:
        _seed_skeleton(org_root, from_example=from_example)
    except Exception:
        # _seed_skeleton uses exist_ok=False, so the dir didn't exist before
        # this call. rollback anything we just created.
        if org_root.exists():
            shutil.rmtree(org_root)
        raise
    try:
        # This request just created the skeleton with exist_ok=False. An
        # absent database on startup is never sufficient creation evidence.
        db_path = OrgPaths(org_root).db_path
        if db_path.exists():
            raise ValueError("fresh_org_database_already_exists")
        if access_owner is not None:
            access_owner["resources_started"] = True
        database = initialize_fresh_org_database(db_path, expected_org_slug=body.slug)
        try:
            from runtime.infrastructure.task_pause_controls import install_pause_schema
            install_pause_schema(database, org_slug=body.slug)
            from runtime.orchestrator.org_config import initialize_fresh_reviewer_agents
            initialize_fresh_reviewer_agents(OrgPaths(org_root), database)
        finally:
            database.close()
        org = await state.add_org(body.slug)
    except Exception as primary:
        # add_org failed AFTER we seeded the skeleton. Roll back the skeleton
        # (it was fresh — we 409'd on org_root.exists() above and mkdir uses
        # exist_ok=False, so we are only removing what THIS call created).
        try:
            state._assert_attachment_unpublished_idle(body.slug)
        except _OrgBusyError:
            primary.add_note("org skeleton retained: attachment published or native owner uncertain")
        else:
            if org_root.exists():
                shutil.rmtree(org_root)
        raise
    return {"slug": org.slug, "root": str(org.root)}


@router.delete("/orgs/{slug}")
async def unload_org(slug: str, request: Request) -> dict:
    state: DaemonState = request.app.state.daemon
    _require_runtime(state)
    if slug not in state.orgs:
        raise HTTPException(
            status_code=404,
            detail={"code": "unknown_org", "slug": slug},
        )
    # Refuse to unload an org with non-terminal tasks: doing so would let the
    # dispatcher silently drop their re-enqueues as 'unknown org', and any
    # in-flight agent callback would hit a 404 because OrgDep can no longer
    # resolve the slug. blocked-escalated waits forever on a founder; do not
    # strand it.
    in_flight = state.orgs[slug].db.get_nonterminal_task_ids()
    if in_flight:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "active_tasks_in_flight",
                "slug": slug,
                "task_ids": in_flight,
            },
        )
    try:
        await state.remove_org(slug)
    except _OrgBusyError as exc:
        detail = {"code": exc.code, "slug": slug}
        if exc.task_ids is not None:
            detail["task_ids"] = exc.task_ids
        raise HTTPException(status_code=409, detail=detail) from exc
    return {"slug": slug, "unloaded": True}
