"""Founder task discussion confirmation. The immutable link is also the receipt."""
from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import threading
import time
from time import monotonic
from typing import TYPE_CHECKING, Self

from fastapi import HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, model_validator

from runtime.daemon.task_discussion_reads import task_href
from runtime.daemon.thread_queue import ThreadJob
from runtime.identities.registry import FormerNameError, classify_message_addresses
from runtime.identities.schema import NamingError
from runtime.infrastructure.async_work import joined_thread
from runtime.infrastructure.database import Database
from runtime.infrastructure.db.task_discussions import resolve_task_discussions
from runtime.infrastructure.memory_collection import CensusReadUnavailable
from runtime.infrastructure.thread_archive import publish_thread_event
from runtime.infrastructure.thread_mentions import MessageAddresses, parse_mentions
from runtime.models import TaskRecord, ThreadMessageKind, ThreadRecord
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.active_authority_policy import (
    ActiveAuthorityPolicyError, assert_no_reserved_team_policy_header,
)
from runtime.orchestrator.org_config import OrgConfig, resolve_org_setting_threads
from runtime.orchestrator.prompt_loader import AgentParseError, list_agents, load_terminated_agent
from runtime.org_secrets.content import REFUSAL_CODE, refuse, snapshot_for
from runtime.org_secrets.matching import Snapshot
from runtime.org_secrets.names import SecretError

if TYPE_CHECKING:
    from runtime.daemon.org_state import OrgState

# A restart invalidates outstanding previews, never stored receipts. Keying also
# keeps the digest of withheld summary bytes out of the public response.
_PREVIEW_KEY = secrets.token_bytes(32)
_CLOCK_LOCK = threading.Lock()
_clock_offset = time.time() - monotonic()
_KEY = r"^[0-9]{10}\.[A-Za-z0-9_-]{16,96}$"
_TERMINAL = {"completed", "failed", "cancelled", "superseded"}
# Reject path separators and diagnostic markers even in an otherwise genuine
# report. Never redact a substring and present the remainder as the original.
_UNSHAREABLE = re.compile(
    r"[/\\]|\b(?:stdout|stderr|terminal_error|traceback|stack trace|agent session failed)\b"
    r"|^[ \t]*(?:\d{4}-\d\d-\d\d[ T]\d\d:\d\d|\d\d:\d\d:\d\d"
    r"|\[?(?:DEBUG|INFO|WARN(?:ING)?|ERROR|CRITICAL|FATAL)\b[:\]\s])"
    r"|\.log\b|\x60{3}",
    re.IGNORECASE | re.MULTILINE,
)


def _preview_time() -> float:
    """Track forward wall adjustments without rewinding this preview key's clock."""
    global _clock_offset
    with _CLOCK_LOCK:
        ticks = monotonic()
        _clock_offset = max(_clock_offset, time.time() - ticks)
        return ticks + _clock_offset


class NewDiscussionThread(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    subject: str
    agent_ids: list[str] = Field(min_length=1)


class ExistingDiscussionThread(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    thread_id: str = Field(pattern=r"^THR-[0-9]+$")


class DiscussionDraft(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    question: str
    new: NewDiscussionThread | None = None
    existing: ExistingDiscussionThread | None = None

    @model_validator(mode="after")
    def valid_draft(self) -> Self:
        if not self.question.strip() or (self.new is None) == (self.existing is None):
            raise ValueError("question_and_one_destination_required")
        if self.new:
            ids = self.new.agent_ids
            if not self.new.subject.strip() or len(ids) != len(set(ids)) or any(not i.strip() for i in ids):
                raise ValueError("invalid_destination")
        return self


class DiscussionCommit(DiscussionDraft):
    preview_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    request_key: str = Field(pattern=_KEY)


async def founder_only(request: Request, response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    if request.query_params or any(
        key.startswith("x-happyranch-") and any(part in key for part in ("session", "agent", "invocation"))
        for key in request.headers
    ):
        raise HTTPException(403, {"code": "human_only"})
    if await request.body():
        if request.method == "GET":
            raise HTTPException(403, {"code": "human_only"})
        data = await request.json()
        bindings = {"actor", "agent", "agent_id", "as_agent", "composer", "speaker", "task_id",
                    "session_id", "task_session", "invocation_id", "invocation_token"}
        if isinstance(data, dict) and bindings.intersection(data):
            raise HTTPException(403, {"code": "human_only"})


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _screen(snapshot: Snapshot, text: str | None) -> str | None:
    if not text or not text.strip() or _UNSHAREABLE.search(text):
        return None
    try:
        refuse(snapshot, text)
        assert_no_reserved_team_policy_header(text, source="discussion")
    except SecretError as exc:
        if exc.code != REFUSAL_CODE:
            raise
        return None
    except ActiveAuthorityPolicyError:
        return None
    return text


def _completion_summary(db: Database, root: TaskRecord) -> str | None:
    # Only a completed callback can supply an inline summary. A terminal
    # note alone may be an executor diagnostic or an earlier step's text.
    if root.status.value != "completed" or not root.assigned_agent or not root.note:
        return None
    row = db.execute(
        """SELECT session_id, status, output_summary, decision_json FROM task_results
           WHERE task_id=? AND agent=? ORDER BY id DESC LIMIT 1""",
        (root.id, root.assigned_agent),
    ).fetchone()
    if not row or row["status"] != "completed" or not row["session_id"]:
        return None
    if root.current_session_id and row["session_id"] != root.current_session_id:
        return None
    # run_step stores decision.summary in preference to output_summary.
    # Check that terminal projection, but only share the report field.
    summary = row["output_summary"]
    if not isinstance(summary, str):
        return None
    if row["decision_json"]:
        try:
            decision = json.loads(row["decision_json"])
        except (TypeError, ValueError):
            return None
        if not isinstance(decision, dict) or decision.get("action") != "done":
            return None
        if decision.get("summary"):
            if decision["summary"] != root.note:
                return None
            if root.current_session_id:
                return summary
    return summary if summary == root.note else None


def _card(slug: str, task: TaskRecord, snapshot: Snapshot) -> dict:
    line = next((s.strip() for s in task.brief.split("\n") if s.strip()), "")
    title = re.sub(r"^#+\s*", "", line)
    # Never expand a long, single-line brief into the discussion.
    label = _screen(snapshot, title) if len(title) <= 160 else None
    return {"task_id": task.id, "status": task.status.value, "label": label or task.id,
            "href": task_href(slug, task.id)}


def _retired_participants(db: Database, archived: set[str]) -> set[str]:
    # For a retained participant cleanup always resets at least one row. Its
    # audit commits with cleanup, before the route records successful termination.
    if not archived:
        return set()
    rows = db.execute(
        """SELECT json_extract(payload, '$.name') AS name FROM audit_log
           WHERE action IN ('thread_session_invalidated', 'agent_managed')
             AND json_valid(payload) AND json_extract(payload, '$.name') IN (SELECT value FROM json_each(?))
           GROUP BY task_id, agent, name
           HAVING min(id) FILTER (WHERE action='thread_session_invalidated'
                    AND json_extract(payload, '$.reason')='termination'
                    AND json_type(payload, '$.rows')='integer' AND json_extract(payload, '$.rows') > 0)
                < max(id) FILTER (WHERE action='agent_managed' AND json_extract(payload, '$.action')='terminate')""",
        (json.dumps(sorted(archived)),),
    )
    return {row["name"] for row in rows}


def _readers(audience: dict) -> list[str]:
    inactive = set(audience.get("inactive_agents", ()))
    return [agent for agent in audience["agents"] if agent not in inactive]


def _destination(db: Database, draft: DiscussionDraft, active: set[str],
                 archived: set[str]) -> tuple[dict, dict, int, str | None]:
    if draft.new:
        audience = dict(founder=True, agents=sorted(draft.new.agent_ids), guests=[], archived=False)
        destination = dict(kind="new", subject=draft.new.subject.strip(), thread_id=None)
        resumed = 0
    else:
        thread_id = draft.existing.thread_id
        thread = db.get_thread(thread_id)
        if thread is None:
            raise HTTPException(403, {"code": "destination_unavailable"})
        destination = dict(kind="existing", subject=thread.subject, thread_id=thread_id)
        audience = json.loads(db._task_thread_audience_json_uncommitted(thread_id))
        retired = _retired_participants(db, archived.intersection(audience["agents"]))
        if retired:
            audience["inactive_agents"] = sorted(retired)
        resumed = db.execute("SELECT max(id) FROM audit_log WHERE task_id=? AND action='thread_resumed'",
                             (thread_id,)).fetchone()[0] or 0
        if audience["archived"]:
            return destination, audience, resumed, "thread_archived"
        if db.execute(
            """SELECT 1 FROM thread_guests WHERE thread_id=? AND
               (state IS NOT 'ended' OR ended_at IS NULL OR ended_cause IS NULL
                OR invite_sha256 IS NOT NULL OR token_sha256 IS NOT NULL) LIMIT 1""", (thread_id,),
        ).fetchone():
            return destination, audience, resumed, "guest_audience"
    readers = set(_readers(audience))
    if not readers or not readers <= active:
        return destination, audience, resumed, "agent_unavailable"
    return destination, audience, resumed, None


def _preview(org: OrgState, selected: str, draft: DiscussionDraft, expires: int,
             active: set[str], archived: set[str], snapshot: Snapshot, addresses: MessageAddresses) -> dict:
    db = org.db
    association = resolve_task_discussions(db, [selected])[selected]
    if association.kind == "unavailable":
        raise HTTPException(503, {"code": "discussion_unavailable"})
    if association.thread_id:
        winner = {"code": "already_linked", "thread_id": association.thread_id, "root_id": association.root_id}
        if isinstance(draft, DiscussionCommit):
            raise HTTPException(409, winner)
        return dict(eligible=False, reason="already_linked", **winner)
    task = db.get_task(selected)
    root = db.get_task(association.root_id)
    destination, audience, resumed, reason = _destination(db, draft, active, archived)
    agents = audience["agents"]
    db.validate_thread_message(addresses)
    if not reason and not set(addresses.agents) <= set(_readers(audience)):
        if isinstance(draft, DiscussionCommit):
            raise HTTPException(409, {"code": "preview_changed"})
        raise HTTPException(422, {"code": "invalid_body_mention"})
    refuse(snapshot, draft.question, draft.new.subject if draft.new else None, destination["subject"])
    for value in (draft.question, destination["subject"]):
        assert_no_reserved_team_policy_header(value, source="discussion")
    finished = root.status.value in _TERMINAL
    summary = _completion_summary(db, root)
    safe = _screen(snapshot, summary)
    outcome = (dict(kind="inline", summary=safe, label=None if safe else "Summary not available")
               if finished else dict(kind="delayed", rule="final_status_and_link_if_unchanged_and_open"))
    preview = dict(
        eligible=reason is None, reason=reason, destination=destination, audience=audience,
        question=draft.question, selected=_card(org.slug, task, snapshot), root=_card(org.slug, root, snapshot),
        owner_absent=task.assigned_agent not in agents, owner_id=task.assigned_agent,
        warning={"kind": "permanent_whole_tree", "root_id": root.id, "later_internal_readers": True},
        outcome=outcome,
    )
    if reason:
        return preview
    path = [r[0] for r in db.execute(
        """WITH RECURSIVE lineage(id,parent) AS (
           SELECT id,parent_task_id FROM tasks WHERE id=? UNION ALL
           SELECT t.id,t.parent_task_id FROM tasks t JOIN lineage l ON t.id=l.parent LIMIT 200)
           SELECT id FROM lineage""", (selected,),
    )]
    command = draft.model_dump(include={"new", "existing", "question"})
    # A participant can leave and rejoin before confirmation. Bind the
    # existing membership rows in addition to the classified audience.
    membership = [tuple(r) for r in db.execute(
        "SELECT agent_name, added_at FROM thread_participants WHERE thread_id=? ORDER BY agent_name",
        (destination["thread_id"],),
    )] if draft.existing else []
    facts = [org.slug, command, path, preview, resumed, membership, root.note if finished else None,
             summary, expires,
             addresses.agents, addresses.founder_only]
    preview["expires_at"] = expires
    preview["preview_digest"] = hmac.digest(_PREVIEW_KEY, _canonical(facts).encode(), "sha256").hex()
    return preview


def _receipt(db: Database, selected: str, key: str, digest: str | None = None) -> dict | None:
    row = db.execute(
        """SELECT selected_task_id, root_task_id, thread_id, question_seq, question_message_id,
                  request_digest, state FROM task_thread_links WHERE request_key=?""", (key,),
    ).fetchone()
    if row is None:
        return None
    if row["selected_task_id"] != selected or (digest is not None and row["request_digest"] != digest):
        raise HTTPException(409, {"code": "request_key_conflict"})
    # Return the original decision even after the pending result settled.
    return dict(state="committed", selected_id=selected, root_id=row["root_task_id"],
                thread_id=row["thread_id"], seq=row["question_seq"], message_id=row["question_message_id"],
                delivery="inline" if row["state"] == "inline" else "pending")


def _insert(db: Database, conn: sqlite3.Connection, selected: str, body: DiscussionCommit, digest: str,
            preview: dict, addresses: MessageAddresses) -> tuple[dict, list[str]]:
    destination = preview["destination"]
    thread_id = destination["thread_id"]
    agents = _readers(preview["audience"])
    if body.new:
        thread_id = db.next_thread_id()
        cap = resolve_org_setting_threads(db, code_default=OrgConfig())["default_turn_cap"]
        db._insert_thread_uncommitted(ThreadRecord(id=thread_id, subject=destination["subject"], turn_cap=cap))
        for agent in agents:
            if not db._add_thread_participant_uncommitted(thread_id, agent, added_by="founder"):
                raise HTTPException(409, {"code": "preview_changed"})
        db.insert_audit_log_uncommitted(
            task_id=thread_id, agent="founder", action="thread_started",
            payload=dict(subject=destination["subject"], initial_recipients=agents, forwarded_from_id=None,
                         composed_by="founder", composed_from_task_id=None, composed_from_dream_id=None),
        )
    seq, arrivals = db.record_conversational_arrival_in(
        conn, thread_id=thread_id, speaker="founder", kind=ThreadMessageKind.MESSAGE,
        body_markdown=body.question, recipients=agents, _addresses=addresses,
    )
    db._increment_thread_turns_used_uncommitted(thread_id)
    db.insert_audit_log_uncommitted(task_id=thread_id, agent="founder", action="thread_message_sent",
                                    payload=dict(seq=seq, kind="message"))
    card = {k: preview[k] for k in ("selected", "root", "outcome")}
    root = card["root"]
    db._insert_task_thread_link_uncommitted(
        root_task_id=root["task_id"], selected_task_id=selected, thread_id=thread_id, question_seq=seq,
        audience_json=json.dumps(preview["audience"], sort_keys=True, separators=(",", ":")),
        card_json=_canonical(card), request_key=body.request_key, request_digest=digest,
        preview_digest=body.preview_digest,
        terminal_status=root["status"] if card["outcome"]["kind"] == "inline" else None,
    )
    receipt = _receipt(db, selected, body.request_key, digest)
    db.insert_audit_log_uncommitted(
        task_id=root["task_id"], agent="founder", action="task_discussion_linked",
        payload=dict(thread_id=thread_id, selected_task_id=selected, message_id=receipt["message_id"]),
    )
    return receipt, [a.invocation_token for a in arrivals if a.invocation_token is not None]


def _run(org: OrgState, selected: str, body: DiscussionDraft | str) -> tuple[dict, list[str] | None]:
    db = org.db
    if not re.fullmatch(r"TASK-[0-9]+", selected):
        raise HTTPException(422, {"code": "invalid_task_id"})
    if isinstance(body, str):
        if not re.fullmatch(_KEY, body):
            raise HTTPException(422, {"code": "invalid_request_key"})
        # Serialize absence against an original request still in flight.
        with db.shared_artifact_transaction():
            receipt = _receipt(db, selected, body)
            if receipt:
                return receipt, None
            return {"state": "absent" if _preview_time() >= int(body[:10]) else "uncertain"}, None

    commit = isinstance(body, DiscussionCommit)
    if commit:
        digest = hashlib.sha256(_canonical([org.slug, selected, body.model_dump()]).encode()).hexdigest()
        # A durable replay needs neither live roster nor fresh content admission.
        prior = _receipt(db, selected, body.request_key, digest)
        if prior:
            return prior, None

    # Filesystem and namespace capture precede the shared connection lock.
    # teams_lock spans capture through publication to serialize retirement.
    paths = OrgPaths(root=org.root)
    defined = {agent.name for agent in list_agents(paths)}
    active = {name for name in defined if name != "founder" and (org.root / "workspaces" / name).is_dir()}
    archived = set()
    if body.existing:
        # Only read files for this destination. The snapshot below checks the
        # actual membership again, so an unseen missing ID stays unresolved.
        thread_id = body.existing.thread_id
        with db._memory_collection_read_budget():
            names = db.list_thread_participant_names_for_threads([thread_id])[thread_id]
        for name in set(names) - defined - {"founder"}:
            if not re.fullmatch(r"[a-z0-9_]{1,64}", name):
                continue
            try:
                if load_terminated_agent(paths, name) is not None:
                    archived.add(name)
            except AgentParseError:
                continue
    snapshot = snapshot_for(org.root)
    subjects, proof = classify_message_addresses(org, parse_mentions(body.question))
    if any(s is None or (s.kind == "agent" and s.lifecycle != "active") for s in subjects):
        raise HTTPException(409 if commit else 422, {"code": "preview_changed" if commit else "invalid_body_mention"})
    addresses = MessageAddresses(
        tuple(dict.fromkeys(s.canonical_id for s in subjects if s.kind == "agent")),
        bool(subjects) and all(s.kind == "founder" for s in subjects), proof,
        founder_addressed=any(s.kind == "founder" for s in subjects),
    )
    if not commit:
        with db._memory_collection_read_budget(), db.coherent_read_view():
            return _preview(org, selected, body, int(_preview_time()) + 300, active, archived, snapshot, addresses), None

    expires = int(body.request_key[:10])
    # Reuse thread composition's synchronous BEGIN IMMEDIATE owner. No
    # attachment operations or filesystem work inside the transaction.
    with db.shared_artifact_transaction() as conn:
        prior = _receipt(db, selected, body.request_key, digest)
        if prior:
            return prior, None
        with db._memory_collection_read_budget():
            preview = _preview(org, selected, body, expires, active, archived, snapshot, addresses)
        if _preview_time() >= expires or not hmac.compare_digest(preview.get("preview_digest", ""), body.preview_digest):
            raise HTTPException(409, {"code": "preview_changed"})
        return _insert(db, conn, selected, body, digest, preview, addresses)


async def discuss(org: OrgState, selected: str, body: DiscussionDraft | str) -> dict:
    result: dict = {}
    tokens: list[str] | None = None

    def execute() -> None:
        nonlocal result, tokens
        result, tokens = _run(org, selected, body)

    try:
        async with org.teams_lock, org.db_lock:
            await joined_thread(execute)
    except FormerNameError as exc:
        raise HTTPException(409, {"code": exc.code, **exc.details}) from exc
    except NamingError as exc:
        if exc.code != "naming_classification_changed":
            raise HTTPException(503, {"code": "discussion_unavailable"}) from exc
        if isinstance(body, DiscussionCommit):
            raise HTTPException(409, {"code": "preview_changed"}) from exc
        raise HTTPException(422, {"code": "invalid_body_mention"}) from exc
    except ActiveAuthorityPolicyError as exc:
        raise HTTPException(422, {"code": "reserved_content"}) from exc
    except (CensusReadUnavailable, sqlite3.Error, OSError, ValueError) as exc:
        raise HTTPException(503, {"code": "discussion_unavailable"}) from exc
    finally:
        # joined_thread waits for a cancelled request's writer before raising.
        # A committed question still owns its native wakes after disconnect.
        if tokens is not None:
            for token in tokens:
                await org.thread_queue.put(ThreadJob(org_slug=org.slug, invocation_token=token))
            await publish_thread_event(org, org.slug, thread_id=result["thread_id"], seq=result["seq"],
                                       speaker="founder", kind="message", preview=body.question)
    return result
