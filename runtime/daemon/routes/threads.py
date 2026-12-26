"""Thread endpoints — email-style multi-agent workchannel."""
from __future__ import annotations

import asyncio
from runtime.infrastructure.async_work import joined_thread
import hashlib
import json as _json
import mimetypes
from collections import OrderedDict
from dataclasses import dataclass, field
from time import monotonic
from uuid import uuid4
from contextvars import ContextVar
from functools import wraps
from collections.abc import Awaitable, Callable

from runtime.infrastructure.attachment_allocation_gauge import allocation_domain, gauge, AllocationLease
import sqlite3

from runtime.org_secrets.content import admit, admit_async, fields, refuse
from datetime import datetime, timezone
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from runtime.daemon.auth import require_token, _require_human
from runtime.daemon.content_disposition import attachment_content_disposition
from runtime.daemon.routes._doctrine import SELF_DISPATCH_HINT
from runtime.daemon.routes._org_dep import OrgDep, OrgStreamDep, _stream_org_events, _stream_org_reader
from runtime.daemon.routes.identities import require_naming_generation
from runtime.daemon.runner import enqueue_task
from runtime.daemon.state import DaemonState
from runtime.daemon.task_discussion_reads import message_cards, task_href, thread_tasks
from runtime.daemon.thread_queue import ThreadJob
from runtime.infrastructure.db.tasks import TaskThreadOriginUnavailable
from runtime.infrastructure.db.task_attributes import AttributeStoreError
from runtime.task_attributes import AttributeValidationError
from runtime.task_attribute_admission import validate_initial_attributes, write_initial_attributes_uncommitted
from runtime.infrastructure.db.threads import ThreadForwardRefused, ThreadResolutionError
from runtime.infrastructure.db.thread_guests import ThreadGuestError
from runtime.infrastructure.memory_collection import CensusReadUnavailable
from runtime.infrastructure.audit_logger import AuditLogger
from runtime.infrastructure.artifact_store import ArtifactStore, InvalidArtifactName
from runtime.infrastructure.thread_scoped_attachment_store import MAX_THREAD_ATTACHMENT_BYTES
from runtime.infrastructure.thread_archive import (
    finish_thread_archive, maybe_auto_archive_thread,
    publish_thread_event as _publish_thread_event,
)
from runtime.models import (
    ResponderStatusEntry,
    TaskRecord,
    TaskStatus,
    ThreadAttachment,
    ThreadInvocationPurpose,
    ThreadInvocationStatus,
    ThreadMessageKind,
    ThreadRecord,
    ThreadStatus,
)
from runtime.orchestrator import prompt_loader
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.org_config import OrgConfig, resolve_org_setting_threads
from runtime.reply_delivery import reply_failure_category
from runtime.identities.registry import classify_message_addresses
from runtime.identities.naming_v2 import valid_agent_label
from runtime.identities.schema import NamingError
from runtime.infrastructure.thread_mentions import MessageAddresses, parse_mentions, scan_message_mentions

from runtime.orchestrator.run_step import (
    _capture_root_worktree_transition, _RootWorktreeTransitions, _root_worktree_batch, _await_root_worktree_batch,
)

from runtime.daemon.routes.artifacts import artifact_error_boundary, artifact_service

router = APIRouter(dependencies=[require_token(), Depends(artifact_error_boundary)])

# Special routing literal for addressing the founder. NOT a real agent name —
# it never appears in `thread_participants`, never receives a ThreadInvocation,
# and is permitted only in `recipients` on agent-initiated composes.
# Routes via the inbox UI instead.
FOUNDER_LITERAL = "@founder"
MAX_THREAD_ATTACHMENTS = 5


def _naming_http_error(exc: NamingError) -> HTTPException:
    code = exc.code
    status = {'former_name': 409, 'naming_classification_changed': 409, 'ambiguous_body_mention': 422}.get(code, 503)
    return HTTPException(status_code=status, detail={'code': code, **getattr(exc, 'details', {})})


def _text_delivery_addresses(
    org: Any, text: str, *, raw_recipients: list[str], participants: list[str], speaker: str,
) -> tuple[list[str], MessageAddresses]:
    """Freeze ordered human targets and one server-derived body audience."""
    import re

    mentions = scan_message_mentions(text)
    to = [address.removeprefix("@") for address in raw_recipients]
    checked_to = [valid_agent_label(address) or re.fullmatch(r"[A-Za-z0-9_]{1,64}", address)
                  for address in to]
    addresses = [address if valid else "" for address, valid in zip(to, checked_to)]
    addresses.extend(mention.address if not mention.invalid else "" for mention in mentions)
    # Invalid syntax is still retained for error reporting, but cannot acquire
    # a claim by folding or by looking like a substring of another address.
    read_addresses = [address for address in addresses if address]
    try:
        subjects, proof = classify_message_addresses(
            org, read_addresses, enhanced=True,
            longer=tuple(dict.fromkeys(span for mention in mentions for span in mention.longer)),
        )
    except NamingError as exc:
        raise _naming_http_error(exc) from exc
    ordered = iter(subjects)
    results = [next(ordered) if address else None for address in addresses]
    recipients = []
    for raw, subject in zip(raw_recipients, results):
        if subject is None or (subject.kind == "agent" and subject.lifecycle != "active"):
            raise HTTPException(404, detail={"code": "unknown_agent", "agent": raw})
        recipients.append(FOUNDER_LITERAL if subject.kind == "founder" else subject.canonical_id)

    roster = set(recipients if raw_recipients else participants)
    found = False
    founder_only = bool(mentions)
    agents = []
    for mention, subject in zip(mentions, results[len(to):]):
        if not mention.invalid and subject is not None and subject.kind == "founder":
            found = True
            continue
        founder_only = False
        eligible = (not mention.invalid and subject is not None and subject.lifecycle == "active"
                    and subject.canonical_id in roster and subject.canonical_id != speaker)
        if eligible:
            agents.append(subject.canonical_id)
        elif mention.bracketed or mention.invalid or speaker == "founder":
            raise HTTPException(422, detail={"code": "invalid_body_mention", "address": mention.address})
    return list(dict.fromkeys(recipients)), MessageAddresses(
        tuple(dict.fromkeys(agents)), founder_only, proof, founder_addressed=found,
    )


def _verify_address_proof(org: Any, addresses: MessageAddresses) -> None:
    if (addresses.naming_rows is not None or addresses.naming_digest is not None) and org.naming_readiness != "ready":
        raise HTTPException(503, detail={"code": "naming_unavailable"})
    try:
        org.db.validate_thread_message(addresses)
    except NamingError as exc:
        raise _naming_http_error(exc) from exc


def _validate_text_delivery(org: Any, addresses: MessageAddresses, recipients: list[str]) -> None:
    _verify_address_proof(org, addresses)
    for name in recipients:
        if name == FOUNDER_LITERAL:
            continue
        if (prompt_loader.load_agent(OrgPaths(org.root), name) is None
                or not (org.root / "workspaces" / name).is_dir()):
            raise HTTPException(409, detail={"code": "naming_classification_changed"})


def _validate_message_addresses(
    org: Any, body_markdown: str | None, *, founder_recipients: list[str] | None = None,
) -> None:
    """Action-boundary admission before effects, outside the Database RLock.

    Agent writers retain native compatibility. Only the existing Founder
    callers supply their current/prospective participant roster.
    """
    try:
        if founder_recipients is None:
            addresses = org.db.prepare_thread_message(body_markdown)
        else:
            from difflib import get_close_matches
            tokens = parse_mentions(body_markdown)
            subjects, proof = classify_message_addresses(org, tokens)
            addresses = MessageAddresses(
                tuple(dict.fromkeys(subject.canonical_id for subject in subjects
                                    if subject is not None and subject.kind == 'agent'
                                    and subject.lifecycle == 'active')),
                bool(subjects) and all(subject is not None and subject.kind == 'founder' for subject in subjects),
                proof,
            )
            roster = set(founder_recipients) - {FOUNDER_LITERAL, "founder"}
            invalid = [(token, subject) for token, subject in zip(tokens, subjects)
                       if subject is None or (subject.kind == 'agent' and (
                           subject.lifecycle != 'active' or subject.canonical_id not in roster))]
            if invalid:
                # Canonical roster reads retain the ID-only outage path. Never
                # infer identity from spelling, and suggest only eligible agents.
                eligible, _ = classify_message_addresses(org, sorted(roster))
                choices = {value for subject in eligible if subject is not None
                           and subject.kind == 'agent' and subject.lifecycle == 'active'
                           for value in (subject.canonical_id, subject.current_label) if value}
                token, subject = invalid[0]
                raise HTTPException(status_code=422, detail={
                    'code': 'invalid_body_mention', 'address': token,
                    'reason': 'unknown_identity' if subject is None else 'not_participant',
                    'suggestions': get_close_matches(token, sorted(choices), n=3, cutoff=0.4),
                    'guidance': 'Use an eligible current participant name or permanent ID; '
                                'select a recipient in To before mentioning them.',
                })
        org.db.validate_thread_message(addresses)
    except NamingError as exc:
        raise _naming_http_error(exc) from exc


def _resolve_message_recipients(org: Any, recipients: list[str], body_markdown: str | None) -> list[str]:
    """Resolve human recipient data only; actor/session fields never enter."""
    tokens = [name[1:] if name.startswith('@') else name for name in recipients]
    try:
        # Former tokens anywhere refuse the WHOLE input before unknown-target
        # diagnostics or creation. Message grammar stays the shipping parser.
        subjects, _proof = classify_message_addresses(org, tokens + parse_mentions(body_markdown))
    except NamingError as exc:
        raise _naming_http_error(exc) from exc
    resolved = []
    for address, subject in zip(recipients, subjects):
        if subject is None or (subject.kind == 'agent' and subject.lifecycle != 'active'):
            raise HTTPException(status_code=404, detail={'code': 'unknown_agent', 'agent': address})
        name = FOUNDER_LITERAL if subject.kind == 'founder' else subject.canonical_id
        if name != FOUNDER_LITERAL and not (org.root / 'workspaces' / name).exists():
            raise HTTPException(status_code=404, detail={'code': 'unknown_agent', 'agent': address})
        if name not in resolved:
            resolved.append(name)
    return resolved


def _create_agent_thread_locked(
    org,
    *,
    composer: str,
    subject: str,
    body_text: str | None,
    recipients: list[str],
    turn_cap: int,
    attachments: list[ThreadAttachment] | None = None,
    composed_from_task_id: str | None = None,
    composed_from_dream_id: str | None = None,
    guard_source: str | None = None,
) -> tuple[str, int, list[str], list[str]]:
    """DB-write core of an agent-initiated compose. Caller MUST hold org.db_lock.

    Inserts the thread, adds the composer plus every non-@founder recipient as a
    participant, appends the opening message, increments turns, emits
    thread_started + thread_message_sent audit rows, and mints REPLY invocations
    for every addressed agent (recipients minus @founder minus the composer).

    Returns (thread_id, seq, tokens_to_enqueue, addressed_agents). The caller
    enqueues the tokens and publishes the thread event after releasing the lock.

    Extracted so non-HTTP callers (e.g. dream completion creating a founder-only
    thread) reuse the exact participant/turn/audit semantics without going
    through the authenticated compose route.
    """
    # This is also the actual non-HTTP dream compose boundary. All address
    # classification occurs before even thread-ID allocation, without awaits.
    recipients = _resolve_message_recipients(org, recipients, body_text)
    _validate_message_addresses(org, body_text)
    seen: set[str] = set()
    deduped: list[str] = []
    for name in recipients:
        if name in seen:
            continue
        seen.add(name)
        deduped.append(name)
    addressed_agents = [
        name for name in deduped if name != FOUNDER_LITERAL and name != composer
    ]

    admit(org.root, subject, body_text, [fields(a, 'display_name', 'content_type') for a in attachments or []])
    thread_id = org.db.next_thread_id()
    org.db.insert_thread(ThreadRecord(
        id=thread_id, subject=subject, turn_cap=turn_cap,
        composed_by=composer,
        composed_from_task_id=composed_from_task_id,
        composed_from_dream_id=composed_from_dream_id,
    ), guard_source=guard_source)
    # Composer + every recipient become participants. @founder is NOT a row
    # (spec §3.3); skip it. The composer is added once explicitly; the loop
    # skips them if they're also in recipients to avoid a duplicate insert.
    org.db.add_thread_participant(thread_id, composer, added_by=composer)
    for name in deduped:
        if name == FOUNDER_LITERAL or name == composer:
            continue
        org.db.add_thread_participant(thread_id, name, added_by=composer)

    seq, arrivals = org.db.record_conversational_arrival(
        thread_id=thread_id, speaker=composer,
        kind=ThreadMessageKind.MESSAGE,
        body_markdown=body_text,
        attachments=attachments or [],
        recipients=addressed_agents,
    )
    org.db.increment_thread_turns_used(thread_id, by=1)
    AuditLogger(org.db).log_thread_started(
        thread_id,
        subject=subject,
        initial_recipients=deduped,
        forwarded_from_id=None,
        composed_by=composer,
        composed_from_task_id=composed_from_task_id,
        composed_from_dream_id=composed_from_dream_id,
    )
    AuditLogger(org.db).log_thread_message_sent(
        thread_id, seq=seq, speaker=composer, kind="message",
        attachment_names=[a.artifact_name for a in (attachments or [])],
    )
    tokens_to_enqueue: list[str] = [
        a.invocation_token for a in arrivals if a.invocation_token is not None
    ]
    # Slice B: report the ACTUAL wake set (mention-narrowed when the thread
    # setting is enabled and valid mentions exist), not the broadcast set.
    return thread_id, seq, tokens_to_enqueue, [a.agent_name for a in arrivals]


class AttachmentRefBody(BaseModel):
    generation: int | None = None
    artifact_name: str = ""
    display_name: str | None = None
    content_type: str | None = None
    # Thread-scoped attachment id (TASK-1616). Mutually exclusive with artifact_name.
    attachment_id: str | None = None


class FileCommit(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True, hide_input_in_errors=True)
    version: Literal[1]
    send_id: str
    operation_ids: list[str] = Field(min_length=1, max_length=5)

    @field_validator('version', mode='before')
    @classmethod
    def exact_version(cls, value: Any) -> Any:
        if type(value) is not int:
            raise ValueError('invalid_request')
        return value

    @field_validator('send_id', 'operation_ids')
    @classmethod
    def exact_ids(cls, value: Any) -> Any:
        from uuid import UUID
        items = value if isinstance(value, list) else [value]
        if len(set(items)) != len(items) or any(str(UUID(item)) != item for item in items):
            raise ValueError('invalid_request')
        return value


class SendError(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    code: str
    max_bytes: int | None
    retryable: bool


class SendContentRefusal(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    code: Literal['org_secret_content_refused']
    message: str


class MessageOperationStatus(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    version: Literal[1]
    send_id: str
    state: Literal['not_started','checking','committing','committed','failed','held']
    thread_id: str | None
    message_seq: int | None
    error: SendError | SendContentRefusal | None


class ComposeBody(BaseModel):
    subject: str
    recipients: list[str]
    body_markdown: str = ""
    attachments: list[AttachmentRefBody] = Field(default_factory=list)
    forwarded_from_id: str | None = None
    forwarded_from_kind: str | None = None  # 'thread'
    file_commit: FileCommit | None = None


class NamingComposeBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    subject: str
    recipients: list[str]
    body_markdown: str = ""
    attachments: list[AttachmentRefBody] = Field(default_factory=list)
    forwarded_from_id: str | None = None
    forwarded_from_kind: str | None = None
    file_commit: FileCommit | None = None


class ComposeAsAgentBody(BaseModel):
    # An otherwise ignored extra must not turn a declared forward into a copy.
    # Keep it out of stored attribution and the existing file receipt format.
    guard_source: str | None = Field(default=None, validation_alias="forwarded_from_id", exclude=True)

    @field_validator("guard_source", mode="before")
    @classmethod
    def _declared_source(cls, value: Any) -> str | None:
        return value if isinstance(value, str) else None

    composer: str
    subject: str
    recipients: list[str]
    body_markdown: str = ""
    attachments: list[AttachmentRefBody] = Field(default_factory=list)
    task_id: str | None = None
    session_id: str | None = None
    file_commit: FileCommit | None = None


@dataclass
class _TaskComposeComparison:
    generation: str
    expires: float
    mode: str
    binding_digest: str
    digest: str
    recipients: tuple[str, ...]
    addresses: MessageAddresses
    draft_id: str | None = None
    send_id: str | None = None
    operations: set[str] = field(default_factory=set)


@dataclass
class _FounderFileComparison:
    generation: str
    expires: float
    digest: str
    thread_id: str | None
    audience: tuple[str, ...]
    addresses: MessageAddresses
    refs: set[tuple[str | None, int | str]]
    draft_id: str | None = None
    operations: set[str] = field(default_factory=set)
    ready_commit: FileCommit | None = None
    uploading: bool = False
    multipart: Literal["private", "shared"] | None = None


# Retain only bounded, short-lived comparison facts. Native task proof is
# revalidated by the handler; the comparison header confers no authority.
_naming_comparisons: OrderedDict[str, _TaskComposeComparison | _FounderFileComparison] = OrderedDict()
_NAMING_COMPARISON_HEADER = "X-HappyRanch-Naming-Comparison"
_NAMING_COMPARISON_LIMIT = 256
_NAMING_COMPARISON_SECONDS = 120


def _save_naming_comparison(comparison: _TaskComposeComparison | _FounderFileComparison) -> str:
    now = monotonic()
    while _naming_comparisons and (
        len(_naming_comparisons) >= _NAMING_COMPARISON_LIMIT
        or next(iter(_naming_comparisons.values())).expires <= now
    ):
        _naming_comparisons.popitem(last=False)
    key = str(uuid4())
    _naming_comparisons[key] = comparison
    return key


def _naming_comparison(request: Request, generation: str, expected_type):
    headers = request.headers.getlist(_NAMING_COMPARISON_HEADER)
    comparison = _naming_comparisons.get(headers[0]) if len(headers) == 1 else None
    if not isinstance(comparison, expected_type) or comparison.generation != generation or comparison.expires <= monotonic():
        raise HTTPException(409, detail={"code": "naming_comparison_required"})
    return headers[0], comparison


def _naming_body_wire(model: type[BaseModel], *, multipart: bool = False) -> dict:
    schema = model.model_json_schema()
    definitions = schema.pop("$defs", {})

    def inline(value):
        if isinstance(value, dict):
            if "$ref" in value:
                return inline(definitions[value["$ref"].rsplit("/", 1)[1]])
            return {key: inline(item) for key, item in value.items()}
        if isinstance(value, list):
            return [inline(item) for item in value]
        return value

    content = {"application/json": {"schema": inline(schema)}}
    if multipart:
        content["multipart/form-data"] = {"schema": {
            "type": "object", "required": ["body"],
            "properties": {
                "body": {"type": "string", "contentMediaType": "application/json"},
                "files": {"type": "array", "maxItems": MAX_THREAD_ATTACHMENTS,
                          "items": {"type": "string", "format": "binary"}},
            },
        }}
    return {"requestBody": {"required": True, "content": content}}


def _founder_reference_set(refs: list[AttachmentRefBody]) -> set[tuple[str | None, int | str]]:
    result: set[tuple[str | None, int | str]] = set()
    if len(refs) > MAX_THREAD_ATTACHMENTS:
        raise HTTPException(422, detail={"code": "too_many_attachments", "max": MAX_THREAD_ATTACHMENTS})
    for ref in refs:
        if (ref.attachment_id and len(ref.attachment_id) <= 200
                and not ref.artifact_name and ref.generation is None):
            result.add((None, ref.attachment_id))
        elif (ref.artifact_name and len(ref.artifact_name) <= 200 and not ref.attachment_id
              and type(ref.generation) is int and ref.generation > 0):
            result.add((ref.artifact_name, ref.generation))
        else:
            raise HTTPException(422, detail={"code": "invalid_request"})
    if len(result) != len(refs):
        raise HTTPException(422, detail={"code": "duplicate_attachment"})
    return result


def _founder_file_digest(body) -> str:
    return hashlib.sha256(
        _json.dumps(body.model_dump(exclude={"attachments", "file_commit"}, mode="json"), sort_keys=True).encode(),
    ).hexdigest()


def _screen_legacy_file_mentions(body_markdown: str | None) -> None:
    # The historical parser cannot carry enhanced intent or prove the absence
    # of a longer claim. Require a comparison before preparing any files.
    if any(m.needs_compatible_receiver for m in scan_message_mentions(body_markdown)):
        raise HTTPException(409, detail={"code": "naming_comparison_required"})


def _validate_founder_file_comparison(org, comparison: _FounderFileComparison) -> None:
    if comparison.expires <= monotonic():
        raise HTTPException(409, detail={"code": "naming_comparison_required"})
    if comparison.thread_id is not None:
        thread = org.db.get_thread(comparison.thread_id)
        audience = tuple(p.agent_name for p in org.db.list_thread_participants(comparison.thread_id))
        if thread is None or thread.status is not ThreadStatus.OPEN or audience != comparison.audience:
            raise HTTPException(409, detail={"code": "naming_classification_changed"})
    # New To targets must all be available. A follow-up freezes the entire
    # roster above, including retired participants with prior obligations.
    targets = comparison.audience if comparison.thread_id is None else comparison.addresses.agents
    _validate_text_delivery(org, comparison.addresses, list(targets))


def _take_founder_file_comparison(org, request, generation, body, thread_id=None) -> _FounderFileComparison:
    key, comparison = _naming_comparison(request, generation, _FounderFileComparison)
    if (comparison.uploading or comparison.multipart or comparison.thread_id != thread_id
            or comparison.digest != _founder_file_digest(body)
            or comparison.ready_commit != body.file_commit
            or comparison.refs != _founder_reference_set(body.attachments)):
        raise HTTPException(409, detail={"code": "naming_classification_changed"})
    _validate_founder_file_comparison(org, comparison)
    del _naming_comparisons[key]
    return comparison


def _founder_ready_sources(org, generation, comparison: _FounderFileComparison, sources: dict[str, str]) -> None:
    commit = comparison.ready_commit
    if sources and (commit is None or not sources.keys() <= set(commit.operation_ids)):
        raise HTTPException(422, detail={"code": "invalid_request"})
    for operation_id, key in sources.items():
        original = _naming_comparisons.get(key)
        if (not isinstance(original, _FounderFileComparison) or original.generation != generation
                or operation_id not in original.operations or original.digest != comparison.digest
                or original.thread_id != comparison.thread_id or original.draft_id != comparison.draft_id
                or original.audience != comparison.audience or original.addresses != comparison.addresses):
            raise HTTPException(409, detail={"code": "naming_classification_changed"})
        _validate_founder_file_comparison(org, original)
        comparison.addresses = original.addresses
        comparison.expires = min(comparison.expires, original.expires)


class _FounderNamingFilePreflight(BaseModel):
    model_config = ConfigDict(extra="forbid")
    draft_id: str | None = Field(default=None, max_length=36)
    sources: dict[str, str] = Field(default_factory=dict, max_length=MAX_THREAD_ATTACHMENTS)


class _FounderComposeFilePreflight(NamingComposeBody, _FounderNamingFilePreflight):
    multipart: Literal["private", "shared"] | None = None


def _task_compose_binding_digest(composer: str, task_id: str, session_id: str) -> str:
    return hashlib.sha256(_json.dumps([composer, task_id, session_id]).encode()).hexdigest()


def _task_compose_digest(body: ComposeAsAgentBody, *, fresh_ready: bool = False) -> str:
    encoded = _json.dumps(
        [body.model_dump(mode="json", exclude={"file_commit"} if fresh_ready else None), body.guard_source],
        sort_keys=True, separators=(",", ":"),
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


async def _read_naming_task_compose(request: Request) -> ComposeAsAgentBody:
    if "multipart/form-data" in request.headers.get("content-type", ""):
        raise HTTPException(422, detail={"code": "naming_text_only"})
    try:
        body = ComposeAsAgentBody.model_validate(await request.json())
    except (TypeError, ValueError) as exc:
        raise HTTPException(422, detail={"code": "invalid_request"}) from exc
    return body


def _validate_display_name(name: str) -> None:
    if not name or len(name) > 200:
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_attachment_display_name"},
        )
    if "/" in name or "\\" in name or any(ord(ch) < 32 for ch in name):
        raise HTTPException(
            status_code=422,
            detail={"code": "invalid_attachment_display_name"},
        )


def _normalize_content_type(content_type: str | None, artifact_name: str) -> str | None:
    if content_type is None or not content_type.strip():
        return mimetypes.guess_type(artifact_name)[0]
    normalized = content_type.strip()
    if len(normalized) > 200 or any(ord(ch) < 32 for ch in normalized):
        raise HTTPException(
            status_code=422,
            detail={
                "code": "invalid_attachment_content_type",
            },
        )
    return normalized


def _attachments_preview(attachments: list[ThreadAttachment]) -> str:
    if not attachments:
        return ""
    names = ", ".join(a.display_name for a in attachments[:3])
    suffix = "" if len(attachments) <= 3 else f" +{len(attachments) - 3} more"
    file_word = "file" if len(attachments) == 1 else "files"
    return f"Attached {len(attachments)} {file_word}: {names}{suffix}"


class _AttachmentReferenceReader(ArtifactStore):
    """Borrow shipping path/name validation without creating a store.

    Attachment-reference preview is read-only, including a missing root;
    callbacks keep their original auth validation order before admission.
    """
    def __init__(self, root: Path) -> None:
        self._root = root


async def _admit_message(
    org: Any, body_text: str | None, refs: list | None = None, *,
    subject: str | None = None, thread_id: str | None = None,
    uploads: list[tuple[str, bytes, str | None]] | None = None,
) -> None:
    """Select every new message copy without artifact lookup or allocation.

    Shared lookup may discover/expire metadata. Read original bytes and private
    attachment metadata before that owner is allowed to perform any effect.
    """
    for ref in refs or []:
        if ref.display_name is not None:
            _validate_display_name(ref.display_name.strip())
        _normalize_content_type(ref.content_type, '')
    await _legacy_admit(org.root, subject, body_text,
                      [fields(ref, 'display_name', 'content_type') for ref in refs or []],
                      uploads)
    shared = _AttachmentReferenceReader(OrgPaths(org.root).artifacts_dir)
    for ref in refs or []:
        attachment_id = getattr(ref, 'attachment_id', None)
        if attachment_id and thread_id:
            row = org.db.get_thread_scoped_attachment(thread_id, attachment_id)
            if row is None:
                raise HTTPException(404, detail={'code': 'thread_attachment_not_found'})
            path = OrgPaths(org.root).threads_dir / thread_id / 'attachments' / attachment_id
            if not path.resolve().is_relative_to(OrgPaths(org.root).threads_dir.resolve()):
                raise HTTPException(400, detail={'code': 'invalid_attachment_ref'})
            await _legacy_admit(org.root, row.display_name, row.content_type)
            display_name = ref.display_name.strip() if ref.display_name else row.display_name
        else:
            name = getattr(ref, 'artifact_name', '')
            try:
                path = shared.path_for(name.strip())
            except InvalidArtifactName:
                raise HTTPException(400, detail={'code': 'invalid_artifact_name'}) from None
            display_name = ref.display_name.strip() if ref.display_name is not None else name.strip()
        normalized_type = _normalize_content_type(ref.content_type, display_name)
        await _legacy_admit(org.root, display_name, normalized_type)
        with gauge.lease() as allocation:
            try:
                with path.open('rb') as stream:
                    content = stream.read(MAX_THREAD_ATTACHMENT_BYTES + 1)
            except OSError:
                raise HTTPException(404, detail={'code': 'attachment_not_found'}) from None
            allocation.buffers(content)
            try:
                if len(content) > MAX_THREAD_ATTACHMENT_BYTES:
                    raise HTTPException(413, detail={'code': 'attachment_too_large'})
                await _legacy_admit(org.root, content)
            finally:
                del content


def _normalize_attachments(
    org: object,
    refs: list[AttachmentRefBody] | None,
    *,
    uploaded_by: str,
) -> list[ThreadAttachment]:
    if not refs:
        return []
    if len(refs) > MAX_THREAD_ATTACHMENTS:
        raise HTTPException(
            status_code=422,
            detail={"code": "too_many_attachments", "max": MAX_THREAD_ATTACHMENTS},
        )
    from runtime.daemon.routes.artifacts import artifact_service, artifact_http_error
    from runtime.infrastructure.shared_artifact_service import SharedArtifactError
    from runtime.infrastructure.db.shared_artifacts import SharedThreadAttachment
    service = artifact_service(org)
    seen: set[str] = set()
    store = _AttachmentReferenceReader(OrgPaths(org.root).artifacts_dir)
    out: list[ThreadAttachment] = []
    for ref in refs:
        artifact_name = ref.artifact_name.strip()
        if artifact_name in seen:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "duplicate_attachment",
                    "artifact_name": artifact_name,
                },
            )
        seen.add(artifact_name)
        try:
            path = store.path_for(artifact_name)
        except InvalidArtifactName as exc:
            raise HTTPException(
                status_code=400,
                detail={
                    "code": "invalid_artifact_name",
                    "name": artifact_name,
                    "message": str(exc),
                },
            ) from exc
        if ref.display_name is None:
            display_name = artifact_name
        else:
            display_name = ref.display_name.strip()
        _validate_display_name(display_name)
        content_type = _normalize_content_type(ref.content_type, artifact_name)
        try:
            row = service.lookup(artifact_name,ref.generation)
        except SharedArtifactError as exc:
            raise artifact_http_error(exc) from exc
        out.append(
            SharedThreadAttachment(
                generation=row.get("generation"),
                artifact_name=artifact_name,
                display_name=display_name,
                size_bytes=row["size_bytes"],
                content_type=content_type,
                uploaded_by=uploaded_by,
            )
        )
    return out


def _normalize_all_attachments(
    org: object,
    refs: list[AttachmentRefBody] | None,
    *,
    uploaded_by: str,
    thread_id: str | None = None,
) -> list[ThreadAttachment]:
    """Dispatch attachment refs to shared-artifact or thread-scoped normalizer.

    Splits the ref list by whether `attachment_id` is set (thread-scoped) or
    `artifact_name` is non-empty (shared artifact). Both types can coexist in
    a single message payload.
    """
    if not refs:
        return []

    shared_refs: list[AttachmentRefBody] = []
    thread_refs: list[ThreadAttachmentRefBody] = []
    for ref in refs:
        if ref.attachment_id:
            if ref.artifact_name:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "ambiguous_attachment_ref",
                        "message": "Provide either artifact_name or attachment_id, not both.",
                    },
                )
            thread_refs.append(
                ThreadAttachmentRefBody(
                    attachment_id=ref.attachment_id,
                    display_name=ref.display_name,
                    content_type=ref.content_type,
                )
            )
        else:
            if not ref.artifact_name:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "code": "empty_attachment_ref",
                        "message": "Provide artifact_name or attachment_id.",
                    },
                )
            shared_refs.append(ref)

    # Validate total count across both types.
    total = len(shared_refs) + len(thread_refs)
    if total > MAX_THREAD_ATTACHMENTS:
        raise HTTPException(
            status_code=422,
            detail={"code": "too_many_attachments", "max": MAX_THREAD_ATTACHMENTS},
        )

    # Dedupe across both types.
    all_ids: set[str] = set()
    for ref in shared_refs:
        if ref.artifact_name in all_ids:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "duplicate_attachment",
                    "artifact_name": ref.artifact_name,
                },
            )
        all_ids.add(ref.artifact_name)
    for ref in thread_refs:
        if ref.attachment_id in all_ids:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "duplicate_attachment",
                    "attachment_id": ref.attachment_id,
                },
            )
        all_ids.add(ref.attachment_id)

    out: list[ThreadAttachment] = []
    if shared_refs:
        out.extend(_normalize_attachments(org, shared_refs, uploaded_by=uploaded_by))
    if thread_refs and thread_id is not None:
        out.extend(
            _normalize_thread_attachments(
                org, thread_refs, thread_id=thread_id, uploaded_by=uploaded_by,
            )
        )
    return out


def _normalize_message_body(
    body_markdown: str | None,
    attachments: list[ThreadAttachment],
) -> str | None:
    has_text = bool(body_markdown and body_markdown.strip())
    if not has_text and not attachments:
        raise HTTPException(status_code=422, detail={"code": "empty_body"})
    return body_markdown if has_text else None


async def _compose_shared(
    slug: str, org: object, *, body: object, speaker: str,
    recipients: list[str], turn_cap: int, attachments: list[ThreadAttachment],
    uploads: list[tuple[str, bytes, str | None]] | None = None,
    private_uploads: list[tuple[str, bytes, str | None]] | None = None,
    comparison: _TaskComposeComparison | _FounderFileComparison | None = None,
) -> dict:
    from runtime.daemon.routes.artifacts import artifact_service, artifact_http_error
    from runtime.infrastructure.shared_artifact_service import SharedArtifactError
    from runtime.infrastructure.thread_file_capacity import UploadError
    from runtime.daemon.routes.thread_files import _joined
    await _legacy_admit(org.root, body.subject, body.body_markdown, uploads, private_uploads,
                      [fields(a, 'display_name', 'content_type') for a in attachments])
    async with org.db_lock:
        def revalidate() -> None:
            if isinstance(comparison, _FounderFileComparison):
                _validate_founder_file_comparison(org, comparison)
            else:
                if comparison.expires <= monotonic():
                    raise HTTPException(409, detail={"code": "naming_comparison_required"})
                _validate_agent_compose_binding(org, body)
                _validate_text_delivery(org, comparison.addresses, [speaker, *recipients])

        if comparison is None:
            recipients = _resolve_message_recipients(org,recipients,body.body_markdown)
            _validate_message_addresses(org,body.body_markdown,
                founder_recipients=recipients if speaker == 'founder' else None)
        else:
            recipients = list(comparison.audience if isinstance(comparison, _FounderFileComparison) else comparison.recipients)
            revalidate()
        service = artifact_service(org)
        try:
            thread_id,seq,arrivals = await _joined(org.db.compose_shared_thread,
                thread=ThreadRecord(id='',subject=body.subject.strip(),turn_cap=turn_cap,
                    composed_by=speaker,composed_from_task_id=getattr(body,'task_id',None),
                    forwarded_from_id=getattr(body,'forwarded_from_id',None),
                    forwarded_from_kind=getattr(body,'forwarded_from_kind',None)),
                guard_source=getattr(body, 'guard_source', None),
                speaker=speaker,participants=([speaker] if speaker != 'founder' else [])+recipients,
                recipients=[name for name in recipients if name not in (speaker,FOUNDER_LITERAL)],
                initial_recipients=recipients,
                body_markdown=body.body_markdown or None,attachments=attachments,
                service=service,uploads=uploads,private_store=_attachment_store(org) if private_uploads else None,
                private_uploads=private_uploads,file_service=org.thread_file_uploads,
                addresses=comparison.addresses if comparison else None,
                revalidate=revalidate if comparison else None)
        except ThreadForwardRefused as exc:
            raise HTTPException(409, detail={"code": exc.code}) from exc
        except NamingError as exc:
            raise _naming_http_error(exc) from exc
        except SharedArtifactError as exc:
            raise artifact_http_error(exc) from exc
        except UploadError as exc:
            raise HTTPException(exc.status, detail=exc.detail(), headers={'Cache-Control': 'no-store'}) from None
    for arrival in arrivals:
        if arrival.invocation_token:
            await org.thread_queue.put(ThreadJob(org_slug=slug,invocation_token=arrival.invocation_token))
    await _publish_thread_event(org,slug,thread_id=thread_id,seq=seq,speaker=speaker,
        kind='message',preview=body.body_markdown or _attachments_preview(attachments),status='open')
    return {'thread_id':thread_id,'started_at':org.db.get_thread(thread_id).started_at.isoformat(),
            'composed_by':speaker,'composed_from_task_id':getattr(body,'task_id',None),
            'pending_replies':[a.agent_name for a in arrivals]}


_legacy_buffers: ContextVar[tuple[AllocationLease, list[bytes]] | None] = ContextVar("legacy_attachment_buffers", default=None)


def _legacy_allocation(call: Callable[..., Awaitable[dict]]) -> Callable[..., Awaitable[dict]]:
    @wraps(call)
    async def counted(*args: Any, **kwargs: Any) -> dict:
        with gauge.lease("legacy_multipart") as allocation, allocation_domain("legacy_multipart"):
            held: list[bytes] = []
            token = _legacy_buffers.set((allocation, held))
            try:
                return await call(*args, **kwargs)
            finally:
                held.clear()
                _legacy_buffers.reset(token)
    return counted


async def _legacy_read(file: Any, limit: int = -1) -> bytes:
    # The returned read copy is ours; UploadFile's parser/spool storage is a
    # framework internal and deliberately outside this gauge's boundary.
    data = await file.read(limit)
    owner = _legacy_buffers.get()
    if owner is not None:
        allocation, held = owner
        held.append(data)
        allocation.buffers(*held)
    return data


async def _legacy_admit(root: Path, *content: object) -> Any:
    if _legacy_buffers.get() is None:
        return await admit_async(root, *content)
    # Keep the request's counted payloads until the SAME scan/snapshot worker
    # retires. Cancellation is then re-raised before any publication proceeds.
    return await joined_thread(admit, root, *content)


@_legacy_allocation
async def _compose_thread_multipart(
    slug: str, org: OrgDep, request: Request, *, uploaded_by: str, comparison: _FounderFileComparison | None = None,
) -> dict:
    """Handle compose as multipart/form-data for thread-scoped attachment uploads."""
    import json as _json
    from fastapi import UploadFile

    # Parse multipart form: expect a 'body' field with JSON, and optional 'files' fields.
    form = await request.form()
    body_raw = form.get("body")
    if body_raw is None:
        raise HTTPException(
            status_code=422, detail={"code": "missing_body_field"},
        )
    try:
        body_data = _json.loads(
            body_raw if isinstance(body_raw, str) else await _legacy_read(body_raw)
        )
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=422, detail={"code": "invalid_body_json"},
        )
    if comparison is not None:
        body = NamingComposeBody.model_validate(body_data)
        if (comparison.digest != _founder_file_digest(body)
                or comparison.refs != _founder_reference_set(body.attachments)):
            raise HTTPException(409, detail={"code": "naming_classification_changed"})
        _validate_founder_file_comparison(org, comparison)
    else:
        body = ComposeBody(**body_data)
        _screen_legacy_file_mentions(body.body_markdown)
    if body.file_commit is not None:
        raise HTTPException(400, detail={"code": "invalid_request"})
    file_fields = [
        v for k, v in form.multi_items()
        if k == "files" and hasattr(v, "read")
    ]

    state: DaemonState = request.app.state.daemon
    subject = body.subject.strip()
    if not subject:
        raise HTTPException(status_code=422, detail={"code": "empty_subject"})
    if not body.recipients:
        raise HTTPException(status_code=422, detail={"code": "empty_recipients"})

    raw_recipients = list(body.recipients)
    body.recipients = (list(comparison.audience) if comparison is not None
                       else _resolve_message_recipients(org, raw_recipients, body.body_markdown))
    # Validate shared artifact refs (if any) via existing path.
    uploaded_contents = [await _legacy_read(field, MAX_THREAD_ATTACHMENT_BYTES + 1) for field in file_fields]
    staged = [(field.filename or 'attachment', content,
               field.content_type or mimetypes.guess_type(field.filename or 'attachment')[0])
              for field, content in zip(file_fields, uploaded_contents)]
    if any(len(content) > MAX_THREAD_ATTACHMENT_BYTES for _, content, _ in staged):
        raise HTTPException(413, detail={'code': 'attachment_too_large'})
    await _admit_message(org, body.body_markdown, body.attachments,
                         subject=body.subject, uploads=staged)
    shared_attachments = _normalize_attachments(
        org, body.attachments, uploaded_by=uploaded_by,
    )

    # Validate recipients.
    org_paths = OrgPaths(root=org.root)
    for name in body.recipients:
        if name == FOUNDER_LITERAL:
            continue
        agent_def = prompt_loader.load_agent(org_paths, name)
        workspace_exists = (org.root / "workspaces" / name).exists()
        if agent_def is None or not workspace_exists:
            raise HTTPException(
                status_code=404,
                detail={"code": "unknown_agent", "agent": name},
            )

    if (body.forwarded_from_id is None) != (body.forwarded_from_kind is None):
        raise HTTPException(
            status_code=422, detail={"code": "forwarded_fields_must_pair"},
        )
    if body.forwarded_from_kind not in (None, "thread"):
        raise HTTPException(
            status_code=422, detail={"code": "forwarded_kind_invalid"},
        )
    if body.forwarded_from_id is not None:
        if body.forwarded_from_kind == "thread":
            src = org.db.get_thread(body.forwarded_from_id)
        else:
            src = None
        if src is None:
            raise HTTPException(
                status_code=404, detail={"code": "forwarded_source_not_found"},
            )
        if org.db.has_task_thread_link(body.forwarded_from_id):
            raise HTTPException(409, detail={"code": ThreadForwardRefused.code})

    turn_cap = resolve_org_setting_threads(org.db, code_default=OrgConfig())["default_turn_cap"]
    addressed_agents = [name for name in body.recipients if name != FOUNDER_LITERAL]

    total_file_count = len(file_fields) + len(shared_attachments)
    if total_file_count > MAX_THREAD_ATTACHMENTS:
        raise HTTPException(
            status_code=422,
            detail={"code": "too_many_attachments", "max": MAX_THREAD_ATTACHMENTS},
        )


    for file_field, content in zip(file_fields, uploaded_contents):
        if len(content) > MAX_THREAD_ATTACHMENT_BYTES:
            raise HTTPException(status_code=413, detail={
                "code": "attachment_too_large", "max_bytes": MAX_THREAD_ATTACHMENT_BYTES,
            })
        _validate_display_name(getattr(file_field, 'filename', None) or "attachment")
    if not file_fields:
        _normalize_message_body(body.body_markdown, shared_attachments)

    if request.query_params.get('shared_uploads') == 'true':
        from runtime.infrastructure.artifact_store import MAX_ARTIFACT_BYTES
        uploads = []
        for file_field,content in zip(file_fields,uploaded_contents):
            if len(content) > MAX_ARTIFACT_BYTES:
                raise HTTPException(413,detail={'code':'artifact_too_large','max_bytes':MAX_ARTIFACT_BYTES})
            filename = file_field.filename or 'attachment'
            uploads.append((filename,content,getattr(file_field,'content_type',None)))
        return await _compose_shared(slug,org,body=body,speaker='founder',recipients=raw_recipients,
            turn_cap=turn_cap,attachments=shared_attachments,uploads=uploads,comparison=comparison)

    if shared_attachments:
        private_uploads = [(field.filename or 'attachment',content,getattr(field,'content_type',None))
                           for field,content in zip(file_fields,uploaded_contents)]
        return await _compose_shared(slug,org,body=body,speaker='founder',recipients=raw_recipients,
            turn_cap=turn_cap,attachments=shared_attachments,private_uploads=private_uploads,comparison=comparison)

    private_uploads = [(field.filename or 'attachment', content,
                        getattr(field, 'content_type', None) or mimetypes.guess_type(field.filename or 'attachment')[0])
                       for field, content in zip(file_fields, uploaded_contents)]
    body.body_markdown = body.body_markdown if body.body_markdown and body.body_markdown.strip() else None
    result = await _compose_shared(slug, org, body=body, speaker='founder', recipients=raw_recipients,
        turn_cap=turn_cap, attachments=[], private_uploads=private_uploads,comparison=comparison)
    result.pop('composed_by')
    result.pop('composed_from_task_id')
    return result


@router.post("/threads")
async def compose_thread(
    slug: str, org: OrgDep, request: Request,
) -> dict:
    return await _compose_thread(slug, org, request)


@router.post("/naming-delivery/v1/{generation}/threads/preflight",
             openapi_extra=_naming_body_wire(_FounderComposeFilePreflight))
async def naming_founder_compose_preflight(generation: str, org: OrgDep, request: Request) -> dict:
    require_naming_generation(org, generation)
    try:
        prepared = _FounderComposeFilePreflight.model_validate(await request.json())
        body = NamingComposeBody.model_validate(prepared.model_dump(exclude={"draft_id", "sources", "multipart"}))
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "invalid_request"}) from exc
    if not body.subject.strip() or not body.recipients:
        raise HTTPException(422, detail={"code": "invalid_request"})
    audience, addresses = _text_delivery_addresses(
        org, body.body_markdown, raw_recipients=body.recipients, participants=[], speaker="founder",
    )
    comparison = _FounderFileComparison(
        generation, monotonic() + _NAMING_COMPARISON_SECONDS, _founder_file_digest(body),
        None, tuple(audience), addresses.compact(), _founder_reference_set(body.attachments),
        draft_id=prepared.draft_id, ready_commit=body.file_commit, multipart=prepared.multipart,
    )
    _validate_founder_file_comparison(org, comparison)
    _founder_ready_sources(org, generation, comparison, prepared.sources)
    return {"comparison": _save_naming_comparison(comparison), "recipients": audience}


@router.post("/naming-delivery/v1/{generation}/threads/shared-attachment")
async def naming_founder_shared_attachment(slug: str, generation: str, org: OrgDep, request: Request) -> dict:
    from runtime.daemon.routes.artifacts import _put_artifact

    require_naming_generation(org, generation)
    _, comparison = _naming_comparison(request, generation, _FounderFileComparison)
    if (comparison.uploading or comparison.multipart or comparison.draft_id
            or comparison.ready_commit or len(comparison.refs) >= MAX_THREAD_ATTACHMENTS):
        raise HTTPException(409, detail={"code": "naming_comparison_required"})
    _validate_founder_file_comparison(org, comparison)
    comparison.uploading = True
    try:
        async with request.form(max_files=1, max_fields=0) as form:
            file = form.get("file")
            if file is None or not hasattr(file, "read"):
                raise HTTPException(422, detail={"code": "invalid_request"})
            thread_id = comparison.thread_id
            result = await _put_artifact(
                org, request, file=file, name=request.query_params.get("name"),
                agent="founder", task_id=None, thread_id=thread_id,
                purpose="thread attachment" if thread_id else None,
                retention="default" if thread_id else None, reason=None, expires_at=None,
                operation_id=None, validate=lambda: _validate_founder_file_comparison(org, comparison),
            )
            comparison.refs.add((result["name"], result["generation"]))
            return result
    finally:
        comparison.uploading = False


@router.post("/naming-delivery/v1/{generation}/threads",
             openapi_extra=_naming_body_wire(NamingComposeBody, multipart=True))
async def naming_delivery_compose(slug: str, generation: str, org: OrgDep, request: Request) -> dict:
    require_naming_generation(org, generation)
    try:
        return await _compose_thread(slug, org, request, generation=generation)
    except ValidationError as exc:
        raise HTTPException(422, detail={"code": "invalid_request"}) from exc


async def _compose_thread(slug: str, org: Any, request: Request, *, generation: str | None = None) -> dict:
    compatible = generation is not None
    comparison = None
    # Support both JSON and multipart/form-data for thread-scoped attachments (TASK-1616).
    content_type = request.headers.get("content-type", "")
    if "multipart/form-data" in content_type:
        if compatible:
            key, comparison = _naming_comparison(request, generation, _FounderFileComparison)
            mode = "shared" if request.query_params.get("shared_uploads") == "true" else "private"
            if comparison.thread_id is not None or comparison.multipart != mode:
                raise HTTPException(409, detail={"code": "naming_classification_changed"})
            _validate_founder_file_comparison(org, comparison)
            del _naming_comparisons[key]
        return await _compose_thread_multipart(
            slug, org, request, uploaded_by="founder", comparison=comparison,
        )
    # JSON path (backward compatible).
    try:
        body_data = await request.json()
    except ValueError as exc:
        if compatible:
            raise HTTPException(422, detail={"code": "invalid_request"}) from exc
        raise
    if compatible:
        naming_body = NamingComposeBody.model_validate(body_data)
        if naming_body.file_commit is not None or naming_body.attachments or _NAMING_COMPARISON_HEADER in request.headers:
            comparison = _take_founder_file_comparison(org, request, generation, naming_body)
        body = ComposeBody(**naming_body.model_dump())
    else:
        body = ComposeBody(**body_data)
    if body.file_commit is not None:
        return await _file_send(request, org, body, mode='compose', comparison=comparison)

    subject = body.subject.strip()
    if not subject:
        raise HTTPException(status_code=422, detail={"code": "empty_subject"})
    if not body.recipients:
        raise HTTPException(status_code=422, detail={"code": "empty_recipients"})
    raw_recipients = list(body.recipients)
    if comparison is not None:
        body.recipients = list(comparison.audience)
        addresses = comparison.addresses
    elif compatible or (not body.attachments and any(
            occurrence.needs_compatible_receiver for occurrence in scan_message_mentions(body.body_markdown))):
        body.recipients, addresses = _text_delivery_addresses(
            org, body.body_markdown, raw_recipients=raw_recipients, participants=[], speaker="founder",
        )
    else:
        addresses = None
        if body.attachments:
            _screen_legacy_file_mentions(body.body_markdown)
        body.recipients = _resolve_message_recipients(org, raw_recipients, body.body_markdown)
    await _admit_message(org, body.body_markdown, body.attachments, subject=body.subject)
    attachments = _normalize_attachments(
        org, body.attachments, uploaded_by="founder",
    )
    body_text = _normalize_message_body(body.body_markdown, attachments)

    # Validate each recipient is an approved agent with a workspace.
    org_paths = OrgPaths(root=org.root)
    for name in body.recipients:
        if name == FOUNDER_LITERAL:
            continue
        agent_def = prompt_loader.load_agent(org_paths, name)
        workspace_exists = (org.root / "workspaces" / name).exists()
        if agent_def is None or not workspace_exists:
            raise HTTPException(
                status_code=404,
                detail={"code": "unknown_agent", "agent": name},
            )

    # Validate forwarded source if set.
    if (body.forwarded_from_id is None) != (body.forwarded_from_kind is None):
        raise HTTPException(
            status_code=422,
            detail={"code": "forwarded_fields_must_pair"},
        )
    if body.forwarded_from_kind not in (None, "thread"):
        raise HTTPException(
            status_code=422,
            detail={"code": "forwarded_kind_invalid"},
        )
    if body.forwarded_from_id is not None:
        if body.forwarded_from_kind == "thread":
            src = org.db.get_thread(body.forwarded_from_id)
        else:
            # Non-thread forwarded_from_kind is no longer supported.
            src = None
        if src is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "forwarded_source_not_found"},
            )
        if org.db.has_task_thread_link(body.forwarded_from_id):
            raise HTTPException(409, detail={"code": ThreadForwardRefused.code})

    # Turn cap from org config (default 500).
    turn_cap = resolve_org_setting_threads(org.db, code_default=OrgConfig())["default_turn_cap"]

    if attachments:
        return await _compose_shared(slug,org,body=body,speaker='founder',recipients=raw_recipients,
            turn_cap=turn_cap,attachments=attachments,comparison=comparison)

    if addresses is not None:
        async with org.teams_lock, org.db_lock:
            thread_id, seq, arrivals = _publish_text_compose(
                org, ThreadRecord(id="", subject=subject, turn_cap=turn_cap,
                                  forwarded_from_id=body.forwarded_from_id,
                                  forwarded_from_kind=body.forwarded_from_kind),
                "founder", body.recipients, body_text, addresses,
                revalidate=(lambda: _validate_founder_file_comparison(org, comparison))
                if comparison is not None else None,
            )
    else:
        thread_id, seq, arrivals = await _compose_legacy_text(
            org, body, body_text, raw_recipients, subject, turn_cap, attachments,
        )
    tokens_to_enqueue = [a.invocation_token for a in arrivals if a.invocation_token is not None]

    for token in tokens_to_enqueue:
        await org.thread_queue.put(ThreadJob(org_slug=slug, invocation_token=token))

    await _publish_thread_event(
        org, slug,
        thread_id=thread_id, seq=seq, speaker="founder",
        kind="message",
        preview=body_text or _attachments_preview(attachments),
        status="open",
    )

    return {
        "thread_id": thread_id,
        "started_at": org.db.get_thread(thread_id).started_at.isoformat(),
        "pending_replies": [a.agent_name for a in arrivals],
    }


def _publish_text_compose(org, thread, speaker, recipients, body_text, addresses, *, guard_source=None, revalidate=None):
    addressed = [name for name in recipients if name not in (FOUNDER_LITERAL, speaker)]
    participants = addressed if speaker == "founder" else [speaker, *addressed]
    _validate_text_delivery(org, addresses, participants)
    with org.db.shared_artifact_transaction() as conn:
        if revalidate is not None:
            revalidate()
        else:
            _verify_address_proof(org, addresses)
        thread.id = org.db.next_thread_id()
        try:
            org.db.insert_thread(thread, uncommitted=True, guard_source=guard_source)
        except ThreadForwardRefused as exc:
            raise HTTPException(409, detail={"code": exc.code}) from exc
        for name in participants:
            if not org.db._add_thread_participant_uncommitted(thread.id, name, added_by=speaker):
                raise HTTPException(409, detail={"code": "naming_classification_changed"})
        seq, arrivals = org.db.record_conversational_arrival_in(
            conn, thread_id=thread.id, speaker=speaker, kind=ThreadMessageKind.MESSAGE,
            body_markdown=body_text, recipients=addressed, _addresses=addresses,
        )
        org.db._increment_thread_turns_used_uncommitted(thread.id)
        org.db.insert_audit_log_uncommitted(
            task_id=thread.id, agent=speaker, action="thread_started",
            payload=dict(subject=thread.subject, initial_recipients=recipients,
                         forwarded_from_id=thread.forwarded_from_id, composed_by=speaker,
                         composed_from_task_id=thread.composed_from_task_id, composed_from_dream_id=None),
        )
        org.db.insert_audit_log_uncommitted(
            task_id=thread.id, agent=speaker, action="thread_message_sent",
            payload=dict(seq=seq, kind="message"),
        )
        if revalidate is not None:
            revalidate()
    return thread.id, seq, arrivals


async def _compose_legacy_text(org, body, body_text, raw_recipients, subject, turn_cap, attachments):
    async with org.db_lock:
        body.recipients = _resolve_message_recipients(org, raw_recipients, body.body_markdown)
        _validate_message_addresses(org, body.body_markdown, founder_recipients=body.recipients)
        addressed_agents = [name for name in body.recipients if name != FOUNDER_LITERAL]
        thread_id = org.db.next_thread_id()
        try:
            org.db.insert_thread(ThreadRecord(
                id=thread_id, subject=subject, turn_cap=turn_cap,
                forwarded_from_id=body.forwarded_from_id,
                forwarded_from_kind=body.forwarded_from_kind,
            ))
        except ThreadForwardRefused as exc:
            raise HTTPException(409, detail={"code": exc.code}) from exc
        for name in body.recipients:
            if name == FOUNDER_LITERAL:
                continue
            org.db.add_thread_participant(thread_id, name, added_by="founder")
        seq, arrivals = org.db.record_conversational_arrival(
            thread_id=thread_id, speaker="founder",
            kind=ThreadMessageKind.MESSAGE,
            body_markdown=body_text,
            attachments=attachments,
            recipients=addressed_agents,
        )
        org.db.increment_thread_turns_used(thread_id, by=1)
        AuditLogger(org.db).log_thread_started(
            thread_id,
            subject=subject,
            initial_recipients=body.recipients,
            forwarded_from_id=body.forwarded_from_id,
        )
        AuditLogger(org.db).log_thread_message_sent(
            thread_id, seq=seq, speaker="founder", kind="message",
            attachment_names=[a.artifact_name for a in attachments],
        )
    return thread_id, seq, arrivals


# ---------------------------------------------------------------------------
# Task 6 — POST /threads/compose-as-agent (agent-initiated threads)
# NOTE: This route must be registered BEFORE /threads/{thread_id} routes so
# FastAPI does not match the literal "compose-as-agent" as a thread_id param.
# ---------------------------------------------------------------------------


@_legacy_allocation
async def _compose_agent_thread_multipart(
    slug: str, org: OrgDep, request: Request, *,
    comparison: _TaskComposeComparison | None = None,
) -> dict:
    """Handle compose-as-agent as multipart/form-data for thread-scoped attachment uploads."""
    import json as _json
    from fastapi import UploadFile

    form = await request.form()
    body_raw = form.get("body")
    if body_raw is None:
        raise HTTPException(
            status_code=422, detail={"code": "missing_body_field"},
        )
    try:
        body_data = _json.loads(
            body_raw if isinstance(body_raw, str) else await _legacy_read(body_raw)
        )
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=422, detail={"code": "invalid_body_json"},
        )
    body = ComposeAsAgentBody(**body_data)
    if comparison is not None and _task_compose_digest(body) != comparison.digest:
        raise HTTPException(409, detail={"code": "naming_classification_changed"})
    if body.file_commit is not None:
        raise HTTPException(400, detail={"code": "invalid_request"})
    file_fields = [
        v for k, v in form.multi_items()
        if k == "files" and hasattr(v, "read")
    ]

    subject = body.subject.strip()
    if not subject:
        raise HTTPException(status_code=422, detail={"code": "empty_subject"})
    if not body.recipients:
        raise HTTPException(status_code=422, detail={"code": "empty_recipients"})

    # Composer must be an approved agent with a workspace.
    org_paths = OrgPaths(root=org.root)
    composer_def = prompt_loader.load_agent(org_paths, body.composer)
    composer_workspace = (org.root / "workspaces" / body.composer).exists()
    if composer_def is None or not composer_workspace:
        raise HTTPException(
            status_code=404,
            detail={"code": "unknown_composer", "agent": body.composer},
        )

    # Task binding.
    if not body.task_id or not body.session_id:
        raise HTTPException(status_code=422, detail={"code": "binding_required"})
    task = org.db.get_task(body.task_id)
    if task is None:
        raise HTTPException(
            status_code=404, detail={"code": "unknown_task", "task_id": body.task_id}
        )
    if task.assigned_agent != body.composer:
        raise HTTPException(
            status_code=403,
            detail={"code": "composer_not_task_owner",
                    "composer": body.composer, "assigned_agent": task.assigned_agent},
        )
    if task.status.value not in ("pending", "in_progress"):
        raise HTTPException(
            status_code=400,
            detail={"code": "task_not_active", "status": task.status.value},
        )
    active_sid = org.sessions.get_active(body.task_id, body.composer)
    if active_sid is None or active_sid != body.session_id:
        raise HTTPException(
            status_code=409,
            detail={"code": "session_mismatch", "active": active_sid, "got": body.session_id},
        )
    # Multipart follows the same purpose boundary as JSON compose. This must
    # precede attachment storage and inline thread creation below.
    if org.sessions.is_recovery_session(body.task_id, body.composer, body.session_id):
        raise HTTPException(status_code=403, detail={"code": "recovery_purpose_forbidden"})
    if body.guard_source is not None and org.db.has_task_thread_link(body.guard_source):
        raise HTTPException(409, detail={"code": ThreadForwardRefused.code})

    raw_recipients = list(body.recipients)
    if comparison is not None:
        body.recipients = list(comparison.recipients)
        _validate_text_delivery(org, comparison.addresses, [body.composer, *body.recipients])
    else:
        _screen_legacy_file_mentions(body.body_markdown)
        body.recipients = _resolve_message_recipients(org, raw_recipients, body.body_markdown)
    # Dedupe recipients.
    seen_rcpt: set[str] = set()
    recipients: list[str] = []
    for name in body.recipients:
        if name in seen_rcpt:
            continue
        seen_rcpt.add(name)
        recipients.append(name)

    # Validate each non-@founder recipient.
    for name in recipients:
        if name == FOUNDER_LITERAL:
            continue
        agent_def = prompt_loader.load_agent(org_paths, name)
        workspace_exists = (org.root / "workspaces" / name).exists()
        if agent_def is None or not workspace_exists:
            raise HTTPException(
                status_code=404,
                detail={"code": "unknown_agent", "agent": name},
            )

    external = [r for r in recipients if r != body.composer]
    founder_in_recipients = FOUNDER_LITERAL in recipients
    if not external and not founder_in_recipients:
        raise HTTPException(status_code=422, detail={"code": "empty_external_recipients"})

    turn_cap = resolve_org_setting_threads(org.db, code_default=OrgConfig())["default_turn_cap"]

    # Validate shared artifact refs (if any).
    uploaded_contents = [await _legacy_read(field, MAX_THREAD_ATTACHMENT_BYTES + 1) for field in file_fields]
    staged = [(field.filename or 'attachment', content,
               field.content_type or mimetypes.guess_type(field.filename or 'attachment')[0])
              for field, content in zip(file_fields, uploaded_contents)]
    if any(len(content) > MAX_THREAD_ATTACHMENT_BYTES for _, content, _ in staged):
        raise HTTPException(413, detail={'code': 'attachment_too_large'})
    await _admit_message(org, body.body_markdown, body.attachments,
                         subject=body.subject, uploads=staged)
    shared_attachments = _normalize_attachments(
        org, body.attachments, uploaded_by=body.composer,
    )

    total_file_count = len(file_fields) + len(shared_attachments)
    if total_file_count > MAX_THREAD_ATTACHMENTS:
        raise HTTPException(
            status_code=422,
            detail={"code": "too_many_attachments", "max": MAX_THREAD_ATTACHMENTS},
        )

    # Inline thread creation (same as _create_agent_thread_locked but we store
    # thread-scoped files before appending the message).
    addressed_agents = [
        name for name in recipients if name != FOUNDER_LITERAL and name != body.composer
    ]


    for file_field, content in zip(file_fields, uploaded_contents):
        if len(content) > MAX_THREAD_ATTACHMENT_BYTES:
            raise HTTPException(status_code=413, detail={
                "code": "attachment_too_large", "max_bytes": MAX_THREAD_ATTACHMENT_BYTES,
            })
        _validate_display_name(getattr(file_field, 'filename', None) or "attachment")
    if not file_fields:
        _normalize_message_body(body.body_markdown, shared_attachments)

    if request.query_params.get('shared_uploads') == 'true':
        from runtime.infrastructure.artifact_store import MAX_ARTIFACT_BYTES
        uploads = []
        for file_field,content in zip(file_fields,uploaded_contents):
            if len(content) > MAX_ARTIFACT_BYTES:
                raise HTTPException(413,detail={'code':'artifact_too_large','max_bytes':MAX_ARTIFACT_BYTES})
            filename = file_field.filename or 'attachment'
            uploads.append((filename,content,getattr(file_field,'content_type',None)))
        return await _compose_shared(slug,org,body=body,speaker=body.composer,recipients=raw_recipients,
            turn_cap=turn_cap,attachments=shared_attachments,uploads=uploads,comparison=comparison)

    if shared_attachments:
        private_uploads = [(field.filename or 'attachment',content,getattr(field,'content_type',None))
                           for field,content in zip(file_fields,uploaded_contents)]
        return await _compose_shared(slug,org,body=body,speaker=body.composer,recipients=raw_recipients,
            turn_cap=turn_cap,attachments=shared_attachments,private_uploads=private_uploads,comparison=comparison)

    private_uploads = [(field.filename or 'attachment', content,
                        getattr(field, 'content_type', None) or mimetypes.guess_type(field.filename or 'attachment')[0])
                       for field, content in zip(file_fields, uploaded_contents)]
    body.body_markdown = body.body_markdown if body.body_markdown and body.body_markdown.strip() else None
    return await _compose_shared(slug, org, body=body, speaker=body.composer, recipients=raw_recipients,
        turn_cap=turn_cap, attachments=[], private_uploads=private_uploads,comparison=comparison)


def _validate_agent_compose_binding(org, body: ComposeAsAgentBody) -> None:
    # Task binding: task exists, composer owns it, task is active, session matches.
    # Status gate runs BEFORE session gate so a finished task surfaces
    # `task_not_active` rather than `session_mismatch` (a completed task has
    # no active session in normal operation; reporting "session mismatch"
    # would mislead the caller).
    if not body.task_id or not body.session_id:
        raise HTTPException(status_code=422, detail={"code": "binding_required"})
    task = org.db.get_task(body.task_id)
    if task is None:
        raise HTTPException(status_code=404, detail={"code": "unknown_task", "task_id": body.task_id})
    if task.assigned_agent != body.composer:
        raise HTTPException(
            status_code=403,
            detail={"code": "composer_not_task_owner",
                    "composer": body.composer, "assigned_agent": task.assigned_agent},
        )
    if task.status.value not in ("pending", "in_progress"):
        raise HTTPException(
            status_code=400,
            detail={"code": "task_not_active", "status": task.status.value},
        )
    active_sid = org.sessions.get_active(body.task_id, body.composer)
    if active_sid is None or active_sid != body.session_id:
        raise HTTPException(
            status_code=409,
            detail={"code": "session_mismatch", "active": active_sid, "got": body.session_id},
        )
    if org.sessions.is_recovery_session(body.task_id, body.composer, body.session_id):
        raise HTTPException(status_code=403, detail={"code": "recovery_purpose_forbidden"})


@router.post("/naming-delivery/v1/{generation}/threads/compose-as-agent/preflight",
             openapi_extra=_naming_body_wire(ComposeAsAgentBody))
async def naming_task_compose_preflight(
    generation: str, org: OrgDep, request: Request,
    mode: Literal["json", "private-multipart", "shared-multipart", "private-ready"] = "json",
    draft_id: str | None = Query(default=None, max_length=36),
    send_id: str | None = Query(default=None, max_length=36),
) -> dict:
    require_naming_generation(org, generation)
    body = await _read_naming_task_compose(request)
    if (body.file_commit is not None and mode != "json") or any(
        not ref.artifact_name or ref.attachment_id or ref.generation is None for ref in body.attachments
    ):
        raise HTTPException(422, detail={"code": "invalid_request"})
    from uuid import UUID

    if mode == "private-ready":
        try:
            if str(UUID(draft_id)) != draft_id or str(UUID(send_id)) != send_id:
                raise ValueError
        except (AttributeError, TypeError, ValueError) as exc:
            raise HTTPException(422, detail={"code": "invalid_request"}) from exc
    elif draft_id is not None or send_id is not None:
        raise HTTPException(422, detail={"code": "invalid_request"})
    _validate_agent_compose_binding(org, body)
    if body.guard_source is not None and org.db.has_task_thread_link(body.guard_source):
        raise HTTPException(409, detail={"code": ThreadForwardRefused.code})
    if not body.subject.strip() or not body.recipients:
        raise HTTPException(422, detail={"code": "invalid_request"})
    recipients, addresses = _text_delivery_addresses(
        org, body.body_markdown, raw_recipients=body.recipients, participants=[], speaker=body.composer,
    )
    _validate_text_delivery(org, addresses, [body.composer, *recipients])
    if not any(name != body.composer for name in recipients):
        raise HTTPException(422, detail={"code": "empty_external_recipients"})
    comparison = _save_naming_comparison(_TaskComposeComparison(
        generation, monotonic() + _NAMING_COMPARISON_SECONDS, mode,
        _task_compose_binding_digest(body.composer, body.task_id, body.session_id),
        _task_compose_digest(body, fresh_ready=mode == "private-ready"),
        tuple(recipients), addresses.compact(), draft_id, send_id,
    ))
    return {"comparison": comparison, "recipients": recipients}


@router.post("/naming-delivery/v1/{generation}/threads/compose-as-agent",
             openapi_extra=_naming_body_wire(ComposeAsAgentBody, multipart=True))
async def naming_task_compose(slug: str, generation: str, org: OrgDep, request: Request) -> dict:
    require_naming_generation(org, generation)
    key, comparison = _naming_comparison(request, generation, _TaskComposeComparison)
    multipart = "multipart/form-data" in request.headers.get("content-type", "")
    mode = ("shared-multipart" if request.query_params.get("shared_uploads") == "true"
            else "private-multipart") if multipart else "json"
    fresh_ready = comparison.mode == "private-ready"
    if mode != comparison.mode and not (mode == "json" and fresh_ready):
        raise HTTPException(409, detail={"code": "naming_classification_changed"})
    # Remove once before dispatch, including if the client loses the response.
    del _naming_comparisons[key]
    if multipart:
        from runtime.daemon.routes.thread_files import _header
        from runtime.infrastructure.thread_file_capacity import UploadError

        try:
            proof = _header(request, shared_multipart=mode == "shared-multipart").proof
        except UploadError as exc:
            raise HTTPException(exc.status, detail=exc.detail()) from None
        if proof.kind != "task" or _task_compose_binding_digest(
            proof.agent_id, proof.task_id, proof.session_id,
        ) != comparison.binding_digest:
            raise HTTPException(409, detail={"code": "naming_classification_changed"})
        binding = ComposeAsAgentBody(
            composer=proof.agent_id, task_id=proof.task_id, session_id=proof.session_id,
            subject="", recipients=[],
        )
        _validate_agent_compose_binding(org, binding)
        _validate_text_delivery(org, comparison.addresses, [binding.composer, *comparison.recipients])
        try:
            return await _compose_agent_thread_multipart(slug, org, request, comparison=comparison)
        except ValidationError as exc:
            raise HTTPException(422, detail={"code": "invalid_request"}) from exc
        finally:
            await request.close()
    body = await _read_naming_task_compose(request)
    if _task_compose_digest(body, fresh_ready=fresh_ready) != comparison.digest or (
        fresh_ready and (body.file_commit is None or body.file_commit.send_id != comparison.send_id
                         or set(body.file_commit.operation_ids) != comparison.operations)
    ):
        raise HTTPException(409, detail={"code": "naming_classification_changed"})
    return await _compose_task_json(slug, org, request, body, comparison=comparison)


@router.post("/threads/compose-as-agent")
async def compose_thread_as_agent(
    slug: str, org: OrgDep, request: Request,
) -> dict:
    content_type = request.headers.get("content-type", "")
    if "multipart/form-data" in content_type:
        return await _compose_agent_thread_multipart(slug, org, request)
    body = ComposeAsAgentBody(**await request.json())
    return await _compose_task_json(slug, org, request, body)


async def _compose_task_json(
    slug: str, org: Any, request: Request, body: ComposeAsAgentBody, *,
    comparison: _TaskComposeComparison | None = None,
) -> dict:
    if body.file_commit is not None:
        return await _file_send(request, org, body, mode="compose-as-agent", comparison=comparison)
    subject = body.subject.strip()
    if not subject:
        raise HTTPException(status_code=422, detail={"code": "empty_subject"})
    if not body.recipients:
        raise HTTPException(status_code=422, detail={"code": "empty_recipients"})

    # Composer must be an approved agent with a workspace.
    org_paths = OrgPaths(root=org.root)
    composer_def = prompt_loader.load_agent(org_paths, body.composer)
    composer_workspace = (org.root / "workspaces" / body.composer).exists()
    if composer_def is None or not composer_workspace:
        raise HTTPException(
            status_code=404,
            detail={"code": "unknown_composer", "agent": body.composer},
        )

    _validate_agent_compose_binding(org, body)
    if body.guard_source is not None and org.db.has_task_thread_link(body.guard_source):
        raise HTTPException(409, detail={"code": ThreadForwardRefused.code})

    raw_recipients = list(body.recipients)
    addresses = None
    if comparison is not None:
        body.recipients = list(comparison.recipients)
        addresses = comparison.addresses
        _validate_text_delivery(org, addresses, [body.composer, *body.recipients])
    elif body.attachments:
        _screen_legacy_file_mentions(body.body_markdown)
    elif any(
            occurrence.needs_compatible_receiver for occurrence in scan_message_mentions(body.body_markdown)):
        body.recipients, addresses = _text_delivery_addresses(
            org, body.body_markdown, raw_recipients=raw_recipients, participants=[], speaker=body.composer,
        )
    await _admit_message(org, body.body_markdown, body.attachments, subject=body.subject)
    attachments = _normalize_attachments(org, body.attachments, uploaded_by=body.composer)
    body_text = _normalize_message_body(body.body_markdown, attachments)
    if addresses is None:
        body.recipients = _resolve_message_recipients(org, raw_recipients, body.body_markdown)
    # Dedupe recipients (preserve order).
    seen: set[str] = set()
    recipients: list[str] = []
    for name in body.recipients:
        if name in seen:
            continue
        seen.add(name)
        recipients.append(name)

    # Validate each non-@founder recipient is approved with a workspace.
    for name in recipients:
        if name == FOUNDER_LITERAL:
            continue
        agent_def = prompt_loader.load_agent(org_paths, name)
        workspace_exists = (org.root / "workspaces" / name).exists()
        if agent_def is None or not workspace_exists:
            raise HTTPException(
                status_code=404,
                detail={"code": "unknown_agent", "agent": name},
            )

    # External-recipients rule: recipients minus composer must be non-empty OR
    # @founder must appear in recipients.
    external = [r for r in recipients if r != body.composer]
    founder_in_recipients = FOUNDER_LITERAL in recipients
    if not external and not founder_in_recipients:
        raise HTTPException(status_code=422, detail={"code": "empty_external_recipients"})

    turn_cap = resolve_org_setting_threads(org.db, code_default=OrgConfig())["default_turn_cap"]

    composed_from_task_id = body.task_id

    if attachments:
        return await _compose_shared(slug,org,body=body,speaker=body.composer,recipients=recipients,
            turn_cap=turn_cap,attachments=attachments,comparison=comparison)

    if addresses is not None:
        def revalidate() -> None:
            if comparison.expires <= monotonic():
                raise HTTPException(409, detail={"code": "naming_comparison_required"})
            _validate_agent_compose_binding(org, body)
            _validate_text_delivery(org, addresses, [body.composer, *recipients])

        async with org.teams_lock, org.db_lock:
            _validate_agent_compose_binding(org, body)
            thread_id, seq, arrivals = _publish_text_compose(
                org, ThreadRecord(id="", subject=subject, turn_cap=turn_cap, composed_by=body.composer,
                                  composed_from_task_id=composed_from_task_id),
                body.composer, recipients, body_text, addresses, guard_source=body.guard_source,
                revalidate=revalidate if comparison is not None else None,
            )
        tokens_to_enqueue = [a.invocation_token for a in arrivals if a.invocation_token is not None]
        wake_recipients = [a.agent_name for a in arrivals]
    else:
        async with org.db_lock:
            recipients = _resolve_message_recipients(org, raw_recipients, body.body_markdown)
            _validate_message_addresses(org, body.body_markdown)
            try:
                thread_id, seq, tokens_to_enqueue, wake_recipients = _create_agent_thread_locked(
                    org,
                    composer=body.composer, guard_source=body.guard_source,
                    subject=subject,
                    body_text=body_text,
                    recipients=recipients,
                    turn_cap=turn_cap,
                    attachments=attachments,
                    composed_from_task_id=composed_from_task_id,
                )
            except ThreadForwardRefused as exc:
                raise HTTPException(409, detail={"code": exc.code}) from exc

    for tok in tokens_to_enqueue:
        await org.thread_queue.put(ThreadJob(org_slug=slug, invocation_token=tok))

    await _publish_thread_event(
        org, slug,
        thread_id=thread_id, seq=seq, speaker=body.composer,
        kind="message",
        preview=body_text or _attachments_preview(attachments),
        status="open",
    )

    return {
        "thread_id": thread_id,
        "started_at": org.db.get_thread(thread_id).started_at.isoformat(),
        "composed_by": body.composer,
        "composed_from_task_id": composed_from_task_id,
        "pending_replies": wake_recipients,
    }


# ---------------------------------------------------------------------------
# Shared serializers
# ---------------------------------------------------------------------------


def _wire_status(db_status: str) -> str:
    """Rename DB status values to the spec's wire enum.

    DB: pending | consumed | declined | failed | timeout
    Wire: pending | replied | declined | failed

    consumed → replied (semantic: agent wrote a reply)
    timeout → failed (semantic: agent did not engage successfully; UI
                       doesn't distinguish crash from timeout at this level)
    """
    if db_status == "consumed":
        return "replied"
    if db_status == "timeout":
        return "failed"
    return db_status


class ThreadListRowResponse(BaseModel):
    """Read-only inbox projection; participants are not persisted thread fields."""
    model_config = ConfigDict(extra="forbid")
    thread_id: str
    subject: str
    status: str
    started_at: str
    archived_at: str | None
    forwarded_from_id: str | None
    forwarded_from_kind: str | None
    turn_cap: int
    turns_used: int
    summary: str | None
    transcript_path: str | None
    composed_by: str | None
    composed_from_task_id: str | None
    composed_from_dream_id: str | None
    resolved_seq: int | None
    resolved_by: str | None
    resolved_at: str | None
    resolved_from_task_id: str | None
    resolution_next_owner: str | None
    last_speaker: str | None
    pinned: bool
    pinned_at: str | None
    last_activity_at: str | None
    participants: list[str]


class ThreadListResponse(BaseModel):
    threads: list[ThreadListRowResponse]


class ThreadListTotals(BaseModel):
    model_config = ConfigDict(extra="forbid")
    open: int
    archived: int
    all: int
    dream_origin: int


class ThreadListPageResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    threads: list[ThreadListRowResponse]
    totals: ThreadListTotals
    has_more: bool
    next_cursor: str | None
    sampled_at: str


def _thread_row_to_dict(t: ThreadRecord, *, participants: list[str] | None = None) -> dict:
    return {
        "thread_id": t.id,
        "subject": t.subject,
        "status": t.status.value,
        "started_at": t.started_at.isoformat(),
        "archived_at": t.archived_at.isoformat() if t.archived_at else None,
        "forwarded_from_id": t.forwarded_from_id,
        "forwarded_from_kind": t.forwarded_from_kind,
        "turn_cap": t.turn_cap,
        "turns_used": t.turns_used,
        "summary": t.summary,
        "transcript_path": t.transcript_path,
        "composed_by": t.composed_by,
        "composed_from_task_id": t.composed_from_task_id,
        "composed_from_dream_id": t.composed_from_dream_id,
        "resolved_seq": t.resolved_seq,
        "resolved_by": t.resolved_by,
        "resolved_at": t.resolved_at.isoformat() if t.resolved_at else None,
        "resolved_from_task_id": t.resolved_from_task_id,
        "resolution_next_owner": t.resolution_next_owner,
        "last_speaker": t.last_speaker,
        "pinned": t.pinned_at is not None,
        "pinned_at": t.pinned_at.isoformat() if t.pinned_at else None,
        "last_activity_at": t.last_activity_at.isoformat() if t.last_activity_at else None,
        "participants": participants or [],
    }


def _responder_entry(e: dict) -> ResponderStatusEntry:
    """Build one responder-status wire entry from a grouped invocation dict.

    Splits the DB `pending` state into `queued` (no subprocess yet) vs
    `working` (subprocess started — `started_at` set). Terminal states go
    through `_wire_status` (consumed→replied, timeout→failed). The invocation's
    authoritative ``purpose`` is passed through unchanged so the web selector
    classifies/dedups by purpose (never by triggering-row kind — a REPLY range
    can anchor on a system row).
    """
    db_status = e["status"]
    if db_status == "pending":
        wire = "working" if e.get("started_at") else "queued"
    else:
        wire = _wire_status(db_status)
    return ResponderStatusEntry(
        agent_name=e["agent_name"],
        purpose=e["purpose"],
        status=wire,
        responded_at=e["consumed_at"],
        started_at=e.get("started_at"),
        decline_reason=e.get("decline_reason"),
        category=reply_failure_category(
            db_status,
            e.get("decline_reason"),
        ),
    )


def _msg_to_dict(m, responders: list[dict] | None = None, *, slug: str | None = None, card: dict | None = None) -> dict:
    d = {
        "seq": m.seq,
        "speaker": m.speaker,
        "kind": m.kind.value,
        "body_markdown": m.body_markdown,
        "decline_reason": m.decline_reason,
        "system_payload": m.system_payload,
        "attachments": [
            attachment.model_dump(mode="json") for attachment in m.attachments
        ],
        "created_at": m.created_at.isoformat(),
    }
    if card is not None:
        d["discussion_card"] = card
    payload = m.system_payload or {}
    if slug and m.kind is ThreadMessageKind.SYSTEM and payload.get("kind_tag") == "task_discussion_result":
        d["root_href"] = task_href(slug, payload["root_id"])
    if responders is not None:
        d["responder_status"] = [
            _responder_entry(e).model_dump(mode="json") for e in responders
        ]
    else:
        d["responder_status"] = []
    return d


# ---------------------------------------------------------------------------
# Task 20 — GET endpoints
# ---------------------------------------------------------------------------


@router.get(
    "/threads", response_model=ThreadListResponse | ThreadListPageResponse,
    responses={400: {"description": "invalid_thread_cursor: malformed or wrong-scope continuation"},
               422: {"description": "Invalid query or pagination combination"}},
)
async def list_threads_endpoint(
    slug: str,
    org: OrgDep,
    request: Request,
    status: str | None = None,
    limit: int = 50,
    page_size: Annotated[int | None, Query(ge=1, le=100, description="Opt in to pages; cannot be combined with explicit limit")] = None,
    cursor: Annotated[str | None, Query(description="Requires page_size; bound to org, bucket and page size")] = None,
) -> ThreadListResponse | ThreadListPageResponse:
    if (page_size is None and cursor is not None) or (page_size is not None and "limit" in request.query_params):
        raise HTTPException(status_code=422, detail={"code": "invalid_thread_pagination"})
    if page_size is not None:
        if status not in (None, "open", "archived"):
            raise HTTPException(status_code=422, detail={"code": "invalid_thread_bucket"})
        try:
            page = org.db.list_threads_page(org=slug, status=status, page_size=page_size, cursor=cursor)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"code": "invalid_thread_cursor"}) from exc
        participants = page.pop("participants")
        page["threads"] = [_thread_row_to_dict(t, participants=participants[t.id]) for t in page["threads"]]
        return ThreadListPageResponse(**page)
    rows = org.db.list_threads(status=status, limit=min(limit, 500))
    participants = org.db.list_thread_participant_names_for_threads([t.id for t in rows])
    return ThreadListResponse(
        threads=[_thread_row_to_dict(t, participants=participants[t.id]) for t in rows]
    )


# ---------------------------------------------------------------------------
# Task 31 — SSE endpoints (/threads/events + /threads/{id}/tail)
# NOTE: /threads/events must be registered BEFORE /threads/{thread_id} so
# FastAPI does not match the literal "events" as a thread_id path param.
# ---------------------------------------------------------------------------


@router.get("/threads/events")
async def threads_inbox_events_endpoint(
    slug: str,
    org: OrgStreamDep,
    request: Request,
) -> StreamingResponse:
    async def gen():
        from runtime.daemon.event_bus import thread_inbox_topic
        async for event in _stream_org_events(request, org, thread_inbox_topic(slug)):
            yield f"data: {_json.dumps(event)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@router.get("/threads/{thread_id}/tail")
async def tail_thread_endpoint(
    slug: str,
    thread_id: str,
    org: OrgStreamDep,
    request: Request,
    since_seq: int = 0,
) -> StreamingResponse:
    t = org.db.get_thread(thread_id)
    if t is None:
        raise HTTPException(status_code=404, detail={"code": "not_found"})

    async def gen():
        # Replay missed messages first (not via the bus — directly from DB).
        with _stream_org_reader(request, org):
            artifact_service(org)
            messages = org.db.list_thread_messages(thread_id, since_seq=since_seq, limit=1000)
        for m in messages:
            yield f"data: {_json.dumps(_msg_to_dict(m))}\n\n"
        # Live updates via the event bus.
        from runtime.daemon.event_bus import thread_topic
        async for event in _stream_org_events(request, org, thread_topic(thread_id)):
            yield f"data: {_json.dumps(event)}\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")


@router.get("/threads/{thread_id}")
async def get_thread_endpoint(
    slug: str,
    thread_id: str,
    org: OrgDep,
    request: Request,
) -> dict:
    """Return thread detail including authoritative ``reply_delivery``.

    Pair precedence is running > queued > held > retry_required > settled
    omission. Held requires an OPEN exchange plus matching HELD participant
    deferral; it is neutral waiting, never subprocess or fault evidence.
    """
    t = org.db.get_thread(thread_id)
    if t is None:
        raise HTTPException(status_code=404, detail={"code": "not_found"})
    participants = [p.agent_name for p in org.db.list_thread_participants(thread_id)]
    artifact_service(org)
    msgs = org.db.list_thread_messages(thread_id, limit=200)
    cards = message_cards(org.db, thread_id, msgs)
    responders_by_seq = org.db.list_invocations_for_thread_grouped_by_seq(thread_id)
    d = _thread_row_to_dict(t)
    d["participants"] = participants
    d["guests"] = await joined_thread(_guests_with_activity, org, request, thread_id)
    # Pass responders unconditionally: the grouped query returns reply and
    # task_followup invocations keyed by their OWN triggering_seq (every
    # invocation carries its authoritative purpose on the wire — TASK-5553 —
    # so a REPLY wake anchored on a SYSTEM row is still classified as a
    # REPLY). The blanket lookup surfaces the followup in-flight strip on its
    # system row without contaminating message rows.
    d["messages"] = [
        _msg_to_dict(m, responders=responders_by_seq.get(m.seq), slug=slug, card=cards.get(m.id))
        for m in msgs
    ]
    d["reply_delivery"] = [
        p.model_dump(mode="json")
        for p in org.db.list_reply_delivery_projections(thread_id)
    ]
    return d


def _guests_with_activity(org: Any, request: Request, thread_id: str) -> list[dict]:
    """Detail-only seat activity (THR-362 spec §7 item 2, §13.2).

    ``listening`` is True while the seat has an open ``wait_for_messages``
    call: the guest MCP route keeps ``(id(org), guest_id)`` in the in-process
    ``app.state.guest_waiters`` set for exactly that call. ``read_from_seq`` is
    the seat's read floor (0 = whole thread, else the first readable seq), so
    the web counts new messages only inside the guest's read scope. Neither
    field is a credential; invite/new-code responses keep their projection.
    """
    guests = org.db.list_thread_guests(thread_id)
    if not guests:
        return guests
    waiters = getattr(request.app.state, "guest_waiters", None) or set()
    with org.db._lock:
        floors = {row["guest_id"]: row["read_from_seq"] for row in org.db._conn.execute(
            "SELECT guest_id, read_from_seq FROM thread_guests WHERE thread_id=?", (thread_id,),
        )}
    out = []
    for guest in guests:
        seat_id = guest["id"].removeprefix("guest:")
        out.append({**guest, "read_from_seq": floors.get(seat_id, 0),
                    "listening": guest["state"] == "joined" and (id(org), seat_id) in waiters})
    return out


class ThreadGuestView(BaseModel):
    id: str
    label: str
    app: Literal["codex_desktop", "claude_desktop"]
    state: Literal["invited", "joined", "ended"]
    expires_at: str
    last_seen_at: str | None
    last_read_seq: int


class InviteThreadGuestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    app_id: Literal["codex_desktop", "claude_desktop"]
    expires: Literal["1h", "24h", "7d"] = "24h"
    from_now: bool = False


class ThreadGuestInviteResponse(BaseModel):
    guest: ThreadGuestView
    invite_code: str
    prompt: str


def _require_guest_loopback(request: Request) -> None:
    if request.client is None or request.client.host not in {"127.0.0.1", "::1", "localhost"}:
        raise HTTPException(status_code=403, detail={"code": "not_localhost"})


_guest_write_dependencies = [Depends(_require_human), Depends(_require_guest_loopback)]


@router.post("/threads/{thread_id}/guests", dependencies=_guest_write_dependencies,
             response_model=ThreadGuestInviteResponse)
async def invite_thread_guest_endpoint(
    slug: str, thread_id: str, body: InviteThreadGuestBody, org: OrgDep, response: Response,
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    try:
        async with org.db_lock:
            result = org.db.invite_thread_guest(thread_id, **body.model_dump())
    except ThreadGuestError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code}) from exc
    await _publish_thread_event(org, slug, thread_id=thread_id, seq=None, speaker="founder",
                                kind="system", preview="guest invited")
    return result


@router.post("/threads/{thread_id}/guests/{guest_id}/new-code", dependencies=_guest_write_dependencies,
             response_model=ThreadGuestInviteResponse)
async def replace_thread_guest_code_endpoint(
    slug: str, thread_id: str, guest_id: str, org: OrgDep, response: Response,
) -> dict:
    response.headers["Cache-Control"] = "no-store"
    try:
        async with org.db_lock:
            return org.db.replace_thread_guest_code(thread_id, guest_id)
    except ThreadGuestError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code}) from exc


@router.post("/threads/{thread_id}/guests/{guest_id}/revoke", dependencies=_guest_write_dependencies,
             response_model=ThreadGuestView)
async def revoke_thread_guest_endpoint(
    slug: str, thread_id: str, guest_id: str, org: OrgDep,
) -> dict:
    try:
        async with org.db_lock:
            result = org.db.revoke_thread_guest(thread_id, guest_id)
    except ThreadGuestError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code}) from exc
    await _publish_thread_event(org, slug, thread_id=thread_id, seq=None, speaker="founder",
                                kind="system", preview="guest ended")
    return result


@router.get("/threads/{thread_id}/messages")
async def list_thread_messages_endpoint(
    slug: str,
    thread_id: str,
    org: OrgDep,
    since_seq: int = 0,
    limit: int = 200,
) -> dict:
    """Page messages with the same authoritative ``reply_delivery`` contract.

    Pair precedence is running > queued > held > retry_required > settled
    omission. Terminal reason is historical metadata exposed only for a
    genuine current retry, never classification proof for held.
    """
    t = org.db.get_thread(thread_id)
    if t is None:
        raise HTTPException(status_code=404, detail={"code": "not_found"})
    effective_limit = min(limit, 1000)
    fetch_limit = effective_limit + 1
    artifact_service(org)
    msgs = org.db.list_thread_messages(thread_id, since_seq=since_seq, limit=fetch_limit)
    has_more = len(msgs) > effective_limit
    if has_more:
        msgs = msgs[:effective_limit]
    next_since_seq = msgs[-1].seq if msgs else since_seq
    cards = message_cards(org.db, thread_id, msgs)
    responders_by_seq = org.db.list_invocations_for_thread_grouped_by_seq(thread_id)
    # Unconditional responders lookup — see get_thread_endpoint: entries are
    # keyed by their own triggering_seq and carry the authoritative purpose on
    # the wire (TASK-5553), so a REPLY anchored on a system row stays a REPLY.
    return {
        "messages": [
            _msg_to_dict(m, responders=responders_by_seq.get(m.seq), slug=slug, card=cards.get(m.id))
            for m in msgs
        ],
        "has_more": has_more,
        "next_since_seq": next_since_seq,
        "reply_delivery": [
            p.model_dump(mode="json")
            for p in org.db.list_reply_delivery_projections(thread_id)
        ],
    }


# ---------------------------------------------------------------------------
# THR-061 PR-1 — GET /threads/{thread_id}/tasks
# ---------------------------------------------------------------------------


@router.get("/threads/{thread_id}/tasks")
async def list_thread_tasks_endpoint(
    slug: str,
    thread_id: str,
    org: OrgDep,
) -> list[dict]:
    """Return native tasks and manually linked roots once, newest first."""
    try:
        with org.db._memory_collection_read_budget(), org.db.coherent_read_view():
            t = org.db.get_thread(thread_id)
            if t is None:
                raise HTTPException(status_code=404, detail={"code": "not_found"})
            return thread_tasks(org.db, thread_id)
    except (CensusReadUnavailable, TaskThreadOriginUnavailable) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc


# ---------------------------------------------------------------------------
# Task 21 — POST /threads/{id}/reply
# ---------------------------------------------------------------------------


class ThreadResolutionBody(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    next_owner: str | None = None


class ReplyBody(BaseModel):
    thread_id: str
    invocation_token: str
    speaker: str
    body_markdown: str = ""
    attachments: list[AttachmentRefBody] = Field(default_factory=list)
    in_response_to_seq: int
    resolution: ThreadResolutionBody | None = None
    file_commit: FileCommit | None = None


def _validate_invocation_token(
    org,
    *,
    token: str,
    expected_agent: str,
    expected_thread_id: str,
    require_purposes: list[ThreadInvocationPurpose],
):
    inv = org.db.get_pending_invocation(token)
    if inv is None:
        any_inv = org.db.get_invocation_any_status(token)
        if any_inv is None:
            raise HTTPException(
                status_code=401,
                detail={"code": "invocation_token_invalid"},
            )
        raise HTTPException(
            status_code=409,
            detail={"code": "invocation_token_consumed", "status": any_inv.status.value},
        )
    if inv.thread_id != expected_thread_id or inv.agent_name != expected_agent:
        raise HTTPException(
            status_code=401,
            detail={"code": "invocation_token_invalid", "reason": "mismatch"},
        )
    if inv.purpose not in require_purposes:
        raise HTTPException(
            status_code=400,
            detail={
                "code": "wrong_invocation_purpose",
                "actual": inv.purpose.value,
                "required": [p.value for p in require_purposes],
            },
        )
    return inv


@router.post("/threads/{thread_id}/reply")
async def reply_thread_endpoint(
    slug: str, thread_id: str, body: ReplyBody, org: OrgDep, request: Request = None,
) -> dict:
    if body.file_commit is not None:
        return await _file_send(request, org, body, mode='reply', thread_id=thread_id)
    t = org.db.get_thread(thread_id)
    if t is None:
        raise HTTPException(status_code=404, detail={"code": "not_found"})
    if t.status is not ThreadStatus.OPEN:
        raise HTTPException(status_code=400, detail={"code": "thread_not_open"})

    if body.resolution is not None and not body.body_markdown.strip():
        raise HTTPException(status_code=422, detail={"code": "resolution_body_required"})

    _validate_invocation_token(
        org, token=body.invocation_token,
        expected_agent=body.speaker, expected_thread_id=thread_id,
        require_purposes=[
            ThreadInvocationPurpose.REPLY,
            ThreadInvocationPurpose.BOOTSTRAP,
            ThreadInvocationPurpose.TASK_FOLLOWUP,
        ],
    )
    if not org.db.is_thread_participant(thread_id, body.speaker):
        raise HTTPException(status_code=403, detail={"code": "not_participant"})
    # _verify_addressed removed: broadcast model; any participant can reply to
    # any message as long as they hold a valid invocation token.

    if body.attachments:
        _screen_legacy_file_mentions(body.body_markdown)
    await _admit_message(org, body.body_markdown, body.attachments, thread_id=thread_id)
    attachments = _normalize_all_attachments(
        org, body.attachments, uploaded_by=body.speaker, thread_id=thread_id,
    )
    body_text = _normalize_message_body(body.body_markdown, attachments)
    tokens_to_enqueue: list[str] = []
    async with org.db_lock:
        inv = org.db.get_pending_invocation(body.invocation_token)
        if inv is None:
            raise HTTPException(status_code=409, detail={"code": "invocation_token_consumed"})
        _validate_message_addresses(org, body_text)
        try:
            seq, settlement, arrivals = org.db.reply_conversational(
                thread_id=thread_id,
                speaker=body.speaker,
                body_markdown=body_text,
                attachments=attachments,
                token=body.invocation_token,
                token_purpose=inv.purpose,
                resolve=body.resolution is not None,
                resolution_next_owner=body.resolution.next_owner if body.resolution is not None else None,
                resolution_teams=org.teams,
                resolution_agents={a.name for a in prompt_loader.list_agents(OrgPaths(org.root))}
                    if body.resolution is not None else None,
            )
        except ThreadResolutionError as exc:
            raise HTTPException(status_code=exc.status_code, detail={"code": exc.code}) from exc
        org.db.increment_thread_turns_used(thread_id, by=1)
        AuditLogger(org.db).log_thread_message_sent(
            thread_id, seq=seq, speaker=body.speaker, kind="message",
            attachment_names=[a.artifact_name for a in attachments],
        )
        tokens_to_enqueue.extend(
            a.invocation_token for a in arrivals if a.invocation_token is not None
        )
        if settlement is not None and settlement.follow_on_token is not None:
            tokens_to_enqueue.append(settlement.follow_on_token)

    for token in tokens_to_enqueue:
        await org.thread_queue.put(ThreadJob(org_slug=slug, invocation_token=token))

    await _publish_thread_event(
        org, slug,
        thread_id=thread_id, seq=seq, speaker=body.speaker,
        kind="message",
        preview=body_text or _attachments_preview(attachments),
        status="open",
    )

    if body.resolution is not None:
        await maybe_auto_archive_thread(org, thread_id, "resolving_reply")
    return {"thread_id": thread_id, "seq": seq, "kind": "message"}


# ---------------------------------------------------------------------------
# Task 22 — POST /threads/{id}/decline
# ---------------------------------------------------------------------------


class DeclineBody(BaseModel):
    thread_id: str
    invocation_token: str
    speaker: str
    reason: str | None = None
    in_response_to_seq: int
    resolution: ThreadResolutionBody | None = None


@router.post("/threads/{thread_id}/decline")
async def decline_thread_endpoint(
    slug: str, thread_id: str, body: DeclineBody, org: OrgDep,
) -> dict:
    t = org.db.get_thread(thread_id)
    if t is None:
        raise HTTPException(status_code=404, detail={"code": "not_found"})
    if t.status is not ThreadStatus.OPEN:
        raise HTTPException(status_code=400, detail={"code": "thread_not_open"})
    _validate_invocation_token(
        org, token=body.invocation_token,
        expected_agent=body.speaker, expected_thread_id=thread_id,
        require_purposes=[
            ThreadInvocationPurpose.REPLY,
            ThreadInvocationPurpose.BOOTSTRAP,
            ThreadInvocationPurpose.TASK_FOLLOWUP,
        ],
    )
    if not org.db.is_thread_participant(thread_id, body.speaker):
        raise HTTPException(status_code=403, detail={"code": "not_participant"})
    # _verify_addressed removed: broadcast model; any participant can decline
    # any message as long as they hold a valid invocation token.

    reason = body.reason.strip() if body.reason else None
    if body.resolution is not None and not reason:
        raise HTTPException(status_code=422, detail={"code": "resolution_reason_required"})
    await admit_async(org.root, body.reason, reason)
    tokens_to_enqueue: list[str] = []
    async with org.db_lock:
        inv = org.db.get_pending_invocation(body.invocation_token)
        if inv is None:
            raise HTTPException(status_code=409, detail={"code": "invocation_token_consumed"})
        if body.resolution is not None or inv.purpose is ThreadInvocationPurpose.REPLY:
            try:
                settlement, catch_up = org.db.settle_conversational_reply_with_exchange(
                    token=body.invocation_token, outcome="decline", decline_reason=reason,
                    resolve=body.resolution is not None, thread_id=thread_id, speaker=body.speaker,
                    resolution_next_owner=body.resolution.next_owner if body.resolution is not None else None,
                    resolution_teams=org.teams,
                    resolution_agents={a.name for a in prompt_loader.list_agents(OrgPaths(org.root))}
                        if body.resolution is not None else None,
                )
            except ThreadResolutionError as exc:
                raise HTTPException(status_code=exc.status_code, detail={"code": exc.code}) from exc
            if settlement is None and body.resolution is None:
                # Legacy/stale pending REPLY not owned by delivery state.
                ok = org.db.mark_invocation_declined(
                    body.invocation_token, decline_reason=reason,
                )
            else:
                ok = True
                if settlement is not None and settlement.follow_on_token is not None:
                    tokens_to_enqueue.append(settlement.follow_on_token)
                # TASK-5966: catch-up tokens minted by the closure evaluation
                # at this settlement (decline route owns the enqueue).
                tokens_to_enqueue.extend(
                    a.invocation_token for a in catch_up
                    if a.invocation_token is not None
                )
        else:
            ok = org.db.mark_invocation_declined(
                body.invocation_token, decline_reason=reason,
            )
        if not ok:
            raise HTTPException(status_code=409, detail={"code": "invocation_token_consumed"})
        AuditLogger(org.db).log_thread_decline_consumed(
            thread_id, agent_name=body.speaker, reason=reason,
        )
        # No thread_messages row, no turns_used increment (spec §6: silent decline).
    for token in tokens_to_enqueue:
        await org.thread_queue.put(ThreadJob(org_slug=slug, invocation_token=token))
    await _publish_thread_event(
        org, slug,
        thread_id=thread_id, seq=None, speaker=body.speaker,
        kind="decline_status", preview=None, status="open",
    )

    if body.resolution is not None:
        await maybe_auto_archive_thread(org, thread_id, "resolving_decline")
    return {"thread_id": thread_id, "status": "declined"}


# ---------------------------------------------------------------------------
# Task 23 — POST /threads/{id}/dispatch
# ---------------------------------------------------------------------------


class DispatchBody(BaseModel):
    model: str | None = None
    reasoning_effort: str | None = None
    thread_id: str
    invocation_token: str
    dispatcher: str
    brief: str
    target_agent: str | None = None
    team: str | None = None
    # THR-018 §3a: optionally name an escalated or in_progress(delegated) predecessor
    # that this continuation supersedes. Honored ONLY for a manager-authorized
    # dispatch (maker-checker); a worker self-dispatch must NEVER auto-close it.
    resolves: str | None = None
    attributes: dict[str, Any] = Field(
        default_factory=dict,
        description="This task's explicit initial values by current attribute key; omitted means empty admission",
    )

    @field_validator("attributes", mode="before")
    @classmethod
    def attribute_object(cls, value: Any) -> dict:
        if not isinstance(value, dict):
            raise HTTPException(422, detail={"code": "attribute_validation_failed",
                                             "errors": {"attributes": ["expected_object"]}})
        return value


class ThreadDispatchResponse(BaseModel):
    task_id: str
    team: str
    assigned_agent: str
    dispatched_from_thread_id: str
    system_message_seq: int
    superseded_task_id: str | None = None
    replayed: bool = False
    model_override: str | None = None
    reasoning_effort_override: str | None = None
    override_source: Literal["founder", "manager"] | None = None
    effective_model: str | None = None
    effective_reasoning_effort: str | None = None
    model_source: Literal["founder", "manager", "agent_default"] = "agent_default"
    reasoning_effort_source: Literal["founder", "manager", "agent_default"] = "agent_default"


@router.post("/threads/{thread_id}/dispatch", response_model=ThreadDispatchResponse)
async def dispatch_from_thread_endpoint(
    slug: str, thread_id: str, body: DispatchBody, org: OrgDep, request: Request,
) -> dict:
    root_transitions = _RootWorktreeTransitions()
    root_tail_failed = False
    try:
        state: DaemonState = request.app.state.daemon
        t = org.db.get_thread(thread_id)
        if t is None:
            raise HTTPException(status_code=404, detail={"code": "not_found"})
        if t.status is not ThreadStatus.OPEN:
            raise HTTPException(status_code=400, detail={"code": "thread_not_open"})
        brief = body.brief.strip()
        if not brief:
            raise HTTPException(status_code=422, detail={"code": "empty_brief"})
        if body.team is not None and not body.team.strip():
            raise HTTPException(status_code=422, detail={"code": "empty_team"})
        if body.target_agent is not None and not body.target_agent.strip():
            raise HTTPException(status_code=422, detail={"code": "empty_target_agent"})

        inv = _validate_invocation_token(
            org, token=body.invocation_token,
            expected_agent=body.dispatcher, expected_thread_id=thread_id,
            require_purposes=[
                ThreadInvocationPurpose.REPLY,
                ThreadInvocationPurpose.BOOTSTRAP,
                ThreadInvocationPurpose.TASK_FOLLOWUP,
            ],
        )
        if not org.db.is_thread_participant(thread_id, body.dispatcher):
            raise HTTPException(status_code=403, detail={"code": "not_participant"})
        if org.teams is None:
            raise HTTPException(status_code=403, detail={"code": "teams_registry_unavailable"})

        dispatcher = body.dispatcher
        async with org.teams_lock:
            is_manager = org.teams.is_team_manager(dispatcher)
            dispatcher_team = (
                org.teams.team_for_manager(dispatcher) if is_manager
                else org.teams.team_for_agent(dispatcher)
            )
            if dispatcher_team is None:
                raise HTTPException(status_code=403, detail={"code": "dispatcher_team_unknown"})
            effective_team = body.team if body.team is not None else dispatcher_team
            if effective_team != dispatcher_team:
                raise HTTPException(
                    status_code=403,
                    detail={"code": "thread_dispatch_team_override_forbidden",
                            "dispatcher_team": dispatcher_team,
                            "requested_team": effective_team,
                            "hint": SELF_DISPATCH_HINT},
                )
            effective_target = body.target_agent if body.target_agent is not None else dispatcher
            if effective_target != dispatcher:
                raise HTTPException(
                    status_code=403,
                    detail={"code": "thread_dispatch_must_be_self",
                            "dispatcher": dispatcher,
                            "requested_target": effective_target,
                            "hint": SELF_DISPATCH_HINT},
                )
            if inv.purpose is ThreadInvocationPurpose.TASK_FOLLOWUP and not is_manager:
                raise HTTPException(
                    status_code=403,
                    detail={"code": "task_followup_dispatch_manager_required"},
                )

        org_paths = OrgPaths(root=org.root)
        agent_def = prompt_loader.load_agent(org_paths, effective_target)
        workspace_exists = (org.root / "workspaces" / effective_target).exists()
        if agent_def is None or not workspace_exists:
            raise HTTPException(status_code=404, detail={"code": "unknown_agent", "agent": effective_target})

        # THR-018 §3a forcing function: an optional `resolves` names a blocked
        # predecessor that this thread-dispatched continuation supersedes. The
        # maker-checker boundary: ONLY a founder/manager-authorized dispatch may
        # auto-close a predecessor — a worker self-dispatch must NEVER. (The founder
        # closes via `revisit`; managers close in-lineage via this thread path.)
        # Validated before the task is created so an ineligible/unauthorized supersede
        # rejects cleanly without orphaning a new root.
        resolves = body.resolves.strip() if body.resolves else None
        if inv.purpose is ThreadInvocationPurpose.TASK_FOLLOWUP and resolves:
            raise HTTPException(status_code=400, detail={"code": "task_followup_dispatch_resolves_forbidden"})
        if resolves:
            if not is_manager:
                raise HTTPException(
                    status_code=403,
                    detail={"code": "thread_supersede_not_authorized",
                            "dispatcher": dispatcher, "resolves": resolves},
                )
            if not _task_in_thread_lineage(org, resolves, thread_id):
                raise HTTPException(status_code=409, detail={"code": "task_not_in_thread_lineage"})
            from runtime.orchestrator.task_pause import assert_origin_unheld
            assert_origin_unheld(org, resolves)
        from runtime.daemon.routes.tasks import _validated_task_overrides, _task_selection_view

        await admit_async(org.root, body.brief, brief, body.model, body.attributes)
        definitions = None
        def dispatch_selection() -> tuple[dict, dict]:
            selection = _validated_task_overrides(
                org, effective_target, body.model, body.reasoning_effort, "manager", definitions=definitions,
            )
            selected = TaskRecord(id="pending", brief=brief, assigned_agent=effective_target, **selection)
            applied = _task_selection_view(selected, org, definitions) if body.model is not None or body.reasoning_effort is not None else {}
            return selection, applied

        digest_parts = [brief, effective_team, effective_target, resolves or "", inv.purpose.value]
        if body.model is not None or body.reasoning_effort is not None:
            digest_parts.append([body.model, body.reasoning_effort])
        if body.attributes:
            # Keep the existing empty-map identity, independent of JSON key order.
            digest_parts.append({"attributes": dict(sorted(body.attributes.items()))})
        request_digest = hashlib.sha256(_json.dumps(
            digest_parts,
            ensure_ascii=False, separators=(",", ":"),
        ).encode("utf-8")).hexdigest()
        async with org.db_lock:
            if org.db.get_pending_invocation(body.invocation_token) is None:
                raise HTTPException(status_code=409, detail={"code": "invocation_token_consumed"})
            if org.db.get_thread(thread_id).status is not ThreadStatus.OPEN:
                raise HTTPException(status_code=400, detail={"code": "thread_not_open"})
            replay = org.db.get_thread_dispatch(body.invocation_token, request_digest)
            if replay is not None:
                from runtime.daemon.routes.tasks import _enqueue_pending_thread_successor
                _enqueue_pending_thread_successor(org, state, replay["task_id"])
                return {**replay, **_task_selection_view(org.db.get_task(replay["task_id"]), org), "dispatched_from_thread_id": thread_id,
                        "superseded_task_id": resolves or None, "replayed": True}

        predecessor = None
        pred_block_kind = None
        if inv.purpose is ThreadInvocationPurpose.TASK_FOLLOWUP:
            async with org.teams_lock:
                if not org.teams.is_team_manager(dispatcher):
                    raise HTTPException(
                        status_code=403,
                        detail={"code": "task_followup_dispatch_manager_required"},
                    )
                async with org.db_lock:
                    selection, applied = dispatch_selection()
                    result = org.db.dispatch_task_followup_replacement(
                        token=body.invocation_token,
                        thread_id=thread_id,
                        dispatcher=dispatcher,
                        task=TaskRecord(
                            id="pending", brief=brief, team=effective_team,
                            assigned_agent=effective_target,
                            dispatched_from_thread_id=thread_id, **selection,
                        ),
                        team=effective_team, request_digest=request_digest, applied_settings=applied,
                        attributes=body.attributes,
                    )
            if not result["ok"]:
                raise HTTPException(status_code=409, detail={"code": result["code"]})
            if result["replayed"]:
                from runtime.daemon.routes.tasks import _enqueue_pending_thread_successor
                _enqueue_pending_thread_successor(org, state, result["task_id"])
                return {key: result[key] for key in (
                    "task_id", "team", "assigned_agent", "system_message_seq",
                )} | {**_task_selection_view(org.db.get_task(result["task_id"]), org), "dispatched_from_thread_id": thread_id, "replayed": True}
            sys_seq = result["system_message_seq"]
            task_id = result["task_id"]
        else:
            async with org.db_lock:
                # Load outside synchronous DB ownership; validation stays after
                # the locked token/replay and predecessor/origin refusals.
                definitions = {effective_target: prompt_loader.load_agent(org_paths, effective_target)}
                from runtime.orchestrator.task_pause import origin_guard
                with origin_guard(org, resolves), org.db.thread_continuation_transaction():
                    if org.db.get_pending_invocation(body.invocation_token) is None:
                        raise HTTPException(status_code=409, detail={"code": "invocation_token_consumed"})
                    replay = org.db.get_thread_dispatch(body.invocation_token, request_digest)
                    if replay is not None:
                        result = {"ok": True, "replayed": True, **replay}
                    else:
                        if resolves:
                            from runtime.daemon.routes.tasks import _eligible_supersede_block_kind
                            predecessor = org.db.get_task(resolves)
                            if predecessor is None:
                                raise HTTPException(
                                    status_code=404,
                                    detail={"code": "predecessor_not_found", "resolves": resolves},
                                )
                            from runtime.orchestrator.task_pause import assert_origin_unheld
                            assert_origin_unheld(org, resolves)
                            pred_block_kind = _eligible_supersede_block_kind(org, predecessor)
                            if pred_block_kind is None:
                                raise HTTPException(
                                    status_code=409,
                                    detail={"code": "predecessor_not_supersedable",
                                            "resolves": resolves,
                                            "predecessor_status": predecessor.status.value},
                                )

                        selection, applied = dispatch_selection()
                        validate_initial_attributes(org.db, body.attributes)
                        task_id = org.db.next_task_id()
                        result = org.db._dispatch_thread_task_uncommitted(
                            token=body.invocation_token, thread_id=thread_id, dispatcher=dispatcher,
                            task=TaskRecord(
                                id=task_id, brief=brief, team=effective_team,
                                assigned_agent=effective_target, dispatched_from_thread_id=thread_id, **selection,
                            ),
                            request_digest=request_digest, applied_settings=applied,
                        )
                        if not result["ok"]:
                            raise HTTPException(status_code=409, detail={"code": result["code"]})
                        if not result["replayed"]:
                            write_initial_attributes_uncommitted(
                                org.db, task_id, body.attributes, actor_id=dispatcher, actor_kind="agent",
                            )
                        sys_seq = result["system_message_seq"]
                        audit = AuditLogger(org.db)
                        # Canonical supersede tail shared with resolve_escalation_in_process
                        # (THR-080 #4).  Closes predecessor + revisit family, wakes parents,
                        # and emits thread followups.
                        if resolves and predecessor is not None:
                            from runtime.daemon.routes.tasks import (
                                _close_predecessor_family_and_run_tail,
                            )
                            _close_predecessor_family_and_run_tail(
                                org, audit,
                                predecessor=predecessor,
                                successor_root=task_id,
                                pred_block_kind=pred_block_kind,
                                actor="thread-dispatch",
                                note_suffix=f"thread {thread_id} dispatch by {dispatcher}",
                                thread_id=thread_id,
                                close_revisit_family=True,
                                root_transitions=root_transitions, uncommitted=True,
                            )

            if result["replayed"]:
                from runtime.daemon.routes.tasks import _enqueue_pending_thread_successor
                _enqueue_pending_thread_successor(org, state, result["task_id"])
                return {key: result[key] for key in (
                    "task_id", "team", "assigned_agent", "system_message_seq",
                )} | {**_task_selection_view(org.db.get_task(result["task_id"]), org), "dispatched_from_thread_id": thread_id,
                     "superseded_task_id": resolves or None, "replayed": True}

        try:
            state.queue.enqueue_if_absent(
                slug, task_id, publisher=lambda: enqueue_task(state, slug, task_id),
            )
        finally:
            from runtime.daemon.routes.tasks import _run_superseded_task_tail
            _run_superseded_task_tail(org, org.db.superseded_tasks_for_successor(task_id))

        await _publish_thread_event(
            org, slug,
            thread_id=thread_id, seq=sys_seq, speaker=dispatcher,
            kind="system", preview=brief[:160], status="open",
        )

        return {
            "task_id": task_id,
            "team": effective_team,
            "assigned_agent": effective_target,
            "dispatched_from_thread_id": thread_id,
            "system_message_seq": sys_seq,
            "superseded_task_id": resolves if (resolves and predecessor is not None) else None,
            "replayed": False,
            **_task_selection_view(org.db.get_task(task_id), org),
        }
    except AttributeValidationError as exc:
        root_tail_failed = True
        raise HTTPException(422, detail={"code": "attribute_validation_failed", "errors": exc.errors}) from exc
    except (AttributeStoreError, sqlite3.Error) as exc:
        root_tail_failed = True
        raise HTTPException(503, detail={"code": "attribute_storage_unavailable"}) from exc
    except BaseException:
        root_tail_failed = True
        raise
    finally:
        if root_transitions:
            await _await_root_worktree_batch(org.orchestrator, root_transitions, teardown_incomplete=root_tail_failed)


# ---------------------------------------------------------------------------
# THR-080 — POST /threads/{id}/resolve-escalation (thread-reachable resolution)
# ---------------------------------------------------------------------------


class ThreadResolveEscalationBody(BaseModel):
    # Keep retired THR-166 envelope keys available to the route.  Pydantic's
    # default extra-ignore behavior would otherwise erase the evidence needed
    # to reject a retired request before it reaches the human resolver.
    model_config = ConfigDict(extra="allow")

    task_id: str
    decision: str  # "supersede" | "continue"
    rationale: str = ""
    # For supersede: the brief for the successor task.
    brief: str = ""
    # THR-080 #2: authority is validated via invocation token, not
    # client-supplied actor. The dispatcher field names the agent whose
    # invocation token is being presented.
    invocation_token: str = ""
    dispatcher: str = ""
_RETIRED_THR166_FIELDS = frozenset({
    "policy_id", "policy_version", "policy_provenance", "continuation_class",
    "attestation_checks", "evidence",
})


def _reject_retired_th166_envelope(body: BaseModel) -> None:
    """Reject legacy autonomous-continuation envelopes by key presence.

    Values are intentionally never echoed: empty, null, malformed, and valid
    values all identify the retired contract equally.
    """
    if _RETIRED_THR166_FIELDS.intersection(body.model_extra or {}):
        raise HTTPException(status_code=410, detail={"code": "retired_autonomous_continuation"})


class ThreadResolveEscalationResponse(BaseModel):
    ok: bool
    task_id: str
    new_status: str
    replayed: bool = False


@router.post(
    "/threads/{thread_id}/resolve-escalation",
    response_model=ThreadResolveEscalationResponse,
    description="Resolve escalations during REPLY, BOOTSTRAP or TASK_FOLLOWUP; "
                "the invocation remains pending until reply or decline.",
    responses={410: {"description": (
        "Retired autonomous continuation (`retired_autonomous_continuation`): "
        "any presence of policy_id, policy_version, policy_provenance, "
        "continuation_class, attestation_checks, or evidence is rejected; "
        "an agent thread continue is retired even without those fields."
    )}},
)
async def resolve_escalation_from_thread(
    slug: str, thread_id: str, body: ThreadResolveEscalationBody,
    org: OrgDep, request: Request,
) -> dict:
    """Resolve an escalated task from the thread surface.

    Delegates the retained thread supersede operation to the shared human
    resolver.  Autonomous thread continuation was retired with THR-166.

    Fail-closed gating (memo §3): the task must be in THIS thread's lineage.
    Manager/founder authority is validated via invocation token — the actor
    is DERIVED from the validated dispatcher, never client-supplied (THR-080 #2).
    """
    state: DaemonState = request.app.state.daemon

    # Load thread and validate it's open.
    t = org.db.get_thread(thread_id)
    if t is None:
        raise HTTPException(status_code=404, detail={"code": "thread_not_found"})

    if t.status is not ThreadStatus.OPEN:
        raise HTTPException(status_code=400, detail={"code": "thread_not_open"})

    _reject_retired_th166_envelope(body)
    if body.decision == "continue":
        raise HTTPException(
            status_code=410,
            detail={"code": "retired_autonomous_continuation"},
        )
    if body.decision != "supersede":
        raise HTTPException(status_code=400, detail={"code": "invalid_decision"})

    # THR-080 #2: Validate authority via invocation token, mirroring
    # the dispatch route pattern. Derive actor from the validated
    # dispatcher — never from a client-supplied body field.
    if not body.invocation_token.strip() or not body.dispatcher.strip():
        raise HTTPException(
            status_code=422,
            detail={"code": "missing_invocation_token"},
        )
    _validate_invocation_token(
        org,
        token=body.invocation_token,
        expected_agent=body.dispatcher,
        expected_thread_id=thread_id,
        require_purposes=[ThreadInvocationPurpose.REPLY, ThreadInvocationPurpose.BOOTSTRAP,
                          ThreadInvocationPurpose.TASK_FOLLOWUP],
    )
    if not org.db.is_thread_participant(thread_id, body.dispatcher):
        raise HTTPException(
            status_code=403,
            detail={"code": "not_participant"},
        )

    # Manager/founder authority required for resolution (mirrors dispatch
    # {resolves:} authority gate).
    dispatcher = body.dispatcher
    if org.teams is None:
        raise HTTPException(status_code=403, detail={"code": "teams_registry_unavailable"})
    async with org.teams_lock:
        is_manager = org.teams.is_team_manager(dispatcher)
    if not is_manager:
        raise HTTPException(
            status_code=403,
            detail={
                "code": "resolve_escalation_not_authorized",
                "dispatcher": dispatcher,
                "remedy": "Manager or founder authority required. "
                          "Use supersede via a manager thread-dispatch, "
                          "or ask a manager to continue this escalation.",
            },
        )
    # Actor derived from the validated dispatcher, not client-supplied.
    actor = dispatcher

    # Validate the target task exists and is in this thread's lineage.
    from runtime.daemon.routes.tasks import resolve_escalation_in_process
    task = org.db.get_task(body.task_id)
    if task is None:
        raise HTTPException(status_code=404, detail={"code": "task_not_found"})

    # Thread-lineage check: the task must either be dispatched from this
    # thread or have an ancestor dispatched from this thread.
    in_lineage = _task_in_thread_lineage(org, body.task_id, thread_id)
    if not in_lineage:
        raise HTTPException(
            status_code=409,
            detail={
                "code": "task_not_in_thread_lineage",
                "task_id": body.task_id,
                "thread_id": thread_id,
            },
        )

    result = await resolve_escalation_in_process(
        org, state,
        task_id=body.task_id,
        decision=body.decision,
        rationale=body.rationale,
        brief=body.brief,
        actor=actor,
        thread_id=thread_id,
        resolution_path="thread_manual_supersede",
        thread_invocation_token=body.invocation_token,
    )
    # Nonterminal action: reply/decline owns delivery acknowledgement and settlement.
    return {"ok": True, "task_id": body.task_id, **result}


def _task_in_thread_lineage(org, task_id: str, thread_id: str) -> bool:
    """True if task_id is dispatched from thread_id, or has an ancestor
    that was dispatched from thread_id."""
    # Direct match.
    task = org.db.get_task(task_id)
    if task is None:
        return False
    if task.dispatched_from_thread_id == thread_id:
        return True
    # Walk up the parent chain.
    current_id = task.parent_task_id
    while current_id:
        current = org.db.get_task(current_id)
        if current is None:
            break
        if current.dispatched_from_thread_id == thread_id:
            return True
        current_id = current.parent_task_id
    return False


# ---------------------------------------------------------------------------
# Task 24 — POST /threads/{id}/send (founder follow-up)
# ---------------------------------------------------------------------------


class SendBody(BaseModel):
    body_markdown: str = ""
    attachments: list[AttachmentRefBody] = Field(default_factory=list)
    # Optional agent binding fields for agent-attributed send (THR-069).
    composer: str | None = None
    task_id: str | None = None
    session_id: str | None = None
    resolution: ThreadResolutionBody | None = None
    file_commit: FileCommit | None = None


class NamingSendBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body_markdown: str = ""
    attachments: list[AttachmentRefBody] = Field(default_factory=list)
    file_commit: FileCommit | None = None
    composer: str | None = None
    task_id: str | None = None
    session_id: str | None = None


class _FounderSendFilePreflight(_FounderNamingFilePreflight):
    body_markdown: str = ""
    attachments: list[AttachmentRefBody] = Field(default_factory=list)
    file_commit: FileCommit | None = None


class _SendThreadError(Exception):
    """In-process send failures — translated to HTTPException by the route."""

    def __init__(self, status_code: int, code: str, **details: object) -> None:
        super().__init__(code)
        self.status_code = status_code
        self.code = code
        self.details = details


def _validate_task_session_binding(
    org: object,
    composer: str,
    task_id: str,
    session_id: str,
) -> None:
    """Validate a task+session binding for agent-initiated thread actions.

    Shared by /send (with agent binding) and /post-as-agent.
    Raises _SendThreadError on validation failures.
    """
    task = org.db.get_task(task_id)
    if task is None:
        raise _SendThreadError(404, "unknown_task", task_id=task_id)
    if task.assigned_agent != composer:
        raise _SendThreadError(
            403, "composer_not_task_owner",
            composer=composer, assigned_agent=task.assigned_agent,
        )
    active_sid = org.sessions.get_active(task_id, composer)
    if active_sid is None or active_sid != session_id:
        raise _SendThreadError(
            409, "session_mismatch", active=active_sid, got=session_id,
        )
    if org.sessions.is_recovery_session(task_id, composer, session_id):
        raise _SendThreadError(403, "recovery_purpose_forbidden")


async def _send_thread_message_inprocess(
    org: object,
    slug: str,
    thread_id: str,
    *,
    body_markdown: str,
    attachments: list[AttachmentRefBody] | None = None,
    # Agent binding for agent-attributed send (THR-069).
    composer: str | None = None,
    task_id: str | None = None,
    session_id: str | None = None,
    resolution: ThreadResolutionBody | None = None,
    compatible: bool = False,
    comparison: _FounderFileComparison | None = None,
) -> dict:
    """Append a message to an open thread + mint reply invocations.

    When agent binding (composer/task_id/session_id) is present, the message is
    attributed to the agent and REPLY invocations are minted to OTHER participants
    only (mirrors /post-as-agent). When absent, the message is attributed to
    'founder' and REPLY is minted to ALL participants (current behavior).

    Returns the same response shape as POST /threads/{id}/send.
    Raises _SendThreadError on validation failures (route translates to HTTP).
    """
    t = org.db.get_thread(thread_id)
    if t is None:
        raise _SendThreadError(404, "not_found")
    if t.status is not ThreadStatus.OPEN:
        raise _SendThreadError(400, "thread_not_open")

    # Derive speaker and addressed list from binding presence (THR-069).
    # FINDING 1 (REVISE): any binding field signals agent intent; if agent
    # intent is signalled, ALL binding fields are required. A partial binding
    # is rejected with binding_required/422 rather than silently falling through
    # to speaker='founder'.
    any_binding = composer is not None or task_id is not None or session_id is not None
    if resolution is not None:
        if not any_binding:
            raise _SendThreadError(422, "binding_required")
        if not body_markdown.strip():
            raise _SendThreadError(422, "resolution_body_required")
    if any_binding:
        if composer is None or task_id is None or session_id is None:
            raise _SendThreadError(422, "binding_required")
        _validate_task_session_binding(org, composer, task_id, session_id)
        # Participate-and-audit guard: the speaker must be a participant.
        participants = [p.agent_name for p in org.db.list_thread_participants(thread_id)]
        if composer not in participants:
            raise _SendThreadError(
                403, "not_a_participant", composer=composer,
            )
        speaker = composer
        uploaded_by = composer
        addressed = [name for name in participants if name != composer]
        sent_from_task_id = task_id
    else:
        speaker = "founder"
        uploaded_by = "founder"
        participants = [p.agent_name for p in org.db.list_thread_participants(thread_id)]
        # Broadcast model: founder /send mints REPLY for every participant.
        addressed = list(participants)
        sent_from_task_id = None

    if compatible:
        membership = org.db.list_thread_participants(thread_id)
        participants = [p.agent_name for p in membership]
        if comparison is not None:
            addresses = comparison.addresses
        else:
            _to, addresses = _text_delivery_addresses(
                org, body_markdown, raw_recipients=[], participants=participants, speaker=speaker,
            )
        await _admit_message(org, body_markdown, attachments, thread_id=thread_id)
        async with org.teams_lock, org.db_lock:
            normalized = _normalize_all_attachments(org, attachments, uploaded_by=speaker, thread_id=thread_id)
            body_text = _normalize_message_body(body_markdown, normalized)
            _validate_text_delivery(org, addresses, list(addresses.agents))
            with org.db.shared_artifact_transaction() as conn:
                current = org.db.get_thread(thread_id)
                if current is None or current.status is not ThreadStatus.OPEN:
                    raise _SendThreadError(409, "naming_classification_changed")
                if membership != org.db.list_thread_participants(thread_id):
                    raise _SendThreadError(409, "naming_classification_changed")
                if any_binding:
                    _validate_task_session_binding(org, composer, task_id, session_id)
                    if composer not in participants:
                        raise _SendThreadError(403, "not_a_participant", composer=composer)
                if comparison is not None:
                    _validate_founder_file_comparison(org, comparison)
                _verify_address_proof(org, addresses)
                seq, arrivals = org.db.record_conversational_arrival_in(
                    conn, thread_id=thread_id, speaker=speaker, kind=ThreadMessageKind.MESSAGE,
                    body_markdown=body_text, attachments=normalized,
                    recipients=[name for name in participants if name != speaker],
                    sent_from_task_id=sent_from_task_id, _addresses=addresses,
                )
                org.db._increment_thread_turns_used_uncommitted(thread_id)
                org.db.insert_audit_log_uncommitted(
                    task_id=thread_id, agent=speaker, action="thread_message_sent",
                    payload=dict(seq=seq, kind="message", **(
                        {"attachment_count": len(normalized),
                         "attachment_names": [a.artifact_name for a in normalized]} if normalized else {}
                    )),
                )
                if comparison is not None:
                    _validate_founder_file_comparison(org, comparison)
        for arrival in arrivals:
            if arrival.invocation_token is not None:
                await org.thread_queue.put(ThreadJob(org_slug=slug, invocation_token=arrival.invocation_token))
        await _publish_thread_event(
            org, slug, thread_id=thread_id, seq=seq, speaker=speaker,
            kind="message", preview=body_text, status="open",
        )
        return {"thread_id": thread_id, "seq": seq, "pending_replies": [a.agent_name for a in arrivals]}

    if attachments:
        _screen_legacy_file_mentions(body_markdown)
    await _admit_message(org, body_markdown, attachments, thread_id=thread_id)
    normalized_attachments = _normalize_all_attachments(
        org, attachments, uploaded_by=uploaded_by, thread_id=thread_id,
    )
    body_text = _normalize_message_body(body_markdown, normalized_attachments)

    # Agent path delegates to the shared helper; founder path does not.
    if any_binding:
        return await _post_agent_message(
            org, slug, thread_id,
            speaker=speaker,
            body_text=body_text,
            attachments=normalized_attachments,
            task_id=sent_from_task_id,
            addressed=addressed,
            resolution=resolution,
        )

    tokens_to_enqueue: list[str] = []
    async with org.db_lock:
        _validate_message_addresses(org, body_text, founder_recipients=[
            p.agent_name for p in org.db.list_thread_participants(thread_id)
        ])
        seq, arrivals = org.db.record_conversational_arrival(
            thread_id=thread_id, speaker=speaker,
            kind=ThreadMessageKind.MESSAGE,
            body_markdown=body_text,
            attachments=normalized_attachments,
            sent_from_task_id=sent_from_task_id,
            recipients=addressed,
        )
        org.db.increment_thread_turns_used(thread_id, by=1)
        AuditLogger(org.db).log_thread_message_sent(
            thread_id, seq=seq, speaker=speaker, kind="message",
            attachment_names=[a.artifact_name for a in normalized_attachments],
        )
        tokens_to_enqueue.extend(
            a.invocation_token for a in arrivals if a.invocation_token is not None
        )

    for token in tokens_to_enqueue:
        await org.thread_queue.put(ThreadJob(org_slug=slug, invocation_token=token))

    await _publish_thread_event(
        org, slug,
        thread_id=thread_id, seq=seq, speaker=speaker,
        kind="message",
        preview=body_text or _attachments_preview(normalized_attachments),
        status="open",
    )

    return {"thread_id": thread_id, "seq": seq, "pending_replies": [a.agent_name for a in arrivals]}


async def _post_agent_message(
    org: object,
    slug: str,
    thread_id: str,
    *,
    speaker: str,
    body_text: str | None,
    attachments: list[ThreadAttachment],
    task_id: str,
    addressed: list[str],
    resolution: ThreadResolutionBody | None = None,
) -> dict:
    """Shared agent-message append/audit/reply/enqueue/SSE/response logic.

    USED BY both /send (agent path) and /post-as-agent to prevent drift.
    Does NOT validate — callers must already have verified the thread is open,
    the task/session binding is valid, the speaker is a participant, and
    `addressed` (participants to mint REPLY for) excludes the speaker.
    """
    tokens_to_enqueue: list[str] = []
    async with org.db_lock:
        _validate_message_addresses(org, body_text)
        try:
            seq, arrivals = org.db.record_conversational_arrival(
                thread_id=thread_id, speaker=speaker,
                kind=ThreadMessageKind.MESSAGE,
                body_markdown=body_text,
                attachments=attachments,
                sent_from_task_id=task_id,
                recipients=[] if resolution is not None else addressed,
                resolve=resolution is not None,
                resolution_next_owner=resolution.next_owner if resolution is not None else None,
                resolution_teams=org.teams,
                resolution_agents={a.name for a in prompt_loader.list_agents(OrgPaths(org.root))}
                    if resolution is not None else None,
            )
        except ThreadResolutionError as exc:
            raise _SendThreadError(exc.status_code, exc.code) from exc
        org.db.increment_thread_turns_used(thread_id, by=1)
        AuditLogger(org.db).log_thread_message_sent(
            thread_id, seq=seq, speaker=speaker, kind="message",
            attachment_names=[a.artifact_name for a in attachments],
        )
        tokens_to_enqueue.extend(
            a.invocation_token for a in arrivals if a.invocation_token is not None
        )

    for token in tokens_to_enqueue:
        await org.thread_queue.put(ThreadJob(org_slug=slug, invocation_token=token))

    await _publish_thread_event(
        org, slug,
        thread_id=thread_id, seq=seq, speaker=speaker,
        kind="message",
        preview=body_text or _attachments_preview(attachments),
        status="open",
    )

    if resolution is not None:
        await maybe_auto_archive_thread(org, thread_id, "resolving_send")

    return {"thread_id": thread_id, "seq": seq, "pending_replies": [a.agent_name for a in arrivals]}


@router.post("/threads/{thread_id}/send")
async def send_thread_endpoint(
    slug: str, thread_id: str, body: SendBody, org: OrgDep, request: Request = None,
) -> dict:
    if body.file_commit is not None:
        return await _file_send(request, org, body, mode='send', thread_id=thread_id)
    try:
        return await _send_thread_message_inprocess(
            org, slug, thread_id,
            body_markdown=body.body_markdown,
            attachments=body.attachments,
            composer=body.composer,
            task_id=body.task_id,
            session_id=body.session_id,
            resolution=body.resolution,
            compatible=not body.attachments and body.resolution is None and any(
                occurrence.needs_compatible_receiver for occurrence in scan_message_mentions(body.body_markdown)
            ),
        )
    except _SendThreadError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, **exc.details},
        ) from exc


@router.post("/naming-delivery/v1/{generation}/threads/{thread_id}/send/preflight",
             openapi_extra=_naming_body_wire(_FounderSendFilePreflight))
async def naming_founder_send_preflight(generation: str, thread_id: str, org: OrgDep, request: Request) -> dict:
    require_naming_generation(org, generation)
    try:
        prepared = _FounderSendFilePreflight.model_validate(await request.json())
        body = NamingSendBody.model_validate(prepared.model_dump(exclude={"draft_id", "sources"}))
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "invalid_request"}) from exc
    audience = tuple(p.agent_name for p in org.db.list_thread_participants(thread_id))
    _, addresses = _text_delivery_addresses(
        org, body.body_markdown, raw_recipients=[], participants=list(audience), speaker="founder",
    )
    comparison = _FounderFileComparison(
        generation, monotonic() + _NAMING_COMPARISON_SECONDS, _founder_file_digest(body),
        thread_id, audience, addresses.compact(), _founder_reference_set(body.attachments),
        draft_id=prepared.draft_id, ready_commit=body.file_commit,
    )
    _validate_founder_file_comparison(org, comparison)
    _founder_ready_sources(org, generation, comparison, prepared.sources)
    return {"comparison": _save_naming_comparison(comparison), "recipients": audience}


@router.post("/naming-delivery/v1/{generation}/threads/{thread_id}/send",
             openapi_extra=_naming_body_wire(NamingSendBody))
async def naming_delivery_send(
    slug: str, generation: str, thread_id: str, org: OrgDep, request: Request,
) -> dict:
    require_naming_generation(org, generation)
    if "multipart/form-data" in request.headers.get("content-type", ""):
        raise HTTPException(422, detail={"code": "naming_text_only"})
    try:
        raw = await request.json()
        if isinstance(raw, dict) and raw.get("resolution"):
            raise HTTPException(422, detail={"code": "naming_text_only"})
        body = NamingSendBody.model_validate(raw)
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "invalid_request"}) from exc
    comparison = None
    if body.file_commit is not None or body.attachments or _NAMING_COMPARISON_HEADER in request.headers:
        comparison = _take_founder_file_comparison(org, request, generation, body, thread_id)
    if body.file_commit is not None:
        return await _file_send(request, org, body, mode="send", thread_id=thread_id, comparison=comparison)
    try:
        return await _send_thread_message_inprocess(
            org, slug, thread_id, body_markdown=body.body_markdown, attachments=body.attachments,
            composer=body.composer, task_id=body.task_id, session_id=body.session_id, compatible=True,
            comparison=comparison,
        )
    except _SendThreadError as exc:
        raise HTTPException(exc.status_code, detail={"code": exc.code, **exc.details}) from exc


# ---------------------------------------------------------------------------
# POST /threads/{id}/post-as-agent — a live task session posts a MESSAGE into
# an EXISTING thread it participates in (THR-027). The task-session analogue of
# /threads/{id}/send: binding checks mirror compose-as-agent; the append +
# broadcast effect mirrors _send_thread_message_inprocess, except the message
# is attributed to the agent and REPLY tokens are minted to OTHER participants
# only (the composer is excluded). Authz is participant-only (founder ruling
# THR-027 seq=18): contrast compose-as-agent, which opens a NEW thread.
# ---------------------------------------------------------------------------


class PostAsAgentBody(BaseModel):
    composer: str
    task_id: str | None = None
    session_id: str | None = None
    body_markdown: str = ""
    attachments: list[AttachmentRefBody] = Field(default_factory=list)
    resolution: ThreadResolutionBody | None = None


@router.post("/threads/{thread_id}/post-as-agent")
async def post_thread_as_agent(
    slug: str, thread_id: str, body: PostAsAgentBody, org: OrgDep,
) -> dict:
    # Task binding — mirrors compose_thread_as_agent: task_id+session_id
    # required, task exists, composer owns it, active session matches.
    if not body.task_id or not body.session_id:
        raise HTTPException(status_code=422, detail={"code": "binding_required"})
    try:
        _validate_task_session_binding(
            org, body.composer, body.task_id, body.session_id,
        )
    except _SendThreadError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, **exc.details},
        ) from exc

    # Thread must exist before participation can be evaluated.
    t = org.db.get_thread(thread_id)
    if t is None:
        raise HTTPException(status_code=404, detail={"code": "not_found"})

    # Authz (participant-only, founder ruling THR-027 seq=18): the composer must
    # already be a current participant of the thread.
    participants = [p.agent_name for p in org.db.list_thread_participants(thread_id)]
    if body.composer not in participants:
        raise HTTPException(
            status_code=403,
            detail={"code": "not_a_participant", "composer": body.composer},
        )

    if t.status is not ThreadStatus.OPEN:
        raise HTTPException(status_code=400, detail={"code": "thread_not_open"})

    if body.resolution is not None and not body.body_markdown.strip():
        raise HTTPException(status_code=422, detail={"code": "resolution_body_required"})
    if body.attachments:
        _screen_legacy_file_mentions(body.body_markdown)
    await _admit_message(org, body.body_markdown, body.attachments, thread_id=thread_id)
    attachments = _normalize_all_attachments(
        org, body.attachments, uploaded_by=body.composer, thread_id=thread_id,
    )
    body_text = _normalize_message_body(body.body_markdown, attachments)

    # Broadcast model: mint REPLY for every OTHER participant (exclude the
    # composer — they are the speaker).
    addressed = [name for name in participants if name != body.composer]

    try:
        return await _post_agent_message(
            org, slug, thread_id,
            speaker=body.composer,
            body_text=body_text,
            attachments=attachments,
            task_id=body.task_id,
            addressed=addressed,
            resolution=body.resolution,
        )
    except _SendThreadError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, **exc.details}) from exc


# ---------------------------------------------------------------------------
# Task 25 — POST /threads/{id}/invite
# ---------------------------------------------------------------------------


class InviteBody(BaseModel):
    agent_name: str


@router.post("/threads/{thread_id}/invite")
async def invite_thread_endpoint(
    slug: str, thread_id: str, body: InviteBody, org: OrgDep,
) -> dict:
    t = org.db.get_thread(thread_id)
    if t is None:
        raise HTTPException(status_code=404, detail={"code": "not_found"})
    if t.status is not ThreadStatus.OPEN:
        raise HTTPException(status_code=400, detail={"code": "thread_not_open"})

    org_paths = OrgPaths(root=org.root)
    agent_def = prompt_loader.load_agent(org_paths, body.agent_name)
    workspace_exists = (org.root / "workspaces" / body.agent_name).exists()
    if agent_def is None or not workspace_exists:
        raise HTTPException(status_code=404, detail={"code": "unknown_agent"})

    # Spec §7: "invite is free" — no turn-cap projection here.
    # turns_used is still incremented at message-send time for display,
    # but cap enforcement was removed per THR-046 msg86.

    async with org.db_lock:
        inserted = org.db.add_thread_participant(thread_id, body.agent_name, added_by="founder")
        if not inserted:
            raise HTTPException(status_code=409, detail={"code": "already_participant"})
        sys_seq = org.db.append_thread_message(
            thread_id=thread_id, speaker="founder",
            kind=ThreadMessageKind.SYSTEM,
            system_payload={
                "kind_tag": "participant_added",
                "agent_name": body.agent_name,
                "added_by": "founder",
            },
        )
        AuditLogger(org.db).log_thread_participant_added(
            thread_id, agent_name=body.agent_name, added_by="founder",
        )

    await _publish_thread_event(
        org, slug,
        thread_id=thread_id, seq=sys_seq, speaker="founder",
        kind="system", preview=f"added {body.agent_name}", status="open",
    )

    return {"thread_id": thread_id, "agent_name": body.agent_name, "system_message_seq": sys_seq}


# ---------------------------------------------------------------------------
# THR-069 msg85 — POST /threads/{id}/remove-participant
# ---------------------------------------------------------------------------


class RemoveParticipantBody(BaseModel):
    agent_name: str


@router.post("/threads/{thread_id}/remove-participant")
async def remove_thread_participant_endpoint(
    slug: str, thread_id: str, body: RemoveParticipantBody, org: OrgDep,
) -> dict:
    t = org.db.get_thread(thread_id)
    if t is None:
        raise HTTPException(status_code=404, detail={"code": "not_found"})
    if t.status is not ThreadStatus.OPEN:
        raise HTTPException(status_code=400, detail={"code": "thread_not_open"})

    async with org.db_lock:
        # Membership is keyed by permanent agent ID, even after retirement
        # archives its definition/workspace. Only nonmembers need a roster check.
        if not org.db.is_thread_participant(thread_id, body.agent_name):
            org_paths = OrgPaths(root=org.root)
            agent_def = prompt_loader.load_agent(org_paths, body.agent_name)
            workspace_exists = (org.root / "workspaces" / body.agent_name).exists()
            if agent_def is None or not workspace_exists:
                raise HTTPException(status_code=404, detail={"code": "unknown_agent"})

        removed = org.db.remove_thread_participant(thread_id, body.agent_name)
        if not removed:
            raise HTTPException(status_code=409, detail={"code": "not_participant"})

        # Discard the pair's owned reply delivery state (explicit boundary) and
        # decline any remaining special-purpose invocations (BOOTSTRAP/
        # TASK_FOLLOWUP) for this agent in this thread.
        org.db.discard_reply_delivery(
            thread_id, agent_name=body.agent_name,
            decline_reason="participant_removed",
            status=ThreadInvocationStatus.DECLINED,
        )
        org.db.decline_pending_invocations_for_agent(
            thread_id, body.agent_name,
            decline_reason="participant_removed",
        )

        sys_seq = org.db.append_thread_message(
            thread_id=thread_id, speaker="founder",
            kind=ThreadMessageKind.SYSTEM,
            system_payload={
                "kind_tag": "participant_removed",
                "agent_name": body.agent_name,
                "removed_by": "founder",
            },
        )
        AuditLogger(org.db).log_thread_participant_removed(
            thread_id, agent_name=body.agent_name, removed_by="founder",
        )

    await _publish_thread_event(
        org, slug,
        thread_id=thread_id, seq=sys_seq, speaker="founder",
        kind="system", preview=f"removed {body.agent_name}", status="open",
    )

    return {"thread_id": thread_id, "agent_name": body.agent_name, "system_message_seq": sys_seq}


# ---------------------------------------------------------------------------
# Task 26 — POST /threads/{id}/extend
# ---------------------------------------------------------------------------


class ExtendBody(BaseModel):
    new_cap: int


@router.post("/threads/{thread_id}/extend")
async def extend_thread_endpoint(
    slug: str, thread_id: str, body: ExtendBody, org: OrgDep,
) -> dict:
    t = org.db.get_thread(thread_id)
    if t is None:
        raise HTTPException(status_code=404, detail={"code": "not_found"})
    if t.status is not ThreadStatus.OPEN:
        raise HTTPException(status_code=400, detail={"code": "thread_not_open"})
    if body.new_cap <= t.turn_cap:
        raise HTTPException(
            status_code=422,
            detail={"code": "new_cap_must_be_greater",
                    "current": t.turn_cap, "requested": body.new_cap},
        )
    async with org.db_lock:
        prior_cap = t.turn_cap
        org.db.set_thread_turn_cap(thread_id, new_cap=body.new_cap)
        sys_seq = org.db.append_thread_message(
            thread_id=thread_id, speaker="founder",
            kind=ThreadMessageKind.SYSTEM,
            system_payload={"kind_tag": "turn_cap_extended",
                            "prior_cap": prior_cap, "new_cap": body.new_cap},
        )

    await _publish_thread_event(
        org, slug,
        thread_id=thread_id, seq=sys_seq, speaker="founder",
        kind="system", preview="turn cap extended", status="open",
    )

    return {"thread_id": thread_id, "turn_cap": body.new_cap}


# ---------------------------------------------------------------------------
# Task 28 — POST /threads/{id}/archive (Phase A) + Task 29 Phase B finalizer
# ---------------------------------------------------------------------------


class ArchiveBody(BaseModel):
    summary: str = ""


@router.post("/threads/{thread_id}/archive")
async def archive_thread_endpoint(
    slug: str, thread_id: str, body: ArchiveBody, org: OrgDep,
) -> dict:
    t = org.db.get_thread(thread_id)
    if t is None:
        raise HTTPException(status_code=404, detail={"code": "not_found"})
    if t.status is ThreadStatus.ARCHIVED:
        return {
            "thread_id": thread_id, "status": "archived",
            "transcript_path": t.transcript_path, "idempotent": True,
        }
    summary = body.summary.strip()

    await admit_async(org.root, body.summary, summary)
    archived_at = datetime.now(timezone.utc)
    async with org.db_lock:
        # Complete native admission/discard/reaper/status/reset/audit/message
        # transaction. A winning committed hold refuses BEFORE any durable
        # archive effect, serialized by the native DB owner through COMMIT.
        sys_seq = org.db.archive_thread_and_reset_sessions(
            thread_id, summary=summary,
            audit_scope_id=thread_id, audit_agent="founder",
            append_archive_message=True,
        )
        if sys_seq is None:
            current = org.db.get_thread(thread_id)
            return {
                "thread_id": thread_id, "status": "archived",
                "transcript_path": current.transcript_path, "idempotent": True,
            }
        participants = [p.agent_name for p in org.db.list_thread_participants(thread_id)]

    transcript_path = await finish_thread_archive(
        org, t, summary=summary, archived_at=archived_at,
        participants=participants, seq=sys_seq,
    )

    return {
        "thread_id": thread_id, "status": "archived",
        "transcript_path": str(transcript_path),
    }


# ---------------------------------------------------------------------------
# POST /threads/{id}/resume — founder reopens an archived thread
# ---------------------------------------------------------------------------


@router.post("/threads/{thread_id}/resume")
async def resume_thread_endpoint(
    slug: str, thread_id: str, org: OrgDep,
) -> dict:
    t = org.db.get_thread(thread_id)
    if t is None:
        raise HTTPException(status_code=404, detail={"code": "not_found"})
    if t.status is ThreadStatus.OPEN:
        return {"thread_id": thread_id, "status": "open", "idempotent": True}
    if t.status is not ThreadStatus.ARCHIVED:
        raise HTTPException(
            status_code=400,
            detail={"code": "thread_not_archived", "status": t.status.value},
        )

    async with org.db_lock:
        org.db.resume_thread_with_audit(thread_id)
        # Re-activate per-pair reply delivery state (idempotent no-op for pairs
        # already cut over; seeds any pair still missing a row).
        org.db.cutover_thread_reply_delivery_state(thread_id)
        sys_seq = org.db.append_thread_message(
            thread_id=thread_id, speaker="founder",
            kind=ThreadMessageKind.SYSTEM,
            system_payload={"kind_tag": "resumed"},
        )

    await _publish_thread_event(
        org, slug,
        thread_id=thread_id, seq=sys_seq, speaker="founder",
        kind="system", preview="resumed", status="open",
    )

    return {"thread_id": thread_id, "status": "open"}


# ---------------------------------------------------------------------------
# THR-209 — founder-only rename + pin/unpin (Phase 1)
#
# Both mutations are presentation/organization controls: they never create a
# thread message, never send a notification, never touch participants or
# unread state, and never change activity timestamps. They write only the
# ``subject`` / ``pinned_at`` column plus an audit row (existing thread-scope
# ``audit_log.task_id`` = THR-* convention). Identity (id), URL, participants,
# routing, unread, and lifecycle are immutable under rename/pin.
# ---------------------------------------------------------------------------


MAX_THREAD_SUBJECT_CHARS = 120


class RenameThreadBody(BaseModel):
    subject: str


class SetThreadPinBody(BaseModel):
    # Strict bool: pin state is a boolean contract — "yes"/1/etc. must not
    # silently coerce into a pin/unpin (THR-209).
    pinned: Annotated[bool, Field(strict=True)]


@router.post("/threads/{thread_id}/rename")
async def rename_thread_endpoint(
    slug: str, thread_id: str, body: RenameThreadBody, org: OrgDep,
) -> dict:
    t = org.db.get_thread(thread_id)
    if t is None:
        raise HTTPException(status_code=404, detail={"code": "not_found"})
    subject = body.subject.strip()
    if not subject:
        raise HTTPException(status_code=422, detail={"code": "empty_subject"})
    if len(subject) > MAX_THREAD_SUBJECT_CHARS:
        raise HTTPException(
            status_code=422,
            detail={"code": "subject_too_long", "max": MAX_THREAD_SUBJECT_CHARS},
        )
    await admit_async(org.root, body.subject, subject, t.subject)
    async with org.db_lock:
        # Atomic (TASK-5644): authoritative subject read + idempotence
        # decision + subject UPDATE + ``thread_renamed`` audit row happen in
        # ONE rollback-safe transaction under this lock. The old value is read
        # INSIDE the transaction, so concurrent renames record a truthful
        # sequential old→new chain (last successful save wins) and an audit
        # failure rolls back the rename — no durable unaudited mutation.
        transitioned = org.db.rename_thread_with_audit(
            thread_id, subject=subject,
        )
        if not transitioned:
            # No-op rename (already the saved title): nothing to write, nothing
            # to audit. Last successful save wins — an identical save succeeds.
            return {
                "thread_id": thread_id, "subject": subject, "idempotent": True,
            }
    return {"thread_id": thread_id, "subject": subject}


@router.post("/threads/{thread_id}/pin")
async def set_thread_pin_endpoint(
    slug: str, thread_id: str, body: SetThreadPinBody, org: OrgDep,
) -> dict:
    t = org.db.get_thread(thread_id)
    if t is None:
        raise HTTPException(status_code=404, detail={"code": "not_found"})
    async with org.db_lock:
        # Atomic (TASK-5644): authoritative ``pinned_at`` read + idempotence
        # decision + pin state UPDATE + ``thread_pinned``/``thread_unpinned``
        # audit row happen in ONE rollback-safe transaction under this lock.
        # Concurrent same/opposite requests re-read durable state inside their
        # transaction (never a stale pre-lock snapshot), so no transition is
        # misclassified and an audit failure rolls back the pin — no durable
        # unaudited transition.
        transitioned = org.db.set_thread_pinned_with_audit(
            thread_id, pinned=body.pinned,
        )
        if not transitioned:
            # Same-state no-op: nothing to write, nothing to audit.
            return {
                "thread_id": thread_id, "pinned": body.pinned, "idempotent": True,
            }
    return {"thread_id": thread_id, "pinned": body.pinned}


# POST /threads/{id}/abort-replies — founder aborts pending reply invocations
# ---------------------------------------------------------------------------


@router.post("/threads/{thread_id}/abort-replies")
async def abort_replies_endpoint(
    slug: str, thread_id: str, org: OrgDep,
) -> dict:
    # Route and all started stop workers retain the original OrgState through
    # request interruption. No teardown/join runs under org/DB/move locks.
    with org._runner_lifetime() as admitted:
        if not admitted:
            raise HTTPException(status_code=503, detail={"code": "org_unavailable"})
        from runtime.daemon.thread_runner import _publish_invocation_event

        def signal(invocations: tuple) -> tuple:
            move = getattr(org.db, "_team_move_coordinator", None)
            return move.threads.signal_aborted_uncommitted(invocations) if move is not None else ((), [])

        async with org.db_lock:
            try:
                outcome = org.db.abort_thread_replies(thread_id, signal=signal)
            except LookupError:
                raise HTTPException(status_code=404, detail={"code": "not_found"}) from None
            except ValueError as exc:
                if str(exc) == "thread_not_open":
                    raise HTTPException(status_code=400, detail={"code": "thread_not_open"}) from None
                raise

        # Claim every captured dispatch before the first cancellable await.
        for control in outcome.controls:
            if control.token.cancelled:
                control.dispatch()
        cancellation = None
        for control in outcome.controls:
            try:
                await control.join_dispatch()
            except asyncio.CancelledError as exc:
                cancellation = cancellation or exc
            except BaseException as exc:
                outcome.errors.append(exc)
        for seq in sorted({inv.triggering_seq for inv in outcome.invocations}):
            try:
                await _publish_invocation_event(
                    org, thread_id=thread_id, agent_name="founder",
                    seq=seq, kind="invocation_settled", status="failed")
            except asyncio.CancelledError as exc:
                cancellation = cancellation or exc
            except Exception as exc:
                outcome.errors.append(exc)
        if outcome.errors or cancellation is not None:
            primary = cancellation or outcome.errors[0]
            primary.add_note(f"abort COMMITTED: thread={thread_id}, count={outcome.aborted_count}, "
                f"invocations={[inv.id for inv in outcome.invocations]}; no rollback or replay")
            for exc in outcome.errors:
                if exc is not primary:
                    primary.add_note(f"thread abort secondary: {exc!r}")
            raise primary
        return {"thread_id": thread_id, "aborted_count": outcome.aborted_count}


# POST /threads/{id}/abort-predecessors/{invocation_id}/attest — founder CLI only
# ---------------------------------------------------------------------------


class AbortPredecessorAttestBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=1000)


@router.post("/threads/{thread_id}/abort-predecessors/{invocation_id}/attest")
async def attest_abort_predecessor_endpoint(
    slug: str, thread_id: str, invocation_id: int, body: AbortPredecessorAttestBody, org: OrgDep,
) -> dict:
    """Founder attests one founder-aborted predecessor settled for the reply veto.

    Writes one append-only audit row; never clears lifecycle `failed_cleanup`.
    """
    from runtime.orchestrator.team_move import DeferredTeamMove
    from runtime.orchestrator.thread_move import AbortPredecessorAttestationRefused

    with org._runner_lifetime() as admitted:
        if not admitted:
            raise HTTPException(status_code=503, detail={"code": "org_unavailable"})
        move = getattr(org.db, "_team_move_coordinator", None)
        if move is None:
            raise HTTPException(status_code=503, detail={"code": "thread_admission_unavailable"})
        async with org.db_lock:
            inv = next((i for i in org.db.list_thread_invocations(thread_id) if i.id == invocation_id), None)
        if inv is None:
            raise HTTPException(status_code=404, detail={"code": "not_found"})
        await admit_async(org.root, body.reason)
        # Host census runs without DB/move locks; unattributed residue blocks.
        host = getattr(org.orchestrator, "_host_supervisor", None)
        if host is None:
            blockers: tuple[dict, ...] = ({"kind": "host_owner_unavailable", "owner_id": org.slug},)
        else:
            blockers = tuple(await asyncio.to_thread(host.team_move_census, org.slug, (inv.agent_name,)))
        async with org.db_lock:
            try:
                return await asyncio.to_thread(
                    move.threads.attest_abort_predecessor, thread_id, invocation_id,
                    agent_id=inv.agent_name, reason=body.reason, host_blockers=blockers,
                )
            except AbortPredecessorAttestationRefused as exc:
                status_code = 404 if exc.code == "not_found" else 409
                raise HTTPException(status_code=status_code, detail={"code": exc.code, **exc.detail}) from None
            except DeferredTeamMove as exc:
                raise HTTPException(status_code=409, detail={"code": exc.code}) from None


# ---------------------------------------------------------------------------
# Thread-scoped attachment routes (TASK-1616)
# ---------------------------------------------------------------------------


def _attachment_store(org: object) -> "ThreadScopedAttachmentStore":
    from runtime.infrastructure.thread_scoped_attachment_store import (
        ThreadScopedAttachmentStore,
    )
    return ThreadScopedAttachmentStore(OrgPaths(org.root).threads_dir)


class ThreadAttachmentRefBody(BaseModel):
    """Reference to a thread-scoped attachment already uploaded."""
    attachment_id: str
    display_name: str | None = None
    content_type: str | None = None


@router.get("/threads/{thread_id}/attachments")
async def list_thread_attachments(
    slug: str, thread_id: str, org: OrgDep, request: Request,
    agent: str | None = Query(None),
    invocation_token: str | None = Query(None),
) -> dict:
    t = org.db.get_thread(thread_id)
    if t is None:
        raise HTTPException(status_code=404, detail={"code": "not_found"})
    # Agent-facing access must carry proof. No-agent requests are rejected
    # so a caller cannot bypass by omitting params. Founder bearer path
    # (agent='founder') remains unrestricted.
    if not agent:
        raise HTTPException(
            status_code=401, detail={"code": "agent_required"},
        )
    if agent != "founder":
        if not invocation_token:
            raise HTTPException(
                status_code=401,
                detail={"code": "invocation_token_required"},
            )
        _validate_invocation_token(
            org, token=invocation_token,
            expected_agent=agent, expected_thread_id=thread_id,
            require_purposes=[
                ThreadInvocationPurpose.REPLY,
                ThreadInvocationPurpose.BOOTSTRAP,
                ThreadInvocationPurpose.TASK_FOLLOWUP,
            ],
        )
        if not org.db.is_thread_participant(thread_id, agent):
            raise HTTPException(status_code=403, detail={"code": "not_participant"})
    rows = org.db.list_thread_scoped_attachments(thread_id)
    return {
        "attachments": [
            {
                "attachment_id": r.attachment_id,
                "thread_id": r.thread_id,
                "display_name": r.display_name,
                "size_bytes": r.size_bytes,
                "content_type": r.content_type,
                "uploaded_by": r.uploaded_by,
                "created_at": r.created_at,
            }
            for r in rows
        ]
    }


def _attachment_read_actor(request: Request, thread_id: str, agent: str | None,
                           invocation_token: str | None) -> tuple[str | None, str | None]:
    """Optional bounded header carrier for the existing founder/invocation authority.

    Keep old CLI query proofs. Upload task proofs confer no new read authority.
    """
    import base64
    import re
    raw = request.headers.getlist("x-happyranch-file-proof")
    if not raw:
        return agent, invocation_token
    try:
        if len(raw) != 1 or len(raw[0]) > 5462 or not re.fullmatch(r"[A-Za-z0-9_-]+", raw[0]):
            raise ValueError
        def closed(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError
                result[key] = value
            return result
        decoded = base64.b64decode(raw[0] + "=" * (-len(raw[0]) % 4), altchars=b"-_", validate=True)
        if len(decoded) > 4096:
            raise ValueError
        control = _json.loads(decoded.decode("utf-8"), object_pairs_hook=closed)
        if (not isinstance(control, dict) or set(control) != {"version", "proof"}
                or type(control["version"]) is not int or control["version"] != 1):
            raise ValueError
        proof = control["proof"]
        if proof == {"kind": "founder"}:
            actor, token = "founder", None
        elif (isinstance(proof, dict) and set(proof) == {"kind", "agent_id", "thread_id", "invocation_token"}
              and proof["kind"] == "invocation" and proof["thread_id"] == thread_id
              and all(isinstance(proof[key], str) and proof[key] for key in proof)):
            actor, token = proof["agent_id"], proof["invocation_token"]
            if actor == "founder":
                raise ValueError
        else:
            raise ValueError
        if (agent is not None and agent != actor) or (invocation_token is not None and invocation_token != token):
            raise ValueError
        return actor, token
    except (ValueError, TypeError, KeyError, RecursionError):
        raise HTTPException(401, detail={"code": "invocation_token_invalid"}) from None


@router.head("/threads/{thread_id}/attachments/{attachment_id}")
@router.get("/threads/{thread_id}/attachments/{attachment_id}", responses={
    206: {"description": "Single byte range"}, 416: {"description": "Bodyless invalid/unsatisfiable range"},
    429: {"description": "Four attachment streams already owned; Retry-After: 1"},
})
async def get_thread_attachment(
    slug: str, thread_id: str, attachment_id: str, org: OrgDep, request: Request,
    agent: str | None = Query(None),
    invocation_token: str | None = Query(None),
):
    from runtime.daemon.attachment_response import attachment_response

    agent, invocation_token = _attachment_read_actor(request, thread_id, agent, invocation_token)

    def authorize():
        if org.db.get_thread(thread_id) is None:
            raise HTTPException(404, detail={"code": "not_found"})
        if not agent:
            raise HTTPException(401, detail={"code": "agent_required"})
        if agent != "founder":
            if not invocation_token:
                raise HTTPException(401, detail={"code": "invocation_token_required"})
            _validate_invocation_token(
                org, token=invocation_token, expected_agent=agent, expected_thread_id=thread_id,
                require_purposes=[ThreadInvocationPurpose.REPLY, ThreadInvocationPurpose.BOOTSTRAP,
                                  ThreadInvocationPurpose.TASK_FOLLOWUP],
            )
            if not org.db.is_thread_participant(thread_id, agent):
                raise HTTPException(403, detail={"code": "not_participant"})
        current = org.db.get_thread_scoped_attachment(thread_id, attachment_id)
        if current is None:
            raise HTTPException(404, detail={"code": "attachment_not_found"})
        return current

    row = await asyncio.to_thread(authorize)

    def revalidate() -> None:
        current = authorize()
        if (current.size_bytes, current.display_name, current.content_type) != (
                row.size_bytes, row.display_name, row.content_type):
            raise HTTPException(404, detail={"code": "attachment_not_found"})

    def open_source():
        return _attachment_store(org).open_reader(thread_id, attachment_id, size=row.size_bytes), {}

    return await attachment_response(request, open_source, revalidate,
        media_type=row.content_type or "application/octet-stream",
        headers={"Content-Disposition": attachment_content_disposition(row.display_name)})


@router.post("/naming-delivery/v1/{generation}/threads/{thread_id}/attachments")
async def naming_founder_private_attachment(
    slug: str, generation: str, thread_id: str, org: OrgDep, request: Request,
) -> dict:
    require_naming_generation(org, generation)
    _, comparison = _naming_comparison(request, generation, _FounderFileComparison)
    if (comparison.uploading or comparison.draft_id or comparison.ready_commit
            or comparison.thread_id != thread_id or len(comparison.refs) >= MAX_THREAD_ATTACHMENTS):
        raise HTTPException(409, detail={"code": "naming_comparison_required"})
    _validate_founder_file_comparison(org, comparison)
    comparison.uploading = True
    try:
        async with request.form(max_files=1, max_fields=0) as form:
            file = form.get("file")
            if file is None or not hasattr(file, "read"):
                raise HTTPException(422, detail={"code": "invalid_request"})
            result = await _upload_thread_attachment(thread_id, org, file, "founder", comparison=comparison)
            comparison.refs.add((None, result["attachment_id"]))
            return result
    finally:
        comparison.uploading = False


@router.post("/threads/{thread_id}/attachments")
async def upload_thread_attachment(
    slug: str,
    thread_id: str,
    org: OrgDep,
    request: Request,
    file: UploadFile = File(...),
    agent: str = Query(...),
) -> dict:
    return await _upload_thread_attachment(thread_id, org, file, agent)


@_legacy_allocation
async def _upload_thread_attachment(
    thread_id: str, org: Any, file: UploadFile, agent: str, *, comparison: _FounderFileComparison | None = None,
) -> dict:
    t = org.db.get_thread(thread_id)
    if t is None:
        raise HTTPException(status_code=404, detail={"code": "not_found"})
    if t.status is not ThreadStatus.OPEN:
        raise HTTPException(status_code=400, detail={"code": "thread_not_open"})
    # Non-founder agents must be thread participants.
    if agent != "founder":
        if not org.db.is_thread_participant(thread_id, agent):
            raise HTTPException(status_code=403, detail={"code": "not_participant"})

    content = await _legacy_read(file, MAX_THREAD_ATTACHMENT_BYTES + 1)
    if len(content) > MAX_THREAD_ATTACHMENT_BYTES:
        raise HTTPException(
            status_code=413,
            detail={
                "code": "attachment_too_large",
                "max_bytes": MAX_THREAD_ATTACHMENT_BYTES,
                "size_bytes": len(content),
            },
        )

    display_name = file.filename or "attachment"
    await _legacy_admit(org.root, display_name, file.content_type, content,
                      mimetypes.guess_type(display_name)[0])
    _validate_display_name(display_name)
    content_type = file.content_type or mimetypes.guess_type(display_name)[0]

    from runtime.daemon.routes.thread_files import _joined
    from runtime.infrastructure.thread_file_capacity import UploadError

    def upload() -> tuple[str, int]:
        if comparison is not None:
            _validate_founder_file_comparison(org, comparison)
        with org.db.private_thread_uploads(org.thread_file_uploads,
                uploads=[(display_name, content, content_type)], speaker=agent, thread_id=thread_id) as (_, written, allocations):
            with org.db._thread_message_operations.publication(org.thread_file_uploads, materializations=allocations) as conn:
                if comparison is not None:
                    _validate_founder_file_comparison(org, comparison)
                attachment = org.db.publish_private_uploads_in(conn, written, agent)[0]
            return attachment.thread_attachment_id, attachment.size_bytes
    try:
        attachment_id, size_bytes = await _joined(upload)
    except UploadError as exc:
        raise HTTPException(exc.status, detail=exc.detail(), headers={'Cache-Control': 'no-store'}) from None

    return {
        "attachment_id": attachment_id,
        "thread_id": thread_id,
        "display_name": display_name,
        "size_bytes": size_bytes,
        "content_type": content_type,
        "uploaded_by": agent,
    }


def _normalize_thread_attachments(
    org: object,
    refs: list[ThreadAttachmentRefBody] | None,
    *,
    thread_id: str,
    uploaded_by: str,
) -> list[ThreadAttachment]:
    """Validate thread-scoped attachment refs and return ThreadAttachment list."""
    if not refs:
        return []
    seen: set[str] = set()
    out: list[ThreadAttachment] = []
    for ref in refs:
        attachment_id = ref.attachment_id.strip()
        if attachment_id in seen:
            raise HTTPException(
                status_code=422,
                detail={
                    "code": "duplicate_attachment",
                    "attachment_id": attachment_id,
                },
            )
        seen.add(attachment_id)
        row = org.db.get_thread_scoped_attachment(thread_id, attachment_id)
        if row is None:
            raise HTTPException(
                status_code=404,
                detail={"code": "thread_attachment_not_found", "attachment_id": attachment_id},
            )
        display_name = (
            ref.display_name.strip() if ref.display_name else row.display_name
        )
        _validate_display_name(display_name)
        content_type = _normalize_content_type(ref.content_type, display_name)
        if content_type is None:
            content_type = row.content_type
        admit(org.root, display_name, content_type)
        out.append(
            ThreadAttachment(
                artifact_name="",
                display_name=display_name,
                size_bytes=row.size_bytes,
                content_type=content_type,
                uploaded_by=uploaded_by,
                thread_attachment_id=attachment_id,
            )
        )
    return out


async def _file_send(request: Request, org: Any, body: Any, *, mode: str,
                     thread_id: str | None = None, comparison: _TaskComposeComparison | _FounderFileComparison | None = None) -> dict:
    """New JSON opt-in only. Legacy and multipart writers retain their path."""
    from runtime.daemon.routes.thread_files import Control, _authority, _enrolled, _joined, _pairs, _REQUEST_SLOTS
    from runtime.infrastructure.thread_file_operations import UploadDestination
    from runtime.infrastructure.thread_file_capacity import UploadCode, UploadError
    from runtime.infrastructure.attachment_reader import AttachmentReader
    from runtime.infrastructure.db.shared_artifacts import SharedThreadAttachment
    from runtime.infrastructure.shared_artifact_service import SharedArtifactError
    commit = body.file_commit
    admitted = _REQUEST_SLOTS.acquire(blocking=False)
    try:
        if not admitted:
            raise UploadError(UploadCode.BUSY)
        if len(request.headers.getlist('authorization')) != 1:
            raise UploadError(UploadCode.AUTHENTICATION_REQUIRED)
        # FastAPI has parsed reply/send bodies already. Validate duplicate keys
        # and the whole wire budget before any protocol receipt/effect.
        raw = await request.body()
        if len(raw) > 65_536 or request.headers.get('content-encoding', 'identity') != 'identity':
            raise UploadError(UploadCode.INVALID_REQUEST)
        _json.loads(raw, object_pairs_hook=_pairs, parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
        if type(commit.version) is not int:
            raise UploadError(UploadCode.INVALID_REQUEST)
        if mode == 'reply':
            proof = dict(kind='invocation', agent_id=body.speaker, thread_id=thread_id,
                         invocation_token=body.invocation_token)
        elif mode == 'compose-as-agent' or any(getattr(body, key, None) is not None
                                             for key in ('composer', 'task_id', 'session_id')):
            if not all(getattr(body, key, None) for key in ('composer', 'task_id', 'session_id')):
                raise UploadError(UploadCode.PROOF_INVALID)
            proof = dict(kind='task', agent_id=body.composer, task_id=body.task_id, session_id=body.session_id)
        else:
            proof = dict(kind='founder')
        control = Control.model_validate(dict(version=1, proof=proof))
        state = request.app.state.daemon
        publication_owner = org.db._thread_message_operations
        lifecycle = getattr(org, '_thread_file_lifecycle', None)
        if lifecycle is not None and not lifecycle.settled_sends:
            raise UploadError(UploadCode.BUSY)
        actor = 'founder' if proof['kind'] == 'founder' else proof['agent_id']
        prior = await _joined(publication_owner.row, actor, commit.send_id)
        first = _json.loads(prior['operation_ids_json'])[0] if prior is not None else commit.operation_ids[0]
        owner, authority = await _joined(_authority, org, control, first, receipt=prior is not None,
                                         bearer=request.headers.get('authorization'))
        if comparison is None and prior is None:
            _screen_legacy_file_mentions(body.body_markdown)
        with org.db._lock:
            upload_row = org.db._conn.execute('SELECT destination_json FROM thread_file_operations_v1 WHERE operation_id=?', (first,)).fetchone()
        if upload_row is None:
            raise UploadError(UploadCode.NOT_FOUND)
        destination = UploadDestination.model_validate_json(upload_row['destination_json'])
        compose = mode in ('compose', 'compose-as-agent')
        recipients = []
        if compose:
            if isinstance(comparison, _FounderFileComparison):
                recipients = list(comparison.audience)
            elif comparison is not None:
                recipients = list(comparison.recipients)
            elif prior and prior['state'] == 'failed' and prior['request_digest'] is None:
                # A terminal pre-admission receipt compares routing IDs only.
                # Frozen IDs need no live naming/workspace lookup, and changed
                # authored mentions must never replace the saved failure.
                for address in body.recipients:
                    recipient = FOUNDER_LITERAL if address in ('founder', FOUNDER_LITERAL) else address.removeprefix('@')
                    if recipient not in destination.recipients:
                        # Current human names may still denote a frozen ID;
                        # this is identity comparison, not fresh availability.
                        try:
                            subjects, _ = classify_message_addresses(org, [recipient])
                        except NamingError:
                            raise UploadError(UploadCode.CONFLICT) from None
                        subject = subjects[0]
                        recipient = (FOUNDER_LITERAL if subject.kind == 'founder' else subject.canonical_id) if subject else None
                    if recipient not in destination.recipients:
                        raise UploadError(UploadCode.CONFLICT)
                    if recipient not in recipients:
                        recipients.append(recipient)
            elif prior and prior['state'] == 'committed':
                recipients = list(destination.recipients)
            else:
                recipients = _resolve_message_recipients(org, list(body.recipients), body.body_markdown)
        if (compose and (destination.kind != 'compose' or tuple(sorted(recipients)) != tuple(sorted(destination.recipients)))) or (
                not compose and (destination.kind != 'thread' or destination.thread_id != thread_id)):
            raise UploadError(UploadCode.CONFLICT)
        if comparison is not None and comparison.draft_id is not None:
            if destination.draft_id != comparison.draft_id:
                raise UploadError(UploadCode.CONFLICT)
        refs = [ref.model_dump(mode='json') for ref in body.attachments]
        authored = body.model_dump(mode='json', exclude={'file_commit','session_id','invocation_token'})
        controls = dict(mode=mode, recipients=recipients,
            legacy_refs=[dict(attachment_id=ref.attachment_id, artifact_name=ref.artifact_name, generation=ref.generation)
                         for ref in body.attachments],
            operation_ids=commit.operation_ids, in_response_to_seq=getattr(body, 'in_response_to_seq', None),
            forwarded_from_id=getattr(body, 'forwarded_from_id', None))
        service_shared = artifact_service(org)
        addresses = comparison.addresses if comparison else None
        effect: dict = {}
        private_records: list = []
        def send_authority() -> bool:
            try:
                return authority()
            except UploadError as error:
                if (mode != 'reply' or error.code != UploadCode.PROOF_CONSUMED or not effect
                        or not org.db._lock._is_owned() or not org.db._conn.in_transaction):
                    raise
                invocation = org.db.get_invocation_any_status(body.invocation_token)
                if (invocation is None or invocation.id != owner.invocation_id
                        or invocation.status.value != 'consumed' or invocation.thread_id != thread_id
                        or invocation.agent_name != actor or invocation.reply_message_seq != effect['seq']
                        or not _enrolled(org, actor)):
                    raise error
                # Only our own exact in-transaction terminal receipt qualifies.
                # Reuse P4's bearer, immutable owner and participant checks;
                # enrollment above remains a fresh-publication requirement.
                historical, receipt_authority = _authority(org, control, first, receipt=True,
                    bearer=request.headers.get('authorization'))
                if historical != owner:
                    raise error
                receipt_authority()
                return True

        def validate() -> None:
            nonlocal addresses
            # Classify from the frozen raw request outside DB writer custody;
            # inside the transaction only validate that original SQL proof.
            if comparison is not None:
                try:
                    if comparison.expires <= monotonic():
                        raise UploadError(UploadCode.SOURCE_CHANGED)
                    if isinstance(comparison, _FounderFileComparison):
                        _validate_founder_file_comparison(org, comparison)
                    else:
                        _validate_text_delivery(org, comparison.addresses, [actor, *recipients])
                except HTTPException:
                    raise UploadError(UploadCode.SOURCE_CHANGED) from None
            elif not org.db._lock._is_owned():
                if compose and _resolve_message_recipients(org, list(body.recipients), body.body_markdown) != recipients:
                    raise UploadError(UploadCode.SOURCE_CHANGED)
                _validate_message_addresses(org, body.body_markdown, founder_recipients=(recipients if compose else
                    [p.agent_name for p in org.db.list_thread_participants(thread_id)]) if actor == 'founder' else None)
                addresses = org.db.prepare_thread_message(body.body_markdown)
            else:
                org.db.validate_thread_message(addresses)
            for original in private_records:
                if org.db.get_thread_scoped_attachment(thread_id, original.attachment_id) != original:
                    raise UploadError(UploadCode.SOURCE_CHANGED)
            if len(refs) + len(commit.operation_ids) > MAX_THREAD_ATTACHMENTS:
                raise UploadError(UploadCode.TOO_MANY)
            resolution = getattr(body, 'resolution', None)
            if resolution is not None and not body.body_markdown.strip():
                raise UploadError(UploadCode.INVALID_METADATA)
            if compose:
                if not body.subject.strip() or not recipients:
                    raise UploadError(UploadCode.INVALID_METADATA)
                if mode == 'compose-as-agent' and not (org.root / 'workspaces' / actor).exists():
                    raise UploadError(UploadCode.PROOF_INVALID)
                if mode == 'compose-as-agent' and not any(r != actor for r in recipients):
                    raise UploadError(UploadCode.INVALID_METADATA)
                if mode == 'compose':
                    if ((body.forwarded_from_id is None) != (body.forwarded_from_kind is None)
                            or body.forwarded_from_kind not in (None, 'thread')
                            or (body.forwarded_from_id and org.db.get_thread(body.forwarded_from_id) is None)):
                        raise UploadError(UploadCode.INVALID_METADATA)
                # Also runs under the final publication writer. Preserve the
                # same 409 on the file operation's durable failure receipt.
                source = body.forwarded_from_id if mode == 'compose' else body.guard_source
                if source is not None and org.db.has_task_thread_link(source):
                    raise UploadError(UploadCode.TASK_THREAD_FORWARD_REFUSED)
            else:
                thread = org.db.get_thread(thread_id)
                if thread is None or thread.status is not ThreadStatus.OPEN:
                    raise UploadError(UploadCode.THREAD_NOT_OPEN)
                if actor != 'founder' and not org.db.is_thread_participant(thread_id, actor):
                    raise UploadError(UploadCode.NOT_PARTICIPANT)

        def select_legacy(snapshot: Any) -> tuple:
            out, selected, private_readers = [], [], []
            seen: set[str] = set()
            try:
                for ref in body.attachments:
                    identifier = ('private:' + ref.attachment_id) if ref.attachment_id else ('shared:' + ref.artifact_name.strip())
                    if identifier in seen or (ref.attachment_id and ref.artifact_name):
                        raise UploadError(UploadCode.INVALID_REQUEST)
                    seen.add(identifier)
                    if ref.attachment_id:
                        row = org.db.get_thread_scoped_attachment(thread_id, ref.attachment_id) if thread_id else None
                        if row is None:
                            raise UploadError(UploadCode.NOT_FOUND)
                        refuse(snapshot, row.display_name, row.content_type)
                        private_records.append(row)
                        reader = AttachmentReader.open(org.root, ('threads', thread_id, 'attachments', ref.attachment_id), size=row.size_bytes)
                        private_readers.append(reader)
                        name = ref.display_name.strip() if ref.display_name is not None else row.display_name
                        mime = _normalize_content_type(ref.content_type, name) if ref.content_type is not None else row.content_type
                        out.append(ThreadAttachment(artifact_name='', thread_attachment_id=ref.attachment_id,
                            display_name=name, content_type=mime, size_bytes=row.size_bytes, uploaded_by=actor))
                    else:
                        name = ref.artifact_name.strip()
                        source = service_shared.select_for_bind(name, ref.generation)
                        selected.append(source)
                        display = ref.display_name.strip() if ref.display_name is not None else name
                        mime = _normalize_content_type(ref.content_type, name)
                        out.append(SharedThreadAttachment(artifact_name=name, display_name=display, content_type=mime,
                            size_bytes=source.reader.size, uploaded_by=actor,
                            generation=source.row['generation'] if source.row else 1))
                    _validate_display_name(out[-1].display_name)
                return out, selected, service_shared, private_readers
            except BaseException:
                for reader in private_readers + [item.reader for item in selected]:
                    reader.close()
                raise

        def allocate(conn: Any) -> str:
            return org.db.next_thread_id() if compose else thread_id

        def publish(conn: Any, actual_thread: str, attachments: list) -> tuple[dict, int]:
            from datetime import datetime, timezone
            resolution = getattr(body, 'resolution', None)
            stamp = datetime.now(timezone.utc).isoformat()
            if compose:
                turn_cap = resolve_org_setting_threads(org.db, code_default=OrgConfig())['default_turn_cap']
                org.db.insert_thread(ThreadRecord(id=actual_thread, subject=body.subject.strip(), turn_cap=turn_cap,
                    composed_by=actor,
                    composed_from_task_id=getattr(body, 'task_id', None),
                    forwarded_from_id=getattr(body, 'forwarded_from_id', None),
                    forwarded_from_kind=getattr(body, 'forwarded_from_kind', None)), uncommitted=True)
                for participant in dict.fromkeys(([actor] if actor != 'founder' else []) + recipients):
                    if participant != FOUNDER_LITERAL:
                        conn.execute('INSERT INTO thread_participants(thread_id,agent_name,added_at,added_by) VALUES(?,?,?,?)',
                                     (actual_thread, participant, stamp, actor))
            for attachment in attachments:
                if attachment.thread_attachment_id and attachment.thread_attachment_id in [
                        p['attachment_id'] for p in conn.execute('SELECT attachment_id FROM thread_file_bind_intents_v1 WHERE actor_id=? AND send_id=?',
                            (owner.actor_id, commit.send_id))]:
                    conn.execute('INSERT INTO thread_scoped_attachments '
                        '(attachment_id,thread_id,display_name,size_bytes,content_type,uploaded_by,created_at) VALUES(?,?,?,?,?,?,?)',
                        (attachment.thread_attachment_id, actual_thread, attachment.display_name, attachment.size_bytes,
                         attachment.content_type, actor, stamp))
            kwargs = dict(thread_id=actual_thread, speaker=actor, body_markdown=body.body_markdown or None,
                attachments=attachments, _addresses=addresses,
                resolve=resolution is not None, resolution_next_owner=resolution.next_owner if resolution else None,
                resolution_teams=org.teams,
                resolution_agents={a.name for a in prompt_loader.list_agents(OrgPaths(org.root))} if resolution else None)
            settlement = None
            if mode == 'reply':
                inv = _validate_invocation_token(org, token=body.invocation_token, expected_agent=actor,
                    expected_thread_id=actual_thread, require_purposes=[ThreadInvocationPurpose.REPLY,
                        ThreadInvocationPurpose.BOOTSTRAP, ThreadInvocationPurpose.TASK_FOLLOWUP])
                seq, settlement, arrivals = org.db.reply_conversational_in(conn, token=body.invocation_token,
                    token_purpose=inv.purpose, **kwargs)
            else:
                addressed = [r for r in (recipients if compose else
                    [p.agent_name for p in org.db.list_thread_participants(actual_thread)]) if r not in (FOUNDER_LITERAL, actor)]
                seq, arrivals = org.db.record_conversational_arrival_in(conn, kind=ThreadMessageKind.MESSAGE,
                    sent_from_task_id=getattr(body, 'task_id', None), recipients=[] if resolution else addressed, **kwargs)
            conn.execute('UPDATE threads SET turns_used=turns_used+1 WHERE id=?', (actual_thread,))
            if compose:
                org.db.insert_audit_log_uncommitted(task_id=actual_thread, agent=actor, action='thread_started',
                    payload=dict(subject=body.subject.strip(), initial_recipients=recipients,
                        forwarded_from_id=getattr(body, 'forwarded_from_id', None),
                        composed_by=actor,
                        composed_from_task_id=getattr(body, 'task_id', None)))
            org.db.insert_audit_log_uncommitted(task_id=actual_thread, agent=actor, action='thread_message_sent',
                payload=dict(seq=seq, kind='message', attachment_count=len(attachments),
                             attachment_names=[a.artifact_name for a in attachments]))
            tokens = [a.invocation_token for a in arrivals if a.invocation_token is not None]
            if settlement is not None and settlement.follow_on_token is not None:
                tokens.append(settlement.follow_on_token)
            effect.update(thread_id=actual_thread, seq=seq, tokens=tokens, attachments=attachments)
            if compose:
                result = dict(thread_id=actual_thread, started_at=org.db.get_thread(actual_thread).started_at.isoformat(),
                              pending_replies=[a.agent_name for a in arrivals])
                if mode == 'compose-as-agent':
                    result.update(composed_by=actor, composed_from_task_id=body.task_id)
            elif mode == 'reply':
                result = dict(thread_id=actual_thread, seq=seq, kind='message')
            else:
                result = dict(thread_id=actual_thread, seq=seq, pending_replies=[a.agent_name for a in arrivals])
            return result, seq

        with state.thread_file_request(org) as uploads:
            # Preserve request/org custody across every native worker, including
            # disconnect and repeated cancellation. No async DB lock spans scan.
            result = await _joined(publication_owner.send, uploads, owner=owner, destination=destination,
                send_id=commit.send_id, operation_ids=commit.operation_ids, controls=controls, authored=authored,
                content=(getattr(body, 'subject', None), body.body_markdown,
                    [(ref.artifact_name, ref.display_name, ref.content_type) for ref in body.attachments]),
                revalidate=send_authority, select_legacy=select_legacy, validate=validate, allocate=allocate, publish=publish)
            if effect:
                for token in effect['tokens']:
                    await org.thread_queue.put(ThreadJob(org_slug=org.slug, invocation_token=token))
                await _publish_thread_event(org, org.slug, thread_id=effect['thread_id'], seq=effect['seq'],
                    speaker=actor, kind='message', preview=body.body_markdown or _attachments_preview(effect['attachments']), status='open')
                if getattr(body, 'resolution', None) is not None:
                    await maybe_auto_archive_thread(org, effect['thread_id'], 'resolving_' + mode)
            from fastapi.responses import JSONResponse
            return JSONResponse(result, headers={'Cache-Control': 'no-store'})
    except UploadError as exc:
        raise HTTPException(exc.status, detail=exc.detail(certain=exc.code == UploadCode.BUSY),
            headers={'Cache-Control': 'no-store', **({'Retry-After':'1'} if exc.code == UploadCode.BUSY else {})}) from None
    except (ValueError, OSError, _SendThreadError, SharedArtifactError):
        raise HTTPException(400, detail={'code': 'invalid_request', 'max_bytes': None, 'retryable': False},
                            headers={'Cache-Control': 'no-store'}) from None
    finally:
        if admitted:
            _REQUEST_SLOTS.release()


def _send_status_wire() -> dict:
    variants = []
    for kind, names in [('founder', []), ('task', ['agent_id','task_id','session_id']),
                         ('invocation', ['agent_id','thread_id','invocation_token'])]:
        properties = dict(kind={'type':'string','const':kind})
        properties.update({name: {'type':'string'} for name in names})
        variants.append(dict(type='object', properties=properties, required=['kind', *names], additionalProperties=False))
    return dict(requestBody={'required':True, 'content':{'application/json':{'schema':{
        'type':'object', 'properties':{'version':{'type':'integer','const':1}, 'proof':{'oneOf':variants}},
        'required':['version','proof'], 'additionalProperties':False}}}},
        parameters=[{'name':'X-HappyRanch-File-Proof','in':'header','required':True,
                     'schema':{'type':'string','maxLength':5462}}])


@router.post('/naming-delivery/v1/{generation}/thread-message-operations/{send_id}/status',
             response_model=MessageOperationStatus, openapi_extra=_send_status_wire())
async def naming_thread_message_status(
    slug: str, generation: str, send_id: str, org: OrgDep, request: Request,
) -> dict:
    require_naming_generation(org, generation)
    return await _thread_message_status(slug, send_id, org, request, expected_proof="founder")


@router.post('/naming-delivery/v1/{generation}/threads/compose-as-agent/status/{send_id}',
             response_model=MessageOperationStatus, openapi_extra=_send_status_wire())
async def naming_task_message_status(
    slug: str, generation: str, send_id: str, org: OrgDep, request: Request,
) -> dict:
    require_naming_generation(org, generation)
    return await _thread_message_status(slug, send_id, org, request, expected_proof="task")


@router.post('/thread-message-operations/{send_id}/status', response_model=MessageOperationStatus,
             openapi_extra=_send_status_wire())
async def thread_message_status(slug: str, send_id: str, org: OrgDep, request: Request) -> dict:
    return await _thread_message_status(slug, send_id, org, request)


async def _thread_message_status(slug, send_id, org, request, *, expected_proof=None) -> dict:
    from runtime.daemon.routes.thread_files import Control, _authority, _header, _joined, _json as parse_control, _read, _REQUEST_SLOTS
    from runtime.infrastructure.thread_file_capacity import UploadCode, UploadError
    admitted = _REQUEST_SLOTS.acquire(blocking=False)
    try:
        if not admitted:
            raise UploadError(UploadCode.BUSY)
        if len(request.headers.getlist('authorization')) != 1:
            raise UploadError(UploadCode.AUTHENTICATION_REQUIRED)
        if request.headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/json':
            raise UploadError(UploadCode.INVALID_REQUEST)
        header = _header(request)
        if expected_proof is not None and header.proof.kind != expected_proof:
            raise UploadError(UploadCode.PROOF_INVALID)
        actor = 'founder' if header.proof.kind == 'founder' else header.proof.agent_id
        operation = org.db._thread_message_operations
        row = await _joined(operation.row, actor, send_id)
        ids = _json.loads(row['operation_ids_json']) if row else []
        owner, authority = await _joined(_authority, org, header, ids[0] if ids else None,
            receipt=row is not None, bearer=request.headers.get('authorization'))
        async with _read(request, 65_536) as raw:
            control = parse_control(raw, Control)
            del raw
        if control.proof != header.proof:
            raise UploadError(UploadCode.PROOF_INVALID)
        await _joined(authority)
        with request.app.state.daemon.thread_file_request(org):
            result = await _joined(operation.status, owner, send_id)
        from fastapi.responses import JSONResponse
        return JSONResponse(result, headers={'Cache-Control': 'no-store'})
    except UploadError as exc:
        error = UploadError(UploadCode.NOT_FOUND) if exc.code == UploadCode.OWNER_MISMATCH else exc
        raise HTTPException(error.status, detail=error.detail(), headers={'Cache-Control': 'no-store'}) from None
    finally:
        if admitted:
            _REQUEST_SLOTS.release()
