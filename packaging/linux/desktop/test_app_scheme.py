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

    def test_partial_identity_and_filename_sanitization(self):
        partial = attachments.OwnedPartial(self.destination, None)
        temporary = Path(self.scratch.name) / partial.partial
        temporary.unlink()
        temporary.write_bytes(b"foreign file")
        partial.close()
        self.assertTrue(temporary.exists(), "cleanup must retain a foreign replacement inode")
        self.assertEqual(temporary.read_bytes(), b"foreign file")
        temporary.unlink()
        self.assertEqual(attachments.safe_name("../bad\\name\x00\n"), "_bad_name__")
        self.assertLessEqual(len(attachments.safe_name("文" * 200).encode()), 200)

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
