"""Daemon-wide bounded attachment response ownership, including stalled clients."""
from __future__ import annotations

from collections.abc import Callable
import hashlib
import threading
import time

import anyio
from fastapi import HTTPException, Request, Response
from starlette.responses import JSONResponse, StreamingResponse

from runtime.daemon.auth import _check_token
from runtime.infrastructure.attachment_reader import AttachmentReader, READ_BLOCK_BYTES

_slots = threading.BoundedSemaphore(4)
_CHECK_BYTES = 2 * 1024 * 1024
_CHECK_SECONDS = 5


class _AttachmentResponse(StreamingResponse):
    def __init__(self, source: AttachmentReader, checkpoint: Callable, **kwargs) -> None:
        self.source, self.checkpoint = source, checkpoint
        super().__init__(**kwargs)

    async def __call__(self, scope, receive, send) -> None:
        async def watch() -> None:
            while True:
                await anyio.sleep(_CHECK_SECONDS)
                try:
                    await self.checkpoint()
                except Exception:
                    # Cancels even a blocked ASGI send. Never render a denial
                    # envelope inside an already-started file representation.
                    raise RuntimeError("attachment stream ended") from None
        try:
            async with anyio.create_task_group() as group:
                group.start_soon(watch)
                try:
                    await super().__call__(scope, receive, send)
                finally:
                    group.cancel_scope.cancel()
        finally:
            try:
                self.source.close()
            finally:
                _slots.release()


async def attachment_response(
    request: Request,
    open_source: Callable[[], tuple[AttachmentReader, dict[str, str]]],
    revalidate: Callable[[], None],
    *,
    media_type: str,
    headers: dict[str, str],
) -> Response:
    """Reserve before opening/hashing; no producer queue and no waiting fifth body.

    Starlette awaits each ASGI send before advancing this iterator. Each read
    owns at most 64 KiB; Uvicorn's bounded write high-water mark supplies network
    backpressure. The timer is independent of the iterator, so a stalled reader
    cannot retain revoked authority or its slot indefinitely.
    """
    from runtime.infrastructure.attachment_reader import AttachmentSourceChanged, byte_range

    def authority() -> None:
        _check_token(request.headers.get("authorization"))
        revalidate()

    await anyio.to_thread.run_sync(authority)
    if not _slots.acquire(blocking=False):
        # The app's existing SPA exception handler drops HTTPException headers.
        # Render this owned refusal directly to preserve Retry-After/no-store.
        return JSONResponse(status_code=429, content={"detail": {"code": "attachment_stream_busy"}},
                            headers={"Retry-After": "1", "Cache-Control": "private, no-store"})
    source = None
    transferred = False
    try:
        source, extra_headers = await anyio.to_thread.run_sync(open_source)

        async def checkpoint() -> None:
            await anyio.to_thread.run_sync(authority)
            await anyio.to_thread.run_sync(source.verify)

        digest = await anyio.to_thread.run_sync(source.cached_digest)
        if digest is None:
            hasher = await anyio.to_thread.run_sync(hashlib.sha256)

            def read_and_hash(size: int) -> int:
                chunk = source.read(size)
                hasher.update(chunk)
                return len(chunk)

            count, checked, last_check = 0, 0, time.monotonic()
            while count < source.size:
                # Default non-abandoning worker cancellation keeps ownership
                # here until this bounded read AND checksum update have ended.
                length = await anyio.to_thread.run_sync(read_and_hash, min(READ_BLOCK_BYTES, source.size - count))
                if not length:
                    raise AttachmentSourceChanged("incomplete attachment")
                count += length
                checked += length
                if checked >= _CHECK_BYTES or time.monotonic() - last_check >= _CHECK_SECONDS:
                    await checkpoint()
                    if await request.is_disconnected():
                        raise AttachmentSourceChanged("attachment reader disconnected")
                    checked, last_check = 0, time.monotonic()
            digest = await anyio.to_thread.run_sync(hasher.hexdigest)
            await anyio.to_thread.run_sync(source.remember_digest, digest)
        await checkpoint()
        etag = f'"sha256-{digest}"'
        representation = {
            **headers, **extra_headers,
            "ETag": etag, "Accept-Ranges": "bytes",
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
            "Content-Length": str(source.size),
        }
        if request.method == "HEAD":
            return Response(media_type=media_type, headers=representation)
        start, end, status = 0, source.size - 1, 200
        ranges = request.headers.getlist("range")
        validators = request.headers.getlist("if-range")
        if ranges and (not validators or validators == [etag]):
            try:
                if len(ranges) != 1:
                    raise ValueError("multiple ranges")
                start, end = byte_range(ranges[0], source.size)
            except ValueError:
                return Response(status_code=416, media_type=media_type, headers={
                    **representation, "Content-Range": f"bytes */{source.size}", "Content-Length": "0",
                })
            status = 206
            representation.update({"Content-Range": f"bytes {start}-{end}/{source.size}",
                                   "Content-Length": str(end - start + 1)})
        await anyio.to_thread.run_sync(source.seek, start)

        async def chunks():
            remaining, checked, last_check = end - start + 1, 0, time.monotonic()
            while remaining:
                if checked >= _CHECK_BYTES or time.monotonic() - last_check >= _CHECK_SECONDS:
                    try:
                        await checkpoint()
                    except Exception:
                        raise RuntimeError("attachment stream ended") from None
                    checked, last_check = 0, time.monotonic()
                chunk = await anyio.to_thread.run_sync(source.read, min(READ_BLOCK_BYTES, remaining))
                if not chunk:
                    raise RuntimeError("attachment stream ended")
                remaining -= len(chunk)
                checked += len(chunk)
                if remaining == 0:
                    try:
                        await checkpoint()
                    except Exception:
                        raise RuntimeError("attachment stream ended") from None
                yield chunk

        result = _AttachmentResponse(source, checkpoint, content=chunks(), status_code=status,
                                     media_type=media_type, headers=representation)
        transferred = True
        return result
    except OSError:
        raise HTTPException(404, detail={"code": "attachment_not_found"}) from None
    finally:
        if not transferred:
            try:
                if source is not None:
                    source.close()
            finally:
                _slots.release()
