"""Standalone native transport checks; system stdlib, no retired pytest suite."""
from __future__ import annotations

from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import tempfile
import threading
import unittest
import errno
import hashlib
import json
import os
import stat
import socket
import struct
import time
from unittest.mock import patch

from app_scheme import Bundle, LocalDaemon, RemoteDaemon, ORIGIN, SchemeError, route
import app_scheme
import attachment_transfer as attachments


class BundleTests(unittest.TestCase):
    def setUp(self) -> None:
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)
        (self.root / "index.html").write_bytes(b"<html>app</html>")
        (self.root / "assets").mkdir()
        (self.root / "assets/app.js").write_bytes(b"export default 42")
        (self.root / "fonts").mkdir()
        (self.root / "fonts/app.woff2").write_bytes(b"font")
        self.bundle = Bundle(self.root)

    def test_packaged_bytes_mime_and_spa_fallback(self) -> None:
        for path, data, mime in (("/", b"<html>app</html>", "text/html"),
                                 ("/settings/connection", b"<html>app</html>", "text/html"),
                                 ("/assets/app.js", b"export default 42", "text/javascript"),
                                 ("/fonts/app.woff2", b"font", "font/woff2")):
            with self.subTest(path=path):
                self.assertEqual(self.bundle.get(path), (data, mime))
        for path in ("/api", "/api/v2/unknown", "/assets", "/assets/"):
            with self.subTest(path=path), self.assertRaises(SchemeError):
                self.bundle.get(path)

    def test_traversal_origin_and_symlink_escape(self) -> None:
        for uri in (ORIGIN + "/../outside", ORIGIN + "/%2e%2e/outside",
                    ORIGIN + "/%252e%252e/outside", ORIGIN + "/assets/%2f../outside",
                    ORIGIN + "/assets/%5coutside", ORIGIN + "/%00", ORIGIN + "/bad%zz",
                    "happyranch-app://other/", "happyranch-app://app@other/", ORIGIN + "/#x"):
            with self.subTest(uri=uri), self.assertRaises(SchemeError):
                route(uri)
        outside = self.root / "private"
        outside.write_bytes(b"must not be served")
        asset = self.root / "assets/app.js"
        asset.unlink()
        asset.symlink_to(outside)
        with self.assertRaises(SchemeError):
            self.bundle.get("/assets/app.js")
        asset.unlink()
        (self.root / "assets").rmdir()
        (self.root / "assets").symlink_to(self.root)
        with self.assertRaises(SchemeError):
            self.bundle.get("/assets/app.js")
        with self.assertRaises(ValueError):
            Bundle(self.root)

    def test_allowlist_and_delivery_pin(self) -> None:
        (self.root / "added-after-start.txt").write_bytes(b"not admitted")
        self.assertEqual(self.bundle.get("/added-after-start.txt")[0], b"<html>app</html>")
        (self.root / "index.html").write_bytes(b"replaced")
        with self.assertRaises(SchemeError):
            self.bundle.get("/settings")


class LocalTransportTests(unittest.TestCase):
    def setUp(self) -> None:
        self.seen = []
        seen = self.seen
        self.reject = False
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args: object) -> None:
                pass

            def do_GET(self) -> None:
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                seen.append((self.command, self.path, dict(self.headers), body))
                if self.path == "/api/v1/health":
                    data, status = b'{"api_contract":{"current":1,"min_client":1}}', 200
                elif self.path == "/api/v1/auth/bootstrap":
                    data = b'{"token":"synthetic-native-bearer"}'
                    status = 200
                elif self.path == "/api/v1/redirect":
                    data, status = b"", 302
                elif fixture.reject:
                    fixture.reject = False
                    data, status = b"", 401
                else:
                    data, status = body or b'{"ok":true}', 200
                self.send_response(status)
                if status == 302:
                    self.send_header("Location", "/api/v1/must-not-follow")
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_POST = do_PUT = do_GET

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.addCleanup(self.finish)
        self.daemon = LocalDaemon(self.server.server_port)
        self.daemon.bootstrap()

    def finish(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def test_json_and_byte_multipart_native_authority(self) -> None:
        values = [("GET", b"", "application/json"),
                  ("POST", '{"hello":"你好"}'.encode(), "application/json"),
                  ("PUT", b'{"value":2}', "application/json"),
                  ("POST", b'--b\r\nContent-Disposition: form-data; name="file"; filename="x"\r\n\r\n\x00\xff\r\n--b--\r\n',
                   "multipart/form-data; boundary=b")]
        for method, body, content_type in values:
            with self.subTest(method=method, content_type=content_type):
                headers = {"Authorization": "page-bearer", "Cookie": "page-cookie", "Forwarded": "for=elsewhere",
                           "X-Forwarded-For": "elsewhere", "X-HappyRanch-Device-Credential": "page-identity",
                           "X-Tailscale-User": "page-user", "Proxy-Authorization": "page-proxy",
                           "Content-Type": content_type, "Last-Event-ID": "42", "If-Match": "version",
                           "Content-Length": "999999", "Host": "other:1", "Accept-Encoding": "gzip"}
                with closing(self.daemon.connection()) as connection:
                    response = self.daemon.send(connection, method, "/api/v1/echo?q=1", headers, body)
                    self.assertEqual(response.status, 200)
                    self.assertEqual(response.read(), body or b'{"ok":true}')
                actual_method, target, actual_headers, actual_body = self.seen[-1]
                actual_headers = {k.lower(): v for k, v in actual_headers.items()}
                self.assertEqual((actual_method, target, actual_body), (method, "/api/v1/echo?q=1", body))
                self.assertEqual(actual_headers["authorization"], "Bearer synthetic-native-bearer")
                self.assertEqual(actual_headers["content-length"], str(len(body)))
                self.assertEqual(actual_headers["content-type"], content_type)
                self.assertEqual(actual_headers["last-event-id"], "42")
                self.assertEqual(actual_headers["if-match"], "version")
                self.assertEqual(actual_headers["accept-encoding"], "identity")
                self.assertEqual(actual_headers["host"], f"127.0.0.1:{self.server.server_port}")
                self.assertFalse(set(actual_headers) & {"cookie", "forwarded", "x-forwarded-for",
                    "x-happyranch-device-credential", "x-tailscale-user", "proxy-authorization"})
        self.assertEqual(sum(path == "/api/v1/auth/bootstrap" for _, path, _, _ in self.seen), 1)

    def test_reset_and_401_rebootstrap_without_replaying_mutation(self) -> None:
        self.daemon.reset()
        self.assertIsNone(self.daemon._bearer)
        self.daemon.bootstrap()
        self.reject = True
        with closing(self.daemon.connection()) as connection:
            response = self.daemon.send(connection, "POST", "/api/v1/echo", {}, b"mutation")
            self.assertEqual(response.status, 401)
            response.close()
        self.daemon.bootstrap()
        with closing(self.daemon.connection()) as connection:
            response = self.daemon.send(connection, "GET", "/api/v1/echo", {}, b"")
            self.assertEqual(response.status, 200)
            response.read()
        self.assertEqual(sum(path == "/api/v1/auth/bootstrap" for _, path, _, _ in self.seen), 3)
        self.assertEqual(sum(method == "POST" for method, *_ in self.seen), 1)

    def test_redirect_and_non_api_never_forward(self) -> None:
        with closing(self.daemon.connection()) as connection, self.assertRaises(SchemeError) as caught:
            self.daemon.send(connection, "GET", "/api/v1/redirect", {}, b"")
        self.assertEqual((caught.exception.status, caught.exception.code), (502, "upstream_redirect"))
        for target in ("/settings", "//other/api/v1/echo", "/api/v1/auth/bootstrap"):
            count = len(self.seen)
            with closing(self.daemon.connection()) as connection, self.assertRaises(SchemeError):
                self.daemon.send(connection, "GET", target, {}, b"")
            self.assertEqual(len(self.seen), count)
        self.assertNotIn("/api/v1/must-not-follow", [path for _, path, _, _ in self.seen])


class AttachmentTests(unittest.TestCase):
    """Native read/Save boundary, real sockets and inspected destination files."""

    def setUp(self) -> None:
        self.data = b"a" * (attachments.CHUNK + 1)
        self.mode, self.requests = "normal", []
        self.arrived = threading.Event()
        self.release = threading.Event()
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):
                pass

            def do_GET(self):
                try:
                    self.handle_request()
                except (BrokenPipeError, ConnectionResetError):
                    pass

            do_PUT = do_POST = do_GET

            def handle_request(self):
                body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
                fixture.requests.append((self.path, {k.lower(): v for k, v in self.headers.items()}, body))
                if self.path == "/api/v1/health":
                    self.answer(200, b'{"api_contract":{"current":1,"min_client":1}}')
                    return
                if self.path == "/api/v1/auth/bootstrap":
                    self.answer(200, b'{"token":"synthetic-attachment-bearer"}')
                    return
                if self.command == "PUT":
                    self.answer(200, body)
                    return
                if self.path == "/api/v1/ordinary":
                    self.send_response(200)
                    self.send_header("Content-Length", str(128 * 1024 * 1024 + 1))
                    self.end_headers()
                    return
                fixture.arrived.set()
                if fixture.mode == "wait":
                    fixture.release.wait(3)  # Controlled initial-media metadata delay.
                if fixture.mode == "stall":
                    fixture.release.wait(3)
                    return
                if fixture.mode.startswith(("429", "503", "502", "401", "403", "404", "416")):
                    mode = fixture.mode
                    status = int(mode[:3])
                    if mode.endswith("once"):
                        fixture.mode = "normal"
                    code = {429: "attachment_stream_busy", 503: "attachment_reads_busy",
                            502: "attachment_response_too_large"}.get(status, "refused")
                    self.answer(status, json.dumps({"error": code}).encode(), {"Retry-After": "1"})
                    return
                total = len(fixture.data)
                tag = '"sha256-' + hashlib.sha256(fixture.data).hexdigest() + '"'
                if fixture.mode == "weak":
                    tag = "W/" + tag
                if fixture.mode == "changed":
                    tag = '"sha256-' + "f" * 64 + '"'
                if not total:
                    self.answer(200, b"", {"ETag": tag})
                    return
                start, end = map(int, self.headers.get("Range", "bytes=0-0")[6:].split("-"))
                end = min(end, total - 1)
                content = fixture.data[start:end + 1]
                if fixture.mode == "wrongStart":
                    # A self-consistent shorter slice must still be rejected
                    # when it starts one byte after the requested offset.
                    content = fixture.data[start + 1:end + 1]
                self.send_response(200 if fixture.mode == "full200" else 206)
                self.send_header("Content-Length", str(len(content)))
                if fixture.mode != "full200":
                    actual_start = start + 1 if fixture.mode == "wrongStart" else start
                    self.send_header("Content-Range", f"bytes {actual_start}-{end}/{total + (fixture.mode == 'totalChanged')}")
                self.send_header("ETag", tag)
                self.send_header("Connection", "close")
                if fixture.mode.startswith("connector"):
                    # Real connector responses retain upstream Date/Server and
                    # close while adding their own identical close field.
                    self.send_header("Server", "synthetic-upstream")
                    self.send_header("Date", "Fri, 04 Dec 2026 00:00:00 GMT")
                    self.send_header("Connection", "keep-alive" if fixture.mode == "connectorConflict" else "close")
                    if fixture.mode == "connectorLength":
                        self.send_header("Content-Length", str(len(content)))
                    if fixture.mode == "connectorETag":
                        self.send_header("ETag", tag)
                self.end_headers()
                if fixture.mode in ("short", "lost"):
                    content = content[:-1]
                if fixture.mode == "long":
                    content += b"!"
                self.wfile.write(content)
                if fixture.mode == "lost":
                    self.wfile.flush()
                    self.connection.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))

            def answer(self, status, body, headers=None):
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                for key, value in (headers or {}).items():
                    self.send_header(key, value)
                self.end_headers()
                self.wfile.write(body)

        class Server(ThreadingHTTPServer):
            def shutdown_request(self, request):
                self.close_request(request)  # Preserve the lost-mode TCP reset.
        self.server = Server(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=lambda: self.server.serve_forever(poll_interval=0.01))
        self.thread.start()
        self.addCleanup(self.cleanup)
        self.scratch = tempfile.TemporaryDirectory()
        self.addCleanup(self.scratch.cleanup)
        self.destination = str(Path(self.scratch.name) / "saved.bin")
        self.lock = threading.RLock()
        self.current = True

    def cleanup(self):
        self.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(2)

    def target(self, remote=False):
        if not remote:
            return LocalDaemon(self.server.server_port)
        fixture = self
        class Session:
            def dial(self, _deadline, acquire):
                stream = socket.create_connection(("127.0.0.1", fixture.server.server_port), timeout=5)
                if not acquire(stream):
                    stream.close()
                    raise OSError("cancelled")
                return stream
            def release(self, stream):
                stream.close()
            def _credential(self):
                return "synthetic-device-credential"
        return RemoteDaemon(Session(), ready=True)

    def reader(self, remote=False):
        return attachments.RangeReader(self.target(remote), "/api/v1/orgs/test/threads/THR-1/attachments/file",
                                       current=lambda: self.current, owner_lock=self.lock)

    def run_save(self, reader=None, consent=None, progress=lambda *_: None):
        return attachments.save(reader or self.reader(), self.destination, consent,
                                empty=not self.data, progress=progress)

    def assert_clean(self, existing=None):
        entries = list(Path(self.scratch.name).iterdir())
        self.assertEqual([p.name for p in entries], [] if existing is None else ["saved.bin"])
        if existing is not None:
            self.assertEqual(Path(self.destination).read_bytes(), existing)

    def test_header_routes_and_raw_upload_local_remote(self):
        proof = "eyJ2ZXJzaW9uIjoxLCJwcm9vZiI6eyJraW5kIjoiZm91bmRlciJ9fQ"
        body = bytes(range(256)) * (attachments.CHUNK // 256)
        for remote in (False, True):
            target = self.target(remote)
            target.bootstrap()
            for path, method, admitted in (
                ("/api/v1/orgs/test/thread-file-operations/id/check/0", "PUT", True),
                ("/api/v1/orgs/test/thread-file-operations/id/store/3", "PUT", True),
                ("/api/v1/orgs/test/thread-file-capabilities", "GET", True),
                ("/api/v1/orgs/test/threads/THR-1/attachments/file", "GET", True),
                ("/api/v1/orgs/test/threads/THR-1/attachments/file", "POST", False),
                ("/api/v1/echo", "PUT", False),
                ("/api/v1/orgs/test/thread-file-operations/id/store/3/extra", "PUT", False),
                ("/api/v1/orgs/test/thread-file-operations/id/store/-1", "PUT", False),
                ("/api/v1/orgs/test/thread-file-operations/id/check/0", "POST", False)):
                headers = {"X-HappyRanch-File-Proof": proof, "If-Range": '"tag"',
                           "X-HappyRanch-Target": "must-strip", "X-HappyRanch-Request-ID": "must-strip",
                           "Content-Type": "application/octet-stream"}
                with closing(target.connection()) as connection:
                    response = target.send(connection, method, path, headers, body if method == "PUT" else b"")
                    with response:
                        while response.read1(65536):
                            pass
                observed = self.requests[-1][1]
                self.assertEqual(observed.get("x-happyranch-file-proof"), proof if admitted else None)
                self.assertEqual(observed.get("if-range"), '"tag"' if method == "GET" and "/attachments/" in path else None)
                self.assertNotIn("x-happyranch-target", observed)
                self.assertNotIn("x-happyranch-request-id", observed)
                if method == "PUT":
                    self.assertEqual(self.requests[-1][2], body)
        path = "/api/v1/orgs/test/thread-file-operations/id/check/0"
        self.assertNotIn("x-happyranch-file-proof", app_scheme.request_headers(
            {"connection": "x-happyranch-file-proof", "x-happyranch-file-proof": proof}, "PUT", path))
        with self.assertRaises(SchemeError):
            app_scheme.request_headers({"x-happyranch-file-proof": "bad\r\nheader"}, "PUT", path)

    def test_media_reader_expected_identity_on_first_slice(self):
        tag = '"sha256-' + hashlib.sha256(self.data).hexdigest() + '"'
        for remote in (False, True):
            for total, expected_tag, valid in ((len(self.data), tag, True),
                    (len(self.data) - 1, tag, False), (len(self.data), '"sha256-' + "f" * 64 + '"', False)):
                with self.subTest(remote=remote, size=total, valid=valid):
                    reader = attachments.RangeReader(self.target(remote),
                        "/api/v1/orgs/test/threads/THR-1/attachments/file", current=lambda: True,
                        owner_lock=self.lock, expected=(total, expected_tag))
                    self.assertIsNone(reader.etag, "expected identity is not a validated response")
                    if valid:
                        self.assertEqual(reader.read(3, 16), b"a" * 16)
                        self.assertEqual((reader.total, reader.etag), (total, tag))
                    else:
                        with self.assertRaisesRegex(attachments.AttachmentError, "^sourceChanged$"):
                            reader.read(3, 16)
                        self.assertIsNone(reader.etag)
                    self.assertEqual(self.requests[-1][1].get("if-range"), expected_tag)

    def test_random_offsets_if_range_and_exact_slice_boundaries(self):
        for remote in (False, True):
            reader = self.reader(remote)
            self.assertEqual(reader.read(attachments.CHUNK - 1, 2), b"aa")
            self.assertEqual(reader.total, len(self.data))
            self.assertEqual(reader.read(0, 1), b"a")
            self.assertEqual(self.requests[-1][1].get("if-range"), reader.etag)
            self.assertEqual(self.requests[-1][1]["range"], "bytes=0-0")
            for bad in (0, -1, attachments.CHUNK + 1, True):
                with self.assertRaises(attachments.AttachmentError):
                    reader.read(0, bad)

        self._reader_pins_target_before_first_slice_and_between_slices()

    def test_connector_repeated_close_is_attachment_only_and_framing_stays_strict(self):
        self.mode = "connectorClose"
        self.assertEqual(self.reader(remote=True).read(0, 3), b"aaa")
        target = self.target(remote=True)
        target.bootstrap()
        with closing(target.connection()) as connection, self.assertRaisesRegex(Exception, "protocol"):
            target.send(connection, "GET", "/api/v1/orgs/test/threads/THR-1/attachments/file/extra",
                        {"Range": "bytes=0-2"}, b"")
        for mode in ("connectorConflict", "connectorLength", "connectorETag"):
            with self.subTest(mode=mode):
                self.mode = mode
                self.assertEqual(self.run_save(self.reader(remote=True))["result"], "failed")
                self.assert_clean()

    def test_save_empty_and_chunk_plus_minus_one(self):
        for remote in (False, True):
            for size in (0, 1, attachments.CHUNK - 1, attachments.CHUNK, attachments.CHUNK + 1):
                with self.subTest(remote=remote, size=size):
                    self.data = b"a" * size
                    result = self.run_save(self.reader(remote))
                    self.assertEqual(result, {"result": "saved", "code": None, "bytes": size, "total": size})
                    self.assert_clean(self.data)
                    Path(self.destination).unlink()

    def test_invalid_response_never_publishes(self):
        for remote in (False, True):
            for mode in ("weak", "wrongStart", "full200", "short", "long", "lost"):
                with self.subTest(remote=remote, mode=mode):
                    self.mode = mode
                    with self.assertRaises(attachments.AttachmentError):
                        self.reader(remote).read(0)
                    result = self.run_save(self.reader(remote))
                    self.assertEqual(result["result"], "failed")
                    self.assert_clean()

    def test_changed_etag_or_total_never_splices(self):
        for remote in (False, True):
            for mode in ("changed", "totalChanged"):
                self.mode = "normal"
                reader = self.reader(remote)
                reader.read(0, 1)
                self.mode = mode
                with self.assertRaisesRegex(attachments.AttachmentError, "sourceChanged"):
                    reader.read(1, 1)
                # A changed second slice must also leave the user's destination
                # intact after the real Save worker has written its first slice.
                # Keep the second slice away from EOF so a changed total has
                # self-consistent framing and reaches the identity check.
                self.data = b"a" * (3 * attachments.CHUNK)
                self.mode = "normal"
                prior = b"existing destination"
                Path(self.destination).write_bytes(prior)
                def change_source(*_):
                    self.mode = mode
                result = self.run_save(self.reader(remote),
                    attachments.destination_identity(self.destination), change_source)
                self.assertEqual(result["code"], "sourceChanged")
                self.assert_clean(prior)
                Path(self.destination).unlink()

    def test_cancel_enospc_revoke_and_target_retirement_preserve_destination(self):
        prior = b"existing user file"
        Path(self.destination).write_bytes(prior)
        for reason in ("cancelled", "targetChanged", "documentChanged", "appClosed", "revoked"):
            self.mode = "normal"
            reader = self.reader()
            def progress(*_):
                if reason == "revoked":
                    self.mode = "403"
                else:
                    reader.cancel(reason)
            result = self.run_save(reader, attachments.destination_identity(self.destination), progress)
            self.assertNotEqual(result["result"], "saved")
            self.assert_clean(prior)
        # Honest injected disk full at the production OS write boundary.
        self.mode = "normal"
        with patch.object(attachments.os, "write", side_effect=OSError(errno.ENOSPC, "injected ENOSPC")):
            result = self.run_save(consent=attachments.destination_identity(self.destination))
        self.assertEqual(result["code"], "diskFull")
        self.assert_clean(prior)

    def test_existing_destination_requires_unchanged_dialog_consent(self):
        Path(self.destination).write_bytes(b"prior")
        self.assertEqual(self.run_save()["code"], "destinationChanged")
        self.assert_clean(b"prior")
        consent = attachments.destination_identity(self.destination)
        self.assertEqual(self.run_save(consent=consent)["result"], "saved")
        self.assert_clean(self.data)
        self._exchange_preserves_concurrent_destination_and_in_place_edits()

    def test_partial_identity_and_filename_sanitization(self):
        partial = attachments.OwnedPartial(self.destination, None)
        temporary = Path(self.scratch.name) / partial.partial
        temporary.unlink()
        temporary.write_bytes(b"foreign file")
        try:
            partial.close()
        except attachments.AttachmentError as error:
            self.assertEqual(str(error), "cleanupUncertain")
        self.assertTrue(temporary.exists(), "cleanup must retain a foreign replacement inode")
        self.assertEqual(temporary.read_bytes(), b"foreign file")
        temporary.unlink()
        self.assertEqual(attachments.safe_name("../bad\\name\x00\n"), "_bad_name__")
        self.assertLessEqual(len(attachments.safe_name("文" * 200).encode()), 200)
        self._cleanup_moves_before_verifying_ownership()

    def _cleanup_moves_before_verifying_ownership(self):
        partial = attachments.OwnedPartial(self.destination, None)
        root = Path(self.scratch.name)
        temporary = root / partial.partial
        real_unlink = os.unlink
        real_rename = getattr(attachments, "rename_entry", None)
        injected = False
        def replace_source():
            nonlocal injected
            if not injected:
                injected = True
                os.rename(temporary, root / "owned-preserved")
                temporary.write_bytes(b"foreign update")
        def unlink(name, **kwargs):
            if name == partial.partial:
                replace_source()
            return real_unlink(name, **kwargs)
        def rename(directory, source, destination, flags):
            if source == partial.partial:
                replace_source()
            return real_rename(directory, source, destination, flags)
        with patch.object(attachments.os, "unlink", unlink), patch.object(attachments, "rename_entry", rename, create=True):
            try:
                partial.close()
            except attachments.AttachmentError as error:
                self.assertEqual(str(error), "cleanupUncertain")
        self.assertTrue(injected)
        self.assertIn(b"foreign update", [p.read_bytes() for p in root.iterdir()])

    def test_publication_verifies_moved_source(self):
        self.data = b"verified attachment"
        root = Path(self.scratch.name)
        real_stat = os.stat
        real_rename = getattr(attachments, "rename_entry", None)
        replaced = False
        def replace_source(name):
            nonlocal replaced
            if not replaced:
                replaced = True
                os.rename(root / name, root / "owned-preserved")
                (root / name).write_bytes(b"short foreign")
        def old_stat(name, **kwargs):
            info = real_stat(name, **kwargs)
            if real_rename is None and isinstance(name, str) and name.startswith(".happyranch-save-"):
                replace_source(name)
            return info
        def rename(directory, source, destination, flags):
            if destination == "saved.bin":
                replace_source(source)
            return real_rename(directory, source, destination, flags)
        with patch.object(attachments.os, "stat", old_stat), patch.object(attachments, "rename_entry", rename, create=True):
            result = self.run_save()
        self.assertTrue(replaced)
        self.assertNotEqual(result["result"], "saved")
        self.assertIn(b"short foreign", [p.read_bytes() for p in root.iterdir()])
        self.assertFalse(Path(self.destination).exists())

    def _exchange_preserves_concurrent_destination_and_in_place_edits(self):
        root = Path(self.scratch.name)
        for event in ("replace", "inPlace", "replaceAgain"):
            with self.subTest(event=event), tempfile.TemporaryDirectory(dir=root) as case:
                self.destination = str(Path(case) / "saved.bin")
                destination = Path(self.destination)
                destination.write_bytes(b"consented")
                consent = attachments.destination_identity(self.destination)
                real_replace = os.replace
                real_rename = getattr(attachments, "rename_entry", None)
                swaps = 0
                def change():
                    if event == "inPlace":
                        destination.write_bytes(b"unconsented in-place edit")
                    else:
                        update = Path(case) / "update"
                        update.write_bytes(b"unconsented replacement")
                        real_replace(update, destination)
                def replace(source, target, **kwargs):
                    change()
                    return real_replace(source, target, **kwargs)
                def rename(directory, source, target, flags):
                    nonlocal swaps
                    if target == "saved.bin" and flags == 2:
                        swaps += 1
                        if swaps == 1:
                            change()
                        elif event == "replaceAgain":
                            update = Path(case) / "third"
                            update.write_bytes(b"second unconsented replacement")
                            real_replace(update, destination)
                    return real_rename(directory, source, target, flags)
                with patch.object(attachments.os, "replace", replace), patch.object(attachments, "rename_entry", rename, create=True):
                    result = self.run_save(consent=consent)
                self.assertNotEqual(result["result"], "saved")
                expected = b"unconsented in-place edit" if event == "inPlace" else b"unconsented replacement"
                self.assertEqual(destination.read_bytes(), expected)
                if event == "replaceAgain":
                    self.assertEqual(result["code"], "saveUncertain")
                    self.assertIn(b"second unconsented replacement", [p.read_bytes() for p in Path(case).iterdir()])
                else:
                    self.assertEqual(result["code"], "destinationChanged")

    def test_unsupported_rename_refuses_before_network(self):
        cdll = attachments.ctypes.CDLL
        for unsupported in (1, 2):
            with self.subTest(unsupported=unsupported), tempfile.TemporaryDirectory(dir=self.scratch.name) as case:
                self.destination = str(Path(case) / "saved.bin")
                actual = cdll(None, use_errno=True).renameat2
                actual.argtypes = [attachments.ctypes.c_int, attachments.ctypes.c_char_p,
                    attachments.ctypes.c_int, attachments.ctypes.c_char_p, attachments.ctypes.c_uint]
                actual.restype = attachments.ctypes.c_int
                class Unsupported:
                    def __init__(self):
                        def rename(*args):
                            if args[-1] == unsupported:
                                attachments.ctypes.set_errno(errno.EOPNOTSUPP)
                                return -1
                            return actual(*args)
                        self.renameat2 = rename
                with patch.object(attachments.ctypes, "CDLL", lambda *a, **k: Unsupported()):
                    result = self.run_save()
                self.assertEqual(result["code"], "filesystemUnsupported")
                self.assertEqual(self.requests, [])
                self.assertFalse(Path(self.destination).exists())
                entries = list(Path(case).iterdir())
                self.assertEqual(len(entries), 3 if unsupported == 1 else 0)
                self.assertTrue(all(p.stat().st_size == 0 for p in entries))

    def test_post_swap_errors_never_claim_saved_or_delete_foreign_files(self):
        self.data = b"verified attachment"
        root = Path(self.scratch.name)
        for event in ("directorySync", "finalReplacement", "displacedReplacement", "finalEdit", "finalTruncate"):
            with self.subTest(event=event), tempfile.TemporaryDirectory(dir=root) as case:
                self.destination = str(Path(case) / "saved.bin")
                destination = Path(self.destination)
                destination.write_bytes(b"consented")
                consent = attachments.destination_identity(self.destination)
                fsync, rename = os.fsync, getattr(attachments, "rename_entry", None)
                exchanged = False
                def move(directory, source, target, flags):
                    nonlocal exchanged
                    if exchanged and flags == 1 and event == "displacedReplacement":
                        (Path(case) / source).write_bytes(b"new user edit")
                    result = rename(directory, source, target, flags)
                    if flags == 2 and target == "saved.bin":
                        exchanged = True
                    return result
                def sync(fd):
                    if stat.S_ISDIR(os.fstat(fd).st_mode) and destination.read_bytes() == self.data:
                        if event == "directorySync":
                            raise OSError(errno.EIO, "injected directory fsync")
                        if event in ("finalEdit", "finalTruncate"):
                            destination.write_bytes(b"edited" if event == "finalEdit" else b"")
                        if event == "finalReplacement":
                            replacement = Path(case) / "replacement"
                            replacement.write_bytes(b"new final file")
                            os.replace(replacement, destination)
                    return fsync(fd)
                with patch.object(attachments.os, "fsync", sync), patch.object(attachments, "rename_entry", move, create=True):
                    result = self.run_save(consent=consent)
                self.assertNotEqual(result["result"], "saved")
                self.assertEqual(result["code"], "cleanupUncertain" if event == "displacedReplacement" else "saveUncertain")
                expected = {"finalReplacement": b"new final file", "finalEdit": b"edited", "finalTruncate": b""}
                self.assertEqual(destination.read_bytes(), expected.get(event, self.data))
                if event == "displacedReplacement":
                    self.assertIn(b"new user edit", [p.read_bytes() for p in Path(case).iterdir()])

    def test_completed_file_edits_survive_publication_rollback_and_cleanup(self):
        self.data = b"verified attachment"
        for event in ("beforeSwap", "afterSwap", "displacedCleanup", "rollback", "rollbackCleanup", "fileSync",
                      "betweenChecks", "freeBetweenChecks"):
            with self.subTest(event=event), tempfile.TemporaryDirectory(dir=self.scratch.name) as case:
                destination = Path(case) / "saved.bin"
                self.destination = str(destination)
                destination.write_bytes(b"consented")
                consent = attachments.destination_identity(self.destination)
                rename, fsync, ours = attachments.rename_entry, os.fsync, attachments.OwnedPartial.ours
                if event == "freeBetweenChecks":
                    destination.unlink()
                    consent = None
                swaps, edited = 0, False
                def edit(path):
                    nonlocal edited
                    edited = True
                    path.write_bytes(b"someone edited our completed inode")
                def move(directory, source, target, flags):
                    nonlocal swaps
                    if target == "saved.bin" and flags == 2:
                        swaps += 1
                        if swaps == 1 and event in ("rollback", "rollbackCleanup"):
                            destination.write_bytes(b"new unconsented destination")
                        if swaps == 2 and event == "rollback":
                            edit(destination)
                    if swaps == 1 and flags == 1 and event == "displacedCleanup":
                        edit(destination)
                    if swaps == 2 and flags == 1 and event == "rollbackCleanup":
                        edit(Path(case) / source)
                    result = rename(directory, source, target, flags)
                    if swaps == 1 and target == "saved.bin" and flags == 2 and event == "afterSwap":
                        edit(destination)
                    return result
                def sync(fd):
                    if stat.S_ISREG(os.fstat(fd).st_mode) and event in ("beforeSwap", "fileSync") and not edited:
                        partial = next(Path(case).glob(".happyranch-save-*.part"))
                        edit(partial)
                        if event == "fileSync":
                            raise OSError(errno.EIO, "injected fsync failure after edit")
                    return fsync(fd)
                def check(partial, name):
                    if name == "saved.bin" and event in ("betweenChecks", "freeBetweenChecks") and not edited:
                        edit(destination)
                    return ours(partial, name)
                with patch.object(attachments, "rename_entry", move), patch.object(attachments.os, "fsync", sync), \
                        patch.object(attachments.OwnedPartial, "ours", check):
                    result = self.run_save(consent=consent)
                self.assertTrue(edited)
                self.assertEqual(result["code"], "saveUncertain")
                entries = [p.read_bytes() for p in Path(case).iterdir()]
                self.assertIn(b"someone edited our completed inode", entries)
                if event in ("betweenChecks", "freeBetweenChecks"):
                    self.assertEqual(destination.read_bytes(), b"someone edited our completed inode", "leave detected final edits in place")
                if event in ("afterSwap", "displacedCleanup", "betweenChecks"):
                    self.assertIn(b"consented", entries, "keep both files when final edit precedes disposal")
                if event in ("rollback", "rollbackCleanup"):
                    self.assertIn(b"new unconsented destination", entries)

    def test_save_follows_symlinked_chosen_folder(self):
        root = Path(self.scratch.name)
        chosen = root / "Downloads"
        actual = root / "actual-folder"
        actual.mkdir()
        chosen.symlink_to(actual, target_is_directory=True)
        self.destination = str(chosen / "saved.bin")
        result = self.run_save()
        self.assertEqual(result["result"], "saved")
        self.assertEqual((actual / "saved.bin").read_bytes(), self.data)

    def _reader_pins_target_before_first_slice_and_between_slices(self):
        for remote in (False, True):
            for after_first in (False, True):
                for change in ("reset", "endpoint"):
                    with self.subTest(remote=remote, after_first=after_first, change=change):
                        reader = self.reader(remote)
                        if after_first:
                            reader.read(0, 1)
                        before = len(self.requests)
                        if change == "reset":
                            reader.target.reset()
                        elif remote:
                            reader.target.session = self.target(True).session
                        else:
                            reader.target.port = self.server.server_port + 1
                        with self.assertRaisesRegex(attachments.AttachmentError, "targetChanged"):
                            reader.read(1 if after_first else 0, 1)
                        self.assertEqual(len(self.requests), before)

    def test_publish_cancel_ordering_and_directory_io(self):
        self.data = b"verified attachment"
        real_fsync = os.fsync
        for after_publish in (False, True):
            with self.subTest(after_publish=after_publish):
                reader = self.reader()
                entered, release = threading.Event(), threading.Event()
                results = []
                def fsync(fd):
                    if stat.S_ISDIR(os.fstat(fd).st_mode) and after_publish and Path(self.destination).exists():
                        entered.set()
                        self.assertTrue(release.wait(2))
                    elif not stat.S_ISDIR(os.fstat(fd).st_mode) and not after_publish:
                        reader.cancel()
                    return real_fsync(fd)
                with patch.object(attachments.os, "fsync", fsync):
                    worker = threading.Thread(target=lambda: results.append(self.run_save(reader)))
                    worker.start()
                    try:
                        if after_publish:
                            self.assertTrue(entered.wait(2))
                            cancelled = threading.Event()
                            cancel = threading.Thread(target=lambda: (reader.cancel(), cancelled.set()))
                            cancel.start()
                            try:
                                self.assertTrue(cancelled.wait(.2), "cancel must not wait for directory I/O")
                            finally:
                                release.set()
                                cancel.join(2)
                    finally:
                        release.set()
                        worker.join(3)
                self.assertFalse(worker.is_alive())
                self.assertEqual(results[0]["result"], "saved" if after_publish else "cancelled")
                self.assert_clean(self.data if after_publish else None)
                if after_publish:
                    Path(self.destination).unlink()

    def test_busy_retry_deadline_covers_headers_and_body(self):
        base = self.server.RequestHandlerClass
        for remote in (False, True):
            for stage in ("headers", "body"):
                with self.subTest(remote=remote, stage=stage):
                    self.data, self.mode = b"x", "429once"
                    done, release = threading.Event(), threading.Event()
                    class Handler(base):
                        def handle_request(inner):
                            if "/attachments/" not in inner.path or self.mode == "429once":
                                return super().handle_request()
                            try:
                                if stage == "headers":
                                    release.wait(.5)
                                    return super().handle_request()
                                inner.send_response(206)
                                inner.send_header("Content-Length", "1")
                                inner.send_header("Content-Range", "bytes 0-0/1")
                                inner.send_header("ETag", '\"sha256-' + hashlib.sha256(b"x").hexdigest() + '\"')
                                inner.end_headers()
                                release.wait(.5)
                                inner.wfile.write(b"x")
                            finally:
                                done.set()
                    self.server.RequestHandlerClass = Handler
                    try:
                        with patch.object(attachments, "BUSY_SECONDS", 1.2):
                            with self.assertRaisesRegex(attachments.AttachmentError, "busy"):
                                self.reader(remote).read(0, 1)
                    finally:
                        release.set()
                        self.assertTrue(done.wait(1))
        self.server.RequestHandlerClass = base

    def test_first_attempt_deadline_and_cancel_cover_bootstrap_and_connect(self):
        for stage in ("bootstrap", "connect"):
            for cancel in (False, True):
                with self.subTest(stage=stage, cancel=cancel):
                    reader = self.reader()
                    reader.target.bootstrap()
                    entered, release = threading.Event(), threading.Event()
                    errors = []
                    connection = reader.target.connection
                    def delayed_connection():
                        result = connection()
                        connect = result.connect
                        def delayed_connect():
                            entered.set()
                            release.wait(1)
                            return connect()
                        result.connect = delayed_connect
                        return result
                    def read():
                        try:
                            reader.read(0, 1)
                        except attachments.AttachmentError as error:
                            errors.append(str(error))
                    before = len(self.requests)
                    if stage == "bootstrap":
                        reader.target._lock.acquire()
                    with patch.object(attachments, "HEADER_TIMEOUT", .12), patch.object(reader.target, "connection", delayed_connection):
                        worker = threading.Thread(target=read)
                        worker.start()
                        try:
                            if stage == "connect":
                                self.assertTrue(entered.wait(1))
                            if cancel:
                                reader.cancel()
                            time.sleep(.18)
                        finally:
                            release.set()
                            if stage == "bootstrap":
                                reader.target._lock.release()
                            worker.join(2)
                    self.assertFalse(worker.is_alive())
                    self.assertEqual(errors, ["cancelled" if cancel else "connectionLost"])
                    self.assertEqual(len(self.requests), before)

    def _busy_deadline_covers_contended_admission(self):
        self.data, self.mode = b"x", "429once"
        reader = self.reader()
        reader.target.bootstrap()
        before = len(self.requests)
        base = self.server.RequestHandlerClass
        holding = threading.Event()
        workers = []
        class Handler(base):
            def handle_request(inner):
                if "/attachments/" in inner.path and self.mode == "429once":
                    def hold():
                        with reader.target._lock:
                            holding.set()
                            time.sleep(1.5)
                    worker = threading.Thread(target=hold)
                    workers.append(worker)
                    worker.start()
                    self.assertTrue(holding.wait(1))
                return super().handle_request()
        self.server.RequestHandlerClass = Handler
        try:
            with patch.object(attachments, "BUSY_SECONDS", 1.2):
                with self.assertRaisesRegex(attachments.AttachmentError, "busy"):
                    reader.read(0, 1)
            self.assertEqual(len([p for p, _, _ in self.requests[before:] if "/attachments/" in p]), 1)
        finally:
            for worker in workers:
                worker.join(2)

    def test_busy_retry_bounds_and_connection_unsuitable(self):
        for remote in (False, True):
            for mode in ("429once", "503once", "429", "503", "502", "401", "403", "404", "416"):
                with self.subTest(remote=remote, mode=mode):
                    self.mode = mode
                    before = len(self.requests)
                    began = time.monotonic()
                    result = self.run_save(self.reader(remote))
                    count = len([r for r in self.requests[before:] if "/attachments/" in r[0]])
                    if mode.endswith("once"):
                        self.assertEqual(result["result"], "saved")
                        Path(self.destination).unlink()
                        self.assertEqual(count, 3)
                    else:
                        self.assertEqual(result["code"], {"429": "busy", "503": "busy", "502": "connectionUnsuitable",
                            "401": "authenticationRequired", "403": "accessDenied", "404": "notFound", "416": "rangeNotSatisfiable"}[mode])
                        self.assertEqual(count, 4 if mode in ("429", "503") else 1)
                        self.assert_clean()
                    self.assertLess(time.monotonic() - began, 15)

        self._busy_deadline_covers_contended_admission()

    def test_four_process_wide_read_slots_and_cancel_stalled_headers(self):
        self.mode = "stall"
        readers = [self.reader(i % 2 == 1) for i in range(5)]
        workers, errors = [], []
        def work(reader):
            try:
                reader.read(0, 1)
            except attachments.AttachmentError as error:
                errors.append(str(error))
        try:
            for reader in readers[:4]:
                worker = threading.Thread(target=work, args=(reader,))
                workers.append(worker)
                worker.start()
            until = time.monotonic() + 2
            while len([r for r in self.requests if "/attachments/" in r[0]]) < 4 and time.monotonic() < until:
                time.sleep(0.01)
            self.assertEqual(len([r for r in self.requests if "/attachments/" in r[0]]), 4)
            fifth = threading.Thread(target=work, args=(readers[4],))
            workers.append(fifth)
            fifth.start()
            fifth.join(0.5)
            self.assertFalse(fifth.is_alive(), "fifth read must refuse without dialing")
            self.assertEqual(errors, ["busy"])
            self.assertEqual(len([r for r in self.requests if "/attachments/" in r[0]]), 4)
        finally:
            began = time.monotonic()
            for reader in readers:
                reader.cancel()
            for worker in workers:
                worker.join(1)
        for worker in workers:
            self.assertFalse(worker.is_alive())
        self.assertLess(time.monotonic() - began, 1)
        self.assertEqual(errors.count("busy"), 1)
        self.assertEqual(errors.count("cancelled"), 4)

    def test_ordinary_remote_response_cap_stays_128_mib(self):
        target = self.target(True)
        target.bootstrap()
        with closing(target.connection()) as connection, self.assertRaises(app_scheme.RemoteError):
            target.send(connection, "GET", "/api/v1/ordinary", {}, b"")


if __name__ == "__main__":
    unittest.main()
