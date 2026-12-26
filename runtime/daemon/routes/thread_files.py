"""Bounded two-pass thread uploads. No send, bind, connector or legacy writer."""
from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import json
import re
import sqlite3
import sys
import threading
from contextlib import asynccontextmanager, contextmanager
from copy import deepcopy
from typing import Annotated, Any, AsyncIterator, Iterator, Literal
from uuid import UUID

import anyio
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from pydantic import Field, ValidationError
from starlette.requests import ClientDisconnect

from runtime.infrastructure.attachment_allocation_gauge import gauge
from runtime.daemon.auth import _check_token
from runtime.daemon.org_state import _OrgBusyError
from runtime.daemon.routes.identities import require_naming_generation
from runtime.daemon.routes.threads import (
    _FounderFileComparison, _SendThreadError, _TaskComposeComparison, _naming_comparison,
    _resolve_message_recipients, _task_compose_binding_digest, _validate_founder_file_comparison,
    _validate_invocation_token, _validate_task_session_binding, _validate_text_delivery,
)
from runtime.identities.schema import NamingError
from runtime.infrastructure.thread_file_capacity import (
    MAX_FILE_BYTES, UploadCode, UploadError, _Closed,
)
from runtime.infrastructure.thread_file_operations import (
    CHUNK_BYTES, INACTIVITY_SECONDS, UploadDestination, UploadOwner,
)
from runtime.models import TaskStatus, ThreadInvocationPurpose, ThreadInvocationStatus, ThreadStatus
from runtime.org_secrets.content import REFUSAL_CODE, REFUSAL_MESSAGE
from runtime.org_secrets.names import SecretError
from runtime.orchestrator import prompt_loader
from runtime.orchestrator._paths import OrgPaths

PROOF_HEADER = "X-HappyRanch-File-Proof"
CONTROL_BYTES = 65_536
# Bound new-route control metadata and outstanding native calls as well as
# chunk buffers. This is process admission, never a stored capacity setting.
_REQUEST_SLOTS = threading.BoundedSemaphore(32)
_ID = Annotated[str, Field(min_length=1, max_length=200, pattern=r"^[a-zA-Z0-9_-]+$")]
_AGENT = Annotated[str, Field(min_length=1, max_length=64, pattern=r"^[a-z0-9_]+$")]
_COUNT = Annotated[int, Field(ge=0)]


class FounderProof(_Closed):
    kind: Literal["founder"]


class TaskProof(_Closed):
    kind: Literal["task"]
    agent_id: _AGENT
    task_id: _ID
    session_id: _ID


class InvocationProof(_Closed):
    kind: Literal["invocation"]
    agent_id: _AGENT
    thread_id: _ID
    invocation_token: _ID


class Control(_Closed):
    version: Literal[1]
    proof: Annotated[FounderProof | TaskProof | InvocationProof, Field(discriminator="kind")]


class ComposeDestination(_Closed):
    kind: Literal["compose"]
    draft_id: str
    recipients: Annotated[list[Annotated[str, Field(min_length=1, max_length=200)]], Field(min_length=1, max_length=100)]


class ThreadDestination(_Closed):
    kind: Literal["thread"]
    draft_id: str
    thread_id: _ID


class Begin(Control):
    destination: Annotated[ComposeDestination | ThreadDestination, Field(discriminator="kind")]
    display_name: str
    content_type: str | None
    size_bytes: _COUNT | None


class EndCheck(Control):
    byte_count: _COUNT
    sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class Error(_Closed):
    code: str
    max_bytes: int | None
    retryable: bool


class CapacityError(Error):
    code: Literal["attachment_quota_exceeded"]
    max_bytes: None
    retryable: Literal[False]
    used_bytes: _COUNT
    reserved_bytes: _COUNT
    requested_bytes: _COUNT
    limit_bytes: _COUNT


class ContentRefusal(_Closed):
    code: Literal["org_secret_content_refused"]
    message: str


class Refusal(_Closed):
    detail: Error | CapacityError | ContentRefusal


class Capacity(_Closed):
    used_bytes: int
    reserved_bytes: int
    limit_bytes: int
    warning_bytes: int
    warning: bool


class CommittedMessage(_Closed):
    thread_id: str
    message_seq: int
    send_id: str


class Status(_Closed):
    version: Literal[1]
    operation_id: str
    state: Literal["checking", "storing", "finalizing", "ready", "bound", "cancelling", "failed", "cancelled", "expired", "held"]
    check_bytes: int
    store_bytes: int
    size_bytes: int | None
    chunk_bytes: Literal[2097152]
    next_index: int
    expires_at: str
    attachment_id: str | None
    sha256: str | None
    capacity: Capacity | None
    error: Error | ContentRefusal | None
    committed_message: CommittedMessage | None


class Capabilities(_Closed):
    version: Literal[1]
    max_file_bytes: Literal[1000000000]
    max_files: Literal[5]
    chunk_bytes: Literal[2097152]
    large_uploads_enabled: bool
    capacity_configured: bool
    streaming_reads: bool


def _invalid() -> UploadError:
    return UploadError(UploadCode.INVALID_REQUEST)


def _pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in items:
        if key in result:
            raise _invalid()
        result[key] = value
    return result


def _json(data: bytes, model: type[Control]) -> Control:
    try:
        def constant(_: str) -> None:
            raise _invalid()
        value = json.loads(data.decode("utf-8"), object_pairs_hook=_pairs, parse_constant=constant)
        if type(value) is not dict or type(value.get("version")) is not int:
            raise _invalid()
        return model.model_validate(value)
    except (ValueError, TypeError, UnicodeError, RecursionError, ValidationError):
        raise _invalid() from None


def _header(request: Request, *, shared_multipart: bool = False) -> Control:
    if (sum(len(k) + len(v) + 4 for k, v in request.scope["headers"]) > 16_384
            or (request.query_params and not (
                shared_multipart and request.query_params.multi_items() == [("shared_uploads", "true")]
            ))):
        raise _invalid()
    values = request.headers.getlist(PROOF_HEADER)
    if len(values) != 1:
        raise UploadError(UploadCode.PROOF_INVALID)
    value = values[0]
    try:
        if len(value) > 5462 or re.fullmatch(r"[A-Za-z0-9_-]+", value) is None:
            raise ValueError
        decoded = base64.b64decode(value + "=" * (-len(value) % 4), altchars=b"-_", validate=True)
        if len(decoded) > 4096 or base64.urlsafe_b64encode(decoded).decode().rstrip("=") != value:
            raise ValueError
        return _json(decoded, Control)
    except (ValueError, binascii.Error, UploadError):
        raise UploadError(UploadCode.PROOF_INVALID) from None


async def _joined(call: Any, *args: Any, **kwargs: Any) -> Any:
    """Neither ASGI disconnect nor repeated cancellation abandons native work."""
    task = asyncio.create_task(asyncio.to_thread(call, *args, **kwargs))
    cancellation = None
    with anyio.CancelScope(shield=True):
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError as exc:
                cancellation = cancellation or exc
            except BaseException:
                if not task.done():
                    raise
                break
        try:
            result = task.result()
        finally:
            if cancellation is not None:
                raise cancellation
    return result


def _destination(org: Any, owner: UploadOwner, destination: UploadDestination, *, receipt: bool) -> None:
    if destination.kind == "thread":
        thread = org.db.get_thread(destination.thread_id)
        if thread is None:
            raise UploadError(UploadCode.NOT_PARTICIPANT)
        if owner.kind != "founder" and not org.db.is_thread_participant(destination.thread_id, owner.actor_id):
            raise UploadError(UploadCode.NOT_PARTICIPANT)
        if owner.kind == "invocation" and destination.thread_id != owner.proof_thread_id:
            raise UploadError(UploadCode.OWNER_MISMATCH)
        if not receipt and thread.status != ThreadStatus.OPEN:
            raise UploadError(UploadCode.THREAD_NOT_OPEN)
    elif not receipt:
        if owner.kind == "invocation":
            raise UploadError(UploadCode.OWNER_MISMATCH)
        for recipient in destination.recipients:
            if recipient == "@founder":
                continue
            if not _enrolled(org, recipient) or not (org.root / "workspaces" / recipient).exists():
                raise UploadError(UploadCode.INVALID_METADATA)


def _enrolled(org: Any, agent_id: str) -> bool:
    # Automation already uses permanent IDs. Read only that exact enrolled
    # definition; never enumerate the namespace at every network frame.
    return (re.fullmatch(r"[a-z0-9_]{1,64}", agent_id) is not None
            and prompt_loader.load_agent(OrgPaths(org.root), agent_id) is not None)


def _authority(org: Any, control: Control, operation_id: str | None, *, receipt: bool,
               bearer: str | None, begin: bool = False) -> tuple[UploadOwner, Any]:
    proof = control.proof
    if proof.kind == "founder":
        owner = UploadOwner(actor_id="founder", kind="founder")
    else:
        if proof.kind == "task":
            # A verifiable original identity, never the raw session credential.
            owner = UploadOwner(actor_id=proof.agent_id, kind="task", task_id=proof.task_id,
                                session_id=hashlib.sha256(proof.session_id.encode()).hexdigest())
        else:
            try:
                invocation = org.db.get_invocation_any_status(proof.invocation_token)
            except ValueError:
                raise UploadError(UploadCode.PROOF_INVALID) from None
            if (invocation is None or invocation.agent_name != proof.agent_id
                    or invocation.thread_id != proof.thread_id):
                raise UploadError(UploadCode.PROOF_INVALID)
            owner = UploadOwner(actor_id=proof.agent_id, kind="invocation", proof_thread_id=proof.thread_id,
                                invocation_id=invocation.id)
    destination = None
    if operation_id is not None:
        try:
            if str(UUID(operation_id)) != operation_id:
                raise ValueError
        except ValueError:
            raise _invalid() from None
        with org.db._lock:
            row = org.db._conn.execute("SELECT * FROM thread_file_operations_v1 WHERE operation_id=?",
                                       (operation_id,)).fetchone()
            if row is None and not begin:
                raise UploadError(UploadCode.NOT_FOUND)
            if row is not None:
                historical = UploadOwner(actor_id=row["actor_id"], kind=row["proof_kind"], task_id=row["task_id"],
                    session_id=row["session_id"], proof_thread_id=row["proof_thread_id"], invocation_id=row["invocation_id"])
                if historical != owner:
                    raise UploadError(UploadCode.OWNER_MISMATCH)
                destination = UploadDestination.model_validate_json(row["destination_json"])

    def revalidate() -> bool:
        try:
            _check_token(bearer)
        except HTTPException:
            raise UploadError(UploadCode.AUTHENTICATION_REQUIRED) from None
        live = True
        if proof.kind == "task":
            task = org.db.get_task(proof.task_id)
            if task is None or task.assigned_agent != proof.agent_id:
                raise UploadError(UploadCode.PROOF_INVALID)
            try:
                _validate_task_session_binding(org, proof.agent_id, proof.task_id, proof.session_id)
                if task.status not in (TaskStatus.PENDING, TaskStatus.IN_PROGRESS):
                    raise UploadError(UploadCode.PROOF_INVALID)
            except (_SendThreadError, UploadError):
                if not receipt or destination is None or org.sessions.is_recovery_session(
                        proof.task_id, proof.agent_id, proof.session_id):
                    raise UploadError(UploadCode.PROOF_INVALID) from None
                live = False  # exact persisted original owner was verified above
        elif proof.kind == "invocation":
            try:
                _validate_invocation_token(org, token=proof.invocation_token, expected_agent=proof.agent_id,
                    expected_thread_id=proof.thread_id, require_purposes=[ThreadInvocationPurpose.REPLY,
                        ThreadInvocationPurpose.BOOTSTRAP, ThreadInvocationPurpose.TASK_FOLLOWUP])
            except (HTTPException, ValueError):
                inv = org.db.get_invocation_any_status(proof.invocation_token)
                if (not receipt or destination is None or inv is None or inv.id != owner.invocation_id
                        or inv.status != ThreadInvocationStatus.CONSUMED):
                    raise UploadError(UploadCode.PROOF_CONSUMED if inv is not None
                                      and inv.status != ThreadInvocationStatus.PENDING else UploadCode.PROOF_INVALID) from None
                live = False
            if not org.db.is_thread_participant(proof.thread_id, proof.agent_id):
                raise UploadError(UploadCode.NOT_PARTICIPANT)
        if destination is not None:
            _destination(org, owner, destination, receipt=receipt)
        # Enrollment may change while a body is in flight, too.
        if live and proof.kind != "founder" and not _enrolled(org, proof.agent_id):
            raise UploadError(UploadCode.PROOF_INVALID)
        return live

    revalidate()
    return owner, revalidate


@contextmanager
def _request(request: Request) -> Iterator[tuple[Any, Any]]:
    state = request.app.state.daemon
    with state.capture_orgs((request.path_params["slug"],)) as orgs:
        org = orgs.get(request.path_params["slug"])
        if org is None:
            raise UploadError(UploadCode.NOT_FOUND)
        with state.thread_file_request(org) as service:
            yield org, service


def _compatible_upload(request: Request, org: Any, control: Control, operation_id: str, *, begin: bool):
    generation = request.path_params.get("generation")
    if generation is None:
        return None, None
    require_naming_generation(org, generation)
    task_route = "/threads/compose-as-agent/" in request.url.path
    if task_route:
        if control.proof.kind != "task":
            raise UploadError(UploadCode.PROOF_INVALID)
        _, comparison = _naming_comparison(request, generation, _TaskComposeComparison)
        if comparison.mode != "private-ready" or comparison.binding_digest != _task_compose_binding_digest(
            control.proof.agent_id, control.proof.task_id, control.proof.session_id,
        ):
            raise UploadError(UploadCode.PROOF_INVALID)
        def validate() -> None:
            from time import monotonic

            if comparison.expires <= monotonic():
                raise UploadError(UploadCode.SOURCE_CHANGED)
            _validate_text_delivery(org, comparison.addresses, [control.proof.agent_id, *comparison.recipients])
    else:
        if control.proof.kind != "founder":
            raise UploadError(UploadCode.PROOF_INVALID)
        _, comparison = _naming_comparison(request, generation, _FounderFileComparison)
        if comparison.ready_commit is not None:
            raise UploadError(UploadCode.SOURCE_CHANGED)
        def validate() -> None:
            _validate_founder_file_comparison(org, comparison)
    if (comparison.draft_id is None or (not begin and operation_id not in comparison.operations)
            or (begin and operation_id not in comparison.operations and len(comparison.operations) >= 5)):
        raise UploadError(UploadCode.SOURCE_CHANGED)
    return comparison, validate


@asynccontextmanager
async def _read(request: Request, cap: int, *, body: Any = None) -> AsyncIterator[bytes]:
    lengths = request.headers.getlist("content-length")
    if len(lengths) > 1 or (lengths and (not lengths[0].isascii() or not lengths[0].isdigit())):
        raise _invalid()
    significant = lengths[0].lstrip("0") if lengths else ""
    if len(significant) > 10:
        raise UploadError(UploadCode.TOO_LARGE if body is not None else UploadCode.INVALID_REQUEST)
    length = int(significant or "0") if lengths else None
    if length is not None and length > cap:
        raise UploadError(UploadCode.TOO_LARGE if body is not None else UploadCode.INVALID_REQUEST)
    if (request.headers.get("content-encoding", "identity") != "identity"
            or (lengths and request.headers.get("transfer-encoding"))):
        raise _invalid()
    with gauge.lease("upload_ingress") as retained, gauge.lease("upload_ingress") as frame, gauge.lease("upload_ingress") as copied:
        data = bytearray()
        last_byte = asyncio.get_running_loop().time()
        receive = None
        try:
            while True:
                if receive is None:
                    receive = asyncio.create_task(request.receive())
                done, _ = await asyncio.wait((receive,), timeout=0.1)
                if (request.app.state.daemon._runner_shutdown
                        or (body is not None and body.operation.cancel.is_set())):
                    raise UploadError(UploadCode.EXPIRED)
                if not done:
                    if asyncio.get_running_loop().time() - last_byte >= INACTIVITY_SECONDS:
                        raise UploadError(UploadCode.EXPIRED)
                    continue
                message, receive = receive.result(), None
                if message["type"] == "http.disconnect":
                    raise ClientDisconnect()
                chunk = message.get("body", b"")
                frame.buffers(chunk)
                if asyncio.get_running_loop().time() - last_byte >= INACTIVITY_SECONDS:
                    raise UploadError(UploadCode.EXPIRED)
                if chunk:
                    last_byte = asyncio.get_running_loop().time()
                    # Count cap+1 before retaining any excess ASGI frame bytes.
                    if len(data) + len(chunk) > cap:
                        raise UploadError(UploadCode.TOO_LARGE if body is not None else UploadCode.INVALID_REQUEST)
                    if body is not None:
                        await _joined(body.service.body_progress, body)
                    data.extend(chunk)
                    retained.resize(len(data))
                more_body = message.get("more_body", False)
                chunk = b""
                message = None
                done.clear()  # drop the finished receive task and its frame
                frame.resize(0)
                if not more_body:
                    break
            if length is not None and len(data) != length:
                raise _invalid()
            result = bytes(data)
            copied.buffers(result)
            data.clear()
            retained.resize(0)
            try:
                yield result
            finally:
                result = b""
        finally:
            if receive is not None:
                receive.cancel()
                await asyncio.gather(receive, return_exceptions=True)

class UploadRoute(APIRoute):
    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs["responses"] = deepcopy(kwargs.get("responses") or {})
        for status, response in kwargs["responses"].items():
            if int(status) >= 400:
                detail = Error.model_json_schema()
                if int(status) == 413:
                    detail = {"anyOf": [detail, CapacityError.model_json_schema()]}
                if int(status) == 409:
                    detail = {"anyOf": [detail, ContentRefusal.model_json_schema()]}
                response.setdefault("content", {}).setdefault("application/json", {})["schema"] = {
                    "type": "object", "properties": {"detail": detail}, "required": ["detail"], "additionalProperties": False}
        super().__init__(*args, **kwargs)
        # Request-only handlers deliberately avoid FastAPI body/parameter
        # validation. Publish their actual wire contract explicitly instead.
        extra: dict[str, Any] = dict(self.openapi_extra or {})
        extra["parameters"] = [
            {"name": name, "in": "path", "required": True, "schema": {"type": "string"}}
            for name in re.findall(r"{([^}]+)}", self.path)
        ] + [{"name": PROOF_HEADER, "in": "header", "required": True,
              "schema": {"type": "string", "maxLength": 5462},
              "description": "Unpadded base64url UTF-8 Control, at most 4096 decoded bytes"},
             {"name": "Authorization", "in": "header", "required": True,
              "schema": {"type": "string"}, "description": "Existing daemon Bearer authority"}]
        endpoint_name = self.endpoint.__name__
        if endpoint_name != "thread_file_capabilities":
            model = Begin if endpoint_name == "begin_thread_file" else EndCheck if endpoint_name == "checked_thread_file" else Control
            schema = model.model_json_schema()
            definitions = schema.pop("$defs", {})
            def inline(value: Any) -> Any:
                if isinstance(value, dict):
                    if "$ref" in value:
                        return inline(definitions[value["$ref"].rsplit("/", 1)[1]])
                    return {key: inline(item) for key, item in value.items() if key != "discriminator"}
                return [inline(item) for item in value] if isinstance(value, list) else value
            chunk = endpoint_name in ("check_thread_file", "store_thread_file")
            extra["requestBody"] = {"required": True, "content": {
                "application/octet-stream" if chunk else "application/json": {
                    "schema": {"type": "string", "format": "binary", "maxLength": CHUNK_BYTES} if chunk else inline(schema)}}}
        self.openapi_extra = extra

    def get_route_handler(self) -> Any:
        handler = super().get_route_handler()

        async def handle(request: Request) -> Any:
            admitted = _REQUEST_SLOTS.acquire(blocking=False)
            try:
                if not admitted:
                    raise UploadError(UploadCode.BUSY)
                try:
                    if len(request.headers.getlist("authorization")) != 1:
                        raise UploadError(UploadCode.AUTHENTICATION_REQUIRED)
                    await _joined(_check_token, request.headers.get("authorization"))
                except HTTPException:
                    raise UploadError(UploadCode.AUTHENTICATION_REQUIRED) from None
                result = await handler(request)
                result.headers["Cache-Control"] = "no-store"
                return result
            except SecretError as exc:
                if exc.code == REFUSAL_CODE:
                    return JSONResponse({"detail": {"code": REFUSAL_CODE, "message": REFUSAL_MESSAGE}},
                                        status_code=409, headers={"Cache-Control": "no-store"})
                error = UploadError(UploadCode.STORE_UNAVAILABLE)
                return JSONResponse({"detail": error.detail()}, status_code=error.status,
                                    headers={"Cache-Control": "no-store"})
            except (UploadError, _OrgBusyError, OSError, sqlite3.Error, NamingError, ValueError) as exc:
                error = exc if isinstance(exc, UploadError) else UploadError(UploadCode.STORE_UNAVAILABLE)
                headers = {"Cache-Control": "no-store", "Connection": "close"}
                if error.code == UploadCode.BUSY:
                    headers["Retry-After"] = "1"
                return JSONResponse({"detail": error.detail(certain=error.code == UploadCode.BUSY)},
                                    status_code=error.status, headers=headers)
            except ClientDisconnect:
                return JSONResponse({"detail": _invalid().detail()}, status_code=400,
                                    headers={"Connection": "close", "Cache-Control": "no-store"})
            finally:
                try:
                    await request.close()
                finally:
                    if admitted:
                        _REQUEST_SLOTS.release()
        return handle


router = APIRouter(route_class=UploadRoute)
_ERRORS = {status: {"description": "Closed upload refusal"} for status in (400, 401, 403, 404, 409, 410, 413, 422, 429, 503, 507)}
_BASE = "/thread-file-operations/{operation_id}"
_NAMING_BASE = "/naming-delivery/v1/{generation}" + _BASE
_TASK_NAMING_BASE = "/naming-delivery/v1/{generation}/threads/compose-as-agent" + _BASE


async def _control(request: Request, action: str) -> JSONResponse:
    control = _header(request)
    operation_id = request.path_params["operation_id"]
    with _request(request) as (org, service):
        comparison = validate_naming = None
        if action in ("status", "cancel"):
            generation = request.path_params.get("generation")
            if generation is not None:
                require_naming_generation(org, generation)
                expected = "task" if "/threads/compose-as-agent/" in request.url.path else "founder"
                if control.proof.kind != expected:
                    raise UploadError(UploadCode.PROOF_INVALID)
        else:
            comparison, validate_naming = _compatible_upload(request, org, control, operation_id, begin=action == "begin")
        owner, revalidate_native = await _joined(_authority, org, control, operation_id,
            receipt=action == "status", bearer=request.headers.get("authorization"), begin=action == "begin")
        if validate_naming is not None:
            await _joined(validate_naming)

        def revalidate() -> bool:
            live = revalidate_native()
            if validate_naming is not None:
                validate_naming()
            return live
        if (len(request.headers.getlist("content-type")) != 1
                or request.headers.get("content-type", "").split(";", 1)[0] != "application/json"):
            raise _invalid()
        model = Begin if action == "begin" else EndCheck if action == "checked" else Control
        async with _read(request, CONTROL_BYTES) as raw:
            payload = _json(raw, model)
            del raw
        if payload.proof != control.proof:
            raise UploadError(UploadCode.PROOF_INVALID)
        if isinstance(payload, Begin):
            if payload.size_bytes is not None and payload.size_bytes > MAX_FILE_BYTES:
                raise UploadError(UploadCode.TOO_LARGE)
            raw_destination = payload.destination.model_dump()
            if "recipients" in raw_destination:
                try:
                    resolved = await _joined(_resolve_message_recipients, org, raw_destination["recipients"], None)
                except (HTTPException, NamingError):
                    raise UploadError(UploadCode.INVALID_METADATA) from None
                if len(resolved) != len(raw_destination["recipients"]):
                    raise _invalid()
                raw_destination["recipients"] = tuple(resolved)
            try:
                destination = UploadDestination.model_validate(raw_destination)
            except ValidationError:
                raise _invalid() from None
            if comparison is not None:
                if isinstance(comparison, _TaskComposeComparison):
                    audience, thread_id = comparison.recipients, None
                else:
                    audience, thread_id = comparison.audience, comparison.thread_id
                matches = (destination.draft_id == comparison.draft_id
                    and ((destination.kind == "thread" and destination.thread_id == thread_id)
                         or (destination.kind == "compose" and thread_id is None
                             and tuple(destination.recipients) == tuple(sorted(audience)))))
                if not matches:
                    raise UploadError(UploadCode.SOURCE_CHANGED)
            await _joined(_destination, org, owner, destination, receipt=False)
            def validate_begin() -> bool:
                revalidate()
                _destination(org, owner, destination, receipt=False)
                return True
            result = await _joined(service.begin, operation_id, owner, destination, validate_begin,
                display_name=payload.display_name, content_type=payload.content_type, size_bytes=payload.size_bytes)
            if comparison is not None:
                comparison.operations.add(operation_id)
            status = 201 if getattr(result, "created", False) else 200
        else:
            kwargs = {"byte_count": payload.byte_count, "sha256": payload.sha256} if isinstance(payload, EndCheck) else {}
            result = await _joined(getattr(service, action), operation_id, owner, revalidate, **kwargs)
            status = 202 if action == "cancel" and result["state"] == "cancelling" else 200
        return JSONResponse(result, status_code=status)


async def _chunk(request: Request, phase: str) -> dict:
    control = _header(request)
    operation_id = request.path_params["operation_id"]
    index = request.path_params["index"]
    if re.fullmatch(r"0|[1-9][0-9]{0,2}", index) is None or int(index) >= 477:
        raise UploadError(UploadCode.INVALID_ORDER)
    with _request(request) as (org, service):
        comparison, validate_naming = _compatible_upload(request, org, control, operation_id, begin=False)
        owner, revalidate_native = await _joined(_authority, org, control, operation_id, receipt=False,
                                                 bearer=request.headers.get("authorization"))
        if validate_naming is not None:
            await _joined(validate_naming)

        def revalidate() -> bool:
            live = revalidate_native()
            if validate_naming is not None:
                validate_naming()
            return live
        if len(request.headers.getlist("content-type")) != 1 or request.headers.get("content-type") != "application/octet-stream":
            raise _invalid()
        admission = service.admit_body(operation_id, owner, revalidate, phase=phase)
        # Enter/exit can do native work. A cancelled enter still owns a context;
        # retain a separate task until its result is known, then always exit it.
        entered = []
        def enter() -> Any:
            body = admission.__enter__()
            entered.append(body)
            return body
        try:
            body = await _joined(enter)
            method = service.check_chunk if phase == "checking" else service.store_chunk
            async with _read(request, CHUNK_BYTES, body=body) as data:
                try:
                    return await _joined(method, body, int(index), data)
                finally:
                    del data
        finally:
            if entered:
                await _joined(admission.__exit__, *sys.exc_info())


@router.put(_TASK_NAMING_BASE, response_model=Status, responses={201: {"description": "New operation", "model": Status}, **_ERRORS}, name="naming_task_begin_thread_file")
@router.put(_NAMING_BASE, response_model=Status, responses={201: {"description": "New operation", "model": Status}, **_ERRORS}, name="naming_founder_begin_thread_file")
@router.put(_BASE, response_model=Status, responses={201: {"description": "New operation", "model": Status}, **_ERRORS})
async def begin_thread_file(request: Request) -> Any:
    return await _control(request, "begin")


@router.put(_TASK_NAMING_BASE + "/check/{index}", response_model=Status, responses=_ERRORS, name="naming_task_check_thread_file")
@router.put(_NAMING_BASE + "/check/{index}", response_model=Status, responses=_ERRORS, name="naming_founder_check_thread_file")
@router.put(_BASE + "/check/{index}", response_model=Status, responses=_ERRORS)
async def check_thread_file(request: Request) -> dict:
    return await _chunk(request, "checking")


@router.post(_TASK_NAMING_BASE + "/checked", response_model=Status, responses=_ERRORS, name="naming_task_checked_thread_file")
@router.post(_NAMING_BASE + "/checked", response_model=Status, responses=_ERRORS, name="naming_founder_checked_thread_file")
@router.post(_BASE + "/checked", response_model=Status, responses=_ERRORS)
async def checked_thread_file(request: Request) -> Any:
    return await _control(request, "checked")


@router.put(_TASK_NAMING_BASE + "/store/{index}", response_model=Status, responses=_ERRORS, name="naming_task_store_thread_file")
@router.put(_NAMING_BASE + "/store/{index}", response_model=Status, responses=_ERRORS, name="naming_founder_store_thread_file")
@router.put(_BASE + "/store/{index}", response_model=Status, responses=_ERRORS)
async def store_thread_file(request: Request) -> dict:
    return await _chunk(request, "storing")


@router.post(_TASK_NAMING_BASE + "/finalize", response_model=Status, responses=_ERRORS, name="naming_task_finalize_thread_file")
@router.post(_NAMING_BASE + "/finalize", response_model=Status, responses=_ERRORS, name="naming_founder_finalize_thread_file")
@router.post(_BASE + "/finalize", response_model=Status, responses=_ERRORS)
async def finalize_thread_file(request: Request) -> Any:
    return await _control(request, "finalize")


@router.post(_TASK_NAMING_BASE + "/status", response_model=Status, responses=_ERRORS, name="naming_task_status_thread_file")
@router.post(_NAMING_BASE + "/status", response_model=Status, responses=_ERRORS, name="naming_founder_status_thread_file")
@router.post(_BASE + "/status", response_model=Status, responses=_ERRORS)
async def status_thread_file(request: Request) -> Any:
    return await _control(request, "status")


@router.post(_TASK_NAMING_BASE + "/cancel", response_model=Status, responses={202: {"description": "Writer draining", "model": Status}, **_ERRORS}, name="naming_task_cancel_thread_file")
@router.post(_NAMING_BASE + "/cancel", response_model=Status, responses={202: {"description": "Writer draining", "model": Status}, **_ERRORS}, name="naming_founder_cancel_thread_file")
@router.post(_BASE + "/cancel", response_model=Status, responses={202: {"description": "Writer draining", "model": Status}, **_ERRORS})
async def cancel_thread_file(request: Request) -> Any:
    return await _control(request, "cancel")


@router.get("/thread-file-capabilities", response_model=Capabilities, responses=_ERRORS)
async def thread_file_capabilities(request: Request) -> dict:
    control = _header(request)
    with _request(request) as (org, service):
        await _joined(_authority, org, control, None, receipt=False, bearer=request.headers.get("authorization"))
        return dict(version=1, max_file_bytes=MAX_FILE_BYTES, max_files=5, chunk_bytes=CHUNK_BYTES,
                    large_uploads_enabled=True, capacity_configured=True,
                    streaming_reads=True)
