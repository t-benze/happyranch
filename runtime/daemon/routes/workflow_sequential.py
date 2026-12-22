"""Sequential Founder projections and settings, plus manager-only creation."""
from __future__ import annotations

import sqlite3
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from fastapi.responses import JSONResponse

from runtime.daemon.auth import _require_human, require_token
from runtime.daemon.routes._org_dep import OrgDep
from runtime.infrastructure.task_pause_controls import PauseControlError
from runtime.workflows.authority import WorkflowAuthorityError
from runtime.workflows.profile_coordinator import ProfileCoordinatorError
from runtime.workflows.sequential_cancel_close import (
    CancelCloseCommand, CancelCloseError, CancelCloseReceipt, operation as cancel_close_operation,
    parse_command as parse_cancel_close, require as cancel_close_require,
)
from runtime.workflows.sequential_coding_policy import CodingEvidenceRefusal
from runtime.workflows.sequential_settings import (
    COMMAND_LIMIT, SettingsCommand, SettingsReceipt, parse_settings_command, settings_operation,
    GenericSettingsCommand, GenericSettingsReceipt, AdmissionCommand, AdmissionReceipt,
)
from runtime.workflows.sequential_task_page import Summaries, TaskHistory
from runtime.workflows.sequential_views import (
    DefinitionList, DefinitionView, ProjectionRefusal, RunDetail, RunList,
    SettingsView, TaskWorkflowView, read_projection,
    GenericRunDetail, HistoricalRunDetail, ProjectionFailure, ProjectionRuns, ProjectionUnavailable,
    TaskRunsView, read_projection_v2, SetupDefinitionList, GenericDefinitionView, GenericSettingsView,
)

router = APIRouter(dependencies=[require_token()])
Identifier = Annotated[str, Path(min_length=1, max_length=128)]
_RESPONSES = {
    401: {'description': 'Existing Founder bearer required; no task-session fallback'},
    403: {'description': 'Current fixed principal or repository authority denied'},
    404: {'description': 'Absent selected record or task (before ownership classification)'},
    409: {'description': 'Unavailable current authority, ownership, compatible history or finite read budget'},
    422: {'description': 'Unexpected/duplicate query or nonempty GET body'},
}


async def _read(request: Request, response: Response, org: OrgDep, kind: str,
                selected: str | None = None) -> object:
    response.headers['Cache-Control'] = 'no-store'
    expected = [('definition_identity', selected)] if kind in ('settings', 'setup-settings') else []
    if list(request.query_params.multi_items()) != expected:
        raise HTTPException(422, detail={'code': 'sequential_read_invalid'})
    async for chunk in request.stream():
        if chunk:
            raise HTTPException(422, detail={'code': 'sequential_read_invalid'})
    # This native existence check deliberately precedes authority/ownership work.
    if kind == 'task' and org.db.get_task(selected) is None:
        raise HTTPException(404, detail={'code': 'task_not_found'})
    try:
        return await read_projection(org, kind=kind, selected=selected)
    except ProjectionRefusal as exc:
        raise HTTPException(exc.status, detail={'code': exc.code}) from None
    except CodingEvidenceRefusal as exc:
        raise HTTPException(409, detail={'code': exc.cause.value}) from None
    except (WorkflowAuthorityError, ProfileCoordinatorError, OSError):
        raise HTTPException(409, detail={'code': 'sequential_authority_unverified'}) from None
    except (sqlite3.Error, ValueError, TypeError, KeyError, IndexError, StopIteration, RecursionError):
        detail = {'code': 'sequential_history_unverified'}
        if kind == 'definitions':
            # The SPA exception handler discards HTTPException headers.
            return JSONResponse({'detail': detail}, status_code=409, headers={'Cache-Control': 'no-store'})
        raise HTTPException(409, detail=detail) from None


@router.get('/workflows/sequential/definitions', response_model=DefinitionList, responses=_RESPONSES)
async def definitions(request: Request, response: Response, org: OrgDep) -> object:
    return await _read(request, response, org, 'definitions')


@router.get('/workflows/sequential/definitions/{definition_id}', response_model=DefinitionView, responses=_RESPONSES)
async def definition(request: Request, response: Response, org: OrgDep, definition_id: Identifier) -> object:
    return await _read(request, response, org, 'definition', definition_id)


@router.get('/workflows/sequential/settings', response_model=SettingsView, responses=_RESPONSES)
async def settings(request: Request, response: Response, org: OrgDep,
                   definition_identity: Annotated[str, Query(max_length=140)]) -> object:
    return await _read(request, response, org, 'settings', definition_identity)


@router.get('/workflows/sequential/runs', response_model=RunList, responses=_RESPONSES)
async def runs(request: Request, response: Response, org: OrgDep) -> object:
    return await _read(request, response, org, 'runs')


@router.get('/workflows/sequential/runs/{run_id}', response_model=RunDetail, responses=_RESPONSES)
async def run(request: Request, response: Response, org: OrgDep, run_id: Identifier) -> object:
    return await _read(request, response, org, 'run', run_id)


@router.get('/tasks/{task_id}/sequential-workflow', response_model=TaskWorkflowView, responses=_RESPONSES)
async def task_workflow(request: Request, response: Response, org: OrgDep, task_id: Identifier) -> object:
    return await _read(request, response, org, 'task', task_id)


def _settings_body(model: Any = SettingsCommand) -> dict:
    schema = model.model_json_schema()
    definitions = schema.pop('$defs', {})

    def inline(value: Any) -> Any:
        if isinstance(value, dict):
            if '$ref' in value:
                return inline(definitions[value['$ref'].rsplit('/', 1)[-1]])
            return {key: inline(item) for key, item in value.items()}
        if isinstance(value, list):
            return [inline(item) for item in value]
        return value
    return {'requestBody': {'required': True, 'content': {'application/json': {'schema': inline(schema)}}}}


async def _settings_operation(request: Request, response: Response, org: OrgDep,
                              operation_key: str | None = None, model: Any = SettingsCommand) -> object:
    response.headers['Cache-Control'] = 'no-store'
    expected = [('operation_key', operation_key)] if request.method == 'GET' else []
    if list(request.query_params.multi_items()) != expected:
        raise HTTPException(422, detail={'code': 'sequential_settings_request_invalid'})
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > COMMAND_LIMIT:
            raise HTTPException(422, detail={'code': 'sequential_settings_request_invalid'})
        raw.extend(chunk)
    command = None
    try:
        if request.method == 'PUT':
            if request.headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/json':
                raise ValueError('content_type')
            if model is SettingsCommand:
                command = parse_settings_command(bytes(raw))
            else:
                from runtime.workflows.sequential_definition import _json
                command = model.model_validate(_json(bytes(raw), COMMAND_LIMIT))
            operation_key = command.operation_key
        elif raw:
            raise ValueError('unexpected_body')
        else:
            # Reuse the closed operation-key grammar; no principal is supplied.
            from pydantic import TypeAdapter
            from runtime.workflows.sequential_contracts import Token
            TypeAdapter(Token).validate_python(operation_key, strict=True)
    except (ValueError, TypeError, RecursionError):
        raise HTTPException(422, detail={'code': 'sequential_settings_request_invalid'}) from None

    def revalidate() -> None:
        daemon = request.app.state.daemon
        if daemon.is_idle or daemon.orgs.get(org.slug) is not org:
            raise ProjectionRefusal('sequential_authority_unverified')

    try:
        revalidate()
        return await settings_operation(org, key=operation_key, command=command, revalidate=revalidate,
            kind=model.model_fields['format'].annotation.__args__[0])
    except ProjectionRefusal as exc:
        raise HTTPException(exc.status, detail={'code': exc.code}) from None
    except CodingEvidenceRefusal as exc:
        raise HTTPException(409, detail={'code': exc.cause.value}) from None
    except (WorkflowAuthorityError, ProfileCoordinatorError, OSError):
        raise HTTPException(409, detail={'code': 'sequential_authority_unverified'}) from None
    except (sqlite3.Error, ValueError, TypeError, KeyError, IndexError, StopIteration, RecursionError):
        raise HTTPException(409, detail={'code': 'sequential_history_unverified'}) from None


@router.put('/workflows/sequential/settings', status_code=409,
    responses={**_RESPONSES, 409: {'description': 'Retired Save@1: sequential_settings_format_retired; no write'}})
async def put_settings(request: Request, response: Response, org: OrgDep) -> object:
    raise HTTPException(409, detail={'code': 'sequential_settings_format_retired'}, headers={'Cache-Control': 'no-store'})


@router.get('/workflows/sequential/settings/operations', response_model=SettingsReceipt,
    responses=_RESPONSES)
async def original_settings_operation(request: Request, response: Response, org: OrgDep,
                                      operation_key: Annotated[str, Query(min_length=1, max_length=128)]) -> object:
    return await _settings_operation(request, response, org, operation_key)


# Current setup ABI. Historical @1 reads retain their original projections.
@router.get('/workflows/sequential/views/v2/definitions', response_model=SetupDefinitionList, responses=_RESPONSES)
async def setup_definitions(request: Request, response: Response, org: OrgDep) -> object:
    return await _read(request, response, org, 'setup-definitions')


@router.get('/workflows/sequential/views/v2/definitions/{definition_id}',
    response_model=DefinitionView | GenericDefinitionView, responses=_RESPONSES)
async def setup_definition(request: Request, response: Response, org: OrgDep, definition_id: Identifier) -> object:
    return await _read(request, response, org, 'setup-definition', definition_id)


@router.get('/workflows/sequential/views/v2/settings', response_model=SettingsView | GenericSettingsView, responses=_RESPONSES)
async def setup_settings(request: Request, response: Response, org: OrgDep,
                         definition_identity: Annotated[str, Query(max_length=140)]) -> object:
    return await _read(request, response, org, 'setup-settings', definition_identity)


@router.put('/workflows/sequential/settings/v2', response_model=GenericSettingsReceipt,
    responses=_RESPONSES, openapi_extra=_settings_body(GenericSettingsCommand))
async def put_generic_settings(request: Request, response: Response, org: OrgDep) -> object:
    return await _settings_operation(request, response, org, model=GenericSettingsCommand)


@router.get('/workflows/sequential/settings/v2/operations', response_model=GenericSettingsReceipt, responses=_RESPONSES)
async def original_generic_settings_operation(request: Request, response: Response, org: OrgDep,
    operation_key: Annotated[str, Query(min_length=1, max_length=128)]) -> object:
    return await _settings_operation(request, response, org, operation_key, GenericSettingsCommand)


@router.put('/workflows/sequential/settings/admission', response_model=AdmissionReceipt,
    responses=_RESPONSES, openapi_extra=_settings_body(AdmissionCommand))
async def put_admission(request: Request, response: Response, org: OrgDep) -> object:
    return await _settings_operation(request, response, org, model=AdmissionCommand)


@router.get('/workflows/sequential/settings/admission/operations', response_model=AdmissionReceipt, responses=_RESPONSES)
async def original_admission_operation(request: Request, response: Response, org: OrgDep,
    operation_key: Annotated[str, Query(min_length=1, max_length=128)]) -> object:
    return await _settings_operation(request, response, org, operation_key, AdmissionCommand)


# S7a additive read-only surface. No Start@2/control/wait mutation is mounted.
_V2_RESPONSES = {**_RESPONSES,
    403: {'model': ProjectionFailure, 'description': 'Current authority denied'},
    409: {'model': ProjectionFailure, 'description': 'Explicit unavailable projection; never an empty run list'},
}


def _unavailable(org: OrgDep, code: str, status: int = 409) -> HTTPException:
    return HTTPException(status, detail=ProjectionUnavailable(org_slug=org.slug, code=code).model_dump(mode='json'),
                         headers={'Cache-Control': 'no-store'})


async def _read_v2(request: Request, response: Response, org: OrgDep, kind: str,
                   selected: str | None = None, cursor: str | None = None, *,
                   task_page_only: bool = False, run_id: str | None = None) -> object:
    response.headers['Cache-Control'] = 'no-store'
    expected = [] if cursor is None else [('cursor', cursor)]
    if list(request.query_params.multi_items()) != expected:
        raise HTTPException(422, detail={'code': 'sequential_read_invalid'})
    async for chunk in request.stream():
        if chunk:
            raise HTTPException(422, detail={'code': 'sequential_read_invalid'})
    if kind == 'task' and org.db.get_task(selected) is None:
        raise HTTPException(404, detail={'code': 'task_not_found'})
    try:
        return await read_projection_v2(org, kind=kind, selected=selected, cursor=cursor,
                                        task_page_only=task_page_only, run_id=run_id)
    except ProjectionRefusal as exc:
        if exc.status in (404, 422):
            raise HTTPException(exc.status, detail={'code': exc.code}, headers={'Cache-Control': 'no-store'}) from None
        raise _unavailable(org, 'authority_denied' if exc.status == 403 else 'history_unverified', exc.status) from None
    except TimeoutError:
        raise _unavailable(org, 'read_budget_exhausted') from None
    except (WorkflowAuthorityError, ProfileCoordinatorError, OSError):
        raise _unavailable(org, 'authority_unverified') from None
    except (sqlite3.Error, ValueError, TypeError, KeyError, IndexError, StopIteration, RecursionError) as exc:
        from runtime.workflows._read_exhaustion import ReadExhaustion
        causal, seen = exc, set()
        while causal is not None and id(causal) not in seen:
            seen.add(id(causal))
            if isinstance(causal, ReadExhaustion):
                raise _unavailable(org, 'read_budget_exhausted') from None
            causal = causal.__cause__
        raise _unavailable(org, 'history_unverified') from None


@router.get('/workflows/sequential/views/v2/runs', response_model=ProjectionRuns, responses=_V2_RESPONSES)
async def runs_v2(request: Request, response: Response, org: OrgDep,
                  cursor: Annotated[str | None, Query(max_length=2048)] = None) -> object:
    return await _read_v2(request, response, org, 'runs', cursor=cursor)


@router.get('/workflows/sequential/views/v2/runs/{run_id}',
    response_model=GenericRunDetail | HistoricalRunDetail, responses=_V2_RESPONSES)
async def run_v2(request: Request, response: Response, org: OrgDep, run_id: Identifier) -> object:
    try:
        return await _read_v2(request, response, org, 'run', run_id)
    except HTTPException as exc:
        # The SPA exception handler drops cache headers. Never cache an unavailable pin.
        return JSONResponse({'detail': exc.detail}, status_code=exc.status_code,
                            headers={'Cache-Control': 'no-store'})


@router.get('/tasks/{task_id}/sequential-workflows', response_model=TaskRunsView, responses=_V2_RESPONSES)
async def task_workflows(request: Request, response: Response, org: OrgDep, task_id: Identifier,
                         cursor: Annotated[str | None, Query(max_length=2048)] = None) -> object:
    return await _read_v2(request, response, org, 'task', task_id, cursor=cursor)


@router.get('/tasks/{task_id}/sequential-workflows/summaries', response_model=Summaries, responses=_V2_RESPONSES)
async def task_workflow_summaries(request: Request, response: Response, org: OrgDep, task_id: Identifier,
                                  cursor: Annotated[str | None, Query(max_length=2048)] = None) -> object:
    return await _read_v2(request, response, org, 'task', task_id, cursor, task_page_only=True)


@router.get('/tasks/{task_id}/sequential-workflows/runs/{run_id}', response_model=TaskHistory, responses=_V2_RESPONSES)
async def task_workflow_history(request: Request, response: Response, org: OrgDep,
                                task_id: Identifier, run_id: Identifier) -> object:
    return await _read_v2(request, response, org, 'task', task_id, task_page_only=True, run_id=run_id)


# Deliberately no agent/callback/engine-control caller for this operation.
async def _cancel_close(request: Request, response: Response, org: OrgDep,
                        run_id: str | None = None, operation_key: str | None = None) -> dict:
    response.headers['Cache-Control'] = 'no-store'
    try:
        cancel_close_require(not request.headers.getlist('X-HappyRanch-Task-Session'), 'invalid_request', 422)
        expected = [] if run_id is None else [('operation_key', operation_key)]
        cancel_close_require(list(request.query_params.multi_items()) == expected, 'invalid_request', 422)
        raw = bytearray()
        async for chunk in request.stream():
            cancel_close_require(len(raw) + len(chunk) <= 16384, 'invalid_request', 422)
            raw.extend(chunk)
        command = None
        if run_id is None:
            command = parse_cancel_close(bytes(raw))
            run_id, operation_key = command.run_id, command.operation_key
        else:
            cancel_close_require(not raw, 'invalid_request', 422)
        def revalidate() -> None:
            daemon = request.app.state.daemon
            cancel_close_require(not daemon.is_idle and daemon.orgs.get(org.slug) is org, 'control_unavailable', 503)
        return await cancel_close_operation(org, run_id=run_id, key=operation_key,
            command=command, revalidate=revalidate)
    except CancelCloseError as exc:
        raise HTTPException(exc.status, detail={'code': exc.code, 'committed': False}) from None
    except (WorkflowAuthorityError, ProfileCoordinatorError, OSError):
        raise HTTPException(503, detail={'code': 'control_unavailable', 'committed': None,
            'readback_required': True}) from None
    except (PauseControlError, sqlite3.Error, ValueError, TypeError, KeyError, IndexError, RecursionError, RuntimeError):
        # Includes an uncertain COMMIT or lease release: do not assert rollback.
        raise HTTPException(503, detail={'code': 'evidence_unavailable', 'committed': None,
            'readback_required': True}) from None


@router.post('/workflows/sequential/cancel-close-never-launched', response_model=CancelCloseReceipt,
    dependencies=[Depends(_require_human)], openapi_extra=_settings_body(CancelCloseCommand),
    responses={code: {'description': 'No native settlement; bounded human-close refusal'}
        for code in (401, 403, 404, 409, 422, 503)})
async def cancel_close_never_launched(request: Request, response: Response, org: OrgDep) -> dict:
    return await _cancel_close(request, response, org)


@router.get('/workflows/sequential/runs/{run_id}/cancel-close-never-launched', response_model=CancelCloseReceipt,
    dependencies=[Depends(_require_human)],
    responses={code: {'description': 'Saved human-close receipt unavailable'} for code in (401, 403, 404, 409, 422, 503)})
async def cancel_close_status(request: Request, response: Response, org: OrgDep,
                              run_id: str, operation_key: str) -> dict:
    return await _cancel_close(request, response, org, run_id, operation_key)


# Body ownership stays with the streaming parser, including malformed media.
agent_author = APIRouter(prefix='/workflows/sequential/authoring/v1', tags=['workflow-authoring'])
author = APIRouter(prefix='/workflows/sequential/authoring/v1', tags=['workflow-authoring'],
                   responses={**_RESPONSES, 503: {'description': 'Content store unavailable'}})


async def _author(request: Request, response: Response, org: OrgDep, kind: str, key: str = '') -> dict:
    from runtime.org_secrets.names import SecretError
    from runtime.workflows.sequential_author_document import InvalidDocument, translate
    from runtime.workflows.sequential_author_views import read_authoring
    from runtime.workflows.sequential_authoring import _command, _HEX, _owner, _SAVE, _RETIRE, author_operation
    from runtime.workflows.sequential_refusals import HistoryRefusal

    def revalidate() -> None:
        daemon = request.app.state.daemon
        if daemon.is_idle or daemon.orgs.get(org.slug) is not org:
            raise ProjectionRefusal('sequential_authority_unverified')

    response.headers['Cache-Control'] = 'no-store'
    query = list(request.query_params.multi_items())
    provenance = None
    if kind == 'create':
        if 'authorization' in request.headers:
            raise HTTPException(401, detail={'code': 'bearer_not_accepted'})
        if query != [('session_id', key)]:
            raise HTTPException(422, detail={'code': 'invalid_request'})
        context = org.sessions.get_context_by_session(key)
        if context is None:
            raise HTTPException(403, detail={'code': 'unknown_session'})
        slug, task_id, agent = context
        if slug != org.slug:
            raise HTTPException(403, detail={'code': 'cross_org_session'})
        provenance = dict(agent_id=agent, task_id=task_id, session_id=key)
    elif kind == 'list' and query:
        key = query[0][1]
        if query != [('after', key)] or not _owner(org.slug, key):
            raise HTTPException(422, detail={'code': 'invalid_request'})
    elif kind == 'operation':
        if query != [('operation_key', key)] or not _HEX.fullmatch(key):
            raise HTTPException(422, detail={'code': 'invalid_request'})
    elif query:
        raise HTTPException(422, detail={'code': 'invalid_request'})
    mutation = kind in ('create', 'save', 'retire')
    raw = bytearray()
    async for chunk in request.stream():
        if not mutation and chunk:
            raise HTTPException(422, detail={'code': 'invalid_request'})
        if len(raw) + len(chunk) > 131072:
            raise HTTPException(413, detail={'code': 'request_too_large'})
        raw.extend(chunk)
    if mutation:
        try:
            command = _command(bytes(raw), create_only=kind == 'create')
            if (request.headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/json'
                    or command['format'] != (_RETIRE if kind == 'retire' else _SAVE)):
                raise ValueError
        except (ValueError, TypeError, RecursionError) as exc:
            if isinstance(exc, HistoryRefusal) and exc.code == 'agent_create_only':
                raise HTTPException(403, detail={'code': exc.code}) from None
            raise HTTPException(422, detail={'code': 'invalid_request'}) from None
    try:
        revalidate()
        if kind == 'create':
            return await author_operation(org, bytes(raw), translate, revalidate, provenance=provenance)
        if mutation:
            return await author_operation(org, bytes(raw), translate, revalidate)
        return await read_authoring(org, kind, key, revalidate)
    except InvalidDocument as exc:
        raise HTTPException(422, detail={'code': 'invalid_document', 'issues': exc.issues}) from None
    except HistoryRefusal as exc:
        code = exc.code
        if code == 'author_identity_invalid' and mutation:
            target = command['identity']
            if isinstance(target, str) and target.startswith('release/'):
                raise HTTPException(409, detail={'code': 'preset_read_only'}) from None
            raise HTTPException(422, detail={'code': 'invalid_request'}) from None
        if code == 'author_not_found':
            raise HTTPException(404, detail={'code': 'workflow_not_found'}) from None
        if code not in ('operation_conflict', 'base_version_stale', 'retired', 'migration_required',
                        'compiler_invariant', 'incompatible_caps'):
            code = 'sequential_history_unverified'
        raise HTTPException(409, detail={'code': code}) from None
    except ProjectionRefusal as exc:
        raise HTTPException(exc.status, detail={'code': exc.code}) from None
    except SecretError as exc:
        raise HTTPException(exc.status, detail={'code': exc.code}) from None
    except (WorkflowAuthorityError, ProfileCoordinatorError, CodingEvidenceRefusal, OSError):
        raise HTTPException(409, detail={'code': 'sequential_authority_unverified'}) from None
    except (sqlite3.Error, ValueError, TypeError, KeyError, IndexError, RecursionError):
        raise HTTPException(409, detail={'code': 'sequential_history_unverified'}) from None


@agent_author.put('/agent/create', responses={
    **_RESPONSES, 401: {'description': 'Authorization header refused'},
    403: {'description': 'Current ordinary team-manager task session and create command required'},
    413: {'description': 'Request exceeds 131072 bytes'}, 503: {'description': 'Content store unavailable'}},
    openapi_extra={'requestBody': {'required': True, 'content': {'application/json': {
        'schema': {'type': 'object', 'description': 'Canonical org-workflow-save@1 with null identity and base 0'}}}}})
async def create_agent_workflow(request: Request, response: Response, org: OrgDep, session_id: str) -> dict:
    return await _author(request, response, org, 'create', session_id)


@author.get('/workflows')
async def author_workflows(request: Request, response: Response, org: OrgDep,
                           after: Annotated[str | None, Query(max_length=77)] = None) -> dict:
    return await _author(request, response, org, 'list', after or '')


@author.get('/workflows/{definition_id}')
async def author_detail(request: Request, response: Response, org: OrgDep, definition_id: Identifier) -> dict:
    return await _author(request, response, org, 'detail', definition_id)


@author.get('/operations')
async def author_receipt(request: Request, response: Response, org: OrgDep,
                         operation_key: Annotated[str, Query(max_length=32)]) -> dict:
    return await _author(request, response, org, 'operation', operation_key)


@author.put('/save', responses={413: {'description': 'Request exceeds 131072 bytes'}},
            openapi_extra={'requestBody': {'required': True, 'content': {'application/json': {
                'schema': {'type': 'object', 'description': 'Canonical org-workflow-save@1'}}}}})
async def save_workflow(request: Request, response: Response, org: OrgDep) -> dict:
    return await _author(request, response, org, 'save')


@author.put('/retire', responses={413: {'description': 'Request exceeds 131072 bytes'}},
            openapi_extra={'requestBody': {'required': True, 'content': {'application/json': {
                'schema': {'type': 'object', 'description': 'Canonical org-workflow-retire@1'}}}}})
async def retire_workflow(request: Request, response: Response, org: OrgDep) -> dict:
    return await _author(request, response, org, 'retire')


router.include_router(author)
