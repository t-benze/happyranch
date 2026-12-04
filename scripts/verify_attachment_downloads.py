#!/usr/bin/env python3
"""Focused attachment reader regressions, outside pytest and daily E2E.

Run: uv run python scripts/verify_attachment_downloads.py
Filename cases isolate auth/org dependencies; range cases use real bearer
checks. --p1-live adds an isolated real HTTP app/database and materialized 1 GB
source/saved-file checks. No upload, provider or daemon lifespan is exercised.
"""
from __future__ import annotations

import asyncio
import hashlib
import os
import socket
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import unquote

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
from fastapi import FastAPI, HTTPException

from runtime.daemon.auth import _check_token
from runtime.daemon.routes import tasks, threads
from runtime.daemon.routes._org_dep import resolve_org
from runtime.infrastructure.task_attachment_store import (
    TaskAttachmentInvalidName,
    TaskAttachmentStore,
    sanitize_display_name,
)
from runtime.infrastructure.thread_scoped_attachment_store import ThreadScopedAttachmentStore
from runtime.orchestrator._paths import OrgPaths


# Literal independent wire expectations; never derive the oracle with the helper.
DOWNLOAD_CASES = (
    ("unicode-chinese", "报告-模板.docx", "__-__.docx",
     "%E6%8A%A5%E5%91%8A-%E6%A8%A1%E6%9D%BF.docx"),
    ("unicode-emoji", "📄-資料.docx", "_-__.docx",
     "%F0%9F%93%84-%E8%B3%87%E6%96%99.docx"),
    ("ascii", "report-template.docx", "report-template.docx", "report-template.docx"),
    ("sensitive", 'report "100%" + #?.docx', "report _100%_ + #?.docx",
     "report%20%22100%25%22%20%2B%20%23%3F.docx"),
)
SAFETY_CASES = (
    ("CR", "\r", "%0D"),
    ("LF", "\n", "%0A"),
    ("NUL", "\x00", "%00"),
    ("DEL", "\x7f", "%7F"),
    ("backslash", "\\", "%5C"),
)
CONTENT = b"\x00synthetic attachment\r\n\xff\x80"


def require(condition: bool, message: str) -> None:
    if not condition:
        raise AssertionError(message)


class Metadata:
    """Only metadata is synthetic; route response construction is never mocked."""

    def __init__(self) -> None:
        self.record = SimpleNamespace(
            display_name="", content_type=None, storage_key="file-key", task_id="TASK-fixture",
            size_bytes=len(CONTENT),
        )

    def get_thread(self, thread_id: str) -> object:
        return SimpleNamespace(id=thread_id)

    def get_thread_scoped_attachment(self, thread_id: str, attachment_id: str) -> object:
        return self.record

    def get_task(self, task_id: str) -> object:
        return SimpleNamespace(id=task_id)

    def get_task_attachment(self, task_id: str, storage_key: str) -> object:
        return self.record


async def check_downloads(root: Path) -> int:
    db = Metadata()
    org = SimpleNamespace(root=root, db=db)
    paths = OrgPaths(root)
    thread_store = ThreadScopedAttachmentStore(paths.threads_dir)
    task_store = TaskAttachmentStore(paths.task_attachments_dir)
    thread_store.put("THR-fixture", "attachment-key", CONTENT)
    task_store.put("file-key", CONTENT)

    app = FastAPI()
    app.include_router(threads.router, prefix="/api/v1/orgs/{slug}")
    app.include_router(tasks.router, prefix="/api/v1/orgs/{slug}")
    app.dependency_overrides[resolve_org] = lambda: org
    app.dependency_overrides[_check_token] = lambda: None
    events: list[dict] = []

    async def observed_app(scope: dict, receive: object, send: object) -> None:
        async def observe(message: dict) -> None:
            if message["type"] == "http.response.body":
                events.append(message.copy())
            await send(message)
        await app(scope, receive, observe)

    failures = 0
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=observed_app, raise_app_exceptions=False),
        base_url="http://synthetic",
    ) as client:
        for label, name, fallback, encoded in DOWNLOAD_CASES:
            # These are the actual name validators used by the upload routes.
            # Existing metadata is seeded; no DOCX upload/MIME claim is made.
            threads._validate_display_name(name)
            require(sanitize_display_name(name) == name, "task name admission")
            for kind, path in (
                ("thread", "/threads/THR-fixture/attachments/attachment-key?agent=founder"),
                ("task", "/tasks/TASK-fixture/attachments/file-key"),
            ):
                # Cover an explicit media type and the existing absent-type fallback.
                for media_type in ("application/pdf", None):
                    db.record.display_name = name
                    db.record.content_type = media_type
                    events.clear()
                    response = await client.get("/api/v1/orgs/fixture" + path)
                    try:
                        require(response.status_code == 200, f"status={response.status_code}")
                        require(response.content == CONTENT, "exact attachment bytes")
                        require(response.headers["content-type"] == (
                            media_type or "application/octet-stream"
                        ), "original media type/fallback")
                        expected = f'attachment; filename="{fallback}"; filename*=UTF-8\'\'{encoded}'
                        header = response.headers["content-disposition"]
                        require(header == expected, f"header={header!r}; expected={expected!r}")
                        require(all(32 <= b < 127 for b in header.encode("ascii")), "ASCII-safe header")
                        require(unquote(header.split("filename*=UTF-8''", 1)[1]) == name, "original UTF-8 name")
                        require(len(events) == 2 and events[0].get("more_body") is True
                                and events[0]["body"] == CONTENT
                                and events[1]["body"] == b""
                                and not events[1].get("more_body"), "streaming ASGI frames")
                        require(db.record.display_name == name, "stored display name unchanged")
                        require(thread_store.read("THR-fixture", "attachment-key") == CONTENT
                                and task_store.read("file-key") == CONTENT, "stored bytes unchanged")
                    except AssertionError as exc:
                        failures += 1
                        print(f"FAIL download/{kind}/{label}/{media_type}: {exc}")
                    else:
                        print(f"PASS download/{kind}/{label}/{media_type}")
    return failures


async def check_ranges(root: Path) -> int:
    """Shipping private router and held file; literal independent source slices."""
    import threading
    from unittest.mock import patch
    import anyio
    from runtime.daemon import attachment_response as responses
    from runtime.daemon import paths as daemon_paths
    from runtime.infrastructure.attachment_reader import AttachmentReader
    loop_thread = threading.get_ident()
    hash_work = {"updates": 0, "finals": 0, "on_loop": 0, "max_block": 0}
    real_sha256 = hashlib.sha256
    hash_gate = None
    hash_entered, hash_finished = threading.Event(), threading.Event()

    class ObservedSHA256:
        # Observe the real checksum, without replacing its byte/hash behavior.
        def __init__(self) -> None:
            self.actual = real_sha256()

        def update(self, chunk: bytes) -> None:
            hash_work["updates"] += 1
            hash_work["on_loop"] += threading.get_ident() == loop_thread
            hash_work["max_block"] = max(hash_work["max_block"], len(chunk))
            if hash_gate is not None:
                hash_entered.set()
                try:
                    require(hash_gate.wait(5), "fixture releases bounded hash worker")
                    self.actual.update(chunk)
                finally:
                    hash_finished.set()
            else:
                self.actual.update(chunk)

        def hexdigest(self) -> str:
            hash_work["finals"] += 1
            hash_work["on_loop"] += threading.get_ident() == loop_thread
            return self.actual.hexdigest()
    db = Metadata()
    db.record.display_name = "synthetic.bin"
    org = SimpleNamespace(root=root, db=db)
    store = ThreadScopedAttachmentStore(OrgPaths(root).threads_dir)
    app = FastAPI()
    app.include_router(threads.router, prefix="/api/v1/orgs/{slug}")
    app.dependency_overrides[resolve_org] = lambda: org
    # Real bearer dependency and real checkpoint dependency use one synthetic
    # disk-backed token. No auth override is used by these new cases.
    home = root / "home"
    home.mkdir()
    with patch.dict("os.environ", {"HAPPYRANCH_DAEMON_HOME": str(home)}), patch.object(
            responses, "hashlib", SimpleNamespace(sha256=ObservedSHA256)):
        daemon_paths.token_file().write_text("synthetic-reader-token")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://synthetic",
                                     headers={"Authorization": "Bearer synthetic-reader-token"}) as client:
            url = "/api/v1/orgs/fixture/threads/THR-fixture/attachments/att-range?agent=founder"
            for size in (0, 1, 257, 131079):
                content = bytes(i % 251 for i in range(size))
                store.put("THR-fixture", "att-range", content)
                db.record.size_bytes = size
                # Each size is a distinct legacy source, never an immutable-ID
                # replacement accidentally admitted by the fixture.
                size_url = url.replace("att-range?", f"att-range-{size}?")
                store.put("THR-fixture", f"att-range-{size}", content)
                full = await client.get(size_url)
                require(full.status_code == 200 and full.content == content, f"full/{size}")
                probe = await client.get(size_url, headers={"Range": "bytes=0-0"})
                require(probe.status_code == (206 if size else 416), f"P1 range status/{size}: {probe.status_code}")
                etag = '"sha256-' + hashlib.sha256(content).hexdigest() + '"'
                require(full.headers["etag"] == etag, f"strong identity/{size}")
                for key, value in (("accept-ranges", "bytes"), ("cache-control", "private, no-store"),
                                   ("x-content-type-options", "nosniff"), ("content-length", str(size))):
                    require(full.headers[key] == value, f"header/{key}/{size}")
                head = await client.head(size_url, headers={"Range": "bytes=bad"})
                require(head.status_code == 200 and head.content == b"" and head.headers == full.headers,
                        f"HEAD ignores Range/{size}")
                cases = [("bytes=0-0", 0, 0), ("bytes=1-7", 1, min(7, size - 1)),
                         ("bytes=100-", 100, size - 1), ("bytes=-3", max(0, size - 3), size - 1),
                         ("bytes=0-999999", 0, size - 1)]
                for value, start, end in cases:
                    response = await client.get(size_url, headers={"Range": value, "If-Range": etag})
                    valid = size > 0 and start < size
                    require(response.status_code == (206 if valid else 416), f"Range {value}/{size}")
                    require(response.content == (content[start:end + 1] if valid else b""), f"slice {value}/{size}")
                    require(response.headers["content-range"] == (
                        f"bytes {start}-{end}/{size}" if valid else f"bytes */{size}"), f"range header {value}/{size}")
                for value in ("", "bytes=", "bytes=-0", "bytes=-1-2", "bytes=3-2", "bytes=0-1,3-4",
                              "items=0-1", "bytes=9223372036854775808-", "bytes=" + "0" * 257 + "-"):
                    response = await client.get(size_url, headers={"Range": value})
                    require(response.status_code == 416 and response.content == b""
                            and response.headers["content-range"] == f"bytes */{size}", f"invalid {value[:30]}/{size}")
                for validator in ('"different"', 'W/' + etag, 'Wed, 01 Jan 2020 00:00:00 GMT'):
                    response = await client.get(size_url, headers={"Range": "bytes=0-0", "If-Range": validator})
                    require(response.status_code == 200 and response.content == content, f"If-Range/{size}")
                print(f"PASS ranges/size={size}/200-206-416-HEAD-IfRange")
            for method in ("GET", "HEAD"):
                denied = await client.request(method, url, headers={"Authorization": "Bearer wrong", "Range": "bytes=0-0"})
                require(denied.status_code == 401 and "etag" not in denied.headers
                        and "content-range" not in denied.headers, f"bearer/{method}")
            require(hash_work["updates"] > 0 and hash_work["finals"] == 4, "observed uncached checksum work")
            require(hash_work["max_block"] <= 65536, "bounded checksum blocks")
            require(hash_work["on_loop"] == 0, f"checksum update/finalization ran on event loop: {hash_work}")
            print(f"PASS ranges/checksum-off-loop {hash_work}")

            # Extend the existing cancellation keeper at real request/reader
            # boundaries. Every barrier delegates to the real descriptor work.
            def free_slots() -> int:
                count = 0
                while responses._slots.acquire(blocking=False):
                    count += 1
                for _ in range(count):
                    responses._slots.release()
                return count

            failures = []
            cases = [("anyio", "hash"), ("direct", "hash"), ("direct", "read"), ("direct", "open"),
                     ("direct", "delivery"), ("double", "read"),
                     ("direct", "verify"), ("direct", "cached_digest"),
                     ("direct", "remember_digest"), ("direct", "seek"),
                     ("direct", "watch")]
            for index, (cancellation, operation) in enumerate(cases):
                identifier = f"att-cancelled-{index}"
                label = f"{cancellation}/{operation}"
                content = b"cancellation"
                store.put("THR-fixture", identifier, content)
                db.record.size_bytes = len(content)
                entered, resume, finished, closed, handling = (threading.Event() for _ in range(5))
                close_count, close_before_finish, worker_errors = 0, False, []
                opened = []
                cancel_scope = None
                real_close = AttachmentReader.close
                target = "read" if operation in ("delivery", "hash") else "verify" if operation == "watch" else operation
                real_operation = getattr(AttachmentReader, target)
                real_response_call = responses._AttachmentResponse.__call__
                delivering, verify_calls = False, 0
                if operation == "hash":
                    hash_gate, hash_entered, hash_finished = resume, entered, finished

                # Cache delivery/watch and explicit verify fixtures through an
                # ordinary 200. Other rows reach the actual uncached operation.
                case_url = url.replace("att-range?", identifier + "?")
                if operation in ("delivery", "watch", "verify"):
                    positive = await client.get(case_url)
                    require(positive.status_code == 200 and positive.content == content,
                            f"{label} authorized cached positive control")

                async def observed_response_call(response: object, scope: dict, receive: object, send: object) -> None:
                    nonlocal delivering
                    delivering = True
                    # Exercise Starlette's direct delivery branch as well as
                    # the legacy disconnect-task branch used by other cases.
                    if operation == "delivery":
                        scope = {**scope, "asgi": {"version": "3.0", "spec_version": "2.4"}}
                    async def stalled_send(message: dict) -> None:
                        if operation == "watch" and message["type"] == "http.response.start":
                            await anyio.sleep_forever()
                        await send(message)
                    await real_response_call(response, scope, receive, stalled_send)

                def observed_operation(*args: object, **kwargs: object) -> object:
                    nonlocal verify_calls
                    reader = None if target == "open" else args[0]
                    selected = (kwargs.get("size") == len(content) if reader is None
                                else reader.parts[-1] == identifier)
                    if selected and operation == "hash":
                        if reader not in opened:
                            opened.append(reader)
                        return real_operation(*args, **kwargs)
                    if selected and operation == "verify":
                        verify_calls += 1
                        selected = verify_calls > 1  # skip construction; gate explicit checkpoint
                    if selected and (operation not in ("delivery", "watch") or delivering):
                        if target == "open":
                            opened.append(real_operation(*args, **kwargs))
                        elif reader not in opened:
                            opened.append(reader)
                        entered.set()
                        try:
                            require(resume.wait(5), f"{label} releases bounded worker")
                            return opened[-1] if target == "open" else real_operation(*args, **kwargs)
                        except BaseException as exc:
                            worker_errors.append(repr(exc))
                            raise
                        finally:
                            finished.set()
                    return real_operation(*args, **kwargs)

                def observed_close(reader: AttachmentReader) -> None:
                    nonlocal close_count, close_before_finish
                    if reader.parts[-1] == identifier:
                        close_count += 1
                        close_before_finish |= not finished.is_set()
                        real_close(reader)
                        closed.set()
                    else:
                        real_close(reader)

                async def cancelled_request() -> None:
                    nonlocal cancel_scope
                    with anyio.CancelScope() as cancel_scope:
                        try:
                            await client.get(case_url)
                        except asyncio.CancelledError:
                            if cancellation == "double":
                                handling.set()
                                await anyio.sleep_forever()
                            raise

                async def until(event: threading.Event) -> None:
                    with anyio.fail_after(5):
                        while not event.is_set():
                            await anyio.sleep(.001)

                with patch.object(AttachmentReader, target, observed_operation), patch.object(
                        AttachmentReader, "close", observed_close), patch.object(
                        responses._AttachmentResponse, "__call__", observed_response_call), patch.object(
                        responses, "_CHECK_SECONDS", .01 if operation == "watch" else 5):
                    task = asyncio.create_task(cancelled_request())
                    try:
                        await until(entered)
                        require(free_slots() == 3, f"{label} owns exactly one slot")
                        if cancellation == "anyio":
                            cancel_scope.cancel()
                        else:
                            task.cancel("direct request cancellation")
                        if cancellation == "double":
                            await until(handling)
                            require(not task.done(), "first cancel is being handled")
                            require(task.cancel("second cancellation during handling"),
                                    "second cancel reaches active request handler")
                        await anyio.sleep(.01)
                        # Observe first, release in finally even on old code.
                        held = not closed.is_set() and free_slots() == 3
                    finally:
                        resume.set()
                        await until(finished)
                        result = (await asyncio.gather(task, return_exceptions=True))[0]
                        # A pending open on broken code loses its result. Keep
                        # fixture cleanup separate from the production close oracle.
                        with anyio.move_on_after(.2):
                            await until(closed)
                        for reader in opened:
                            if not reader.stream.closed:
                                real_close(reader)
                        hash_gate = None
                    try:
                        require(held, f"{label} retains source/slot until worker finishes")
                        require(not close_before_finish and close_count == 1 and not worker_errors,
                                f"{label} worker before exactly one close: "
                                f"early={close_before_finish} closes={close_count} errors={worker_errors}")
                        require(free_slots() == 4, f"{label} restores exactly four slots")
                        require((result is None and cancel_scope.cancelled_caught) if cancellation == "anyio" else
                                isinstance(result, asyncio.CancelledError), f"{label} propagates cancellation")
                    except AssertionError as exc:
                        failures.append(str(exc))
                        print(f"FAIL ranges/cancellation/{label}: {exc}")
                    else:
                        print(f"PASS ranges/cancellation/{label}/worker-before-close-once/slots=4")
            # The route can return a response that never enters __call__.
            # Observe this through the route/task boundary, without invoking a
            # production cleanup helper or relying on response garbage collection.
            for mode in ("cancel", "error", "queued"):
                identifier = f"att-handoff-{mode}"
                case_url = url.replace("att-range?", identifier + "?")
                store.put("THR-fixture", identifier, b"handoff")
                db.record.size_bytes = len(b"handoff")
                opened, close_count = [], 0
                real_open, real_close = AttachmentReader.open, AttachmentReader.close
                real_run_sync = anyio.to_thread.run_sync
                limiter = anyio.to_thread.current_default_thread_limiter()
                borrowers = []
                queued = asyncio.Event()

                def observed_open(*args: object, **kwargs: object) -> AttachmentReader:
                    reader = real_open(*args, **kwargs)
                    opened.append(reader)
                    return reader

                def observed_handoff_close(reader: AttachmentReader) -> None:
                    nonlocal close_count
                    if reader.parts[-1] == identifier:
                        close_count += 1
                    real_close(reader)

                async def abandoned_response(response: object, scope: dict, receive: object, send: object) -> None:
                    if mode == "error":
                        raise RuntimeError("synthetic failure before response entry")
                    asyncio.current_task().cancel("cancel before response entry")
                    await anyio.sleep(0)

                async def queued_run_sync(function: object, *args: object, **kwargs: object) -> object:
                    result = await real_run_sync(function, *args, **kwargs)
                    if isinstance(result, tuple) and isinstance(result[0], AttachmentReader):
                        # Occupy the ordinary AnyIO limiter after open, so the
                        # next real submission cannot start a worker or claim.
                        for _ in range(limiter.total_tokens):
                            borrower = object()
                            await limiter.acquire_on_behalf_of(borrower)
                            borrowers.append(borrower)
                        queued.set()
                    return result

                with patch.object(AttachmentReader, "open", observed_open), patch.object(
                        AttachmentReader, "close", observed_handoff_close), patch.object(
                        responses._AttachmentResponse, "__call__", abandoned_response), patch.object(
                        anyio.to_thread, "run_sync", queued_run_sync if mode == "queued" else real_run_sync):
                    task = asyncio.create_task(client.get(case_url))
                    try:
                        if mode == "queued":
                            with anyio.fail_after(5):
                                await queued.wait()
                            await anyio.sleep(.01)
                            task.cancel("cancel queued descriptor work")
                        result = (await asyncio.gather(task, return_exceptions=True))[0]
                        await anyio.sleep(.01)  # request-task completion callbacks
                        returned = free_slots()
                        production_closed = close_count
                    finally:
                        for borrower in borrowers:
                            limiter.release_on_behalf_of(borrower)
                        # Preserve evidence if old production loses the owner.
                        for reader in opened:
                            if not reader.stream.closed:
                                real_close(reader)
                        for _ in range(4 - returned):
                            responses._slots.release()  # fixture-only recovery on pre-fix code
                    try:
                        require(isinstance(result, RuntimeError if mode == "error" else asyncio.CancelledError),
                                f"{mode} preserves caller failure/cancellation")
                        require(len(opened) == 1 and production_closed == 1 and returned == 4,
                                f"{mode} handoff/queue cleanup exactly once: "
                                f"opened={len(opened)} closed={production_closed} slots={returned}")
                    except AssertionError as exc:
                        failures.append(str(exc))
                        print(f"FAIL ranges/cancellation/{mode}: {exc}")
                    else:
                        print(f"PASS ranges/cancellation/{mode}/handoff-or-queued/close-once/slots=4")
            require(not failures, "cancellation ownership: " + "; ".join(failures))
    return 0


def check_safety() -> int:
    from runtime.daemon.content_disposition import attachment_content_disposition

    failures = 0
    for label, char, encoded in SAFETY_CASES:
        name = f"report{char}.docx"
        try:
            header = attachment_content_disposition(name)
            require(header == (
                f'attachment; filename="report_.docx"; filename*=UTF-8\'\'report{encoded}.docx'
            ), f"unsafe or incorrectly encoded header: {header!r}")
            require(all(32 <= b < 127 for b in header.encode("ascii")), "printable ASCII only")
            require(unquote(header.split("filename*=UTF-8''", 1)[1]) == name, "original preserved")
            # Observe admission separately from defensive formatting. DEL differs
            # between the existing validators; preserve that existing difference.
            if label == "DEL":
                threads._validate_display_name(name)
            else:
                try:
                    threads._validate_display_name(name)
                except HTTPException as exc:
                    require(exc.status_code == 422
                            and exc.detail["code"] == "invalid_attachment_display_name",
                            f"thread admission/{label}")
                else:
                    raise AssertionError(f"thread admitted {label}")
            try:
                sanitize_display_name(name)
            except TaskAttachmentInvalidName:
                pass
            else:
                raise AssertionError(f"task admitted {label}")
        except AssertionError as exc:
            failures += 1
            print(f"FAIL helper/{label}: {exc}")
        else:
            print(f"PASS helper/{label}")
    return failures


async def main() -> int:
    print(f"source={Path(__file__).resolve().parents[1]} python={sys.executable} {sys.version}")
    with tempfile.TemporaryDirectory(prefix="attachment-downloads-") as scratch:
        # Historical filename cases isolate auth. P1 cases below exercise it.
        from unittest.mock import patch
        with patch("runtime.daemon.attachment_response._check_token", return_value=None):
            failures = await check_downloads(Path(scratch))
        failures += await check_ranges(Path(scratch))
    failures += check_safety()
    print(f"attachment downloads: failures={failures}")
    return int(bool(failures))


async def check_live_reader() -> int:
    """P1-only real HTTP fixture, never an uploader or a provider/lifespan run.

    All data/home/port/processes belong to a TemporaryDirectory under TMPDIR.
    Use --p1-live explicitly: it materializes and independently hashes 1 GB.
    """
    import base64
    import json
    import threading
    import time
    from contextlib import ExitStack
    from unittest.mock import patch
    import uvicorn
    from scripts.test_agent_retirement import fixture, PREFIX, HEADERS
    from runtime.daemon.routes.artifacts import artifact_service
    from runtime.infrastructure.attachment_reader import AttachmentReader
    from runtime.models import ThreadRecord, ThreadInvocationPurpose, ThreadMessageKind, ThreadAttachment

    with tempfile.TemporaryDirectory(prefix="p1-http-") as scratch, ExitStack() as isolation:
        isolated_home = Path(scratch) / "client-home"
        isolated_home.mkdir(mode=0o700)
        isolation.enter_context(patch.dict(os.environ, {"HOME": str(isolated_home),
            "XDG_CONFIG_HOME": str(isolated_home / "config"), "XDG_CACHE_HOME": str(isolated_home / "cache")}))
        async with fixture(Path(scratch) / "isolated") as (org, asgi_client):
            db, tid = org.db, "THR-901"
            db.insert_thread(ThreadRecord(id=tid, subject="Synthetic reader fixture"))
            db.add_thread_participant(tid, "worker", added_by="founder")
            store = ThreadScopedAttachmentStore(org.root / "threads")
            manifests = {}
            shared_before = [tuple(row) for row in db.execute("SELECT * FROM shared_artifacts")]
            shared_files_before = list((org.root / "artifacts").rglob("*"))
            for size in (1, 10 * 1024 * 1024, 100_000_000, 1_000_000_000):
                aid = db.next_thread_attachment_id()
                path = store.path_for(tid, aid)
                path.parent.chmod(0o700)
                count = 0
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
                with os.fdopen(fd, "wb", buffering=0) as output:
                    while count < size:
                        # Offset-distinguishable bytes, no sparse/truncate fixture.
                        block = hashlib.sha256(count.to_bytes(8, "big")).digest() * 2048
                        block = block[:min(len(block), size - count)]
                        require(output.write(block) == len(block), "fixture complete write")
                        count += len(block)
                    os.fsync(output.fileno())
                hasher, counted = hashlib.sha256(), 0
                with path.open("rb", buffering=0) as independent:
                    while chunk := independent.read(65536):
                        hasher.update(chunk)
                        counted += len(chunk)
                require(count == counted == size and path.stat().st_blocks * 512 >= size, "materialized fixture")
                db.insert_thread_scoped_attachment(attachment_id=aid, thread_id=tid, display_name="synthetic.bin",
                    size_bytes=size, content_type="application/octet-stream", uploaded_by="founder")
                manifests[size] = dict(id=aid, path=path, sha256=hasher.hexdigest(), size=size)
                print("FIXTURE", json.dumps({k: str(v) for k, v in manifests[size].items()}), flush=True)

            cold_id = db.next_thread_attachment_id()
            store.put(tid, cold_id, b"cold")
            db.insert_thread_scoped_attachment(attachment_id=cold_id, thread_id=tid, display_name="cold.bin",
                size_bytes=4, content_type="application/octet-stream", uploaded_by="founder")
            private_rows_before = [tuple(row) for row in db.execute("SELECT * FROM thread_scoped_attachments")]

            stats = {"read_max": 0, "body_max": 0, "body_bytes": 0, "reads": 0, "network_queue_max": 0}
            loop = asyncio.get_running_loop()
            loop_thread = threading.get_ident()
            hash_started, hash_headers = asyncio.Event(), asyncio.Event()
            large_hash_bytes = 0
            reading = AttachmentReader.read
            def observed_read(reader, size):
                nonlocal large_hash_bytes
                require(threading.get_ident() != loop_thread, "attachment read stays off loop")
                result = reading(reader, size)
                stats["read_max"] = max(stats["read_max"], len(result))
                stats["reads"] += 1
                if reader.size == 1_000_000_000 and not hash_headers.is_set():
                    large_hash_bytes += len(result)
                    loop.call_soon_threadsafe(hash_started.set)
                return result
            actual_app = asgi_client._transport.app
            async def observed_app(scope, receive, send):
                async def observed_send(event):
                    if event["type"] == "http.response.body":
                        stats["body_max"] = max(stats["body_max"], len(event.get("body", b"")))
                        stats["body_bytes"] += len(event.get("body", b""))
                    await send(event)
                await actual_app(scope, receive, observed_send)

            listener = socket.socket()
            listener.bind(("127.0.0.1", 0))
            listener.listen(128)
            port = listener.getsockname()[1]
            (Path(scratch) / "port").write_text(str(port))
            from runtime.infrastructure.shared_artifact_references import install_reference_seams
            install_reference_seams(org, origin=f"http://127.0.0.1:{port}")
            # Real shipping app/router/auth/database over Uvicorn. Lifespan is
            # deliberately off: no executors, provider jobs or live registry.
            server = uvicorn.Server(uvicorn.Config(observed_app, lifespan="off", access_log=False, log_level="critical"))
            serving = asyncio.create_task(server.serve(sockets=[listener]))
            deadline = time.monotonic() + 10
            while not server.started and not serving.done() and time.monotonic() < deadline:
                await asyncio.sleep(.01)
            require(server.started, "disposable daemon starts")
            print(f"SERVER pid={os.getpid()} port={port} isolated_home={org.root.parent.parent.parent / 'home'}", flush=True)
            from runtime.daemon import paths as daemon_paths
            daemon_paths.port_file().write_text(str(port))

            def memory():
                values = {}
                for line in Path("/proc/self/smaps_rollup").read_text().splitlines():
                    if line.startswith(("Rss:", "Pss:")):
                        key, value, _ = line.split()
                        values[key[:-1]] = int(value) * 1024
                return values
            def attachment_fds():
                found = []
                for fd in Path("/proc/self/fd").iterdir():
                    try:
                        target = os.readlink(fd)
                        if str(org.root / "threads") in target and "/attachments/" in target:
                            found.append(fd.name)
                    except FileNotFoundError:
                        pass
                return found
            def url(size):
                return f"{PREFIX}/threads/{tid}/attachments/{manifests[size]['id']}?agent=founder"
            samples = []
            async def sample():
                while True:
                    samples.append(memory())
                    for connection in server.server_state.connections:
                        stats["network_queue_max"] = max(stats["network_queue_max"], connection.transport.get_write_buffer_size())
                    await asyncio.sleep(.1)
            sampling = asyncio.create_task(sample())
            clients = []
            unrelated = None
            try:
                with patch.object(AttachmentReader, "read", observed_read):
                    async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{port}", headers=HEADERS, timeout=30) as client:
                        async def unrelated_request() -> None:
                            await asyncio.wait_for(hash_started.wait(), 30)
                            before, started = large_hash_bytes, time.monotonic()
                            response = await client.get(f"{PREFIX}/threads/{tid}")
                            elapsed = time.monotonic() - started
                            require(response.status_code == 200 and response.json()["thread_id"] == tid,
                                    "unrelated small request answered")
                            require(0 < before <= large_hash_bytes < 1_000_000_000 and not hash_headers.is_set(),
                                    "small request completed during uncached 1 GB hash")
                            print("PASS P1-h concurrent small request", json.dumps(dict(seconds=elapsed,
                                hash_bytes_before=before, hash_bytes_after=large_hash_bytes)), flush=True)

                        unrelated = asyncio.create_task(unrelated_request())
                        # Grow only the fixture size; client and server own bounded
                        # blocks throughout. Hash the actual received representation.
                        for size, manifest in manifests.items():
                            start_sample = len(samples)
                            hasher, received = hashlib.sha256(), 0
                            destination = Path(scratch) / f"download-{size}.bin"
                            with destination.open("xb", buffering=0) as saved:
                                destination.chmod(0o600)
                                started = time.monotonic()
                                async with client.stream("GET", url(size)) as response:
                                    uncached_first_response_seconds = time.monotonic() - started
                                    if size == 1_000_000_000:
                                        hash_headers.set()
                                        await unrelated
                                    require(response.status_code == 200, f"full HTTP/{size}")
                                    require(response.headers["content-length"] == str(size), "HTTP length")
                                    async for block in response.aiter_raw(65536):
                                        require(saved.write(block) == len(block), "owned download complete write")
                                        hasher.update(block)
                                        received += len(block)
                                        # Yield to memory sampling and bounded backpressure.
                                        await asyncio.sleep(0)
                                os.fsync(saved.fileno())
                            require(received == size and hasher.hexdigest() == manifest["sha256"], "independent HTTP checksum")
                            saved_hash = hashlib.sha256()
                            with destination.open("rb", buffering=0) as saved:
                                while block := saved.read(65536):
                                    saved_hash.update(block)
                            require(destination.stat().st_size == size and saved_hash.hexdigest() == manifest["sha256"],
                                    "owned saved file independently matches original fixture")
                            etag = '"sha256-' + manifest["sha256"] + '"'
                            require(response.headers["etag"] == etag, "independent large representation ETag")
                            started = time.monotonic()
                            head = await client.head(url(size), headers={"Range": "bytes=invalid"})
                            cached_first_response_seconds = time.monotonic() - started
                            require(head.status_code == 200 and head.content == b""
                                    and head.headers["content-length"] == str(size) and head.headers["etag"] == etag,
                                    "large HEAD ignores Range without file body")
                            for value, first, last in (("bytes=0-0", 0, 0),
                                    (f"bytes={size//2}-{size//2+63}", size//2, min(size//2+63, size-1)),
                                    ("bytes=-64", max(0, size-64), size-1),
                                    (f"bytes={size-1}-", size-1, size-1),
                                    (f"bytes={size-1}-{size+100}", size-1, size-1)):
                                selected = await client.get(url(size), headers={"Range": value, "If-Range": etag})
                                with manifest["path"].open("rb") as independent:
                                    independent.seek(first)
                                    expected = independent.read(last-first+1)
                                require(selected.status_code == 206 and selected.content == expected
                                        and selected.headers['content-range'] == f"bytes {first}-{last}/{size}",
                                        f"large exact source slice/{size}/{value}")
                            print("P1-a/h", json.dumps(dict(size=size, bytes=received, sha256=hasher.hexdigest(),
                                uncached_first_response_seconds=uncached_first_response_seconds,
                                cached_first_response_seconds=cached_first_response_seconds,
                                memory_samples=samples[start_sample:] or [memory()])), flush=True)
                        require([tuple(row) for row in db.execute("SELECT * FROM shared_artifacts")] == shared_before
                                and list((org.root / "artifacts").rglob("*")) == shared_files_before
                                and [tuple(row) for row in db.execute("SELECT * FROM thread_scoped_attachments")] == private_rows_before,
                                "private read changes no metadata and creates no shared files")

                        from runtime.org_secrets.names import SecretError
                        from runtime.org_secrets.content import admit
                        with patch("runtime.org_secrets.content.snapshot_for", side_effect=SecretError("org_secret_store_unavailable", 503)):
                            try:
                                admit(org.root, "Synthetic new authored bytes")
                            except SecretError as exc:
                                require(exc.status == 503, "fresh admission fault positive control")
                            else:
                                raise AssertionError("admission fault did not engage")
                            cold = await client.get(f"{PREFIX}/threads/{tid}/attachments/{cold_id}?agent=founder")
                            require(cold.status_code == 200 and cold.content == b"cold", "uncached descriptor hash independent of admission")
                            for method, headers, expected in (("GET", {}, 200), ("HEAD", {}, 200),
                                                              ("GET", {"Range": "bytes=0-0"}, 206)):
                                response = await client.request(method, url(1), headers=headers)
                                require(response.status_code == expected, "old reads independent of fresh admission")
                        print("PASS P1-f admission unavailable; existing GET/HEAD/range still readable", flush=True)

                        # Real retained CLI client against the isolated listener.
                        from cli.client.client import OpcClient
                        def old_client():
                            legacy = OpcClient.from_env()
                            try:
                                return legacy.get_thread_attachment(slug="alpha", thread_id=tid,
                                    attachment_id=manifests[1]["id"], agent="founder")
                            finally:
                                legacy._client.close()
                        require(await asyncio.to_thread(old_client) == manifests[1]["path"].read_bytes(), "old small CLI fetch")
                        # Content-Length completion can reach the client before
                        # the server's send/finally unwinds. Observe that real
                        # closure before measuring the guest's separate call.
                        closure_deadline = time.monotonic() + 1
                        while attachment_fds() and time.monotonic() < closure_deadline:
                            await asyncio.sleep(.01)
                        require(not attachment_fds(), "legacy response descriptor closes")

                        service = artifact_service(org)
                        invited = db.invite_thread_guest(tid, app_id="codex_desktop")
                        gid = invited["guest"]["id"].removeprefix("guest:")
                        joined = db.join_thread_guest(tid, gid, invited["invite_code"], {})
                        incoming = Path(joined["in_dir"])
                        guest_before = list(incoming.iterdir())
                        large = manifests[1_000_000_000]
                        seq = db.append_thread_message(thread_id=tid, speaker="founder", kind=ThreadMessageKind.MESSAGE,
                            body_markdown="Synthetic large participant file", attachments=[ThreadAttachment(
                                artifact_name="", thread_attachment_id=large["id"], display_name="large.bin",
                                size_bytes=large["size"], uploaded_by="founder")])
                        try:
                            db.fetch_thread_guest_attachment(joined["guest_token"], f"message:{seq}:0", service)
                        except ValueError as exc:
                            require("10 MiB" in str(exc), "large guest refusal reason")
                        else:
                            raise AssertionError("guest accepted large participant bytes")
                        require(list(incoming.iterdir()) == guest_before and not attachment_fds(),
                                f"guest refusal leaves no cache/fd residue: {attachment_fds()}")
                        try:
                            store.read_small(tid, large["id"])
                        except ValueError:
                            pass
                        else:
                            raise AssertionError("unbounded compatibility read")
                        print("PASS P1-e large guest fetch refused without residue; old CLI fetch; capped read_small", flush=True)

                        # Cached late seeks must not repeat the checksum prefix.
                        before_reads = stats["reads"]
                        selected = 999_999_980
                        response = await client.get(url(1_000_000_000), headers={"Range": f"bytes={selected}-"})
                        with manifests[1_000_000_000]["path"].open("rb") as independent:
                            independent.seek(selected)
                            expected = independent.read(20)
                        require(response.status_code == 206 and response.content == expected
                                and stats["reads"] - before_reads == 1, "cached direct late seek, no prefix/hash reread")
                        print("PASS P1-b/c cached legacy seek reads=1 bytes=20", flush=True)

                        invocation = db.mint_thread_invocation(thread_id=tid, agent_name="worker", triggering_seq=0,
                                                              purpose=ThreadInvocationPurpose.BOOTSTRAP)
                        agent_url = url(1).replace("agent=founder", f"agent=worker&invocation_token={invocation.invocation_token}")
                        require((await client.get(agent_url)).status_code == 200, "real invocation positive control")
                        proof = base64.urlsafe_b64encode(json.dumps({"version": 1, "proof": {"kind": "invocation",
                            "agent_id": "worker", "thread_id": tid, "invocation_token": invocation.invocation_token}}).encode()).decode().rstrip("=")
                        require((await client.get(agent_url.split("?")[0], headers={"X-HappyRanch-File-Proof": proof})).status_code == 200,
                                "bounded invocation header")
                        for method in ("GET", "HEAD"):
                            for bad in (agent_url.replace("agent=worker", "agent=keeper"),
                                        agent_url.replace(invocation.invocation_token, "invalid"),
                                        agent_url.split("?")[0], agent_url.replace(tid, "THR-999"),
                                        agent_url.replace("/alpha/", "/missing/")):
                                denied = await client.request(method, bad, headers={"Range": "bytes=0-0"})
                                require(denied.status_code in (400, 401, 403, 404, 409) and "etag" not in denied.headers
                                        and "content-range" not in denied.headers, "non-leaking authority denial")
                        db.remove_thread_participant(tid, "worker")
                        require((await client.get(agent_url)).status_code == 403, "valid proof/nonparticipant")
                        db.add_thread_participant(tid, "worker", added_by="founder")
                        db.mark_invocation_declined(invocation.invocation_token)
                        require((await client.get(agent_url)).status_code == 409, "consumed proof denied")
                        print("PASS P1-d real authority controls and denials", flush=True)

                        invocation = db.mint_thread_invocation(thread_id=tid, agent_name="worker", triggering_seq=0,
                                                              purpose=ThreadInvocationPurpose.BOOTSTRAP)
                        flowing = url(1_000_000_000).replace("agent=founder", f"agent=worker&invocation_token={invocation.invocation_token}")
                        delivered_at_revoke = None
                        received, tail = 0, b""
                        try:
                            async with client.stream("GET", flowing) as response:
                                require(response.status_code == 200, "flowing read positive control")
                                async for block in response.aiter_raw(65536):
                                    received += len(block)
                                    tail = (tail + block)[-1024:]
                                    if delivered_at_revoke is None:
                                        db.remove_thread_participant(tid, "worker")
                                        delivered_at_revoke = stats["body_bytes"]
                        except httpx.RemoteProtocolError:
                            pass
                        require(delivered_at_revoke is not None and received < 1_000_000_000
                                and stats["body_bytes"] - delivered_at_revoke <= 2 * 1024 * 1024
                                and b'"detail"' not in tail, "flowing 2 MiB revocation checkpoint without JSON")
                        db.add_thread_participant(tid, "worker", added_by="founder")
                        print(f"PASS P1-d flowing post-revoke emitted_bytes={stats['body_bytes']-delivered_at_revoke}", flush=True)

                        received, tail, truncated = 0, b"", False
                        try:
                            async with client.stream("GET", url(100_000_000)) as response:
                                require(response.status_code == 200, "source mutation positive control")
                                async for block in response.aiter_raw(65536):
                                    received += len(block)
                                    tail = (tail + block)[-1024:]
                                    if not truncated:
                                        with manifests[100_000_000]["path"].open("r+b") as changed:
                                            changed.truncate(99_999_999)
                                        truncated = True
                        except httpx.RemoteProtocolError:
                            pass
                        require(truncated and received < 100_000_000 and b'"detail"' not in tail,
                                "source changed after headers truncates body, no JSON")
                        changed_head = await client.head(url(100_000_000))
                        require(changed_head.status_code == 404 and 'etag' not in changed_head.headers,
                                "changed source refuses next HEAD before representation headers")
                        print("PASS P1-c truncate during delivery and refuse next identity", flush=True)

                        # Existing shared generation owner remains authoritative.
                        service = artifact_service(org)
                        metadata = service.metadata(agent="worker", thread_id=tid, purpose="Synthetic reader", retention="default")
                        shared = service.put("reader-shared.bin", b"shared legacy bytes", metadata)
                        shared_url = f"{PREFIX}/artifacts/reader-shared.bin?generation={shared['generation']}"
                        response = await client.get(shared_url, headers={"Range": "bytes=7-12"})
                        require(response.status_code == 206 and response.content == b"legacy", "shared pinned range")
                        require((await client.get(shared_url.replace("generation=1", "generation=999"))).status_code == 404,
                                "no alternate shared generation")
                        newer = service.put("reader-shared.bin", b"new shared bytes", metadata)
                        current = await client.get(f"{PREFIX}/artifacts/reader-shared.bin", headers={"Range": "bytes=4-9"})
                        require(newer["generation"] != shared["generation"] and current.status_code == 206
                                and current.content == b"shared", "new shared generation has its own identity cache")
                        old_pin = await client.get(shared_url)
                        require(old_pin.status_code == 410 and old_pin.json()['detail']['reason'] == 'replaced',
                                "old pin preserves replaced-generation lifecycle denial")
                        with db.shared_artifact_transaction() as conn:
                            conn.execute("INSERT INTO shared_artifact_operations "
                                "(operation_id,name,generation,operation,phase,created_at,updated_at) "
                                "VALUES('synthetic-pending','reader-shared.bin',?,'put','prepared','2026-01-01','2026-01-01')",
                                (newer['generation'],))
                        pending = await client.get(f"{PREFIX}/artifacts/reader-shared.bin")
                        require(pending.status_code == 503 and pending.json()['detail']['code'] == 'artifact_operation_pending'
                                and 'etag' not in pending.headers, "pending publication refusal")
                        with db.shared_artifact_transaction() as conn:
                            conn.execute("DELETE FROM shared_artifact_operations WHERE operation_id='synthetic-pending'")
                        for state in ('recoverable', 'deleted'):
                            with db.shared_artifact_transaction() as conn:
                                conn.execute("UPDATE shared_artifact_generations SET state=?,reason='retention_expired' "
                                             "WHERE name='reader-shared.bin' AND generation=?", (state, newer['generation']))
                            refused = await client.get(f"{PREFIX}/artifacts/reader-shared.bin")
                            require(refused.status_code == 410 and refused.json()['detail']['state'] == state
                                    and 'etag' not in refused.headers, f"shared lifecycle/{state}")
                        with db.shared_artifact_transaction() as conn:
                            conn.execute("UPDATE shared_artifact_generations SET state='active',reason=NULL "
                                         "WHERE name='reader-shared.bin' AND generation=?", (newer['generation'],))
                        (service.store.root / 'reader-shared.bin').unlink()
                        missing = await client.get(f"{PREFIX}/artifacts/reader-shared.bin")
                        require(missing.status_code == 410 and missing.json()['detail']['state'] == 'storage_missing'
                                and 'etag' not in missing.headers, "missing shared source retains lifecycle refusal")
                        print("PASS P1-g shared pinned small download/range", flush=True)

                        # Four stalled TCP readers plus a fifth. Tiny receive
                        # windows keep transport backpressure observable.
                        async def stalled(target):
                            sock = socket.socket()
                            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024)
                            sock.setblocking(False)
                            await asyncio.get_running_loop().sock_connect(sock, ("127.0.0.1", port))
                            reader, writer = await asyncio.open_connection(sock=sock)
                            writer.write((f"GET {target} HTTP/1.1\r\nHost: 127.0.0.1\r\nAuthorization: {HEADERS['Authorization']}\r\n\r\n").encode())
                            await writer.drain()
                            header = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 10)
                            require(header.startswith(b"HTTP/1.1 200"), f"stalled authorized control: {header.splitlines()[0]!r}")
                            clients.append(writer)
                            return reader, writer
                        for _ in range(4):
                            await stalled(url(1_000_000_000))
                        await asyncio.sleep(.2)
                        fifth = await client.get(url(1))
                        require(fifth.status_code == 429 and fifth.headers.get('retry-after') == '1',
                                f"fifth stream refusal: {fifth.status_code} {dict(fifth.headers)}")
                        require(len(attachment_fds()) == 4, "four held descriptors")
                        print("P1-h stalled", json.dumps(dict(fds=attachment_fds(), memory=memory(), **stats)), flush=True)
                        for writer in clients:
                            writer.close()
                            await writer.wait_closed()
                        clients.clear()
                        await asyncio.sleep(.2)
                        require(not attachment_fds() and (await client.get(url(1))).status_code == 200,
                                "disconnect closes descriptors and returns slots")

                        # Revoke while send is stalled, without waiting for a
                        # consumer pull. Observe fd release within one 5s tick.
                        invocation = db.mint_thread_invocation(thread_id=tid, agent_name="worker", triggering_seq=0,
                                                              purpose=ThreadInvocationPurpose.BOOTSTRAP)
                        target = url(1_000_000_000).replace("agent=founder", f"agent=worker&invocation_token={invocation.invocation_token}")
                        reader, writer = await stalled(target)
                        revoked = time.monotonic()
                        db.remove_thread_participant(tid, "worker")
                        limit = time.monotonic() + 5.5
                        while attachment_fds() and time.monotonic() < limit:
                            await asyncio.sleep(.05)
                        require(not attachment_fds(), "5s stalled revocation closes fd")
                        require((await client.get(url(1))).status_code == 200, "revoked stream slot returned")
                        print(f"PASS P1-d/h stalled revocation fd_release_seconds={time.monotonic()-revoked:.3f}", flush=True)
                        writer.get_extra_info("socket").setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024 * 1024)
                        body_count, tail = 0, b""
                        while block := await asyncio.wait_for(reader.read(65536), 5):
                            body_count += len(block)
                            tail = (tail + block)[-1024:]
                        require(body_count < 1_000_000_000 and b"not_participant" not in tail
                                and b'"detail"' not in tail, "revocation truncates body without JSON")
                        writer.close()
                        await writer.wait_closed()
                        clients.clear()

                        # A known identity may not be retargeted even to equal
                        # bytes; unsafe paths fail before representation headers.
                        path = manifests[1]["path"]
                        replacement = path.with_suffix(".replacement")
                        replacement.write_bytes(path.read_bytes())
                        replacement.replace(path)
                        response = await client.get(url(1), headers={"Range": "bytes=0-0"})
                        require(response.status_code == 404 and "etag" not in response.headers, "recorded replacement refused")
                        path.unlink()
                        path.symlink_to(manifests[10*1024*1024]["path"])
                        require((await client.get(url(1))).status_code == 404, "symlink refused")
                        path.unlink()
                        os.mkfifo(path)
                        require((await client.get(url(1))).status_code == 404, "nonregular refused without blocking")
                        print("PASS P1-c source replacement/symlink/FIFO", flush=True)
                        require(stats["read_max"] <= 65536 and stats["body_max"] <= 65536
                                and stats["network_queue_max"] < 2 * 1024 * 1024, "bounded blocks and transport queues")
                        require(not sampling.done(), "memory/transport sampling stayed active")
                        print("P1-h final", json.dumps(stats), flush=True)
            finally:
                if unrelated is not None:
                    unrelated.cancel()
                    await asyncio.gather(unrelated, return_exceptions=True)
                for writer in clients:
                    writer.close()
                sampling.cancel()
                await asyncio.gather(sampling, return_exceptions=True)
                server.should_exit = True
                await asyncio.wait_for(serving, 10)
                listener.close()
                require(not attachment_fds(), "server teardown releases every fixture fd")
                print("TEARDOWN owned server stopped; fixture temporary directory will be removed", flush=True)
    require(not Path(scratch).exists(), "1 GB fixture deleted")
    print("PASS P1 fixture deletion", flush=True)
    return 0


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--p1-live", action="store_true", help="materialize 1 GB and exercise disposable HTTP readers")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(check_live_reader() if args.p1_live else main()))
