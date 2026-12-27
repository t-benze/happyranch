"""Local owner Memory Settings. Test and private note indexing."""
from __future__ import annotations

import asyncio
from contextlib import ExitStack
import hmac
import secrets
import threading
import time
from pathlib import Path
from typing import Annotated, Awaitable, Callable, Literal, TypeVar

from fastapi import APIRouter, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from runtime.daemon.memory_index import Progress, index_for, lifespan
from runtime.daemon.routes._org_dep import OrgDep
from runtime.infrastructure import memory_consent as store
from runtime.infrastructure.async_work import joined_thread
from runtime.infrastructure.memory_consent import Connection, Consent, ConsentError
from runtime.infrastructure.memory_embeddings import (
    TIMEOUT_SECONDS, Destination, EmbeddingError, destination, embed, parse_json,
)
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.agent_def import parse_agent_text
from runtime.org_secrets.content import REFUSAL_CODE, admit_async
from runtime.org_secrets.names import SecretError

_SAMPLE = "The orchard opens at dawn."
_MAX_BODY = 16 * 1024


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    api_key: str = Field(pattern=r"^[!-~]{1,4096}$", repr=False, json_schema_extra={"writeOnly": True})


class _OpenAI(_Input):
    provider: Literal["openai"]
    model: Literal["text-embedding-3-small", "text-embedding-3-large"]


class _Qwen(_Input):
    provider: Literal["qwen"]
    region: Literal["beijing", "singapore", "hong-kong"]
    model: Literal["text-embedding-v4"]


class _Custom(_Input):
    provider: Literal["custom"]
    base_url: str = Field(min_length=1, max_length=2048)
    model: str = Field(pattern=r"^[A-Za-z0-9._:/@+-]{1,256}$")


class ConnectionResult(BaseModel):
    dimensions: int
    proof: str | None = None


class MemoryStatus(BaseModel):
    revision: str
    enabled: bool
    agents: list[str]
    connection: Connection | None
    issue: Literal["storage_unavailable"] | None = None


_Token = Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
_Agent = Annotated[str, Field(pattern=r"^[a-z0-9_]{1,64}$")]
_Selection = _OpenAI | _Qwen | _Custom


class _Revision(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, hide_input_in_errors=True)
    revision: _Token


class _Change(_Revision):
    agents: list[_Agent] = Field(min_length=1, max_length=256)


class _Confirm(_Change):
    selection: _Selection
    proof: _Token
    dimensions: int = Field(ge=1, le=8192)


class _Remove(_Revision):
    agent: _Agent


class _Reviews:
    """One volatile review per loaded org. No retained API key or provider response."""

    def __init__(self) -> None:
        self.lock = asyncio.Lock()
        self.salt = secrets.token_bytes(32)
        self.issued = self.latest = 0
        self.reading: dict[int, asyncio.Event] = {}
        self.binding: bytes | None = None
        self.expires = 0.0

    async def settle(self) -> None:
        # A newer body might be current (supersede) or stale (ignore).
        # Wait without the lock so the body can declare its revision.
        while self.reading and (newest := max(self.reading)) > self.latest:
            await self.reading[newest].wait()

    async def claim(self, root: Path, ticket: int, revision: str | None) -> bytes:
        async with self.lock:
            data = await asyncio.to_thread(store.snapshot, root)
            if revision is not None:
                self.check(data, revision)
            if ticket <= self.latest:
                raise ConsentError("stale_review")
            self.latest, self.binding = ticket, None
            return data

    def revision(self, data: bytes) -> str:
        return hmac.digest(self.salt, data, "sha256").hex()

    def check(self, data: bytes, revision: str) -> None:
        if self.revision(data) != revision:
            raise ConsentError("stale_revision")

    def digest(self, proof: str, revision: str, selection: _Selection, width: int) -> bytes:
        # The nonce is random. Only the server holds the keyed comparison.
        message = f"{proof}:{revision}:{width}:{selection.model_dump_json()}"
        return hmac.digest(self.salt, message.encode(), "sha256")

    def verify(self, body: _Confirm) -> None:
        actual = self.digest(body.proof, body.revision, body.selection, body.dimensions)
        if (self.binding is None or time.monotonic() >= self.expires
                or not hmac.compare_digest(self.binding, actual)):
            raise ConsentError("stale_review")


def _reviews(org: OrgDep) -> _Reviews:
    # The attachment owns the lock and nonce. Detach/reload drops both.
    if "_memory_reviews" not in vars(org):
        vars(org)["_memory_reviews"] = _Reviews()
    return vars(org)["_memory_reviews"]


_INPUTS = (_OpenAI, _Qwen, _Custom)
_ADAPTER = TypeAdapter(_OpenAI | _Qwen | _Custom)


def _selection_schema(*, test: bool) -> dict:
    shapes = [model.model_json_schema() for model in _INPUTS]
    if test:
        for shape in shapes:
            shape["properties"]["revision"] = TypeAdapter(_Token).json_schema()
    return {"oneOf": shapes}


_BODY = {"required": True, "content": {"application/json": {"schema": _selection_schema(test=True)}}}


def _error(status: int, code: str) -> JSONResponse:
    return JSONResponse({"detail": {"code": code}}, status_code=status)


class _ConnectionRoute(APIRoute):
    """Close errors around dependencies too, including validation and org lookup."""

    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handler = super().get_route_handler()

        async def guarded(request: Request) -> Response:
            try:
                request.state.memory_deadline = time.monotonic() + TIMEOUT_SECONDS
                async with asyncio.timeout(TIMEOUT_SECONDS):
                    response = await handler(request)
            except TimeoutError:
                if getattr(request.state, "memory_replaced", False):
                    response = _error(503, "check_status")
                else:
                    response = _error(504, "timeout")
            except HTTPException as exc:
                code = {401: "unauthorized", 404: "not_found", 409: "org_unavailable"}.get(
                    exc.status_code, "request_refused")
                response = _error(exc.status_code, code)
            except RequestValidationError:
                response = _error(422, "invalid_request")
            except ConsentError as exc:
                response = _error(exc.status, exc.code)
            except (OSError, SecretError):
                response = _error(503, "storage_unavailable")
            except EmbeddingError as exc:
                status = {"unsafe_destination": 422, "invalid_request": 422, "timeout": 504}.get(exc.code, 502)
                response = _error(status, exc.code)
            except Exception:
                response = _error(503, "service_unavailable")
            response.headers["Cache-Control"] = "no-store"
            return response

        return guarded


_ERRORS = {code: {"description": "Refused with a safe detail.code"}
           for code in (401, 404, 409, 422, 500, 503, 504)}
_BODY_ERRORS = {400: {"description": "Disconnected"}, 413: {"description": "Request too large"}}
router = APIRouter(route_class=_ConnectionRoute, responses=_ERRORS, lifespan=lifespan)


async def _screen(request: Request, root: Path, selection: _Selection, current: Consent | None) -> Destination:
    chosen = selection.model_dump(exclude={"api_key"})
    target = destination(**chosen)
    key = selection.api_key
    bearer = request.headers["authorization"].removeprefix("Bearer ").strip()
    outbound = (target.authority, target.path, target.model, _SAMPLE)
    fields = (*outbound, *chosen.values())
    if bearer in key or any(key in value or bearer in value for value in fields):
        raise ConsentError("invalid_request", 422)
    if current:
        previous = current.connection.model_dump(exclude={"dimensions", "version"}, exclude_none=True)
        if (any(current.api_key in value for value in fields)
                or (previous != chosen and current.api_key in key)):
            raise ConsentError("fresh_key_required")
    try:
        snapshot = await admit_async(root, *fields, key)
    except SecretError as exc:
        if exc.code == REFUSAL_CODE:
            raise ConsentError(REFUSAL_CODE) from None
        raise ConsentError("screening_unavailable", 503)
    except Exception:
        raise ConsentError("screening_unavailable", 503)
    if snapshot.availability != "available":
        raise ConsentError("screening_unavailable", 503)
    return target


async def _test(request: Request, org: OrgDep, selection: _Selection, ticket: int,
                revision: str | None, data: bytes) -> ConnectionResult:
    reviews = _reviews(org)
    async with reviews.lock:
        if reviews.latest != ticket:
            raise ConsentError("stale_review")
        current, _ = await asyncio.to_thread(store.open_consent, org.root, data)
        target = await _screen(request, org.root, selection, current)

    async def dispatch(write: Callable[[], None]) -> None:
        await reviews.settle()
        # Writers and superseding Tests also take this lock. No suspension
        # between releasing it and writer.write on the same event loop.
        async with reviews.lock:
            if reviews.latest != ticket or await asyncio.to_thread(store.snapshot, org.root) != data:
                raise ConsentError("stale_review")
            if current is not None:
                await asyncio.to_thread(store.open_consent, org.root, data)

        write()

    width = len(await embed(target, selection.api_key, _SAMPLE, dispatch=dispatch))
    await reviews.settle()
    async with reviews.lock:
        if reviews.latest != ticket or await asyncio.to_thread(store.snapshot, org.root) != data:
            raise ConsentError("stale_review")
        if revision is None:
            return ConnectionResult(dimensions=width)
        proof = secrets.token_hex(32)
        reviews.binding = reviews.digest(proof, revision, selection, width)
        reviews.expires = time.monotonic() + 300
        return ConnectionResult(dimensions=width, proof=proof)


_T = TypeVar("_T")


async def _body(request: Request, adapter: TypeAdapter[_T]) -> _T:
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if request.scope["query_string"] or content_type != "application/json":
        raise ConsentError("invalid_request", 422)
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > _MAX_BODY:
            raise ConsentError("request_too_large", 413)
        raw.extend(chunk)
    try:
        return adapter.validate_python(parse_json(raw))
    except (ValueError, RecursionError):
        raise ConsentError("invalid_request", 422)


@router.post(
    "/settings/memory/test", response_model=ConnectionResult, response_model_exclude_none=True,
    responses={**_BODY_ERRORS, 502: {"description": "Provider failure"}},
    openapi_extra={"requestBody": _BODY, "parameters": [
        {"in": "header", "name": "X-Memory-Revision", "required": False, "schema": {"type": "string"}},
    ]},
)
async def test_memory_connection(request: Request, org: OrgDep) -> ConnectionResult | Response:
    """Send one fixed sample to the selected service. Charges may apply.

    Requires a fresh dedicated key. No save or opt-in. Include the current
    revision in the JSON body for a one-time proof. Direct callers may
    alternatively supply X-Memory-Revision. Never supply both.
    """
    # Number attempts before reading a potentially slow body. A rejected
    # revision never takes the slot. A current attempt takes it even when
    # the selection that follows is invalid.
    reviews = _reviews(org)
    reviews.issued += 1
    ticket = reviews.issued
    reviews.reading[ticket] = asyncio.Event()
    try:
        headers = request.headers.getlist("x-memory-revision")
        revision = headers[0] if headers else None
        if len(headers) > 1:
            raise ConsentError("invalid_request", 422)
        try:
            fields = await _body(request, TypeAdapter(dict[str, object]))
        except ConsentError:
            # A rejected body can still be a current header or legacy Test.
            await reviews.claim(org.root, ticket, revision)
            raise
        if "revision" in fields:
            if headers:
                raise ConsentError("invalid_request", 422)
            revision = TypeAdapter(_Token).validate_python(fields.pop("revision"), strict=True)
        data = await reviews.claim(org.root, ticket, revision)
    except ValueError:
        raise ConsentError("invalid_request", 422) from None
    finally:
        reviews.reading.pop(ticket).set()
    try:
        selection = _ADAPTER.validate_python(fields)
    except ValueError:
        raise ConsentError("invalid_request", 422) from None

    # The body is drained. The next ASGI event is a disconnect. Join both
    # tasks on every exit so abandoning a test cannot start a delayed POST.
    disconnect = asyncio.create_task(request.receive())
    probe = asyncio.create_task(_test(request, org, selection, ticket, revision, data))
    try:
        await asyncio.wait((disconnect, probe), return_when=asyncio.FIRST_COMPLETED)
        if disconnect.done():
            return _error(400, "disconnected")
        return probe.result()
    finally:
        disconnect.cancel()
        probe.cancel()
        await asyncio.gather(disconnect, probe, return_exceptions=True)


def _status(reviews: _Reviews, data: bytes, current: Consent | None) -> MemoryStatus:
    return MemoryStatus(
        revision=reviews.revision(data), enabled=current is not None,
        agents=sorted(current.grants) if current else [],
        connection=current.connection if current else None,
    )


@router.get("/settings/memory/status")
async def memory_status(request: Request, org: OrgDep) -> MemoryStatus:
    if request.scope["query_string"]:
        raise ConsentError("invalid_request", 422)
    reviews = _reviews(org)
    async with reviews.lock:
        data = await asyncio.to_thread(store.snapshot, org.root)
        try:
            current, _ = await asyncio.to_thread(store.open_consent, org.root, data)
        except ConsentError:
            return _status(reviews, data, None).model_copy(update={"issue": "storage_unavailable"})
        index = index_for(org)
        if not index.recovered:
            async with index.lock:
                await index.recover(current)
        return _status(reviews, data, current)


def _load_agents(root: Path, selected: list[str], inventory: store.Inventory) -> None:
    # The shared loader holds the canonical roster lock across I/O and parsing.
    # These candidates only become authoritative after _publish rechecks
    # membership and every file stamp under the writer gates.
    paths = OrgPaths(root)
    for agent in selected:
        text = store.read_agent_definition(paths.agents_dir / f"{agent}.md", inventory)
        parse_agent_text(text, expected_name=agent)


def _check_members(org: OrgDep, body: _Change) -> None:
    if not set(body.agents).issubset(org.teams.all_agents()):
        raise ConsentError("unknown_agent")


def _prepare(org: OrgDep, body: _Revision, current: Consent | None,
             inventory: store.Inventory) -> Consent | None:
    """Collect proposed boundaries for validation under the writer gates."""
    updated = None
    if isinstance(body, _Change):
        selected = set(body.agents)
        if isinstance(body, _Confirm):
            fields = body.selection.model_dump(exclude={"api_key"})
            version = current.connection.version if current else 0
            changed = (not current or current.api_key != body.selection.api_key
                       or current.connection.dimensions != body.dimensions
                       or current.connection.model_dump(exclude_none=True,
                           exclude={"dimensions", "version"}) != fields)
            connection = Connection(**fields, dimensions=body.dimensions, version=version + int(changed))
            key = body.selection.api_key
            grants = {} if changed else {k: v for k, v in current.grants.items() if k in selected}
        else:
            if current is None or not current.grants.keys() < selected:
                raise ConsentError("invalid_selection")
            connection, key, grants = current.connection, current.api_key, current.grants.copy()
        grants.update(store.new_grants(org.root, selected - grants.keys(), inventory))
        updated = Consent(connection=connection, api_key=key, grants=grants)
    elif isinstance(body, _Remove):
        if current is None or body.agent not in current.grants:
            raise ConsentError("invalid_selection")
        remaining = {k: v for k, v in current.grants.items() if k != body.agent}
        if remaining:
            updated = current.model_copy(update={"grants": remaining})
    return updated


async def _publish(request: Request, org: OrgDep, body: _Revision, reviews: _Reviews,
                   staged: store.Publication, inventory: store.Inventory) -> None:
    loop = asyncio.get_running_loop()
    ready = loop.create_future()
    proceed = threading.Event()
    deadline = request.state.memory_deadline

    def worker() -> None:
        # Reserve a worker before taking any shared gate. No further pool
        # scheduling between the last metadata checks and the rename.
        loop.call_soon_threadsafe(ready.set_result, None)
        if not proceed.wait(max(0, deadline - time.monotonic())):
            raise TimeoutError
        staged.replace(deadline, inventory)

    async def watch_disconnect() -> None:
        try:
            await request.receive()  # the body has already been drained
        finally:
            staged.abort()

    work = loop.run_in_executor(None, worker)
    disconnect = asyncio.create_task(watch_disconnect())
    with ExitStack() as gates:
        try:
            await asyncio.wait((ready, disconnect), return_when=asyncio.FIRST_COMPLETED)
            if disconnect.done():
                raise ConsentError("disconnected", 400)
            if isinstance(body, _Confirm):
                reviews.verify(body)
                deadline = min(deadline, reviews.expires)
            # Bound both the second gate wait and metadata I/O. Aborted
            # readers drain outside the gates under exclusive file ownership.
            async with asyncio.timeout(1):
                deadline = min(deadline, time.monotonic() + 1)
                for gate in (org.teams_lock, org.db_lock):
                    await gate.acquire()
                    gates.callback(gate.release)
                if isinstance(body, _Change):
                    _check_members(org, body)
                proceed.set()
                await asyncio.wait((work, disconnect), return_when=asyncio.FIRST_COMPLETED)
                if disconnect.done():
                    raise ConsentError("disconnected", 400)
                work.result()
        finally:
            if staged.abort():
                gates.close()
            proceed.set()
            disconnect.cancel()
            # Never abandon a native writer, even on repeated cancellation.
            drain = asyncio.gather(work, disconnect, return_exceptions=True)
            cancelled = None
            while not drain.done():
                try:
                    await asyncio.shield(drain)
                except asyncio.CancelledError as exc:
                    cancelled = exc
            if staged.replaced:
                request.state.memory_replaced = True
                reviews.latest, reviews.binding = reviews.issued, None
            if cancelled:
                raise cancelled
            if staged.replaced and not disconnect.cancelled():
                raise ConsentError("check_status", 503)


async def _save(request: Request, org: OrgDep, model: type[_Revision]) -> MemoryStatus:
    body = await _body(request, TypeAdapter(model))
    if isinstance(body, _Change) and len(set(body.agents)) != len(body.agents):
        raise ConsentError("invalid_selection", 422)
    reviews = _reviews(org)
    if isinstance(body, _Confirm):
        await reviews.settle()
    async with reviews.lock:
        data = await asyncio.to_thread(store.snapshot, org.root)
        reviews.check(data, body.revision)
        current = cipher = None
        if isinstance(body, _Confirm):
            reviews.verify(body)
        if isinstance(body, (_Change, _Remove)):
            current, cipher = await asyncio.to_thread(store.open_consent, org.root, data)
        if isinstance(body, _Confirm):
            await _screen(request, org.root, body.selection, current)
        inventory: store.Inventory = {}
        if isinstance(body, _Change):
            async with org.teams_lock:
                _check_members(org, body)
            await joined_thread(_load_agents, org.root, body.agents, inventory)
            if current is None and isinstance(body, _Confirm):
                cipher = await joined_thread(store.initial_cipher, org.root, data)

        # Neither the scan nor either fsync holds an org gate. The review
        # lock and file lock stay owned until the last worker has drained.
        updated = await joined_thread(_prepare, org, body, current, inventory)
        stack = ExitStack()
        try:
            staged = await joined_thread(stack.enter_context, store.stage(org.root, data, updated, cipher))
            index = index_for(org)
            async with index.lock:
                try:
                    await _publish(request, org, body, reviews, staged, inventory)
                finally:
                    if staged.replaced:
                        try:
                            await index.recover(updated)
                        except Exception:
                            raise ConsentError("check_status", 503) from None
            return _status(reviews, staged.data, updated)
        finally:
            await joined_thread(stack.close)


def _schema(model: type[_Revision]) -> dict:
    schema = model.model_json_schema()
    if model is _Confirm:
        # Inline the existing Test shape. Local #/$defs refs would otherwise
        # resolve against the root of the OpenAPI document.
        schema.pop("$defs")
        schema["properties"]["selection"] = _selection_schema(test=False)
    return {"requestBody": {"required": True, "content": {"application/json": {"schema": schema}}}}


@router.post("/settings/memory/confirm", responses=_BODY_ERRORS, openapi_extra=_schema(_Confirm))
async def confirm_memory_connection(request: Request, org: OrgDep) -> MemoryStatus:
    """Confirm a tested selection and explicit agents, including rotations and switches."""
    return await _save(request, org, _Confirm)


@router.post("/settings/memory/change", responses=_BODY_ERRORS, openapi_extra=_schema(_Change))
async def change_memory_agents(request: Request, org: OrgDep) -> MemoryStatus:
    """Add agents to the unchanged connection, preserving existing grants."""
    return await _save(request, org, _Change)


@router.post("/settings/memory/remove", responses=_BODY_ERRORS, openapi_extra=_schema(_Remove))
async def remove_memory_agent(request: Request, org: OrgDep) -> MemoryStatus:
    """Revoke one agent. Removing the last disables the connection."""
    return await _save(request, org, _Remove)


@router.post("/settings/memory/disable", responses=_BODY_ERRORS, openapi_extra=_schema(_Revision))
async def disable_memory_connection(request: Request, org: OrgDep) -> MemoryStatus:
    """Revoke all grants and erase the encrypted credential, even while locked."""
    return await _save(request, org, _Revision)


class _Preview(_Remove):
    mode: Literal["history", "reindex"] = "history"


class _Retry(_Remove):
    proof: _Token


class _Start(_Preview):
    proof: _Token


async def _control(request: Request, org: OrgDep, operation: str,
                   model: type[_Remove] = _Remove) -> Progress:
    body = await _body(request, TypeAdapter(model))
    reviews = _reviews(org)
    # The index writer compares these exact bytes again before acting.
    # No review or consent mutation needs to wait for content screening.
    data = await asyncio.to_thread(store.snapshot, org.root)
    reviews.check(data, body.revision)
    return await index_for(org).control(
        request.app.state.daemon, body.agent, operation,
        body.proof if isinstance(body, (_Start, _Retry)) else None,
        body.mode if isinstance(body, _Preview) else "history", data)


@router.post("/settings/memory/preview", responses=_BODY_ERRORS, openapi_extra=_schema(_Preview))
async def preview_memory_index(request: Request, org: OrgDep) -> Progress:
    return await _control(request, org, "preview", _Preview)


@router.post("/settings/memory/cancel", responses=_BODY_ERRORS, openapi_extra=_schema(_Remove))
async def cancel_memory_index(request: Request, org: OrgDep) -> Progress:
    return await _control(request, org, "cancel")


@router.post("/settings/memory/start", responses=_BODY_ERRORS, openapi_extra=_schema(_Start))
async def start_memory_index(request: Request, org: OrgDep) -> Progress:
    return await _control(request, org, "start", _Start)


@router.post("/settings/memory/progress", responses=_BODY_ERRORS, openapi_extra=_schema(_Remove))
async def progress_memory_index(request: Request, org: OrgDep) -> Progress:
    return await _control(request, org, "progress")


@router.post("/settings/memory/stop", responses=_BODY_ERRORS, openapi_extra=_schema(_Remove))
async def stop_memory_index(request: Request, org: OrgDep) -> Progress:
    return await _control(request, org, "stop")


@router.post("/settings/memory/retry", responses=_BODY_ERRORS, openapi_extra=_schema(_Retry))
async def retry_memory_index(request: Request, org: OrgDep) -> Progress:
    return await _control(request, org, "retry", _Retry)
