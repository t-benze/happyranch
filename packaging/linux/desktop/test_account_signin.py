"""Accepted C01-C13 contracts in the existing direct desktop unittest venue."""
from __future__ import annotations

import base64
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace as NS
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
import account_signin as protocol

store = protocol._store
START = "nsi_" + "a" * 26
CODE = base64.urlsafe_b64encode(b"c" * 32).decode().rstrip("=")


def tuple_json(generation: int = 1) -> dict:
    anchor = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=1)
    def stamp(delta: timedelta) -> str:
        return (anchor + delta).isoformat().replace("+00:00", "Z")
    secret = base64.urlsafe_b64encode(bytes([generation]) * 32).decode().rstrip("=")
    refresh = base64.urlsafe_b64encode(bytes([generation + 64]) * 32).decode().rstrip("=")
    return dict(status="signed_in" if generation == 1 else "refreshed", generation=generation,
        refresh_generation=generation, session_id="sess_" + "a" * 26, family_id="rfam_" + "e" * 26,
        access_token=f"hrna1.sess_{'a' * 26}.{generation}.{secret}",
        refresh_token=f"hrnr1.rfam_{'e' * 26}.{generation}.{refresh}", kind="native", assurance="email_control",
        authenticated_at=stamp(timedelta()), last_user_activity_at=stamp(timedelta()),
        access_expires_at=stamp(timedelta(minutes=15)), idle_expires_at=stamp(timedelta(days=7)),
        absolute_expires_at=stamp(timedelta(days=30)))


class Item:
    def __init__(self, collection: object, attrs: dict, raw: str) -> None:
        self.collection, self.attrs, self.raw = collection, attrs, raw

    def get_attributes(self) -> dict:
        return dict(self.attrs)

    def get_locked(self) -> bool:
        return False

    def load_secret_sync(self, _cancel: object) -> bool:
        return True

    def get_secret(self) -> object:
        return NS(get_text=lambda: self.raw)

    def delete_sync(self, _cancel: object) -> bool:
        if self.collection.mode != "delete-lies":
            self.collection.items.remove(self)
        return True


class FakeSecret:
    """GI condition fixture only: all binding, decode and readback is production."""
    def __init__(self) -> None:
        self.items, self.calls, self.mode = [], [], "ok"
        self.ServiceFlags, self.CollectionFlags = NS(OPEN_SESSION=2), NS(LOAD_ITEMS=2)
        self.SchemaFlags, self.SchemaAttributeType = NS(NONE=0), NS(STRING=0)
        self.SearchFlags, self.ItemCreateFlags = NS(ALL=2, UNLOCK=4), NS(REPLACE=1)
        self.Service = NS(get_sync=self.service)
        self.Collection = NS(for_alias_sync=self.alias)
        self.Schema = NS(new=lambda name, *_: name)
        self.Value = NS(new=lambda raw, *_: raw)
        self.Item = NS(create_sync=self.create)
        self.Service.unlock_sync = lambda *_: self.forbidden("unlock")
        self.Collection.create_sync = lambda *_: self.forbidden("create-collection")

    def forbidden(self, name: str) -> None:
        self.calls.append(name)
        raise OSError("synthetic forbidden custody request")

    def service(self, *_args: object) -> object:
        self.calls.append("service")
        if self.mode == "unavailable":
            raise OSError("synthetic provider diagnostic")
        return self

    def alias(self, _service: object, name: str, *_args: object) -> object:
        self.calls.append(name)
        return self

    def get_object_path(self) -> str:
        return "/other" if self.mode == "alternate" else store.LOGIN

    def get_locked(self) -> bool:
        return self.mode == "locked"

    def search_sync(self, _schema: object, attrs: dict, *_args: object) -> list:
        if _args[0] & self.SearchFlags.UNLOCK:
            self.forbidden("unlock")
        return [i for i in self.items if all(i.attrs.get(k) == v for k, v in attrs.items())]

    def create(self, _collection: object, schema: str, attrs: dict, _label: str,
               raw: str, _flags: object, _cancel: object) -> object:
        self.calls.append("write")
        if self.mode == "denied":
            raise OSError("synthetic provider diagnostic")
        attrs = {"xdg:schema": schema, **attrs}
        self.items[:] = [i for i in self.items if i.attrs != attrs]
        item = Item(self, attrs, "{}" if self.mode == "bad-readback" else raw)
        self.items.append(item)
        return item


class AccountTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fake, self.launched, self.requests = FakeSecret(), [], []
        gio = NS(Cancellable=lambda: NS(cancel=lambda: None),
                 AppInfo=NS(launch_default_for_uri=lambda uri, _ctx: self.launched.append(uri) or True))
        self.gi = patch.dict("sys.modules", {"gi": NS(require_version=lambda *_: None),
                                            "gi.repository": NS(Secret=self.fake, Gio=gio)})
        self.gi.start()
        self.addCleanup(self.gi.stop)
        self.start_override, self.responses, self.bound = {}, {}, False
        self.initial, self.successor = tuple_json(), tuple_json(2)
        for name in protocol.TIMES:
            self.successor[name] = self.initial[name]
        outer = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args: object) -> None:
                pass

            def respond(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"null")
                outer.requests.append((self.command, self.path, dict(self.headers), body))
                if self.path in outer.responses:
                    result = outer.responses[self.path]
                    status, value = result(body) if callable(result) else result
                elif self.path == "/auth/native/start":
                    address = urlsplit(body["callback"])
                    with socket.socket() as probe:
                        try:
                            probe.bind((address.hostname, address.port))
                        except OSError:
                            outer.bound = True
                    status, value = 201, dict(status="started", start_id=START,
                        browser_url=outer.origin + "/signin/native/" + START,
                        expires_at=(datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat().replace("+00:00", "Z"))
                    value.update(outer.start_override)
                elif self.path == "/auth/native/exchange":
                    status, value = 200, outer.initial
                elif self.path == "/auth/native/refresh":
                    status, value = 200, outer.successor
                elif self.path == "/auth/native/logout":
                    status, value = 204, None
                else:
                    status, value = 200, {"sessions": []}
                raw = value if isinstance(value, bytes) else json.dumps(value).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                if status == 302:
                    self.send_header("Location", "https://other.invalid/credential-target")
                self.send_header("Content-Length", str(len(raw) if status != 204 else 0))
                self.end_headers()
                if status != 204:
                    self.wfile.write(raw)
            do_POST = do_GET = respond
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.origin = f"http://127.0.0.1:{self.server.server_port}"
        self.server_thread = threading.Thread(target=lambda: self.server.serve_forever(poll_interval=0.01))
        self.server_thread.start()
        self.account = protocol.Account(environment="development", origin=self.origin)

    def tearDown(self) -> None:
        self.account.close()
        self.server.shutdown()
        self.server.server_close()
        self.server_thread.join(2)

    def wait(self, predicate: object) -> None:
        deadline = time.monotonic() + 3
        while not predicate() and time.monotonic() < deadline:
            time.sleep(0.005)
        self.assertTrue(predicate(), "expected account transition did not complete")

    def callback(self, query: str | None = None, path: str = protocol.CALLBACK_PATH,
                 method: str = "GET", attempt: object = None) -> tuple[int, dict, bytes]:
        attempt = attempt or self.account.attempt
        conn = http.client.HTTPConnection("127.0.0.1", attempt.server.server_port, timeout=2)
        try:
            conn.request(method, path + "?" + (query if query is not None else f"code={CODE}&state={attempt.state}"))
            response = conn.getresponse()
            return response.status, dict(response.headers), response.read()
        finally:
            conn.close()

    def sign_in(self) -> None:
        self.account.start()
        self.assertEqual(self.callback()[0], 200)
        self.wait(lambda: self.account.snapshot()["state"] == "signed_in")

    def count(self, path: str) -> int:
        return sum(r[1] == "/auth/native/" + path for r in self.requests)

    def test_c01_start_vectors_binding_labels_and_fixed_profile(self) -> None:
        with patch.object(protocol.secrets, "token_bytes", side_effect=[bytes(range(32)), bytes([255]) * 32]):
            self.account.start("")
        body = self.requests[-1][3]
        self.assertTrue(self.bound)
        self.assertEqual(set(body), {"challenge_method", "challenge", "state", "installation_key", "label", "platform", "callback"})
        self.assertEqual(body["challenge"], "6oZqdX5MOLq_qBJ8vppAnT4fk6AP8UiP9zX8-Rev_9A")
        self.assertEqual(self.account.attempt.verifier, "AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8")
        self.assertNotEqual(body["state"], self.account.attempt.verifier)
        self.assertEqual(body["state"], "__________________________________________8")
        self.assertEqual(body["callback"], self.account.attempt.callback)
        self.assertEqual((body["platform"], body["challenge_method"], body["label"]), ("linux", "S256", ""))
        self.assertEqual(self.requests[-1][2]["Content-Type"], "application/json")
        port = self.account.attempt.server.server_port
        self.assertGreater(port, 0)
        self.account.start("界" * 42 + "ab")
        for label in ("界" * 43, "x\n", "x\x7f"):
            with self.assertRaises(protocol.AccountError):
                self.account.start(label)
        with patch.dict(os.environ, HAPPYRANCH_AUTH_ORIGIN="http://invalid", HAPPYRANCH_ENV="production"):
            ordinary = protocol.Account()
            self.assertEqual((ordinary.environment, ordinary.origin), ("test", "https://test.happyranch.ai"))
            ordinary.close()

    def test_c02_browser_confinement_and_start_metadata(self) -> None:
        url = self.origin + "/signin/native/" + START
        overrides = [{"browser_url": url + suffix} for suffix in ("?x=1", "#x", "/")]
        overrides += [{"browser_url": self.origin + "/signin/native/nsi_" + "e" * 26},
                      {"browser_url": "https://other.invalid/signin/native/" + START},
                      {"browser_url": self.origin.replace("127.0.0.1", "localhost") + "/signin/native/" + START},
                      {"start_id": "nsi_" + "b" * 26}, {"status": "other"}, {"expires_at": "bad"},
                      {"expires_at": "2020-01-01T00:00:00Z"}]
        for index, override in enumerate(overrides):
            with self.subTest(index=index):
                self.start_override = override
                self.account.start()
                self.assertEqual(self.launched, [])
                self.assertEqual(self.account.snapshot()["state"], "protocol")
        self.start_override = {}
        self.account.start()
        self.assertEqual(self.launched, [url])
        self.responses["/auth/native/start"] = (401, {"error": "credential_unavailable"})
        self.account.start()
        self.assertEqual(self.account.snapshot()["state"], "sign_in_again")

    def test_c03_callback_rejections_do_not_consume_and_headers_are_neutral(self) -> None:
        for kind in ("path", "method", "extra", "duplicate", "state", "short", "long", "padded", "encoding"):
            with self.subTest(kind=kind):
                self.account.start()
                attempt = self.account.attempt
                query, path, method = f"code={CODE}&state={attempt.state}", protocol.CALLBACK_PATH, "GET"
                if kind == "path": path += "/"
                if kind == "method": method = "POST"
                if kind == "extra": query += "&extra=x"
                if kind == "duplicate": query += "&code=" + CODE
                if kind == "state": query = "code=" + CODE + "&state=" + "a" * 43
                if kind == "short": query = query.replace(CODE, CODE[:-1])
                if kind == "long": query = query.replace(CODE, CODE + "A")
                if kind == "padded": query = query.replace(CODE, CODE + "=")
                if kind == "encoding": path = "/happyranch/signin/%63allback"
                status, headers, raw = self.callback(query, path, method)
                self.assertEqual(status, 400)
                self.assertEqual(headers["Cache-Control"], "no-store")
                self.assertEqual(headers["Referrer-Policy"], "no-referrer")
                self.assertNotIn(CODE.encode(), raw)
                self.assertFalse(attempt.consumed)
                self.assertEqual(self.callback()[0], 200)
                self.wait(lambda: self.account.snapshot()["state"] == "signed_in")
        self.assertEqual(self.count("exchange"), 9)

    def test_c04_exact_frame_signature_closed_exchange_and_transport(self) -> None:
        self.sign_in()
        start, exchange = self.requests[0][3], self.requests[1][3]
        self.assertEqual(set(exchange), {"start_id", "code", "verifier", "state", "signature"})
        frame = (f"HappyRanch.NativeExchange.v1\ndevelopment\n{self.origin}\nPOST\n/auth/native/exchange\n"
                 f"{START}\n{CODE}\n{exchange['verifier']}\n{start['state']}\n{start['callback']}\n{start['installation_key']}\n").encode()
        key = Ed25519PublicKey.from_public_bytes(base64.urlsafe_b64decode(start["installation_key"] + "="))
        try:
            key.verify(base64.urlsafe_b64decode(exchange["signature"] + "=="), frame)
        except InvalidSignature:
            self.fail("signature did not verify against the independently specified LF frame")
        self.assertTrue(self.account.recheck())
        self.account.sign_out()
        for method, path, headers, body in self.requests:
            self.assertFalse(any(k.lower() in ("cookie", "origin") for k in headers))
            if path.endswith(("sessions", "logout")):
                self.assertEqual(sum(k.lower() == "authorization" for k in headers), 1)
            else:
                self.assertNotIn("Authorization", headers)

    def test_c05_late_exchange_cancel_supersession_and_lost_output(self) -> None:
        arrived, release = threading.Event(), threading.Event()
        def exchange(_body: dict) -> tuple:
            arrived.set()
            release.wait(3)
            return 200, self.initial
        self.responses["/auth/native/exchange"] = exchange
        self.account.start()
        self.callback()
        self.assertTrue(arrived.wait(2))
        with socket.socket() as probe:
            with self.assertRaises(OSError):
                probe.bind(("127.0.0.1", self.account.attempt.server.server_port))
        self.account.cancel()
        self.account.start()
        newer = self.account.attempt
        release.set()
        for worker in self.account.threads:
            if worker is not threading.current_thread() and worker is not self.account.threads[-1]:
                worker.join(0.2)
        self.assertIs(self.account.attempt, newer)
        self.assertTrue(self.account.store.load()["session"] is None, "expected absent account value")
        self.responses["/auth/native/exchange"] = (200, b"{")
        self.callback()
        self.wait(lambda: self.account.snapshot()["state"] == "unavailable")
        count = self.count("exchange")
        self.account.retry()
        self.assertEqual(self.count("exchange"), count)
        self.assertEqual(self.account.snapshot()["state"], "waiting")

    def test_c05_cancel_while_start_is_blocked(self) -> None:
        arrived, release = threading.Event(), threading.Event()
        def start(_body: dict) -> tuple:
            arrived.set()
            release.wait(3)
            return 201, dict(status="started", start_id=START,
                browser_url=self.origin + "/signin/native/" + START,
                expires_at=(datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat().replace("+00:00", "Z"))
        self.responses["/auth/native/start"] = start
        worker = threading.Thread(target=self.account.start)
        worker.start()
        self.assertTrue(arrived.wait(2))
        self.account.cancel()
        release.set()
        worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertEqual(self.launched, [])
        self.assertEqual(self.account.snapshot()["state"], "signed_out")
        self.responses.clear()
        self.account.start()
        self.account.cancel()
        self.assertEqual(self.account.snapshot()["state"], "signed_out")
        self.assertTrue(self.account.store.load()["session"] is None)

    def test_c06_serial_refresh_delayed_401_and_durable_successor(self) -> None:
        self.sign_in()
        old = deepcopy(self.account.record["session"])
        arrived, release = threading.Event(), threading.Event()
        save = self.account.store.save
        def held_save(value: dict) -> None:
            arrived.set()
            release.wait(3)
            save(value)
        workers = [threading.Thread(target=self.account._refresh, args=(old,)) for _ in range(6)]
        with patch.object(self.account.store, "save", side_effect=held_save):
            for worker in workers: worker.start()
            self.assertTrue(arrived.wait(2))
            self.assertTrue(all(worker.is_alive() for worker in workers), "waiters escaped before save/readback")
            self.assertEqual(self.account.store.load()["session"]["generation"], 1)
            release.set()
            for worker in workers: worker.join(3)
        self.assertFalse(any(worker.is_alive() for worker in workers))
        self.assertEqual(self.count("refresh"), 1)
        self.account._refresh(old)
        self.assertEqual(self.count("refresh"), 1)
        fresh = store.AccountStore("development", self.origin).load()["session"]
        self.assertEqual((fresh["generation"], fresh["refresh_generation"]), (2, 2))
        self.assertTrue(fresh == self.successor)
        self.sign_in()
        self.close_during_refresh(ambiguous=False)

    def close_during_refresh(self, *, ambiguous: bool, response: bytes = b"{") -> None:
        """C06/C08: issued rotation settles before close and saved restart."""
        account = self.account
        anchor = datetime.now(timezone.utc).replace(microsecond=0) - timedelta(minutes=16)
        previous = account.record["session"]
        for field, delta in (("authenticated_at", timedelta()), ("last_user_activity_at", timedelta()),
                             ("access_expires_at", timedelta(minutes=15)),
                             ("idle_expires_at", timedelta(days=7)), ("absolute_expires_at", timedelta(days=30))):
            previous[field] = (anchor + delta).isoformat().replace("+00:00", "Z")
            self.successor[field] = previous[field]
        self.successor["access_expires_at"] = (datetime.now(timezone.utc) + timedelta(minutes=14)).isoformat().replace("+00:00", "Z")
        account.store.save(account.record)
        key = account.record["private_key"]
        issued, response_release = threading.Event(), threading.Event()
        saving, save_release = threading.Event(), threading.Event()
        def refresh(_body: dict) -> tuple:
            issued.set()
            response_release.wait(3)
            return 200, response if ambiguous else self.successor
        def sessions(_body: object) -> tuple:
            return ((200, {"sessions": []}) if self.requests[-1][2].get("Authorization") ==
                    "Bearer " + self.successor["access_token"] else (401, {"error": "credential_unavailable"}))
        create = self.fake.create
        def held_create(*args: object) -> object:
            if issued.is_set():
                saving.set()
                save_release.wait(3)
            return create(*args)
        self.responses["/auth/native/refresh"] = refresh
        self.responses["/auth/native/sessions"] = sessions
        before = self.count("refresh")
        closer = threading.Thread(target=account.close)
        with patch.object(self.fake.Item, "create_sync", side_effect=held_create):
            account._thread(account.recheck)
            try:
                self.assertTrue(issued.wait(2))
                retained = store.AccountStore("development", self.origin).load()
                self.assertTrue(retained["session"] is None, "issued refresh predecessor remained restorable")
                self.assertTrue(retained["private_key"] == key)
                closer.start()
                self.wait(lambda: account.closed)
                closed_projection = account.snapshot()
                self.assertTrue(closer.is_alive(), "close escaped an issued refresh")
                response_release.set()
                if not ambiguous:
                    self.assertTrue(saving.wait(1), "close discarded issued rotation without settling custody")
                    self.assertTrue(closer.is_alive(), "close escaped successor save/readback")
                    retained = store.AccountStore("development", self.origin).load()
                    self.assertTrue(retained["session"] is None)
                save_release.set()
                closer.join(3)
                self.assertFalse(closer.is_alive())
                self.assertFalse(any(t.is_alive() for t in account.threads), "close left an account worker alive")
                self.assertEqual(account.snapshot(), closed_projection, "closed account published a late UI state")
            finally:
                response_release.set()
                save_release.set()
                if closer.ident is not None:
                    closer.join(3)
        saved = account.store.load()
        self.assertTrue(saved["private_key"] == key, "close must retain the installation key")
        if ambiguous:
            self.assertTrue(saved["session"] is None, "ambiguous close left the issued predecessor restorable")
        else:
            self.assertEqual(saved["session"]["generation"], 2)
        replacement = protocol.Account(environment="development", origin=self.origin)
        try:
            replacement.restore()
            self.assertEqual(replacement.snapshot()["state"], "signed_out" if ambiguous else "signed_in")
            self.assertEqual(self.count("refresh") - before, 1, "restart replayed an issued refresh")
        finally:
            replacement.close()

    def test_c07_access_refresh_denial_removes_session_retains_key(self) -> None:
        for refresh_denied in (True, False):
            with self.subTest(refresh_denied=refresh_denied):
                self.sign_in()
                key = self.account.record["private_key"]
                self.responses["/auth/native/sessions"] = (401, {"error": "credential_unavailable"})
                if refresh_denied:
                    self.responses["/auth/native/refresh"] = (401, {"error": "credential_unavailable"})
                else:
                    self.responses.pop("/auth/native/refresh", None)
                before = self.count("refresh"), self.count("sessions")
                self.assertFalse(self.account.recheck())
                self.assertEqual(self.account.snapshot()["state"], "sign_in_again")
                self.assertEqual(self.count("refresh") - before[0], 1)
                self.assertEqual(self.count("sessions") - before[1], 1 if refresh_denied else 2)
                loaded = self.account.store.load()
                self.assertTrue(loaded["session"] is None, "expected absent account value")
                self.assertTrue(loaded["private_key"] == key)
                self.responses.clear()

    def test_c08_error_table_retention_and_no_redirect(self) -> None:
        self.sign_in()
        for status, error, category in ((400, "invalid_request", "protocol"), (413, "invalid_request", "protocol"),
                (415, "invalid_request", "protocol"), (403, "authentication_unavailable", "protocol"),
                (404, "not_found", "protocol"), (405, "method_unavailable", "protocol"),
                (409, "session_limit_reached", "protocol"), (429, "rate_limited", "protocol"),
                (503, "authorization_unavailable", "unavailable"), (302, "unexpected", "protocol")):
            with self.subTest(status=status):
                self.responses["/auth/native/sessions"] = (status, {"error": error})
                before = len(self.requests)
                self.assertFalse(self.account.recheck())
                self.assertEqual(self.account.snapshot()["state"], category)
                self.assertIsNotNone(self.account.store.load()["session"])
                self.assertEqual(len(self.requests) - before, 1)
        self.responses["/auth/native/start"] = (429, {"error": "rate_limited"})
        self.account.start()
        self.assertEqual(self.account.snapshot()["state"], "rate_limited")
        self.responses.pop("/auth/native/start")
        self.responses.pop("/auth/native/sessions")
        self.assertTrue(self.account.recheck())
        # Real Services maximum: ten nine-field DTOs, 128 UTF-8 byte labels.
        # Go's default JSON encoder expands each ASCII <, > and & to six bytes.
        for label in ("x" * 128, ("<>&" * 43)[:128]):
            with self.subTest(list_label=label[:3]):
                rows = [dict(session_id="sess_" + "b" * 24 + identity + "a", label=label,
                    platform="linux", created_at="2026-12-11T14:00:00.123456Z",
                    last_activity_at="2026-12-11T14:00:00.123456Z", current=i == 0,
                    expires_at="2026-12-18T14:00:00.123456Z", idle_expires_at="2026-12-18T14:00:00.123456Z",
                    absolute_expires_at="2027-01-10T14:00:00.123456Z") for i, identity in enumerate("abcdefghij")]
                rows[0]["session_id"] = self.initial["session_id"]
                raw = json.dumps({"sessions": rows}, separators=(",", ":"))
                for char, escape in (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026")):
                    raw = raw.replace(char, escape)
                payload = (raw + "\n").encode()
                self.responses["/auth/native/sessions"] = (200, payload)
                self.assertTrue(self.account.recheck(), "supported maximum Services list was refused")
                self.assertEqual(self.account.snapshot()["state"], "signed_in")
        # Keep independent, finite limits for list success and small responses.
        for path, raw in (("sessions", b'{"sessions":[]}' + b' ' * 32768),
                          ("sessions", b'{"sessions":[],"sessions":[]}'),
                          ("sessions", b'{"sessions":' + b'[' * 20 + b']' * 20 + b'}'),
                          ("refresh", b'{}' + b' ' * 8192), ("exchange", b'{}' + b' ' * 8192)):
            with self.subTest(bounded_path=path, size=len(raw)):
                self.responses["/auth/native/" + path] = (200, raw)
                with self.assertRaises(protocol.AccountError):
                    self.account._request("/auth/native/" + path, {} if path != "sessions" else None)
        with self.assertRaises(ValueError):
            store.strict_json(b'{}' + b' ' * 8192)

    def test_c08_f2_ambiguous_refresh_is_never_replayed(self) -> None:
        self.sign_in()
        preserved = deepcopy(self.account.record["session"])
        self.responses["/auth/native/sessions"] = (401, {"error": "credential_unavailable"})
        self.responses["/auth/native/refresh"] = (503, {"error": "authorization_unavailable"})
        self.assertFalse(self.account.recheck())
        self.assertEqual(self.account.snapshot()["state"], "unavailable")
        self.assertTrue(self.account.store.load()["session"] == preserved)
        self.assertEqual(self.count("refresh"), 1)
        self.responses.clear()
        for raw in (b"", b"{", b'{"status":"refreshed"}'):
            with self.subTest(response_kind=len(raw)):
                self.sign_in()
                self.responses["/auth/native/sessions"] = (401, {"error": "credential_unavailable"})
                self.responses["/auth/native/refresh"] = (200, raw)
                before = self.count("refresh")
                self.assertFalse(self.account.recheck())
                self.assertEqual(self.account.snapshot()["state"], "unavailable")
                self.assertTrue(self.account.store.load()["session"] is None, "expected absent account value")
                self.account.retry()
                self.assertEqual(self.count("refresh") - before, 1)
                self.responses.clear()

    def test_c09_store_binding_malformed_key_restart_and_peer_preservation(self) -> None:
        self.sign_in()
        value = deepcopy(self.account.record)
        other = store.AccountStore("test", "https://other.invalid")
        peer = self.account._new_record("peer")
        peer.update(environment="test", origin="https://other.invalid")
        other.save(peer)
        home = Item(self.fake, {"xdg:schema": "ai.happyranch.LinuxClient.v1"}, "synthetic-home-secret")
        unrelated = Item(self.fake, {"xdg:schema": "org.other.App"}, "synthetic-foreign")
        self.fake.items += [home, unrelated]
        replacement = protocol.Account(environment="development", origin=self.origin)
        replacement.restore()
        self.assertEqual(replacement.snapshot()["state"], "signed_in")
        self.assertTrue(replacement.record["private_key"] == value["private_key"])
        replacement.close()
        for field in ("private_key", "public_key"):
            broken = deepcopy(value)
            broken[field] = store.encode64(bytes(32))
            with self.assertRaises(store.StoreError): self.account.store.save(broken)
        target = next(item for item in self.fake.items if item.attrs == {"xdg:schema": store.SCHEMA, **self.account.store.attrs})
        original = target.raw
        try:
            for raw in ("{}", original[:-1] + ',"version":1}', original.replace('"version":1', '"version":true')):
                target.raw = raw
                with self.assertRaises(store.StoreError):
                    self.account.store.load()
            invalid = json.loads(original)
            invalid["session"] = {"status": "signed_in"}
            target.raw = json.dumps(invalid)
            invalid_restart = protocol.Account(environment="development", origin=self.origin)
            invalid_restart.restore()
            self.assertFalse(invalid_restart.usable)
            self.assertEqual(invalid_restart.snapshot()["state"], "sign_in_again")
            invalid_restart.close()
        finally:
            target.raw = original
        ambiguous = Item(self.fake, {"xdg:schema": store.SCHEMA,
                         "environment": self.account.store.attrs["environment"]}, "synthetic-malformed")
        self.fake.items.append(ambiguous)
        try:
            with self.assertRaises(store.StoreError):
                self.account.store.load()
            with self.assertRaises(store.StoreError):
                self.account.store.delete()
            self.assertIn(target, self.fake.items)
        finally:
            self.fake.items.remove(ambiguous)
        self.account.sign_out()
        self.assertTrue(self.account.store.load() is None, "expected absent account value")
        self.assertTrue(other.load() == peer)
        self.assertIn(home, self.fake.items)
        self.assertIn(unrelated, self.fake.items)

    def test_c10_memory_only_and_failed_rotation_save(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            with patch.dict(os.environ, HOME=str(root), XDG_DATA_HOME=str(root / "data"), XDG_CONFIG_HOME=str(root / "config")):
                for mode in ("unavailable", "locked", "denied", "alternate"):
                    with self.subTest(mode=mode):
                        self.fake.mode = mode
                        self.sign_in()
                        self.assertFalse(self.account.snapshot()["saved"])
                        self.assertTrue(self.account.usable)
                self.assertEqual(list(root.rglob("*")), [])
                replacement = protocol.Account(environment="development", origin=self.origin)
                replacement.restore()
                self.assertTrue(replacement.record is None, "expected absent account value")
                self.assertFalse(replacement.usable)
                replacement.close()
        self.assertTrue(set(self.fake.calls) <= {"service", "default", "write"})
        self.fake.mode = "ok"
        self.sign_in()
        previous = deepcopy(self.account.record["session"])
        before = self.count("refresh")
        self.fake.mode = "denied"
        with self.assertRaisesRegex(protocol.AccountError, "unavailable"):
            self.account._refresh(previous)
        self.assertEqual(self.count("refresh"), before, "unconfirmed invalidation issued a rotation")
        self.fake.mode = "ok"
        def fail_successor_save(_body: dict) -> tuple:
            self.fake.mode = "bad-readback"  # after confirmed key-only pre-issuance custody
            return 200, self.successor
        self.responses["/auth/native/refresh"] = fail_successor_save
        self.account._refresh(previous)
        self.assertEqual(self.account.record["session"]["generation"], 2)
        self.assertFalse(self.account.snapshot()["saved"])
        self.fake.mode = "ok"
        self.assertTrue(self.account.store.load() is None, "expected absent account value")

    def test_c11_signout_drains_refresh_and_fences_late_exchange(self) -> None:
        self.sign_in()
        key = self.account.record["private_key"]
        arrived, release = threading.Event(), threading.Event()
        def refresh(_body: dict) -> tuple:
            arrived.set()
            release.wait(3)
            return 200, self.successor
        self.responses["/auth/native/refresh"] = refresh
        rotation = threading.Thread(target=self.account._refresh, args=(self.account.record["session"],))
        rotation.start()
        self.assertTrue(arrived.wait(2))
        logout = threading.Thread(target=self.account.sign_out)
        logout.start()
        release.set()
        rotation.join(3)
        logout.join(3)
        self.assertFalse(rotation.is_alive() or logout.is_alive())
        logout_request = next(r for r in self.requests if r[1].endswith("logout"))
        self.assertTrue(logout_request[2]["Authorization"] == "Bearer " + self.successor["access_token"])
        self.assertEqual((logout_request[0], logout_request[3]), ("POST", {}))
        self.assertTrue(self.account.store.load() is None, "expected absent account value")
        self.account.sign_out()
        self.account.start()
        self.assertFalse(self.account.record["private_key"] == key)
        self.account.cancel()
        arrived.clear()
        release.clear()
        def late_exchange(_body: dict) -> tuple:
            arrived.set()
            release.wait(3)
            return 200, self.initial
        self.responses["/auth/native/exchange"] = late_exchange
        self.account.start()
        self.callback()
        self.assertTrue(arrived.wait(2))
        self.account.sign_out()
        self.account.start()
        newer = self.account.attempt
        release.set()
        for worker in self.account.threads: worker.join(0.2)
        self.assertIs(self.account.attempt, newer)
        self.assertTrue(self.account.store.load()["session"] is None, "late exchange restored signed-out custody")
        self.assertEqual(self.account.snapshot()["state"], "waiting")
        self.account.cancel()
        self.account.sign_out()

    def test_c11_local_cleanup_on_server_failure_and_honest_delete_gap(self) -> None:
        self.sign_in()
        home = Item(self.fake, {"xdg:schema": "ai.happyranch.LinuxClient.v1"}, "synthetic-home")
        self.fake.items.append(home)
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        token_file = Path(scratch.name) / "daemon.token"
        token_file.write_bytes(b"synthetic-daemon-token")
        self.responses["/auth/native/logout"] = (503, {"error": "authorization_unavailable"})
        self.account.sign_out()
        self.assertTrue(self.account.store.load() is None, "expected absent account value")
        self.assertEqual(self.account.snapshot()["notice"], "local_sign_out")
        self.assertEqual(token_file.read_bytes(), b"synthetic-daemon-token")
        self.assertIn(home, self.fake.items)
        self.sign_in()
        self.responses["/auth/native/logout"] = (401, {"error": "credential_unavailable"})
        self.account.sign_out()
        self.assertTrue(self.account.store.load() is None)
        self.assertEqual(self.account.snapshot()["notice"], "local_sign_out")
        self.sign_in()
        self.fake.mode = "delete-lies"
        self.account.sign_out()
        self.assertTrue(self.account.snapshot()["removal_uncertain"])
        self.assertIsNotNone(self.account.store.load())

    def test_c11_expired_access_refreshes_once_before_logout(self) -> None:
        self.sign_in()
        decision = protocol.timestamp(self.initial["access_expires_at"]) + 1
        successor = deepcopy(self.successor)
        successor["access_expires_at"] = datetime.fromtimestamp(decision + 899, timezone.utc).isoformat().replace("+00:00", "Z")
        self.responses["/auth/native/refresh"] = (200, successor)
        with patch.object(protocol.time, "time", return_value=decision):
            self.account.sign_out()
        self.assertEqual(self.count("refresh"), 1)
        request = next(r for r in self.requests if r[1].endswith("logout"))
        self.assertTrue(request[2]["Authorization"] == "Bearer " + successor["access_token"],
                        "logout must use the refreshed winning access")
        self.assertTrue(self.account.store.load() is None)
        self.assertEqual(self.account.snapshot()["notice"], "")

        for response in (successor, b"", b"{"):
            with self.subTest(rotation="success" if isinstance(response, dict) else response):
                self.sign_in()
                key = self.account.record["private_key"]
                before = self.count("refresh")
                custody_at_issue = []
                def provider_lost(_body: dict) -> tuple:
                    custody_at_issue.append(self.account.store.load())
                    self.fake.mode = "unavailable"  # after issuance, before logout/deletion
                    return 200, response
                self.responses["/auth/native/refresh"] = provider_lost
                self.responses["/auth/native/logout"] = (503, {"error": "authorization_unavailable"})
                with patch.object(protocol.time, "time", return_value=decision):
                    self.account.sign_out()
                self.assertEqual(self.count("refresh") - before, 1)
                self.assertTrue(self.account.snapshot()["removal_uncertain"])
                self.assertEqual(self.account.snapshot()["notice"], "local_sign_out")
                self.assertEqual(self.account.snapshot()["state"], "signed_out")
                self.assertFalse(self.account.snapshot()["saved"])
                if isinstance(response, dict):
                    request = [r for r in self.requests if r[1].endswith("logout")][-1]
                    self.assertTrue(request[2]["Authorization"] == "Bearer " + successor["access_token"])
                self.fake.mode = "ok"
                self.account.close()
                self.account = protocol.Account(environment="development", origin=self.origin)
                self.responses["/auth/native/sessions"] = (401, {"error": "credential_unavailable"})
                self.responses["/auth/native/refresh"] = (401, {"error": "credential_unavailable"})
                self.account.restore()
                self.assertEqual(self.count("refresh") - before, 1,
                                 "restart replayed an issued refresh during expired-access sign-out")
                self.assertTrue(custody_at_issue[0]["session"] is None,
                                "sign-out issued refresh before confirming key-only custody")
                retained = self.account.store.load()
                self.assertTrue(retained["private_key"] == key, "ambiguous deletion lost installation identity")
                self.assertTrue(retained["session"] is None, "issued predecessor remained restorable")
                self.assertEqual(self.account.snapshot()["state"], "signed_out")
                self.responses.clear()

        for mode in ("denied", "locked", "unavailable", "bad-readback"):
            with self.subTest(prerequisite=mode):
                self.sign_in()
                before = self.count("refresh"), self.count("logout")
                self.fake.mode = mode
                try:
                    with patch.object(protocol.time, "time", return_value=decision):
                        self.account.sign_out()
                finally:
                    self.fake.mode = "ok"
                self.assertEqual((self.count("refresh"), self.count("logout")), before,
                                 "unconfirmed sign-out custody issued a rotation")
                self.assertEqual(self.account.snapshot()["state"], "signed_out")
                self.assertEqual(self.account.snapshot()["notice"], "local_sign_out")
                self.assertFalse(self.account.snapshot()["saved"])
                if mode in ("locked", "unavailable"):
                    self.assertTrue(self.account.snapshot()["removal_uncertain"])
                else:
                    self.assertTrue(self.account.store.load() is None, "final sign-out deletion was skipped")

    def test_c13_redacted_errors_reprs_and_transport_failures(self) -> None:
        self.sign_in()
        value = deepcopy(self.account.record)
        output = io.StringIO()
        for exception in (socket.gaierror("synthetic diagnostic"), TimeoutError("synthetic diagnostic"),
                          ConnectionRefusedError("synthetic diagnostic")):
            with patch.object(socket, "create_connection", side_effect=exception), patch("sys.stderr", output):
                with self.assertRaises(protocol.AccountError) as caught:
                    self.account._request("/auth/native/sessions", access=value["session"]["access_token"])
                self.assertTrue(caught.exception.__context__ is None, "expected absent account value")
                self.assertTrue(caught.exception.__cause__ is None, "expected absent account value")
                self.assertFalse(self.account.recheck())
                self.assertEqual(self.account.snapshot()["state"], "unavailable")
        safe = (repr(self.account) + repr(self.account.store) + repr(self.account.record)
                + repr(self.account.record["session"]) + repr(self.account.store.load()) + output.getvalue())
        self.fake.mode = "denied"
        with self.assertRaises(store.StoreError) as caught:
            self.account.store.save(value)
        self.assertTrue(caught.exception.__context__ is None, "expected absent account value")
        safe += repr(caught.exception)
        self.fake.mode = "ok"
        gio = sys.modules["gi.repository"].Gio
        with patch.object(gio.AppInfo, "launch_default_for_uri", side_effect=OSError("synthetic browser diagnostic")), \
                patch("sys.stderr", output):
            self.account.start()
        self.assertEqual(self.account.snapshot()["state"], "protocol")
        safe += output.getvalue() + json.dumps(self.account.snapshot())
        self.assertNotIn("synthetic browser diagnostic", safe)
        self.assertNotIn("synthetic diagnostic", safe)
        for name in ("private_key", "access_token", "refresh_token"):
            secret = value[name] if name == "private_key" else value["session"][name]
            self.assertTrue(secret not in safe, "fixture credential crossed redaction boundary")
            self.assertTrue(all(secret not in uri for uri in self.launched))

    def test_f3_network_success_table_rejects_before_custody(self) -> None:
        defects = [("access_token", "hrba1.invalid"), ("session_id", "sess_invalid"), ("generation", 0),
                   ("generation", True), ("refresh_generation", 2), ("kind", "browser"),
                   ("assurance", "other"), ("authenticated_at", "invalid"),
                   ("absolute_expires_at", "2020-01-01T00:00:00Z"), ("refresh_token", "x" * 257),
                   ("access_token", self.initial["access_token"].replace(".1.", ".01.")),
                   ("access_token", self.initial["access_token"] + "="),
                   ("family_id", "rfam_" + "a" * 26), ("refresh_token", "非ASCII"),
                   ("status", None), ("extra", "unexpected"), ("missing", "kind"),
                   ("generation", -1), ("generation", 1.0)]
        defects.append(("access_expires_at", self.initial["idle_expires_at"]))
        defects.append(("access_expires_at", (datetime.fromisoformat(self.initial["authenticated_at"].replace("Z", "+00:00"))
                                               + timedelta(seconds=30)).isoformat().replace("+00:00", "Z")))
        for field, invalid in defects:
            with self.subTest(field=field):
                broken = deepcopy(self.initial)
                if field == "missing":
                    del broken[invalid]
                else:
                    broken[field] = invalid
                self.responses["/auth/native/exchange"] = (200, broken)
                self.account.start()
                self.callback()
                self.wait(lambda: self.account.attempt is None)
                self.assertEqual(self.account.snapshot()["state"], "sign_in_again")
                self.assertTrue(self.account.store.load()["session"] is None, "expected absent account value")
        self.responses.clear()
        self.sign_in()

    def test_f3_refresh_identity_generation_and_closed_json(self) -> None:
        for field, invalid in (("generation", 3), ("refresh_generation", 1),
                               ("session_id", "sess_" + "e" * 26),
                               ("authenticated_at", "2020-01-01T00:00:00Z")):
            with self.subTest(field=field):
                self.sign_in()
                invalid_reply = deepcopy(self.successor)
                invalid_reply[field] = invalid
                if field == "generation":
                    invalid_reply["refresh_generation"] = invalid
                    for name in ("access_token", "refresh_token"):
                        invalid_reply[name] = invalid_reply[name].replace(".2.", f".{invalid}.")
                if field == "session_id":
                    invalid_reply["access_token"] = invalid_reply["access_token"].replace(self.successor["session_id"], invalid)
                self.responses["/auth/native/refresh"] = (200, invalid_reply)
                with self.assertRaises(protocol.AccountError):
                    self.account._refresh(self.account.record["session"])
                self.assertTrue(self.account.store.load()["session"] is None, "expected absent account value")
        self.responses.clear()
        for raw in (b'{"status":"signed_in","status":"signed_in"}', b'{}{}', b'null'):
            with self.subTest(json_kind=len(raw)):
                self.responses["/auth/native/exchange"] = (200, raw)
                self.account.start()
                self.callback()
                self.wait(lambda: self.account.snapshot()["state"] == "unavailable")
                self.assertTrue(self.account.store.load()["session"] is None, "expected absent account value")

    def test_c03_duplicate_and_original_expiry_boundary(self) -> None:
        self.account.start()
        attempt = self.account.attempt
        original_time, listener = time.time, self.account.threads[-1]
        with patch.object(protocol.time, "time", side_effect=lambda: attempt.deadline - 0.000001
                          if threading.current_thread() is listener else original_time()):
            self.assertEqual(self.callback()[0], 200)
        self.wait(lambda: self.account.snapshot()["state"] == "signed_in")
        self.assertEqual(self.count("exchange"), 1)
        self.assertEqual(self.account.snapshot()["state"], "signed_in")
        self.account.start()
        attempt = self.account.attempt
        listener = self.account.threads[-1]
        with patch.object(protocol.time, "time", side_effect=lambda: attempt.deadline
                          if threading.current_thread() is listener else original_time()):
            try:
                status = self.callback()[0]
            except (OSError, http.client.HTTPException):
                status = 0  # expiry may have already closed the bound listener
            self.assertIn(status, (0, 400))
        self.assertFalse(attempt.consumed)
        self.assertEqual(self.count("exchange"), 1)

    def test_c03_concurrent_duplicate_has_one_exchange(self) -> None:
        self.account.start()
        attempt = self.account.attempt
        arrived, release = threading.Event(), threading.Event()
        def exchange(_body: dict) -> tuple:
            arrived.set()
            release.wait(3)
            return 200, self.initial
        self.responses["/auth/native/exchange"] = exchange
        statuses = []
        def call() -> None:
            try:
                statuses.append(self.callback(attempt=attempt)[0])
            except (OSError, http.client.HTTPException):
                statuses.append(0)  # consumed listener may already be closed
        workers = [threading.Thread(target=call) for _ in range(2)]
        for worker in workers: worker.start()
        self.assertTrue(arrived.wait(2))
        release.set()
        for worker in workers: worker.join(3)
        self.wait(lambda: self.account.snapshot()["state"] == "signed_in")
        self.assertEqual(statuses.count(200), 1)
        self.assertEqual(self.count("exchange"), 1)

    def test_c05_cancel_during_production_save_readback(self) -> None:
        self.account.start()
        arrived, release = threading.Event(), threading.Event()
        save = self.account.store.save
        def delayed(value: dict) -> None:
            if value["session"] is not None:
                arrived.set()
                release.wait(3)
            save(value)
        with patch.object(self.account.store, "save", side_effect=delayed):
            self.callback()
            self.assertTrue(arrived.wait(2))
            cancel = threading.Thread(target=self.account.cancel)
            cancel.start()
            self.wait(lambda: self.account.attempt.cancelled.is_set())
            release.set()
            cancel.join(3)
        self.assertFalse(cancel.is_alive())
        self.assertTrue(self.account.store.load()["session"] is None, "expected absent account value")
        self.assertEqual(self.account.snapshot()["state"], "signed_out")

    def test_c08_real_tls_trusted_and_untrusted_handshake(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            key, cert = Path(directory) / "key.pem", Path(directory) / "cert.pem"
            result = subprocess.run(["openssl", "req", "-x509", "-newkey", "ed25519", "-nodes",
                "-keyout", str(key), "-out", str(cert), "-days", "1", "-subj", "/CN=127.0.0.1",
                "-addext", "subjectAltName=IP:127.0.0.1"], capture_output=True)
            self.assertEqual(result.returncode, 0, "local TLS fixture generation failed")
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(cert, key)
            tls = ThreadingHTTPServer(("127.0.0.1", 0), self.server.RequestHandlerClass)
            tls.socket = context.wrap_socket(tls.socket, server_side=True)
            worker = threading.Thread(target=lambda: tls.serve_forever(poll_interval=0.01))
            worker.start()
            try:
                origin = f"https://127.0.0.1:{tls.server_port}"
                trusted = protocol.Account(environment="development", origin=origin, ca=str(cert))
                try:
                    status = trusted._request("/auth/native/sessions")[0]
                except protocol.AccountError:
                    self.fail("constructor CA did not authorize the local TLS peer")
                self.assertEqual(status, 200)
                untrusted = protocol.Account(environment="development", origin=origin)
                with self.assertRaisesRegex(protocol.AccountError, "unavailable") as caught:
                    untrusted._request("/auth/native/sessions")
                self.assertTrue(caught.exception.__context__ is None, "expected absent account value")
                trusted.close()
                untrusted.close()
            finally:
                tls.shutdown()
                tls.server_close()
                worker.join(2)

    def test_c08_saved_startup_rechecks_unavailable_then_denied(self) -> None:
        self.sign_in()
        self.responses["/auth/native/sessions"] = (503, {"error": "authorization_unavailable"})
        replacement = protocol.Account(environment="development", origin=self.origin)
        try:
            replacement.restore()
            self.assertFalse(replacement.usable)
            self.assertEqual(replacement.snapshot()["state"], "unavailable")
            self.assertIsNotNone(replacement.store.load()["session"])
            self.responses.clear()
            replacement.retry()
            self.assertTrue(replacement.usable)
            self.responses["/auth/native/sessions"] = (401, {"error": "credential_unavailable"})
            self.responses["/auth/native/refresh"] = (401, {"error": "credential_unavailable"})
            replacement.recheck()
            self.assertEqual(replacement.snapshot()["state"], "sign_in_again")
            self.assertTrue(replacement.store.load()["session"] is None, "expected absent account value")
        finally:
            replacement.close()

        for response in (b"", b"{"):
            with self.subTest(close_response_bytes=len(response)):
                self.responses.clear()
                if self.account.closed:
                    self.account = protocol.Account(environment="development", origin=self.origin)
                self.sign_in()
                self.close_during_refresh(ambiguous=True, response=response)

    def test_c12_native_gtk_projection_actions_and_both_locales(self) -> None:
        self.gi.stop()
        try:
            import gi
            gi.require_version("Gtk", "3.0")
            gi.require_version("Secret", "1")
            from gi.repository import GLib, Gtk, Gio, Secret
            if not Gtk.init_check([])[0]:
                self.skipTest("requires documented desktop/Broadway display venue")
        except BaseException:
            self.gi.start()
            raise
        import account_ui
        locale = account_ui.sibling("app_locale")
        with patch.dict(sys.modules, _happyranch_account_signin=protocol), \
                patch.object(protocol, "Account", return_value=self.account), \
                patch.object(gi.repository, "Secret", self.fake), \
                patch.object(Gio.AppInfo, "launch_default_for_uri", side_effect=lambda uri, _ctx: self.launched.append(uri) or True), \
                patch.object(locale, "_state", {"current": "en", "persisted": True}):
            panel = account_ui.AccountPanel()
            def settle(predicate: object) -> None:
                deadline = time.monotonic() + 3
                while not predicate() and time.monotonic() < deadline:
                    if GLib.MainContext.default().pending():
                        GLib.MainContext.default().iteration(False)
                    time.sleep(0.005)
                panel.render()
                self.assertTrue(predicate())
            try:
                settle(lambda: not panel.busy)
                self.assertEqual(panel.status.get_text(), "Signed out")
                panel.buttons.get_children()[0].emit("clicked")
                settle(lambda: not panel.busy)
                self.assertEqual(panel.status.get_text(), "Waiting for browser")
                panel.buttons.get_children()[0].emit("clicked")
                panel.render()
                self.assertEqual(panel.status.get_text(), "Signed out")
                panel.buttons.get_children()[0].emit("clicked")
                settle(lambda: not panel.busy)
                self.callback()
                settle(lambda: self.account.snapshot()["state"] == "signed_in")
                before = len(self.requests)
                locale._state["current"] = "zh-CN"
                panel.render()
                self.assertIn("已登录", panel.status.get_text())
                self.assertEqual(len(self.requests), before)
                self.responses["/auth/native/sessions"] = (503, {"error": "authorization_unavailable"})
                panel.buttons.get_children()[0].emit("clicked")
                settle(lambda: not panel.busy)
                self.assertEqual(panel.status.get_text(), "授权不可用")
                locale._state["current"] = "en"
                panel.render()
                self.assertEqual(panel.status.get_text(), "authorization unavailable")
                self.responses["/auth/native/sessions"] = (401, {"error": "credential_unavailable"})
                self.responses["/auth/native/refresh"] = (401, {"error": "credential_unavailable"})
                panel.buttons.get_children()[0].emit("clicked")
                settle(lambda: not panel.busy)
                self.assertEqual(panel.status.get_text(), "Sign in again")
                self.responses.clear()
                self.fake.mode = "unavailable"
                panel.buttons.get_children()[0].emit("clicked")
                settle(lambda: not panel.busy)
                self.callback()
                settle(lambda: self.account.snapshot()["state"] == "signed_in")
                self.assertIn("not saved — you'll need to sign in again after closing", panel.warning.get_text())
                before = len(self.requests)
                locale._state["current"] = "zh-CN"
                panel.render()
                self.assertIn("未保存", panel.warning.get_text())
                self.assertEqual(len(self.requests), before)
                locale._state["current"] = "en"
                self.fake.mode = "ok"
                panel.render()
                panel.buttons.get_children()[-1].emit("clicked")
                settle(lambda: not panel.busy)
                self.assertEqual(panel.status.get_text(), "Signed out")
                self.assertTrue(self.account.store.load() is None, "expected absent account value")
                # C12 owns the actual GTK main-loop boundary, not just snapshot().
                arrived, release = threading.Event(), threading.Event()
                heartbeat, timings = threading.Event(), {}
                service = self.fake.service
                def delayed_provider(*args: object) -> object:
                    arrived.set()
                    release.wait(3)
                    return service(*args)
                before = len(self.requests), len(self.launched)
                with patch.object(self.fake.Service, "get_sync", side_effect=delayed_provider):
                    panel.buttons.get_children()[0].emit("clicked")
                    self.assertTrue(arrived.wait(2))
                    started = time.monotonic()
                    # Release independently so a broken main-loop callback can
                    # fail with an assertion rather than hang this keeper.
                    rescue = threading.Timer(0.9, release.set)
                    rescue.start()
                    def controls() -> bool:
                        timings["heartbeat"] = time.monotonic() - started
                        begin = time.monotonic()
                        panel.buttons.get_children()[0].emit("clicked")  # actual Cancel
                        panel.render()
                        timings["cancel"] = time.monotonic() - begin
                        timings["cancelled_text"] = panel.status.get_text()
                        begin = time.monotonic()
                        panel.close()
                        timings["close"] = time.monotonic() - begin
                        heartbeat.set()
                        return False
                    source = GLib.timeout_add(350, controls)
                    try:
                        deadline = time.monotonic() + 2
                        while not heartbeat.is_set() and time.monotonic() < deadline:
                            GLib.MainContext.default().iteration(False)
                            time.sleep(0.005)
                        self.assertTrue(heartbeat.is_set(), "GTK controls did not run")
                        self.assertLess(timings["heartbeat"], 0.7, "custody blocked the GTK render timer/main loop")
                        self.assertLess(timings["cancel"], 0.2, "Cancel blocked on custody")
                        self.assertEqual(timings["cancelled_text"], "Signed out")
                        self.assertLess(timings["close"], 0.2, "panel close blocked on custody")
                        self.assertTrue(any(t.is_alive() for t in self.account.threads), "panel worker was not tracked")
                        closed_projection = self.account.snapshot()
                    finally:
                        if not heartbeat.is_set():
                            GLib.source_remove(source)
                        release.set()
                        rescue.join(2)
                panel.wait_closed()
                self.assertFalse(any(t.is_alive() for t in self.account.threads), "panel close left its worker alive")
                self.assertEqual(self.account.snapshot(), closed_projection)
                self.assertEqual((len(self.requests), len(self.launched)), before, "cancelled save released a start/browser request")
            finally:
                panel.close()
                self.gi.start()


class RealKeyringTests(unittest.TestCase):
    def test_c09_disposable_account_roundtrip_rotation_and_signout(self) -> None:
        root = os.environ.get("HAPPYRANCH_DISPOSABLE_KEYRING", "")
        if not root:
            self.skipTest("requires documented disposable private bus/login keyring")
        self.assertEqual(Path(os.environ["HOME"]), Path(root) / "home")
        self.assertIn("task-tmp", Path(root).parts)
        for key in ("XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_RUNTIME_DIR"):
            self.assertTrue(Path(os.environ[key]).is_relative_to(root))
        account = protocol.Account(environment="development", origin="https://account.invalid")
        self.addCleanup(account.store.delete)
        value = account._new_record("Synthetic account")
        value["session"] = tuple_json()
        self.assertTrue(account.store.load() is None, "expected absent account value")
        account.store.save(value)
        self.assertTrue(store.AccountStore(account.environment, account.origin).load() == value)
        peer = store.AccountStore("test", "https://peer.invalid")
        self.addCleanup(peer.delete)
        other = deepcopy(value)
        other.update(environment="test", origin="https://peer.invalid")
        peer.save(other)
        import test_client_store as home_fixture
        home_store = home_fixture.store.SecretStore(home_fixture.owner._native)
        home_record = home_fixture.record()
        home_store.save(home_record)
        self.addCleanup(home_store.delete, home_record)
        def foreign(secret: object, collection: object, _schema: object, cancel: object) -> None:
            schema = secret.Schema.new("org.other.AccountTest", secret.SchemaFlags.NONE,
                {"marker": secret.SchemaAttributeType.STRING})
            secret.Item.create_sync(collection, schema, {"marker": "fixture"}, "Synthetic foreign item",
                secret.Value.new("synthetic-foreign", -1, "text/plain"), secret.ItemCreateFlags.REPLACE, cancel)
        account.store._run(foreign)
        def read_foreign(secret: object, collection: object, _schema: object, cancel: object) -> bool:
            items = collection.search_sync(None, {"xdg:schema": "org.other.AccountTest", "marker": "fixture"},
                                           secret.SearchFlags.ALL, cancel)
            return (len(items) == 1 and items[0].load_secret_sync(cancel)
                    and items[0].get_secret().get_text() == "synthetic-foreign")
        self.assertTrue(account.store._run(read_foreign))
        account.record = value
        successor = tuple_json(2)
        for field in protocol.TIMES: successor[field] = value["session"][field]
        account.record["session"] = protocol.session_json(successor, value["session"])
        account._save()
        self.assertTrue(account.saved)
        self.assertEqual(account.store.load()["session"]["generation"], 2)
        self.assertTrue(home_fixture.store.encode(home_store.load(home_record)) == home_fixture.store.encode(home_record))
        self.assertTrue(account.store._run(read_foreign))
        # No network dependency: real OS custody deletion is the boundary here;
        # actual logout transport is owned by C11's local server contract.
        with patch.object(account, "_request", return_value=(204, {})):
            account.sign_out()
        self.assertTrue(store.AccountStore(account.environment, account.origin).load() is None, "expected absent account value")
        self.assertTrue(peer.load() == other)
        self.assertTrue(home_fixture.store.encode(home_store.load(home_record)) == home_fixture.store.encode(home_record))
        self.assertTrue(account.store._run(read_foreign))
        peer.delete()
        account.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
