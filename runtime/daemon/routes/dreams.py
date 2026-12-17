"""Dream endpoints: private scheduled agent reflection."""
from __future__ import annotations

from runtime.org_secrets.content import admit_async, fields

import asyncio
from datetime import datetime, timezone
from functools import partial
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from runtime.daemon.auth import require_token
from runtime.daemon import dream_proposals
from runtime.daemon.routes import task_attributes
from runtime.daemon.routes._org_dep import OrgDep
from runtime.daemon.routes.agents import _finish_consumer_write, _memory_workspace_write
from runtime.daemon.routes.threads import (
    FOUNDER_LITERAL,
    _create_agent_thread_locked,
    _publish_thread_event,
    _resolve_message_recipients,
    _validate_message_addresses,
)
from runtime.infrastructure.audit_logger import AuditLogger
from runtime.infrastructure.dream_store import DreamStore, InvalidDreamTranscript
from runtime.infrastructure.learnings_store import NOTE_PARSE_ERRORS, LearningSlugExists, MemoryItem, MemoryStore
from runtime.infrastructure.memory_migration import migrate_workspace, check_workspace_content
from runtime.models import DreamKbCandidate, DreamStatus
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.org_config import OrgConfig, load_org_config, resolve_org_setting_threads

router = APIRouter(dependencies=[require_token()])


def _store(org) -> DreamStore:
    return DreamStore(org.root / "dreams")


class DreamLearningBody(BaseModel):
    slug: str
    title: str
    topic: str
    body: str


class DreamKbCandidateBody(BaseModel):
    slug: str
    title: str
    topic: str
    rationale: str
    body_markdown: str


class FounderThreadBody(BaseModel):
    needed: bool = False
    subject: str | None = None
    body_markdown: str | None = None


class DreamCompleteBody(BaseModel):
    summary: str = Field(min_length=1)
    memory_proposals: list[dict] = Field(
        default_factory=list,
        description="Up to five private correct, supersede or retire proposals with task evidence.",
    )
    learnings: list[DreamLearningBody] = []
    kb_candidates: list[DreamKbCandidateBody] = []
    founder_thread: FounderThreadBody = Field(default_factory=FounderThreadBody)


def _dream_to_dict(dream, *, candidates=None, transcript: str | None = None) -> dict:
    data = {
        "dream_id": dream.id,
        "agent_name": dream.agent_name,
        "local_date": dream.local_date,
        "scheduled_for": dream.scheduled_for.isoformat(),
        "window_start": dream.window_start.isoformat() if dream.window_start else None,
        "window_end": dream.window_end.isoformat(),
        "started_at": dream.started_at.isoformat() if dream.started_at else None,
        "ended_at": dream.ended_at.isoformat() if dream.ended_at else None,
        "status": dream.status.value,
        "summary": dream.summary,
        "transcript_path": dream.transcript_path,
        "new_learnings_count": dream.new_learnings_count,
        "kb_candidate_count": dream.kb_candidate_count,
        "founder_thread_id": dream.founder_thread_id,
        "error": dream.error,
    }
    if candidates is not None:
        data["kb_candidates"] = [
            {
                "id": c.id,
                "dream_id": c.dream_id,
                "agent_name": c.agent_name,
                "slug": c.slug,
                "title": c.title,
                "topic": c.topic,
                "rationale": c.rationale,
                "status": c.status,
                "promoted_kb_slug": c.promoted_kb_slug,
            }
            for c in candidates
        ]
    if transcript is not None:
        data["transcript"] = transcript
    return data


@router.get("/dreams/status")
def dream_status(slug: str, org: OrgDep, agent: str | None = None) -> dict:
    dreams = org.db.list_dreams(agent=agent, limit=20)
    return {"recent": [_dream_to_dict(d) for d in dreams]}


@router.get("/dreams")
def list_dreams(
    slug: str,
    org: OrgDep,
    agent: str | None = None,
    limit: int = 50,
    include_candidates: Literal["pending"] | None = None,
) -> dict:
    dreams = org.db.list_dreams(agent=agent, limit=limit)
    pending: dict[str, list[DreamKbCandidate]] = {d.id: [] for d in dreams}
    for candidate in org.db.list_pending_dream_kb_candidates([d.id for d in dreams]):
        pending[candidate.dream_id].append(candidate)
    rows = []
    for dream in dreams:
        data = _dream_to_dict(dream)
        data["pending_kb_candidate_count"] = len(pending[dream.id])
        if include_candidates == "pending":
            data["pending_kb_candidates"] = [_candidate_to_dict(c) for c in pending[dream.id]]
        rows.append(data)
    return {"dreams": rows}


@router.get("/dreams/{dream_id}")
def show_dream(slug: str, dream_id: str, org: OrgDep) -> dict:
    dream = org.db.get_dream(dream_id)
    if dream is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "dream_id": dream_id})
    candidates = org.db.list_dream_kb_candidates(dream_id=dream_id)
    transcript = None
    if dream.transcript_path:
        try:
            transcript = _store(org).read_transcript(dream_id)
        except FileNotFoundError:
            transcript = None
    return _dream_to_dict(dream, candidates=candidates, transcript=transcript)


@router.post("/dreams/{dream_id}/complete")
async def complete_dream(slug: str, dream_id: str, body: DreamCompleteBody, org: OrgDep, request: Request) -> dict:
    async with org.db_lock:
        if body.founder_thread.needed:
            if not (body.founder_thread.subject or "").strip():
                raise HTTPException(status_code=422, detail={"code": "empty_thread_subject"})
            if not (body.founder_thread.body_markdown or "").strip():
                raise HTTPException(status_code=422, detail={"code": "empty_thread_body"})

        dream = org.db.get_dream(dream_id)
        if dream is None:
            raise HTTPException(status_code=404, detail={"code": "not_found", "dream_id": dream_id})
        if dream.status != DreamStatus.RUNNING:
            raise HTTPException(status_code=400, detail={"code": "dream_not_running", "status": dream.status.value})

        await admit_async(org.root, body.summary, body.memory_proposals,
                          [fields(item, "slug", "title", "topic", "body") for item in body.learnings],
                          [fields(item, "slug", "title", "topic", "rationale", "body_markdown") for item in body.kb_candidates],
                          *fields(body.founder_thread, "subject", "body_markdown"))
        if body.kb_candidates:
            slugs = {row.slug for row in org.db.list_dream_kb_candidates(dream_id=dream_id)}
            for candidate in body.kb_candidates:
                if candidate.slug in slugs:
                    raise HTTPException(422, detail={"code": "duplicate_candidate_slug"})
                slugs.add(candidate.slug)

        # Preflight every reflection and intermediate index before the first thread,
        # migration or memory write in this compound completion.
        workspace = org.root / "workspaces" / dream.agent_name
        source = workspace / ('memory' if (workspace / 'memory').exists() else 'learnings')
        compaction_config = load_org_config(OrgPaths(root=org.root)).memory_compaction
        preview = MemoryStore(source, compaction_config=compaction_config, for_dream=True)
        first = int(preview.next_id().split('-')[1])
        reflections = [MemoryItem(
            id=f"MEM-{first + index:03d}", slug=item.slug, title=item.title,
            topic=item.topic, body=item.body if item.body.endswith('\n') else item.body + '\n',
            source_task=dream_id,
        ) for index, item in enumerate(body.learnings)]
        try:
            destinations = check_workspace_content(workspace)
            complete_history = preview.check_batch(reflections, agent=dream.agent_name)
        except LearningSlugExists:
            raise HTTPException(422, detail={"code": "slug_exists"}) from None
        except (KeyError, *NOTE_PARSE_ERRORS):
            if source.name != "learnings":
                raise
            raise HTTPException(422, detail={"code": "invalid_memory_migration"}) from None
        batch = await asyncio.to_thread(
            dream_proposals.prepare, org.db, dream, preview, body.memory_proposals, reflections,
            destinations=destinations,
        )
        if body.founder_thread.needed:
            _resolve_message_recipients(org, [FOUNDER_LITERAL], body.founder_thread.body_markdown)
            _validate_message_addresses(org, body.founder_thread.body_markdown)

        transcript = dict(
            dream_id=dream_id,
            agent_name=dream.agent_name,
            local_date=dream.local_date,
            window_start=dream.window_start.isoformat() if dream.window_start else None,
            window_end=dream.window_end.isoformat(),
            summary=body.summary,
            transcript_markdown=body.summary,
            new_learnings_count=len(body.learnings),
            kb_candidate_count=len(body.kb_candidates),
        )
        # next_thread_id is a read. The same writer lock covers compose, so
        # this includes the actual ID width even across a digit boundary.
        try:
            await asyncio.to_thread(
                DreamStore.validate_transcript, **transcript,
                founder_thread_id=org.db.next_thread_id() if body.founder_thread.needed else None,
            )
        except InvalidDreamTranscript as exc:
            raise HTTPException(422, detail={"code": exc.code}) from exc

        founder_thread_id = None
        founder_thread_seq: int | None = None
        founder_thread_preview = ""

        def compose():
            nonlocal founder_thread_id, founder_thread_seq, founder_thread_preview
            if not body.founder_thread.needed:
                return
            # Route founder-thread creation through the shared compose helper so
            # the founder thread gets the same participant semantics, turn
            # accounting, and thread_started/thread_message_sent audit rows as an
            # agent-initiated compose. Recipients are @founder only: the dream
            # agent is the sole participant; no other agent is looped in.
            turn_cap = resolve_org_setting_threads(org.db, code_default=OrgConfig())["default_turn_cap"]
            founder_thread_preview = body.founder_thread.body_markdown
            founder_thread_id, founder_thread_seq, _tokens, _addressed = _create_agent_thread_locked(
                org,
                composer=dream.agent_name,
                subject=body.founder_thread.subject.strip(),
                body_text=founder_thread_preview,
                recipients=[FOUNDER_LITERAL],
                turn_cap=turn_cap,
                composed_from_dream_id=dream_id,
            )

        def finish_completion() -> None:
            # THR-032 Phase R: dream reflections are memory items. Migrate a legacy
            # learnings/ workspace forward first (idempotent), then write to memory/.
            workspace = org.root / "workspaces" / dream.agent_name
            migrate_workspace(workspace)
            memory_dir = workspace / "memory"
            memory_dir.mkdir(parents=True, exist_ok=True)
            store = MemoryStore(
                memory_dir, compaction_config=compaction_config if complete_history else None, for_dream=True,
                on_auto_compaction=partial(AuditLogger(org.db).log_memory_compaction,
                                           agent=dream.agent_name, reason="compaction (auto_trigger)"),
            )
            for learning in body.learnings:
                _memory_workspace_write(store, store.write_entry, MemoryItem(
                    id=store.next_id(),
                    slug=learning.slug,
                    title=learning.title,
                    topic=learning.topic,
                    body=learning.body if learning.body.endswith("\n") else learning.body + "\n",
                    source_task=dream_id,
                ), agent=dream.agent_name)
            if body.learnings:
                _memory_workspace_write(store, store.regenerate_index)

            for candidate in body.kb_candidates:
                org.db.insert_dream_kb_candidate(DreamKbCandidate(
                    dream_id=dream_id,
                    agent_name=dream.agent_name,
                    slug=candidate.slug,
                    title=candidate.title,
                    topic=candidate.topic,
                    rationale=candidate.rationale,
                    body_markdown=candidate.body_markdown,
                ))

            now = datetime.now(timezone.utc)
            transcript_path = _store(org).write_transcript(
                **transcript, founder_thread_id=founder_thread_id,
            )
            org.db.update_dream(
                dream_id,
                status=DreamStatus.COMPLETED,
                ended_at=now,
                summary=body.summary,
                transcript_path=str(transcript_path),
                new_learnings_count=len(body.learnings),
                kb_candidate_count=len(body.kb_candidates),
                founder_thread_id=founder_thread_id,
            )

            if founder_thread_id is not None:
                AuditLogger(org.db).log_dream_founder_thread_created(
                    dream_id, dream.agent_name, founder_thread_id=founder_thread_id,
                )
            AuditLogger(org.db).log_dream_completed(
                dream_id,
                dream.agent_name,
                new_learnings_count=len(body.learnings),
                kb_candidate_count=len(body.kb_candidates),
                founder_thread_id=founder_thread_id,
            )

        # Drain the whole admitted completion, not individual reflection writes.
        # All file/index/transcript work stays off-loop while db_lock is held.
        async def publish():
            # Only this request's batch may become visible on completion.
            await asyncio.to_thread(dream_proposals.save, preview, dream_id, batch)
            compose()
            await asyncio.to_thread(finish_completion)

        await _finish_consumer_write(publish())

    if founder_thread_id is not None:
        await _publish_thread_event(
            org, slug,
            thread_id=founder_thread_id, seq=founder_thread_seq,
            speaker=dream.agent_name, kind="message",
            preview=founder_thread_preview, status="open",
        )

    return {"dream_id": dream_id, "status": "completed", "founder_thread_id": founder_thread_id}


def _candidate_to_dict(candidate: DreamKbCandidate) -> dict:
    return {
        "id": candidate.id,
        "dream_id": candidate.dream_id,
        "agent_name": candidate.agent_name,
        "slug": candidate.slug,
        "title": candidate.title,
        "topic": candidate.topic,
        "rationale": candidate.rationale,
        "body_markdown": candidate.body_markdown,
        "status": candidate.status,
        "promoted_kb_slug": candidate.promoted_kb_slug,
        "created_at": candidate.created_at.isoformat(),
        "updated_at": candidate.updated_at.isoformat(),
    }


@router.post("/dreams/candidates/{candidate_id}/accept")
async def accept_candidate(slug: str, candidate_id: int, org: OrgDep) -> dict:
    from runtime.daemon.routes.kb import _kb_write
    from runtime.infrastructure.kb_store import KBEntry

    rows = org.db.list_dream_kb_candidates(candidate_id=candidate_id)
    if not rows:
        raise HTTPException(status_code=404, detail={"code": "candidate_not_found", "candidate_id": candidate_id})
    candidate = rows[0]

    if candidate.status == "promoted":
        return _candidate_to_dict(candidate)
    if candidate.status != "pending":
        raise HTTPException(
            status_code=400,
            detail={"code": "candidate_already_decided", "status": candidate.status},
        )

    entry = KBEntry(
        slug=candidate.slug,
        title=candidate.title,
        type="precedent",
        topic=candidate.topic,
        body=candidate.body_markdown,
        source_task=candidate.dream_id,
    )

    async with org.kb_lock:
        written = _kb_write(org, entry, agent=candidate.agent_name, force_new_sibling=False)

    org.db.update_dream_kb_candidate(
        candidate_id, status="promoted", promoted_kb_slug=written.slug,
    )
    updated = org.db.list_dream_kb_candidates(candidate_id=candidate_id)[0]
    return _candidate_to_dict(updated)


@router.post("/dreams/candidates/{candidate_id}/dismiss")
async def dismiss_candidate(slug: str, candidate_id: int, org: OrgDep) -> dict:
    rows = org.db.list_dream_kb_candidates(candidate_id=candidate_id)
    if not rows:
        raise HTTPException(status_code=404, detail={"code": "candidate_not_found", "candidate_id": candidate_id})
    candidate = rows[0]

    if candidate.status == "rejected":
        return _candidate_to_dict(candidate)
    if candidate.status == "promoted":
        raise HTTPException(
            status_code=400,
            detail={"code": "candidate_already_promoted", "status": candidate.status},
        )
    if candidate.status != "pending":
        raise HTTPException(
            status_code=400,
            detail={"code": "candidate_already_decided", "status": candidate.status},
        )

    org.db.update_dream_kb_candidate(candidate_id, status="rejected")
    updated = org.db.list_dream_kb_candidates(candidate_id=candidate_id)[0]
    return _candidate_to_dict(updated)


async def _review(request, org, owner, session_id, action, proposal_id=None):
    context = task_attributes._context(org, session_id)

    def checked():
        if (not context or context[2] != owner
                or task_attributes._session_reason(request, org, session_id, context)):
            raise HTTPException(403, detail={"code": "owner_session_required"})
        return dream_proposals.review(org, owner, action, proposal_id)

    result = await task_attributes._access(org, context, checked)
    return JSONResponse(result, headers={"Cache-Control": "no-store"})


_PROPOSALS = "/agents/{agent_name}/memory/proposals"


_OWNER_ERRORS = {403: {"description": "Current owner task session required"},
                 503: {"description": "Private proposal storage unavailable"}}
_ITEM_ERRORS = {**_OWNER_ERRORS, 404: {"description": "Unknown proposal"}}
_DECISION_ERRORS = {**_ITEM_ERRORS, 409: {"description": "Stale, protected or already decided"}}


@router.get(_PROPOSALS, responses=_OWNER_ERRORS)
async def list_proposals(slug: str, agent_name: str, session_id: str, org: OrgDep, request: Request):
    return await _review(request, org, agent_name, session_id, "list")


@router.get(_PROPOSALS + "/{proposal_id}", responses=_ITEM_ERRORS)
async def show_proposal(slug: str, agent_name: str, proposal_id: str, session_id: str,
                        org: OrgDep, request: Request):
    return await _review(request, org, agent_name, session_id, "show", proposal_id)


@router.post(_PROPOSALS + "/{proposal_id}/apply", responses=_DECISION_ERRORS)
async def apply_proposal(slug: str, agent_name: str, proposal_id: str, session_id: str,
                         org: OrgDep, request: Request):
    return await _review(request, org, agent_name, session_id, "apply", proposal_id)


@router.post(_PROPOSALS + "/{proposal_id}/dismiss", responses=_DECISION_ERRORS)
async def dismiss_proposal(slug: str, agent_name: str, proposal_id: str, session_id: str,
                           org: OrgDep, request: Request):
    return await _review(request, org, agent_name, session_id, "dismiss", proposal_id)
