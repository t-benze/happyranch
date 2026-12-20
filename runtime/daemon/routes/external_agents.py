"""Local project setup. The external router has no daemon bearer dependency."""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.requests import ClientDisconnect

from runtime.daemon.auth import _require_human, require_token
from runtime.daemon.external_helper import helper, prompt
from runtime.daemon.org_state import _OrgBusyError
from runtime.infrastructure.async_work import joined_thread
from runtime.infrastructure.db.external_agents import RegistrationError

logger = logging.getLogger(__name__)
_SETUP = re.compile(r"/api/v1/orgs/[^/]+/external(?:-agents)?(?:/|$)")


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class StartRegistration(_Input):
    create_key: str
    name: str


class SetupRevision(_Input):
    setup_rev: int = Field(ge=1)


class RedeemSetup(_Input):
    code: str


class ConfirmSetup(_Input):
    pass


class Registration(BaseModel):
    agent_id: str
    name: str
    label: str
    setup_rev: int
    state: Literal["pending", "claimed", "registered", "ended"]
    ended_cause: Literal["cancelled", "setup_lapsed", "removed"] | None
    setup_expires_at: str
    created_at: str
    claimed_at: str | None
    registered_at: str | None
    ended_at: str | None
    last_seen_at: str | None
    live_grants: list[int] = Field(max_length=0)


class RegistrationIssue(Registration):
    prompt: str | None = None


class RegistrationReplacement(Registration):
    prompt: str


class RegistrationPage(BaseModel):
    agents: list[Registration]
    after: int | None


class ProjectIdentity(BaseModel):
    org: str
    agent_id: str
    state: Literal["claimed", "registered"]
    name: str


class SetupDetail(BaseModel):
    code: str
    current: Registration | None = None


class SetupFailure(BaseModel):
    detail: SetupDetail


def _json(model: type[_Input]) -> dict:
    # Parse only after the credential and cumulative body gates.
    return {"requestBody": {"required": True, "content": {
        "application/json": {"schema": model.model_json_schema()},
    }}}


async def setup_response(request: Request, call_next):
    """Cover dependency errors, route misses and preflight as well as successes."""
    # BaseHTTPMiddleware streams only nonempty chunks to call_next. Keep the
    # original receiver for the setup gate, the sole consumer of this body,
    # so even empty continuation frames count against the request budget.
    request.state.setup_receive = request.receive
    try:
        response = await call_next(request)
    except Exception:
        logger.error("Local registration request failed")
        response = JSONResponse({"detail": {"code": "request_failed"}}, status_code=500)
    finally:
        del request.state.setup_receive
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-HR-Min-Version"] = "1"
    return response


def _loopback(request: Request) -> None:
    if request.client is None or request.client.host not in ("127.0.0.1", "::1"):
        raise HTTPException(403, {"code": "loopback_only"})


def _port(request: Request) -> int:
    server = request.scope.get("server")
    return (server and server[1]) or request.app.state.daemon.settings.daemon_port


async def _body(request: Request) -> None:
    read = request.method == "GET"
    types = request.headers.getlist("content-type")
    if not read and (len(types) != 1 or types[0].partition(";")[0].strip().lower() != "application/json"):
        raise HTTPException(415, {"code": "json_required"})
    raw = bytearray()
    try:
        async with asyncio.timeout(5):
            for _ in range(8192):
                frame = await request.state.setup_receive()
                if frame["type"] != "http.request":
                    raise ClientDisconnect()
                fragment = frame.get("body", b"")
                if read and fragment:
                    raise HTTPException(415, {"code": "body_not_allowed"})
                if len(raw) + len(fragment) > 4096:
                    raise HTTPException(413, {"code": "too_large"})
                raw.extend(fragment)
                if not frame.get("more_body"):
                    break
            else:
                raise HTTPException(413, {"code": "too_many_frames"})
    except (TimeoutError, ClientDisconnect):
        raise HTTPException(408, {"code": "incomplete_request"}) from None
    request.state.setup_body = raw


async def _external_gate(request: Request) -> None:
    _loopback(request)
    port = _port(request)
    headers = request.headers
    hosts = headers.getlist("host")
    if len(hosts) != 1 or hosts[0].lower() not in {
        f"127.0.0.1:{port}", f"localhost:{port}", f"[::1]:{port}",
    } or "origin" in headers:
        raise HTTPException(403, {"code": "local_only"})
    auth = headers.getlist("authorization")
    if any(key in headers for key in ("cookie", "proxy-authorization", "x-api-key")):
        raise HTTPException(401, {"code": "registration_not_active"})
    if request.scope["endpoint"] not in (project_helper, register):
        if len(auth) != 1 or not re.fullmatch(r"Bearer hrext_[A-Za-z0-9_-]{43}", auth[0]):
            raise HTTPException(401, {"code": "registration_not_active"})
        request.state.login = auth[0][7:]
    elif auth:
        raise HTTPException(401, {"code": "registration_not_active"})
    await _body(request)


async def _founder_gate(request: Request) -> None:
    _loopback(request)
    if len(request.headers.getlist("authorization")) != 1:
        raise HTTPException(401, {"code": "invalid_credentials"})
    await _body(request)


def _parse(request: Request, model: type[_Input]):
    try:
        return model.model_validate_json(request.state.setup_body)
    except ValidationError:
        raise HTTPException(422, {"code": "invalid_request"}) from None


async def _perform(request: Request, slug: str, operation):
    try:
        with request.app.state.daemon.capture_orgs((slug,)) as orgs:
            org = orgs.get(slug)
            if org is None:
                raise HTTPException(404, {"code": "unknown_org"})
            if operation is None:
                return
            try:
                async with asyncio.timeout(2):
                    await org.db_lock.acquire()
            except TimeoutError:
                raise HTTPException(503, {"code": "try_again"}) from None
            try:
                return await joined_thread(operation, org.db)
            finally:
                org.db_lock.release()
    except _OrgBusyError:
        raise HTTPException(503, {"code": "try_again"}) from None
    except RegistrationError as error:
        code = str(error)
        status = {"setup_changed": 409, "name_taken": 409, "try_again": 503, "not_found": 404}.get(code, 422)
        detail = {"code": code}
        if error.current:
            detail["current"] = error.current
        raise HTTPException(status, detail) from None


founder = APIRouter(
    prefix="/external-agents", dependencies=[require_token(), Depends(_require_human), Depends(_founder_gate)],
    responses={status: {"model": SetupFailure} for status in (404, 409, 413, 415, 422, 503)},
)
project = APIRouter(prefix="/external", dependencies=[Depends(_external_gate)])


@founder.get("")
async def list_registrations(request: Request, slug: str, after: int = Query(0, ge=0, le=2**63-1)) -> RegistrationPage:
    rows, cursor = await _perform(request, slug, lambda db: db.list_external_agents(after))
    return RegistrationPage(agents=rows, after=cursor)


@founder.get("/by-create-key/{create_key}")
async def by_key(request: Request, slug: str, create_key: str) -> Registration:
    row = await _perform(request, slug, lambda db: db.external_agent_by_key(create_key))
    if row is None:
        raise HTTPException(404, {"code": "not_seen"})
    return Registration(**row)


@founder.get("/{agent_id}")
async def by_id(request: Request, slug: str, agent_id: str) -> Registration:
    row = await _perform(request, slug, lambda db: db.external_agent(agent_id))
    if row is None:
        raise HTTPException(404, {"code": "not_found"})
    return Registration(**row)


@founder.post("", openapi_extra=_json(StartRegistration), response_model_exclude_unset=True)
async def start_registration(request: Request, slug: str) -> RegistrationIssue:
    body = _parse(request, StartRegistration)
    row, code = await _perform(request, slug, lambda db: db.start_external_agent(body.create_key, body.name))
    if code:
        row["prompt"] = prompt(slug, _port(request), code)
    return RegistrationIssue(**row)


@founder.post("/{agent_id}/replace-code", openapi_extra=_json(SetupRevision))
async def replace_code(request: Request, slug: str, agent_id: str) -> RegistrationReplacement:
    body = _parse(request, SetupRevision)
    row, code = await _perform(request, slug, lambda db: db.replace_external_code(agent_id, body.setup_rev))
    return RegistrationReplacement(**row, prompt=prompt(slug, _port(request), code))


@founder.post("/{agent_id}/cancel", openapi_extra=_json(SetupRevision))
async def cancel_setup(request: Request, slug: str, agent_id: str) -> Registration:
    body = _parse(request, SetupRevision)
    row = await _perform(request, slug, lambda db: db.cancel_external_agent(agent_id, body.setup_rev))
    return Registration(**row)


@project.get("/helper", response_class=PlainTextResponse)
async def project_helper(request: Request, slug: str) -> str:
    await _perform(request, slug, None)
    return helper(slug, _port(request))


@project.post("/register", response_class=PlainTextResponse, openapi_extra=_json(RedeemSetup),
              responses={401: {"content": {"text/plain": {"schema": {"type": "string"}}}}})
async def register(request: Request, slug: str) -> PlainTextResponse:
    body = _parse(request, RedeemSetup)
    login = await _perform(request, slug, lambda db: db.redeem_external_code(body.code))
    if login is None:
        logger.warning("External setup code refused")
        await asyncio.sleep(1)
        return PlainTextResponse("Setup code not accepted.\n", status_code=401)
    return PlainTextResponse(f"Authorization: Bearer {login}\n")


async def _contact(request: Request, slug: str, confirm: bool) -> ProjectIdentity:
    login = request.state.login
    row = await _perform(request, slug, lambda db: db.external_contact(login, confirm=confirm))
    if not row:
        raise HTTPException(401, {"code": "registration_not_active"})
    return ProjectIdentity(org=slug, **row)


@project.get("/me")
async def project_me(request: Request, slug: str) -> ProjectIdentity:
    return await _contact(request, slug, False)


@project.post("/me/confirm", openapi_extra=_json(ConfirmSetup))
async def project_confirm(request: Request, slug: str) -> ProjectIdentity:
    _parse(request, ConfirmSetup)
    return await _contact(request, slug, True)
