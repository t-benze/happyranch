"""CLI-only secret access; proof is in the body, never the request URL."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response

from runtime.daemon.auth import _check_token
from runtime.daemon.routes.secrets import SecretRoute, _body
from runtime.daemon.secret_reads import read_secret
from runtime.org_secrets.names import SecretError

router = APIRouter(route_class=SecretRoute, dependencies=[Depends(_check_token)])


async def _read(request: Request, *, listing: bool) -> bytes | dict:
    fields = {'session_id', 'org', 'invocation_token'} | (set() if listing else {'name'})
    try:
        body = await _body(request, fields)
    except SecretError:
        body = None  # malformed authenticated attempts still get an unbound audit
    return await asyncio.to_thread(read_secret, request.app.state.daemon, body, listing=listing)


@router.post('/secrets/get', response_class=Response)
async def get_secret(request: Request) -> Response:
    value = await _read(request, listing=False)
    return Response(value, media_type='application/octet-stream')


@router.post('/secrets/list')
async def list_secret_names(request: Request) -> dict:
    return await _read(request, listing=True)
