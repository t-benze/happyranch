"""Explicit, stateless Memory Settings connection test under the Settings bearer."""
from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from runtime.daemon.routes._org_dep import OrgDep
from runtime.infrastructure.memory_embeddings import TIMEOUT_SECONDS, EmbeddingError, destination, embed, parse_json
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


_INPUTS = (_OpenAI, _Qwen, _Custom)
_ADAPTER = TypeAdapter(_OpenAI | _Qwen | _Custom)
_BODY = {"required": True, "content": {"application/json": {
    "schema": {"oneOf": [model.model_json_schema() for model in _INPUTS]},
}}}


def _error(status: int, code: str) -> JSONResponse:
    return JSONResponse({"detail": {"code": code}}, status_code=status)


class _ConnectionRoute(APIRoute):
    """Close errors around dependencies too, including validation and org lookup."""

    def get_route_handler(self):
        handler = super().get_route_handler()

        async def guarded(request: Request):
            try:
                async with asyncio.timeout(TIMEOUT_SECONDS):
                    response = await handler(request)
            except TimeoutError:
                response = _error(504, "timeout")
            except HTTPException as exc:
                code = {401: "unauthorized", 404: "not_found", 409: "org_unavailable"}.get(
                    exc.status_code, "request_refused")
                response = _error(exc.status_code, code)
            except RequestValidationError:
                response = _error(422, "invalid_request")
            except EmbeddingError as exc:
                status = {"unsafe_destination": 422, "invalid_request": 422, "timeout": 504}.get(exc.code, 502)
                response = _error(status, exc.code)
            except Exception:
                response = _error(503, "service_unavailable")
            response.headers["Cache-Control"] = "no-store"
            return response

        return guarded


router = APIRouter(route_class=_ConnectionRoute)


async def _test(request: Request, root: Path, selection: _OpenAI | _Qwen | _Custom):
    target = destination(**selection.model_dump(exclude={"api_key"}))
    key = selection.api_key
    bearer = request.headers["authorization"].removeprefix("Bearer ").strip()
    outbound = (target.authority, target.path, target.model, _SAMPLE)
    if bearer in key or any(key in value or bearer in value for value in outbound):
        return _error(422, "invalid_request")
    try:
        snapshot = await admit_async(root, *outbound, key)
        if snapshot.availability != "available":
            return _error(503, "screening_unavailable")
    except SecretError as exc:
        if exc.code == REFUSAL_CODE:
            return _error(409, REFUSAL_CODE)
        return _error(503, "screening_unavailable")
    except Exception:
        return _error(503, "screening_unavailable")
    vector = await embed(target, key, _SAMPLE)
    return ConnectionResult(dimensions=len(vector))


@router.post(
    "/settings/memory/test", response_model=ConnectionResult,
    openapi_extra={"requestBody": _BODY},
    responses={code: {"description": "Refused with a safe detail.code"} for code in
               (400, 401, 404, 409, 413, 422, 500, 502, 503, 504)},
)
async def test_memory_connection(request: Request, org: OrgDep):
    """Send one fixed sample to the selected service. Charges may apply.

    Requires a fresh dedicated key. Never saves, enables, or authorizes future sends.
    """
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if request.scope["query_string"] or content_type != "application/json":
        return _error(422, "invalid_request")
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > _MAX_BODY:
            return _error(413, "request_too_large")
        raw.extend(chunk)
    try:
        selection = _ADAPTER.validate_python(parse_json(raw))
    except (ValueError, RecursionError):
        return _error(422, "invalid_request")

    # The body is drained. The next ASGI event is a disconnect. Join both
    # tasks on every exit so abandoning a test cannot start a delayed POST.
    disconnect = asyncio.create_task(request.receive())
    probe = asyncio.create_task(_test(request, org.root, selection))
    try:
        await asyncio.wait((disconnect, probe), return_when=asyncio.FIRST_COMPLETED)
        if disconnect.done():
            return _error(400, "disconnected")
        return probe.result()
    finally:
        disconnect.cancel()
        probe.cancel()
        await asyncio.gather(disconnect, probe, return_exceptions=True)
