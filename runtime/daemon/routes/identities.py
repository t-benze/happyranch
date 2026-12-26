"""Unpublished naming API slice; permanent IDs remain every actor/owner key.

Reads never reconcile/install naming. Operator rename reuses the existing bearer
trust surface, which cannot cryptographically identify a human holding it.
"""
from __future__ import annotations

from runtime.org_secrets.content import admit_async

import re
from typing import Literal, get_args

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr, ValidationError, field_validator

from runtime.daemon.auth import _require_human, require_token
from runtime.daemon.routes._org_dep import OrgDep
from runtime.infrastructure.async_work import joined_thread
from runtime.identities.naming_v2 import valid_agent_label
from runtime.identities.registry import (
    Subject, classify, current_identity_records, rename_owner,
)
from runtime.identities.schema import NamingError
from runtime.models import ThreadStatus
from runtime.orchestrator import prompt_loader
from runtime.orchestrator._paths import OrgPaths

router = APIRouter(dependencies=[require_token()])

# Existing task/session and thread invocation models use these identity keys.
# Like cutover/activation raw guards, inspect presence BEFORE lossy decoding.
# No shared auth helper or its other consumers are changed by this guard.
_BINDING_FIELDS = frozenset({
    'task', 'task_id', 'session', 'session_id', 'agent', 'agent_id', 'agent_name',
    'composer', 'speaker', 'thread', 'thread_id', 'invocation', 'invocation_id',
    'invocation_token', 'token', 'actor', 'actor_id', 'principal', 'principal_id',
    'principal_kind', 'org', 'org_slug',
})
_LABEL = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,63}', re.ASCII)
_ID = re.compile(r'[a-z0-9_]{1,64}', re.ASCII)


class IdentityView(BaseModel):
    canonical_id: str
    kind: Literal['agent', 'founder']
    lifecycle: Literal['active', 'pending', 'terminated', 'absent', 'founder']
    addressable_name: str | None
    name_revision: int | None
    canonical_definition_revision: str | None
    naming_status: Literal['ready', 'unavailable']


# Captured naming producer categories only; never expose arbitrary exception text.
NamingDiagnostic = Literal[
    'identity_name_unavailable',
    'naming_absent_chosen_missing',
    'naming_absent_default_corrupt',
    'naming_caller_transaction',
    'naming_canonical_unavailable',
    'naming_capture_changed',
    'naming_capture_directory',
    'naming_capture_symlink',
    'naming_claim_corrupt',
    'naming_current_claim_missing',
    'naming_database_unavailable',
    'naming_definition_bound',
    'naming_duplicate_or_founder_id',
    'naming_file_bound_or_type',
    'naming_file_total_bound',
    'naming_foreign_key_corrupt',
    'naming_founder_missing',
    'naming_live_id_missing',
    'naming_lookup_unavailable',
    'naming_not_initialized',
    'naming_not_installed',
    'naming_owner_corrupt',
    'naming_preflight_unavailable',
    'naming_projection_mismatch',
    'naming_release_reference_unavailable',
    'naming_row_bound',
    'naming_scan_deadline',
    'naming_schema_layout_mismatch',
    'naming_schema_marker_mismatch',
    'naming_schema_object_bound',
    'naming_team_malformed',
    'naming_team_membership_mismatch',
    'naming_team_memory_disk_mismatch',
    'naming_whole_database_mismatch',
    'naming_workflow_read_exhausted',
]
_NAMING_DIAGNOSTICS = frozenset(get_args(NamingDiagnostic))


class IdentityList(BaseModel):
    identities: list[IdentityView]
    naming_diagnostic: NamingDiagnostic | None


class NamingDeliveryVersion(BaseModel):
    version: Literal[1] = 1
    generation: str
    operations: list[Literal[
        "resolve", "compose-text", "send-text", "compose-as-agent-text",
        "compose-as-agent-multipart", "compose-as-agent-references", "compose-as-agent-ready", "compose-as-agent-upload",
        "compose-references", "send-references", "upload-shared",
        "compose-ready", "send-ready", "upload-private", "ready-status", "compose-multipart", "upload-private-reference",
    ]]


class NamingDeliveryIdentityList(IdentityList):
    naming_delivery: NamingDeliveryVersion


def require_naming_generation(org, generation: str) -> None:
    if generation != org.authority_v2_origin_boot_id:
        raise HTTPException(409, detail={"code": "naming_receiver_changed"})


class RenameBody(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    addressable_name: StrictStr = Field(min_length=1, max_length=64,
                                      pattern=r'^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$')
    expected_name_revision: StrictInt = Field(gt=0)


class AgentRenameBody(RenameBody):
    addressable_name: StrictStr = Field(
        min_length=1, max_length=64,
        description=(
            'Unicode 15.0 letters or numbers first, followed by letters, numbers, attached '
            'marks, underscores, hyphens or internal U+0020 spaces. Default-ignorable '
            'characters are excluded. The exact spelling is stored.'
        ),
    )

    @field_validator('addressable_name')
    @classmethod
    def check_spelling(cls, value: str) -> str:
        if not valid_agent_label(value):
            raise ValueError('invalid agent name')
        return value


class ResolveBody(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    addresses: list[StrictStr] = Field(min_length=1, max_length=128)
    context: Literal['thread_recipient', 'task_owner', 'lookup'] = 'lookup'
    thread_id: StrictStr | None = Field(default=None, min_length=1, max_length=128)


class Resolution(BaseModel):
    address: str
    status: Literal['resolved', 'former_name', 'unknown_identity',
                    'invalid_identity_address', 'ineligible_identity', 'naming_unavailable']
    identity: IdentityView | None
    eligible: bool


class ResolveResponse(BaseModel):
    resolutions: list[Resolution]


def _view(subject: Subject, revision: str | None = None) -> IdentityView:
    return IdentityView(canonical_id=subject.canonical_id, kind=subject.kind,
                        lifecycle=subject.lifecycle, addressable_name=subject.current_label,
                        name_revision=subject.revision, canonical_definition_revision=revision,
                        naming_status='ready' if subject.revision is not None else 'unavailable')


def _definition_revision(org, subject: Subject) -> str | None:
    if subject.kind == 'founder' or subject.lifecycle == 'absent':
        return None
    paths = OrgPaths(org.root)
    if subject.lifecycle == 'active':
        return prompt_loader.agent_revision(paths, subject.canonical_id)
    import hashlib
    directory = paths.pending_agents_dir if subject.lifecycle == 'pending' else paths.agents_dir / '_terminated'
    try:
        return hashlib.sha256((directory / f'{subject.canonical_id}.md').read_bytes()).hexdigest()
    except FileNotFoundError:
        return None


@router.get('/identities', response_model=IdentityList)
def list_identities(org: OrgDep) -> IdentityList:
    identities = [_view(subject, revision)
                  for subject, revision in current_identity_records(org)]
    diagnostic = None
    if any(identity.naming_status == 'unavailable' for identity in identities):
        # A fresh metadata read can fail while the cached diagnostic is null.
        # Rows remain authoritative about availability; never repair on GET.
        captured = getattr(org, 'naming_diagnostic', None)
        diagnostic = (captured if isinstance(captured, str) and captured in _NAMING_DIAGNOSTICS
                      else 'naming_database_unavailable')
    return IdentityList(identities=identities, naming_diagnostic=diagnostic)


@router.get('/naming-delivery/v1/identities', response_model=NamingDeliveryIdentityList)
def naming_delivery_identities(org: OrgDep, response: Response) -> NamingDeliveryIdentityList:
    response.headers["Cache-Control"] = "no-store"
    return NamingDeliveryIdentityList(
        **list_identities(org).model_dump(),
        naming_delivery=NamingDeliveryVersion(
            generation=org.authority_v2_origin_boot_id,
            operations=[
                "resolve", "compose-text", "send-text", "compose-as-agent-text",
                "compose-as-agent-multipart", "compose-as-agent-references", "compose-as-agent-ready", "compose-as-agent-upload",
                "compose-references", "send-references", "upload-shared",
                "compose-ready", "send-ready", "upload-private", "ready-status", "compose-multipart", "upload-private-reference",
            ],
        ),
    )


@router.post('/identities/resolve', response_model=ResolveResponse)
def resolve_identities(body: ResolveBody, org: OrgDep) -> ResolveResponse:
    return _resolve_identities(body, org)


@router.post('/naming-delivery/v1/{generation}/identities/resolve', response_model=ResolveResponse,
             openapi_extra={"requestBody": {"required": True, "content": {
                 "application/json": {"schema": ResolveBody.model_json_schema()},
             }}})
async def naming_delivery_resolve(generation: str, org: OrgDep, request: Request) -> ResolveResponse:
    require_naming_generation(org, generation)
    try:
        body = ResolveBody.model_validate(await request.json())
    except ValueError as exc:
        raise HTTPException(422, detail={"code": "invalid_identity_request"}) from exc
    return await joined_thread(_resolve_identities, body, org, enhanced=True)


def _resolve_identities(body: ResolveBody, org: OrgDep, *, enhanced: bool = False) -> ResolveResponse:
    thread = None
    if body.thread_id is not None:
        if body.context != 'thread_recipient':
            raise HTTPException(status_code=422, detail={'code': 'invalid_identity_context'})
        thread = org.db.get_thread(body.thread_id)
        if thread is None:
            raise HTTPException(status_code=404, detail={'code': 'unknown_thread'})
    results = []
    for address in body.addresses:
        # Existing thread recipient admission stays on its current grammar.
        human_lookup = enhanced or body.context != 'thread_recipient'
        valid_label = valid_agent_label(address) if human_lookup else _LABEL.fullmatch(address) is not None
        if not valid_label and not (address.isascii() and _ID.fullmatch(address.lower())):
            results.append(Resolution(address=address, status='invalid_identity_address',
                                      identity=None, eligible=False))
            continue
        try:
            subject = classify(org, address, human_lookup=human_lookup)
        except NamingError:
            results.append(Resolution(address=address, status='naming_unavailable',
                                      identity=None, eligible=False))
            continue
        if subject is None:
            # Leading underscore is an actual same-owner ID exception only.
            status = 'unknown_identity' if valid_label else 'invalid_identity_address'
            results.append(Resolution(address=address, status=status, identity=None, eligible=False))
            continue
        if subject.classification == 'former':
            # Diagnostic only: current name is exposed, never forwarded.
            results.append(Resolution(address=address, status='former_name',
                                      identity=_view(subject), eligible=False))
            continue
        eligible = body.context == 'lookup'
        if body.context == 'task_owner':
            eligible = (subject.kind == 'agent' and subject.lifecycle == 'active'
                        and subject.canonical_id in org.teams.all_agents()
                        and prompt_loader.load_agent(OrgPaths(org.root), subject.canonical_id) is not None)
        elif body.context == 'thread_recipient':
            # Founder is a human inbox target, never an agent participant.
            eligible = (thread is None or thread.status is ThreadStatus.OPEN) and (subject.kind == 'founder' or (
                subject.lifecycle == 'active'
                and prompt_loader.load_agent(OrgPaths(org.root), subject.canonical_id) is not None
                and (org.root / 'workspaces' / subject.canonical_id).exists()
                and (body.thread_id is None or org.db.is_thread_participant(body.thread_id, subject.canonical_id))))
        results.append(Resolution(address=address,
                                  status='resolved' if eligible else 'ineligible_identity',
                                  identity=_view(subject, _definition_revision(org, subject)), eligible=eligible))
    # This read is neither authorization nor reservation. Later action owners
    # must revalidate current canonical lifecycle/context at their own boundary.
    return ResolveResponse(resolutions=results)


def _rename_body(raw: object, request: Request, model: type[RenameBody]) -> RenameBody:
    if (set(request.query_params) & _BINDING_FIELDS or
            isinstance(raw, dict) and set(raw) & _BINDING_FIELDS):
        raise HTTPException(status_code=403, detail={'code': 'identity_operator_binding_rejected'})
    try:
        body = model.model_validate(raw)
    except ValidationError:
        raise HTTPException(status_code=422, detail={'code': 'invalid_identity_request'}) from None
    # Fullmatch also rejects a trailing newline accepted by some `$` patterns.
    if model is RenameBody and _LABEL.fullmatch(body.addressable_name) is None:
        raise HTTPException(status_code=422, detail={'code': 'invalid_identity_request'})
    return body


async def _rename(org, kind: str, canonical_id: str, body: RenameBody) -> IdentityView:
    await admit_async(org.root, body.addressable_name)
    try:
        subject = await rename_owner(org, kind=kind, canonical_id=canonical_id,
                                     label=body.addressable_name,
                                     expected_revision=body.expected_name_revision)
        return _view(subject, _definition_revision(org, subject))
    except NamingError as exc:
        code = exc.code
        status = (404 if code == 'identity_owner_absent' else
                  409 if code in {'stale_identity_revision', 'identity_name_unavailable'} else
                  422 if code.startswith('invalid_identity_') else 503)
        raise HTTPException(status_code=status, detail={'code': code}) from None
    except Exception:
        # Includes ambiguous postcommit failure. Read back before attempting
        # another CAS; no invented rollback/success or raw DB/path diagnostics.
        raise HTTPException(status_code=503, detail={'code': 'naming_unavailable'}) from None


def _rename_openapi(model: type[RenameBody]) -> dict:
    return {'requestBody': {'required': True, 'content': {
        'application/json': {'schema': model.model_json_schema()},
    }}}


@router.put('/agents/{agent_id}/addressable-name', response_model=IdentityView,
            dependencies=[Depends(_require_human)], openapi_extra=_rename_openapi(AgentRenameBody))
async def rename_agent_identity(agent_id: str, org: OrgDep, request: Request,
                                raw: object = Body(...)) -> IdentityView:
    body = _rename_body(raw, request, AgentRenameBody)
    if _ID.fullmatch(agent_id) is None or agent_id == 'founder':
        raise HTTPException(status_code=404, detail={'code': 'identity_owner_absent'})
    return await _rename(org, 'agent', agent_id, body)


@router.put('/founder/addressable-name', response_model=IdentityView,
            dependencies=[Depends(_require_human)], openapi_extra=_rename_openapi(RenameBody))
async def rename_founder_identity(org: OrgDep, request: Request,
                                  raw: object = Body(...)) -> IdentityView:
    return await _rename(org, 'founder', 'founder', _rename_body(raw, request, RenameBody))
