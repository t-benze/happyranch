"""Focused CLI transfer cases, outside the retired suites.

uv run --frozen python cli/tests/thread_files_cases.py
uv run --frozen python cli/tests/thread_files_cases.py --http  # durable job
--http uses the retained P4 fixture, real CLI processes and an actual 1 GB file.
"""
from __future__ import annotations

import argparse
import asyncio
from contextlib import redirect_stderr, redirect_stdout
import hashlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4
from typing import Any, Callable

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import httpx

from cli.client.client import OpcClient
from cli.client.thread_files import CHUNK_BYTES, MAX_BYTES, ThreadFiles, TransferError, download
from cli.commands.threads import _prepare_private_files, cmd_threads_file_operation

CONTROL = {"version": 1, "proof": {"kind": "founder"}}
CAPS = dict(version=1, max_file_bytes=MAX_BYTES, max_files=5, chunk_bytes=CHUNK_BYTES,
            large_uploads_enabled=True, capacity_configured=True, streaming_reads=True)


def client(handler: Callable[[httpx.Request], httpx.Response]) -> OpcClient:
    value = OpcClient("http://fixture", "synthetic-cli-token")
    value._client.close()
    value._client = httpx.Client(base_url=value.base_url, headers=value.headers, transport=httpx.MockTransport(handler))
    return value


class TransferCases(unittest.TestCase):
    def test_two_pass_chunks_source_change_and_replay(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "source.bin"
            content = b"x" * (CHUNK_BYTES + 3)
            path.write_bytes(content)
            for mutation in (False, True):
                calls, stored = [], bytearray()
                lost = False

                def handle(request: httpx.Request) -> httpx.Response:
                    nonlocal lost
                    endpoint = request.url.path
                    self.assertEqual(request.extensions["timeout"], dict(connect=10, read=120, write=120, pool=120))
                    self.assertNotIn("synthetic-cli-token", str(request.url))
                    self.assertIn("x-happyranch-file-proof", request.headers)
                    calls.append(endpoint)
                    data = dict(state="checking", next_index=0)
                    if "/check/" in endpoint:
                        index = int(endpoint.rsplit("/", 1)[1])
                        self.assertEqual(request.headers["content-type"], "application/octet-stream")
                        self.assertLessEqual(len(request.content), CHUNK_BYTES)
                        self.assertEqual(request.content, content[index * CHUNK_BYTES:(index + 1) * CHUNK_BYTES])
                        if index == 0 and not lost:
                            lost = True
                            raise httpx.ReadError("synthetic lost chunk receipt")
                        data["next_index"] = index + 1
                    elif endpoint.endswith("/status"):
                        data["next_index"] = 0  # positively unapplied; identical chunk replay is safe
                    elif endpoint.endswith("/checked"):
                        end = json.loads(request.content)
                        self.assertEqual((end["byte_count"], end["sha256"]), (len(content), hashlib.sha256(content).hexdigest()))
                        data.update(state="storing", next_index=0)
                        if mutation:
                            path.write_bytes(b"y" * len(content))
                    elif "/store/" in endpoint:
                        stored.extend(request.content)
                        data.update(state="storing", next_index=int(endpoint.rsplit("/", 1)[1]) + 1)
                    elif endpoint.endswith("/finalize"):
                        data.update(state="ready", size_bytes=len(stored), sha256=hashlib.sha256(stored).hexdigest())
                    return httpx.Response(200, json=data)

                path.write_bytes(content)
                with client(handle) as connection, redirect_stderr(io.StringIO()):
                    transfer = ThreadFiles(connection, "alpha", CONTROL)
                    destination = dict(kind="thread", draft_id=str(uuid4()), thread_id="THR-1")
                    if mutation:
                        with self.assertRaisesRegex(TransferError, "source_changed"):
                            transfer.upload(path, destination)
                        self.assertFalse(any(p.endswith("/finalize") for p in calls))
                    else:
                        result = transfer.upload(path, destination)
                        self.assertEqual(result["sha256"], hashlib.sha256(content).hexdigest())
                        self.assertEqual(bytes(stored), content)
                    self.assertEqual(sum(p.endswith("/check/0") for p in calls), 2)

    def test_capability_off_old_and_shared_never_upload_large(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "file.bin"
            source.write_bytes(b"x" * (10 * 1024 * 1024 + 1))
            for capability in (None, {**CAPS, "large_uploads_enabled": False}, {**CAPS, "capacity_configured": False}):
                calls = []

                def handle(request: httpx.Request) -> httpx.Response:
                    calls.append(request)
                    return httpx.Response(404 if capability is None else 200, json=capability or {})

                with client(handle) as connection, redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit) as caught:
                        _prepare_private_files(connection, "alpha", {}, [source], "founder", "THR-1", False)
                    self.assertEqual(caught.exception.code, 2)
                    self.assertEqual([c.method for c in calls], ["GET"])
                    source.write_bytes(b"small")
                    self.assertFalse(_prepare_private_files(connection, "alpha", {}, [source], "founder", "THR-1", False))
                    calls.clear()
                    self.assertFalse(_prepare_private_files(connection, "alpha", {}, [source], "founder", "THR-1", True))
                    self.assertEqual(calls, [])
                source.write_bytes(b"x" * (10 * 1024 * 1024 + 1))

    def test_uncertain_send_reconciles_without_resend(self) -> None:
        for state, interrupted, expected_exit in (("committed", False, 0), ("checking", False, 5),
                                                ("failed", False, 3), ("not_started", False, 5),
                                                ("committed", True, 0), ("checking", True, 5),
                                                ("failed", True, 130), ("not_started", True, 5)):
            calls = []
            send_id, op = str(uuid4()), str(uuid4())

            def handle(request: httpx.Request) -> httpx.Response:
                calls.append(request.url.path)
                if request.url.path.endswith("/send"):
                    if interrupted:
                        raise KeyboardInterrupt
                    raise httpx.ReadError("synthetic lost send receipt")
                if request.url.path.endswith("/cancel"):
                    return httpx.Response(200, json={"state": "cancelled"})
                if "/thread-message-operations/" in request.url.path:
                    return httpx.Response(200, json=dict(state=state, send_id=send_id, thread_id="THR-1", message_seq=1))
                return httpx.Response(200, json=dict(state="bound" if state == "committed" else "ready"))

            with client(handle) as connection, redirect_stderr(io.StringIO()) as progress, redirect_stdout(io.StringIO()) as receipt:
                transfer = ThreadFiles(connection, "alpha", CONTROL)
                payload = dict(body_markdown="Synthetic", file_commit=dict(version=1, send_id=send_id, operation_ids=[op]))
                try:
                    transfer.post_message("/api/v1/orgs/alpha/threads/THR-1/send", payload)
                    self.fail("uncertain response returned without reconciliation")
                except (TransferError, SystemExit) as exc:
                    self.assertEqual(exc.exit_code if isinstance(exc, TransferError) else exc.code, expected_exit)
                self.assertEqual(sum(p.endswith("/send") for p in calls), 1)
                self.assertTrue(any(send_id in p for p in calls))
                self.assertTrue(any(op in p for p in calls))
                results = [json.loads(line) for line in receipt.getvalue().splitlines()]
                self.assertEqual(results[-1]["send_id"], send_id)
                if state != "committed":
                    self.assertEqual(results[-1]["operation_ids"], [op])
                self.assertNotIn(send_id, progress.getvalue())
                self.assertNotIn(op, progress.getvalue())

    def test_download_integrity_atomic_replace_and_busy_bound(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            output = Path(root) / "file.bin"
            original = b"keep original"
            for kind in ("good", "short", "digest", "busy"):
                output.write_bytes(original)
                calls = []

                def handle(request: httpx.Request) -> httpx.Response:
                    if request.url.path.endswith("capabilities"):
                        return httpx.Response(200, json=CAPS)
                    calls.append(request)
                    self.assertEqual(request.extensions["timeout"], dict(connect=10, read=120, write=120, pool=120))
                    self.assertNotIn("invocation_token", str(request.url))
                    if kind == "busy":
                        return httpx.Response(429, stream=httpx.ByteStream(b'{"detail":{"code":"attachment_stream_busy"}}'), headers={"Retry-After": "0"})
                    return httpx.Response(200, stream=httpx.ByteStream(b"file"), headers={
                        "Content-Length": "5" if kind == "short" else "4",
                        "ETag": '"sha256-' + hashlib.sha256(b"bad!" if kind == "digest" else b"file").hexdigest() + '"'})

                with client(handle) as connection:
                    if kind == "good":
                        self.assertEqual(download(connection, slug="alpha", thread_id="THR-1", attachment_id="ATT-1",
                                                  output=output, agent="founder", invocation_token=None), 4)
                        self.assertEqual(output.read_bytes(), b"file")
                    else:
                        with self.assertRaises(TransferError) as caught:
                            download(connection, slug="alpha", thread_id="THR-1", attachment_id="ATT-1",
                                     output=output, agent="founder", invocation_token=None)
                        self.assertEqual(caught.exception.exit_code, 4)
                        self.assertEqual(output.read_bytes(), original)
                    self.assertEqual(list(Path(root).glob(".happyranch-*")), [])
                    self.assertEqual(len(calls), 4 if kind == "busy" else 1)

    def test_upload_failure_cancellation_reports_confirmed_and_unknown(self) -> None:
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "source.bin"
            control = Path(root) / "control.json"
            control.write_text(json.dumps({**CONTROL, "destination": dict(
                kind="thread", draft_id=str(uuid4()), thread_id="THR-1")}))
            second = Path(root) / "second.bin"
            second.write_bytes(b"x")
            invalid = Path(root) / os.fsdecode(b"invalid-\xff.bin")
            invalid.write_bytes(b"x")
            scenarios = [("sigint", state) for state in ("cancelled", "lost")]
            scenarios += [("source-change", state) for state in ("cancelled", "held", "cancelling", "lost")]
            scenarios += [(failure, state) for failure in ("ordinary-begin", "ordinary-transfer")
                          for state in ("cancelled", "held", "lost", "exception")]
            scenarios += [("source-change", "exception"), ("sigint", "exception"),
                          ("begin-lost-404", "absent"), ("invalid-name", "cancelled"),
                          ("busy", "absent"), ("invalid_metadata", "absent")]
            for entry in ("attach", "standalone"):
                rows = scenarios + ([("mixed-busy", "held"), ("mixed-invalid_metadata", "held"),
                                     ("mixed-busy", "cancelled"), ("second-transfer", "exception")]
                                    if entry == "attach" else [])
                for failure, cleanup in rows:
                    with self.subTest(entry=entry, failure=failure, cleanup=cleanup):
                        source.write_bytes(b"x")
                        calls = []
                        operations = []
                        refused = []
                        begins = []
                        mixed = failure.startswith("mixed-") or failure == "second-transfer"

                        def handle(request: httpx.Request) -> httpx.Response:
                            endpoint = request.url.path
                            calls.append(endpoint)
                            if endpoint.endswith("/orgs"):
                                return httpx.Response(200, json={"orgs": [{"slug": "alpha"}]})
                            if endpoint.endswith("capabilities"):
                                return httpx.Response(200, json=CAPS)
                            if "/check/" in endpoint:
                                if failure == "sigint":
                                    raise KeyboardInterrupt
                                if failure == "ordinary-transfer" or (failure == "second-transfer" and len(operations) == 2):
                                    raise RuntimeError("synthetic-private-proof must not be printed")
                                return httpx.Response(200, json=dict(state="checking", next_index=1))
                            if endpoint.endswith("/checked"):
                                return httpx.Response(200, json=dict(state="storing", next_index=0))
                            if "/store/" in endpoint:
                                if failure == "source-change":
                                    before = source.stat()
                                    os.utime(source, ns=(before.st_atime_ns, before.st_mtime_ns + 1_000_000_000))
                                return httpx.Response(200, json=dict(state="storing", next_index=1))
                            if endpoint.endswith("/finalize"):
                                return httpx.Response(200, json=dict(state="ready", size_bytes=1,
                                                                    sha256=hashlib.sha256(b"x").hexdigest()))
                            if endpoint.endswith(("/cancel", "/status")):
                                if cleanup == "lost":
                                    raise httpx.ReadError("synthetic cleanup transport loss")
                                if cleanup == "exception":
                                    raise RuntimeError("synthetic-private-proof must not be printed")
                                if cleanup == "absent":
                                    return httpx.Response(404, json={"detail": {"code": "operation_not_found"}})
                                return httpx.Response(200, json={"state": cleanup})
                            self.assertEqual(request.method, "PUT")
                            op = endpoint.rsplit("/", 1)[1]
                            begins.append(op)
                            refusal = failure.removeprefix("mixed-")
                            if refusal in ("busy", "invalid_metadata") and (not mixed or operations):
                                if op not in refused:
                                    refused.append(op)
                                return httpx.Response(429 if refusal == "busy" else 422,
                                                      json={"detail": {"code": "upload_busy" if refusal == "busy" else refusal}},
                                                      headers={"Retry-After": "0"})
                            operations.append(op)
                            if failure == "ordinary-begin":
                                raise RuntimeError("synthetic-private-proof must not be printed")
                            if failure == "begin-lost-404":
                                raise httpx.ReadError("synthetic lost Begin receipt")
                            return httpx.Response(201, json={"state": "checking"})

                        paths = [source, second] if mixed else [source, invalid] if failure == "invalid-name" else [source]
                        standalone_source = invalid if failure == "invalid-name" else source
                        with client(handle) as connection, redirect_stderr(io.StringIO()) as stream, redirect_stdout(io.StringIO()) as receipt:
                            with patch.object(OpcClient, "from_env", return_value=connection):
                                with self.assertRaises(SystemExit) as caught:
                                    if entry == "attach":
                                        _prepare_private_files(connection, "alpha", {}, paths, "founder", "THR-1", False)
                                    else:
                                        cmd_threads_file_operation(argparse.Namespace(
                                            org="alpha", from_file=str(control), agent=None,
                                            file_action="upload", file=standalone_source))
                            self.assertNotIn("synthetic-private-proof", stream.getvalue() + receipt.getvalue())
                            self.assertFalse(any(p.endswith("/send") for p in calls))
                            if failure == "invalid-name":
                                self.assertEqual(caught.exception.code, 2)
                                self.assertEqual(begins, [])
                                self.assertEqual(receipt.getvalue(), "")
                                continue
                            if failure in ("busy", "invalid_metadata"):
                                self.assertEqual(caught.exception.code, 4 if failure == "busy" else 3)
                                self.assertEqual(len(begins), 4 if failure == "busy" else 1)
                                self.assertEqual(len(set(begins)), 1)
                                self.assertEqual(operations, [])
                                self.assertEqual(receipt.getvalue(), "")
                                self.assertNotIn("Check status", stream.getvalue())
                                self.assertFalse(any(p.endswith(("/cancel", "/status")) for p in calls))
                                continue
                            self.assertEqual(len(operations), 2 if failure == "second-transfer" else 1)
                            original_exit = 130 if failure == "sigint" else 3 if failure == "mixed-invalid_metadata" else 4
                            expected = original_exit if cleanup == "cancelled" else 5
                            self.assertEqual(caught.exception.code, expected)
                            results = [json.loads(line) for line in receipt.getvalue().splitlines()]
                            expected_cancel = "confirmed" if cleanup == "cancelled" else "unknown" if cleanup in ("lost", "exception", "absent") else "unconfirmed"
                            self.assertEqual(results[0]["operations"][0]["operation_id"], operations[0])
                            self.assertEqual(results[0]["operations"][0]["cancel"], expected_cancel)
                            self.assertNotIn(operations[0], stream.getvalue())
                            base = "/api/v1/orgs/alpha/thread-file-operations/" + operations[0]
                            self.assertEqual(calls.count(base + "/cancel"), 1)
                            self.assertEqual(calls.count(base + "/status"), 1 if cleanup in ("lost", "absent") else 0)
                            if not mixed:
                                self.assertFalse(any(p.endswith(("/finalize", "/send")) for p in calls))
                            else:
                                self.assertEqual(calls.count(base + "/finalize"), 1)
                                for op in refused:
                                    self.assertNotIn(op, receipt.getvalue())
                                    self.assertNotIn("/api/v1/orgs/alpha/thread-file-operations/" + op + "/cancel", calls)
                            if failure == "source-change":
                                self.assertEqual(calls.count(base + "/store/0"), 1)
                                if cleanup == "cancelled":
                                    self.assertIn("source_changed", stream.getvalue())
                                else:
                                    self.assertEqual(results[-1]["operation_ids"], operations)
                                    self.assertEqual(results[-1]["check_status"], "threads attachments status <operation-uuid>")
                            if expected == 5:
                                self.assertEqual(results[-1]["operation_ids"], operations)
                                self.assertEqual(results[-1]["check_status"], "threads attachments status <operation-uuid>")
                            if failure == "second-transfer":
                                self.assertEqual([r["operation_id"] for r in results[0]["operations"]], operations)
                                self.assertEqual(calls.count("/api/v1/orgs/alpha/thread-file-operations/" + operations[1] + "/cancel"), 1)

    def test_upload_busy_retries_are_bounded(self) -> None:
        calls = []

        def handle(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return httpx.Response(429, json={"detail": {"code": "upload_busy"}}, headers={"Retry-After": "2"})

        with client(handle) as connection, patch("cli.client.thread_files.time.sleep") as sleep:
            transfer = ThreadFiles(connection, "alpha", CONTROL)
            with self.assertRaisesRegex(TransferError, "retry limit"):
                transfer.status(str(uuid4()))
            self.assertEqual(len(calls), 4)
            self.assertEqual([call.args[0] for call in sleep.call_args_list], [2, 2, 2])


async def http_cases(size: int) -> None:
    # Reuse the supported P4 venue; its module isolates HOME before runtime imports.
    sys.path.insert(0, str(ROOT / "scripts"))
    from test_thread_file_routes import HTTPVenue, CONFIG, control, headers

    class Faults:
        def __init__(self, app: Any) -> None:
            self.app, self.mode, self.sends = app, "", 0

        async def __call__(self, scope: dict, receive: Any, send: Any) -> None:
            path = scope.get("path", "")
            sending = scope.get("method") == "POST" and path.endswith("/send")
            if sending:
                self.sends += 1
            drop = sending and self.mode == "send500"
            corrupt = scope.get("method") == "GET" and "/attachments/" in path and self.mode == "corrupt"
            flipped = False

            async def forward(message: dict) -> None:
                nonlocal flipped
                if drop:
                    if message["type"] == "http.response.start":
                        # Actual server COMMIT precedes its response. Discard the receipt.
                        await send({**message, "status": 500})
                        return
                if corrupt and message["type"] == "http.response.body" and message.get("body") and not flipped:
                    flipped = True
                    body = message["body"]
                    message = {**message, "body": bytes([body[0] ^ 1]) + body[1:]}
                await send(message)

            await self.app(scope, receive, forward)

    with tempfile.TemporaryDirectory(prefix="cli-thread-files-") as directory:
        root = Path(directory)
        venue = HTTPVenue(root, configs={"alpha": CONFIG, "off": {**CONFIG, "large_thread_uploads_enabled": False}, "unset": None})
        source, target = root / "source.bin", root / "download.bin"

        async def no_provider(*_: object) -> None:
            await asyncio.Future()

        workers = patch("runtime.daemon.thread_queue.thread_worker_loop", no_provider)
        workers.start()
        try:
            await venue.start()
            proxy = Faults(venue.server.config.loaded_app)
            venue.server.config.loaded_app = proxy
            digest, actual = hashlib.sha256(), 0
            with source.open("wb") as fixture:
                while actual < size:
                    block = b"x" * min(CHUNK_BYTES, size - actual)
                    fixture.write(block)
                    actual += len(block)
                    digest.update(block)
            assert actual == size
            print("fixture_actual_bytes", actual, "sha256", digest.hexdigest(), flush=True)
            payload = root / "send.json"
            payload.write_text(json.dumps({"body_markdown": "Synthetic CLI private file"}))

            async def cli(*args: str, expected: int = 0, name: str = "case") -> subprocess.CompletedProcess[str]:
                command = ["/usr/bin/time", "-v", "-o", str(root / (name + ".time")), sys.executable, "-m", "cli.main", "threads", *args]
                env = {**os.environ, "PYTHONPATH": str(ROOT)}
                result = await asyncio.to_thread(subprocess.run, command, cwd=ROOT, env=env, capture_output=True, text=True, timeout=1800)
                print("CLI", name, "exit", result.returncode, "stdout", result.stdout[:4000], "stderr_tail", result.stderr[-4000:], flush=True)
                assert result.returncode == expected, (name, result.returncode, result.stdout[-2000:], result.stderr[-2000:])
                timing = (root / (name + ".time")).read_text()
                print("RSS", name, re.search(r"Maximum resident set size \(kbytes\): (\d+)", timing).group(1), "KiB", flush=True)
                return result

            await cli("send", "--org", "alpha", "--thread-id", "THR-1", "--from-file", str(payload), "--attach", str(source), name="upload-send")
            rows = venue.org.db.list_thread_scoped_attachments("THR-1")
            assert len(rows) == 1 and rows[0].size_bytes == size
            count = venue.org.db._conn.execute("SELECT COUNT(*) FROM thread_messages WHERE thread_id='THR-1' AND kind='message'").fetchone()[0]
            assert count == 1, count
            await cli("attachments", "get", "--org", "alpha", "--thread-id", "THR-1", rows[0].attachment_id, "--agent", "founder", "--output", str(target), name="download")
            downloaded, byte_count = hashlib.sha256(), 0
            with target.open("rb") as stream:
                for block in iter(lambda: stream.read(65_536), b""):
                    downloaded.update(block)
                    byte_count += len(block)
            assert (byte_count, downloaded.hexdigest()) == (actual, digest.hexdigest())
            print("download_actual_bytes", byte_count, "sha256", downloaded.hexdigest(), "exactly_one_message", count, flush=True)
            target.unlink()
            # Actual +1 file, not a sparse-stat fixture; server Begin independently refuses 413.
            if size == MAX_BYTES:
                with source.open("ab") as stream:
                    stream.write(b"x")
                await cli("send", "--org", "alpha", "--thread-id", "THR-1", "--from-file", str(payload), "--attach", str(source), expected=2, name="plus-one")
                response = await venue.client.put("/api/v1/orgs/alpha/thread-file-operations/" + str(uuid4()), headers=headers(), json={
                    **control(), "destination": {"kind": "thread", "draft_id": str(uuid4()), "thread_id": "THR-1"},
                    "display_name": "synthetic.bin", "content_type": None, "size_bytes": MAX_BYTES + 1})
                assert response.status_code == 413 and response.json()["detail"]["max_bytes"] == MAX_BYTES
                print("plus_one_server", response.status_code, response.json(), flush=True)
            source.write_bytes(b"small synthetic")
            # A post-COMMIT 500 exercises the real CLI's status reconciliation.
            proxy.mode = "send500"
            before = proxy.sends
            result = await cli("send", "--org", "alpha", "--thread-id", "THR-1", "--from-file", str(payload), "--attach", str(source), name="uncertain-send")
            assert json.loads(result.stdout)["state"] == "committed"
            assert proxy.sends == before + 1
            message_count = venue.org.db._conn.execute("SELECT COUNT(*) FROM thread_messages WHERE thread_id='THR-1' AND kind='message'").fetchone()[0]
            assert message_count == 2
            send_id = json.loads(result.stdout)["send_id"]
            assert send_id not in result.stderr
            await cli("message-status", send_id, "--org", "alpha", "--agent", "founder", name="send-status")
            proxy.mode = "corrupt"
            small = venue.org.db.list_thread_scoped_attachments("THR-1")[-1]
            await cli("attachments", "get", "--org", "alpha", "--thread-id", "THR-1", small.attachment_id, "--agent", "founder", "--output", str(target), expected=4, name="corrupt-download")
            assert not target.exists() and not list(root.glob(".happyranch-*"))
            proxy.mode = ""
            for org in ("unset", "off"):
                source.write_bytes(b"x" * (10 * 1024 * 1024 + 1))
                await cli("send", "--org", org, "--thread-id", "THR-1", "--from-file", str(payload), "--attach", str(source), expected=2, name=org + "-large")
                source.write_bytes(b"small synthetic")
                await cli("send", "--org", org, "--thread-id", "THR-1", "--from-file", str(payload), "--attach", str(source), name=org + "-small")
                org_state = venue.state.get_org(org)
                assert org_state.db._conn.execute("SELECT COUNT(*) FROM shared_artifacts").fetchone()[0] == 0
            assert venue.org.db._conn.execute("SELECT COUNT(*) FROM shared_artifacts").fetchone()[0] == 0
            print("HTTP_CASES_PASS no shared fallback; one original request per uncertain send", flush=True)
        finally:
            try:
                if venue.state is not None:
                    counts = {slug: state.db._conn.execute("SELECT COUNT(*) FROM shared_artifacts").fetchone()[0]
                              for slug, state in venue.state.orgs.items()}
                    print("shared_artifact_rows", counts, flush=True)
                    assert all(value == 0 for value in counts.values()), counts
            finally:
                try:
                    await venue.close()
                finally:
                    workers.stop()
                    source.unlink(missing_ok=True)
                    target.unlink(missing_ok=True)
                    print("disposable_daemon_stopped fixtures_deleted", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--http", action="store_true")
    parser.add_argument("--bytes", type=int, default=MAX_BYTES)
    options, remaining = parser.parse_known_args()
    if options.http:
        asyncio.run(http_cases(options.bytes))
    else:
        unittest.main(argv=[sys.argv[0], *remaining], verbosity=2)
