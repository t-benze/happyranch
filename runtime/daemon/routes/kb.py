"""Shared knowledge-base endpoints."""
from __future__ import annotations

from runtime.org_secrets.content import admit

import asyncio
import hashlib
import logging
from typing import Optional

import yaml

from runtime.daemon.kb_maintenance import Maintenance, refuse, retired_link
from runtime.daemon.routes.identities import _BINDING_FIELDS
from runtime.daemon.routes.task_attributes import _context, _roster, _session_reason
from runtime.orchestrator.canonical_roster import canonical_roster

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

_log = logging.getLogger(__name__)

from runtime.daemon.auth import require_token
from runtime.daemon.routes.agents import _finish_consumer_write
from runtime.infrastructure.audit_logger import AuditLogger
from runtime.daemon.org_state import OrgState
from runtime.daemon.routes._org_dep import OrgDep
from runtime.infrastructure.kb_store import (
    InvalidEntry,
    InvalidSlug,
    KBEntry,
    KBStore,
    KBWrite,
    NotFound,
    SlugExists,
)

router = APIRouter(dependencies=[require_token()])


def _store(org: OrgState) -> KBStore:
    return KBStore(org.root / "kb")


@router.get("/kb")
def list_kb(
    slug: str,
    org: OrgDep,
    topic: Optional[str] = None,
    type: Optional[str] = None,  # noqa: A002
) -> dict:
    summaries = _store(org).list_entries(topic=topic, type=type)
    return {
        "entries": [
            {
                "slug": s.slug,
                "title": s.title,
                "type": s.type,
                "topic": s.topic,
                "tags": s.tags,
                "updated_at": s.updated_at,
            }
            for s in summaries
        ]
    }


@router.get("/kb/search")
def search_kb(slug: str, org: OrgDep, q: str, limit: int = 20) -> dict:
    hits = _store(org).search(q, limit=limit)
    return {
        "hits": [
            {"slug": h.slug, "title": h.title, "snippet": h.snippet, "score": h.score}
            for h in hits
        ]
    }


# Declared BEFORE /kb/{entry_slug} so the literal path is not captured by the
# slug path param (same ordering reason as /kb/search above).
@router.get("/kb/stats")
def kb_view_stats(slug: str, org: OrgDep) -> dict:
    """Return KB entries by agent-CLI view count, most-viewed first.

    Reads from the daemon `kb_views` tally (agent-CLI reads only — web reads
    are not counted). See kb-view-tracking-caller-signal.
    """
    return {"entries": org.db.kb_view_stats()}


@router.get("/kb/{entry_slug}", responses={410: {"description": "kb_entry_retired with survivor_slug and archive_id"}})
def get_kb(slug: str, entry_slug: str, org: OrgDep, request: Request) -> dict:
    try:
        entry = _store(org).read_entry(entry_slug)
    except InvalidSlug as exc:
        raise HTTPException(400, detail={"code": "invalid_slug"}) from exc
    except NotFound:
        link = retired_link(org, entry_slug)
        if link:
            raise HTTPException(410, detail=link)
        raise HTTPException(
            status_code=404, detail={"code": "not_found", "slug": entry_slug}
        )
    # Count agent-CLI reads only: the CLI client tags requests with
    # X-HappyRanch-Surface: cli; the web SPA does not. Record only after a
    # successful entry read (never on the 404 path above). A tracking-write
    # failure must never 500 the read — mirror the non-fatal regenerate_index
    # pattern and log-and-continue so the 200 body still returns.
    if request.headers.get("x-happyranch-surface") == "cli":
        try:
            org.db.record_kb_view(entry_slug)
        except Exception:  # noqa: BLE001 — view tracking is non-fatal
            _log.warning("kb_views record failed for %s", entry_slug, exc_info=True)
    return {
        "slug": entry.slug,
        "title": entry.title,
        "type": entry.type,
        "topic": entry.topic,
        "tags": entry.tags,
        "authored_by": entry.authored_by,
        "authored_at": entry.authored_at,
        "updated_by": entry.updated_by,
        "updated_at": entry.updated_at,
        "source_task": entry.source_task,
        "supersedes": entry.supersedes,
        "body": entry.body,
    }


class KBAddBody(BaseModel):
    agent: str
    slug: str
    title: str
    type: str
    topic: str
    body: str
    tags: list[str] = []
    source_task: Optional[str] = None
    supersedes: Optional[str] = None
    force_new_sibling: bool = False


class KBUpdateBody(BaseModel):
    agent: str
    slug: str
    title: str
    type: str
    topic: str
    body: str
    tags: list[str] = []
    source_task: Optional[str] = None
    supersedes: Optional[str] = None


def prepare_writes(store: KBStore, entries: list[KBEntry], agent: str, *, dream_id: str | None = None,
                   update: bool = False, force_new_sibling: bool = False) -> tuple[list[KBWrite], str]:
    try:
        if not dream_id and not update:
            entry, = entries
            admit(store.root.parent, entry.slug, entry.title, entry.type, entry.topic, entry.tags, entry.body)
            store.validate_slug(entry.slug)
            if store.path_for(entry.slug).exists() or store.reserved(entry.slug):
                raise HTTPException(409, detail={"code": "slug_exists"})
            if not force_new_sibling and store.find_near_duplicates(title=entry.title, tags=entry.tags):
                raise HTTPException(409, detail={"code": "near_duplicate", "suggestion": "update"})
        return store.prepare_batch(entries, agent, dream_id=dream_id, update=update)
    except InvalidSlug as exc:
        raise HTTPException(400, detail={"code": "invalid_slug", "message": str(exc)}) from exc
    except (SlugExists, FileExistsError) as exc:
        raise HTTPException(409, detail={"code": "slug_exists"}) from exc
    except InvalidEntry as exc:
        status = 413 if exc.code == "entry_too_large" else 400
        raise HTTPException(status, detail={"code": exc.code, "message": str(exc)}) from exc
    except NotFound as exc:
        raise HTTPException(404, detail={"code": "not_found", "slug": entries[0].slug}) from exc


def _write_agent(org: OrgState, body: KBAddBody | KBUpdateBody) -> KBEntry:
    store = _store(org)
    entry = KBEntry(**body.model_dump(exclude={"agent", "force_new_sibling"}))
    writes, index = prepare_writes(store, [entry], body.agent, update=isinstance(body, KBUpdateBody),
                                   force_new_sibling=isinstance(body, KBAddBody) and body.force_new_sibling)
    write, = writes
    # An unchanged historical supersedes pointer may outlive its active
    # target. Require the same verified archive as the retired GET.
    if (entry.supersedes and not store.path_for(entry.supersedes).exists()
            and not retired_link(org, entry.supersedes)):
        raise HTTPException(400, detail={"code": "invalid_supersedes"})
    before = hashlib.sha256(write.previous).hexdigest() if write.previous is not None else None
    try:
        store.install(writes, index)
    except FileExistsError as exc:
        raise HTTPException(409, detail={"code": "slug_exists"}) from exc
    try:
        with org.db._lock:
            if org.db.in_transaction:
                raise RuntimeError("KB audit needs its own transaction")
            try:
                AuditLogger(org.db).log_kb_write(body.agent, entry.slug, write.digest, before=before)
                org.db.commit()
            except BaseException:
                org.db.rollback()
                raise
    except Exception:
        store.undo(writes)
        try:
            store.regenerate_index()
        except Exception:
            _log.warning("KB rollback index rebuild failed. Run kb reindex.")
        raise
    return write.entry


@router.post("/kb")
async def add_kb(slug: str, body: KBAddBody, org: OrgDep) -> dict:
    async with org.db_lock, org.kb_lock:
        written = await _finish_consumer_write(asyncio.to_thread(_write_agent, org, body))
    return {"slug": written.slug, "updated_at": written.updated_at}


@router.post("/kb/reindex")
async def reindex_kb(slug: str, org: OrgDep) -> dict:
    async with org.kb_lock:
        _store(org).regenerate_index()
    return {"ok": True}


@router.post("/kb/{entry_slug}")
async def update_kb(slug: str, entry_slug: str, body: KBUpdateBody, org: OrgDep) -> dict:
    if body.slug != entry_slug:
        raise HTTPException(status_code=400, detail={"code": "slug_mismatch"})
    async with org.db_lock, org.kb_lock:
        updated = await _finish_consumer_write(asyncio.to_thread(_write_agent, org, body))
    return {"slug": updated.slug, "updated_at": updated.updated_at, "updated_by": updated.updated_by}


@router.delete("/kb/{entry_slug}")
async def delete_kb(
    slug: str,
    entry_slug: str,
    org: OrgDep,
    agent: str,
    confirm: bool = False,
    as_founder: bool = False,
) -> dict:
    if not as_founder and (org.teams is None or not org.teams.is_team_manager(agent)):
        raise HTTPException(
            status_code=403,
            detail={"code": "delete_forbidden", "required": "team_manager"},
        )
    if not confirm:
        raise HTTPException(status_code=400, detail={"code": "confirm_required"})
    store = _store(org)
    async with org.kb_lock:
        try:
            store.delete_entry(entry_slug)
        except InvalidSlug as exc:
            raise HTTPException(400, detail={"code": "invalid_slug"}) from exc
        except NotFound:
            raise HTTPException(status_code=404, detail={"code": "not_found", "slug": entry_slug})
        try:
            store.regenerate_index()
        except Exception:  # noqa: BLE001 — regen is non-fatal per spec §6.3
            _log.warning("kb _index.md regeneration failed after write", exc_info=True)
    return {"ok": True, "slug": entry_slug}


async def _maintenance(request: Request, org: OrgState, operation: str, body: dict) -> dict:
    params = request.query_params
    sid = params.get("session_id")
    if (set(params) - {"session_id"} or len(params.getlist("session_id")) > 1
            or body.keys() & (_BINDING_FIELDS | {"as_founder", "as_agent"})):
        refuse("kb_manager_required", 403)

    def authorize() -> str:
        if sid is None:
            return "founder"  # router already required the shared bearer
        context = _context(org, sid)
        if not context:
            refuse("kb_manager_required", 403)
        _, task, agent = context
        with canonical_roster(org.root), org.sessions.binding_lease(task, agent), org.db._lock:
            if _session_reason(request, org, sid, context):
                refuse("kb_manager_required", 403)
            teams, actor = _roster(org, agent)
            if (not teams or actor.role != "manager" or teams.teams_for_manager(agent) != (actor.team,)
                    or teams.executable_manager_for_team(actor.team) != agent):
                refuse("kb_manager_required", 403)
        return agent

    def execute() -> dict:
        manager = Maintenance(org, authorize)
        try:
            if operation == "restore":
                if set(body) != {"archive_id"}:
                    refuse()
                return manager.restore(body["archive_id"])
            kind, mode = operation.split("-")
            return manager.plan(kind, mode == "apply", body)
        except (KeyError, TypeError, ValueError, AttributeError, yaml.YAMLError, IndexError):
            refuse()
        except OSError:
            refuse("kb_maintenance_unavailable", 503)

    async with org.teams_lock, org.db_lock, org.kb_lock:
        return await _finish_consumer_write(asyncio.to_thread(execute))


_MAINTENANCE = {403: {"description": "Manager task session required for agent context"},
                409: {"description": "kb_plan_stale"},
                422: {"description": "kb_plan_invalid"}}


@router.post("/kb/~maintenance/cleanup-plan", responses=_MAINTENANCE)
async def kb_cleanup_plan(request: Request, org: OrgDep, body: dict, session_id: str | None = None) -> dict:
    return await _maintenance(request, org, "cleanup-plan", body)


@router.post("/kb/~maintenance/cleanup-apply", responses={
    **_MAINTENANCE, 422: {"description": "kb_plan_invalid or kb_plan_over_cap"}})
async def kb_cleanup_apply(request: Request, org: OrgDep, body: dict, session_id: str | None = None) -> dict:
    return await _maintenance(request, org, "cleanup-apply", body)


@router.post("/kb/~maintenance/restore", responses={
    **_MAINTENANCE, 409: {"description": "kb_plan_stale or kb_restore_slug_occupied"}})
async def kb_restore(request: Request, org: OrgDep, body: dict, session_id: str | None = None) -> dict:
    return await _maintenance(request, org, "restore", body)


@router.post("/kb/~maintenance/import-plan", responses=_MAINTENANCE)
async def kb_import_plan(request: Request, org: OrgDep, body: dict, session_id: str | None = None) -> dict:
    return await _maintenance(request, org, "import-plan", body)


@router.post("/kb/~maintenance/import-apply", responses=_MAINTENANCE)
async def kb_import_apply(request: Request, org: OrgDep, body: dict, session_id: str | None = None) -> dict:
    return await _maintenance(request, org, "import-apply", body)
