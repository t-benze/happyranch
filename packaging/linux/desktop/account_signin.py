"""Native Services identity, owned exclusively by the system-Python GTK process.

No daemon/WebKit/CLI integration. Network failures carry closed categories only.
"""
from __future__ import annotations

from datetime import datetime
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
from pathlib import Path
import re
import secrets
import ssl
import sys
import threading
import time
from types import MappingProxyType
from urllib.parse import parse_qsl, urlsplit

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

_spec = importlib.util.spec_from_file_location("_happyranch_account_store", Path(__file__).with_name("account_store.py"))
_store = sys.modules.get(_spec.name)
if _store is None:
    _store = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_store)
    sys.modules[_spec.name] = _store

ENVIRONMENT = "test"
ORIGIN = "https://test.happyranch.ai"
CALLBACK_PATH = "/happyranch/signin/callback"
ID = r"[a-z2-7]{25}[aeimquy4]"
START_ID = "nsi_" + ID
TIMES = ("authenticated_at", "access_expires_at", "last_user_activity_at", "idle_expires_at", "absolute_expires_at")
SESSION_FIELDS = {"status", "access_token", "refresh_token", "session_id", "family_id", "generation",
                  "refresh_generation", "kind", "assurance", *TIMES}
# Ten nine-field Services DTOs with 128-byte labels expanded up to sixfold
# by Go's HTML-safe JSON encoder fit below 12 KiB. Keep 4 KiB of margin.
SESSION_LIST_BYTES = 16384


class AccountError(Exception):
    def __init__(self, category: str, status: int = 0) -> None:
        super().__init__(category)
        self.category, self.status = category, status


def timestamp(value: object) -> float:
    if type(value) is not str or re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?Z", value) is None:
        raise ValueError("invalid account data")
    return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()


def session_json(value: dict, previous: dict | None = None, *, restored: bool = False) -> dict:
    """Validate token roles, canonical encodings, identities, clocks and rotation."""
    try:
        if (type(value) not in (dict, _store.SecretRecord) or set(value) != SESSION_FIELDS
                or value["status"] not in (("signed_in", "refreshed") if restored else
                                           ("refreshed",) if previous else ("signed_in",))
                or value["kind"] != "native" or value["assurance"] != "email_control"
                or re.fullmatch("sess_" + ID, value["session_id"]) is None
                or re.fullmatch("rfam_" + ID, value["family_id"]) is None):
            raise ValueError()
        for field, token_field, prefix, identity in (
                ("generation", "access_token", "hrna1", "session_id"),
                ("refresh_generation", "refresh_token", "hrnr1", "family_id")):
            generation, token = value[field], value[token_field]
            if (type(generation) is not int or not 1 <= generation <= 18446744073709551615
                    or type(token) is not str or len(token) > 256):
                raise ValueError()
            parts = token.split(".")
            if len(parts) != 4 or parts[:3] != [prefix, value[identity], str(generation)]:
                raise ValueError()
            _store.decode64(parts[3])
        if value["generation"] != value["refresh_generation"]:
            raise ValueError()
        times = {k: timestamp(value[k]) for k in TIMES}
        auth, access, activity, idle, absolute = (times[k] for k in TIMES)
        if not (auth <= activity < idle <= absolute and auth < access <= min(idle, absolute)
                and absolute == auth + 30 * 86400 and idle <= activity + 7 * 86400):
            raise ValueError()
        if not restored:
            now = time.time()
            if not auth <= now < access <= now + 15 * 60:
                raise ValueError()
        if previous is None and not restored:
            if value["generation"] != 1 or activity != auth or idle != auth + 7 * 86400:
                raise ValueError()
        if previous is not None:
            if (any(value[k] != previous[k] for k in ("session_id", "family_id", "kind", "assurance",
                    "authenticated_at", "last_user_activity_at", "idle_expires_at", "absolute_expires_at"))
                    or value["generation"] != previous["generation"] + 1
                    or value["refresh_generation"] != previous["refresh_generation"] + 1
                    or any(value[k] == previous[k] for k in ("access_token", "refresh_token"))):
                raise ValueError()
        return _store.SecretRecord(value)
    except Exception:
        pass
    raise AccountError("protocol")


def launch_browser(uri: str) -> None:
    from gi.repository import Gio
    if not Gio.AppInfo.launch_default_for_uri(uri, None):
        raise AccountError("protocol")


class Attempt:
    def __init__(self, generation: int, key: object, server: object) -> None:
        self.generation, self.key, self.server = generation, key, server
        self.verifier = _store.encode64(secrets.token_bytes(32))
        self.state = _store.encode64(secrets.token_bytes(32))
        self.public_key = _store.encode64(key.public_key().public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw))
        self.callback = f"http://127.0.0.1:{server.server_port}{CALLBACK_PATH}"
        self.start_id, self.deadline, self.consumed = "", 0.0, False
        self.cancelled = threading.Event()

    def __repr__(self) -> str:
        return "Attempt(<redacted>)"


class Account:
    def __init__(self, *, environment: str = ENVIRONMENT, origin: str = ORIGIN, ca: str | None = None) -> None:
        # Constructor-only overrides are for isolated protocol qualification.
        # No package/UI/argv/environment request selector exists.
        parsed = urlsplit(origin)
        if (environment not in ("test", "development", "production")
                or parsed.scheme not in ("https", "http") or not parsed.hostname
                or parsed.username is not None or parsed.password is not None
                or parsed.path or parsed.query or parsed.fragment
                or parsed.scheme == "http" and parsed.hostname != "127.0.0.1"):
            raise AccountError("configuration")
        self.environment, self.origin, self.ca = environment, origin, ca
        self.store = _store.AccountStore(environment, origin)
        self.lock = threading.Condition(threading.RLock())
        self.control = threading.Lock()  # never held during custody or network I/O
        self.generation, self.attempt, self.record = 0, None, None
        self.refreshing, self.signing_out, self.closed = False, False, False
        self.usable, self.saved, self.removal_uncertain = False, False, False
        self.state, self.notice = "signed_out", ""
        self.threads = []
        self._publish()

    def __repr__(self) -> str:
        return "Account(<redacted>)"

    def snapshot(self) -> dict:
        return dict(self.projection)

    def _publish(self) -> None:
        with self.control:
            if not self.closed:
                self.projection = MappingProxyType(dict(state=self.state, saved=self.saved, notice=self.notice,
                    removal_uncertain=self.removal_uncertain,
                    label=self.record["label"] if self.record else ""))

    def _request(self, path: str, body: dict | None = None, access: str | None = None) -> tuple[int, dict]:
        import json
        parsed = urlsplit(self.origin)
        connection = None
        try:
            if parsed.scheme == "https":
                connection = http.client.HTTPSConnection(parsed.hostname, parsed.port,
                    timeout=10, context=ssl.create_default_context(cafile=self.ca))
            else:
                connection = http.client.HTTPConnection(parsed.hostname, parsed.port, timeout=10)
            headers = {"Accept": "application/json"}
            payload = None
            if body is not None:
                payload = json.dumps(body, separators=(",", ":"), ensure_ascii=True).encode("ascii")
                headers["Content-Type"] = "application/json"
            if access is not None:
                headers["Authorization"] = "Bearer " + access
            # http.client has no proxy/cookie jar, redirect handler or retries.
            connection.request("POST" if body is not None else "GET", path, payload, headers)
            reply = connection.getresponse()
            if reply.status == 204:
                return 204, {}
            limit = SESSION_LIST_BYTES if path == "/auth/native/sessions" and reply.status == 200 else 8192
            raw = reply.read(limit + 1)
            value = _store.strict_json(raw, max_bytes=limit)
            if reply.getheader("Content-Type", "").split(";", 1)[0].strip().lower() != "application/json":
                raise ValueError()
            if reply.status >= 300:
                errors = {400: "invalid_request", 413: "invalid_request", 415: "invalid_request",
                    401: "credential_unavailable", 403: "authentication_unavailable", 404: "not_found",
                    405: "method_unavailable", 409: "session_limit_reached", 429: "rate_limited",
                    503: "authorization_unavailable"}
                if value != {"error": errors.get(reply.status)} or reply.status not in errors:
                    raise AccountError("protocol")
                raise AccountError("unavailable" if reply.status == 503 else
                                   "rate_limited" if reply.status == 429 and path == "/auth/native/start" else
                                   "denied" if reply.status == 401 else "protocol", reply.status)
            return reply.status, value
        except AccountError:
            raise
        except Exception:
            pass
        finally:
            if connection is not None:
                try:
                    connection.close()
                except Exception:
                    pass
        raise AccountError("unavailable")

    def _save(self) -> None:
        try:
            self.store.save(self.record)
            self.saved = True
        except _store.StoreError:
            self.saved = False
            # A successor is authoritative in memory; never restore an old
            # refresh tuple after a failed save/readback.
            try:
                self.store.delete()
            except _store.StoreError:
                self.removal_uncertain = True

    def _clear_session(self) -> None:
        self.generation += 1  # fence older successful access responses as well
        self.usable = False
        if self.record is not None:
            self.record["session"] = None
            self._save()  # retain installation key, remove session tuple

    def restore(self) -> None:
        with self.lock:
            if self.closed or self.record is not None:
                return
            try:
                value = self.store.load()
                if value is None:
                    return
                if value["session"] is not None:
                    value["session"] = session_json(value["session"], restored=True)
                self.record, self.saved = value, True
                self.state = "checking" if value["session"] else "signed_out"
                self._publish()
            except (_store.StoreError, AccountError):
                self.state = "sign_in_again"
                self._publish()
                return
        if value["session"]:
            self.recheck()

    def _new_record(self, label: str) -> dict:
        key = Ed25519PrivateKey.generate()
        return _store.SecretRecord(version=1, environment=self.environment, origin=self.origin, label=label, session=None,
            private_key=_store.encode64(key.private_bytes(serialization.Encoding.Raw,
                serialization.PrivateFormat.Raw, serialization.NoEncryption())),
            public_key=_store.encode64(key.public_key().public_bytes(
                serialization.Encoding.Raw, serialization.PublicFormat.Raw)))

    def _stop_attempt(self) -> None:
        if self.attempt is not None:
            self.attempt.server.server_close()
            self.attempt = None

    def cancel(self) -> None:
        pending = self.attempt
        if pending is not None:
            pending.cancelled.set()  # also fences a save/readback currently holding the lock
        with self.control:
            if self.closed:
                return
            if self.projection["state"] == "waiting":
                self.projection = MappingProxyType(dict(self.projection, state="signed_out"))
        if self.lock.acquire(blocking=False):
            try:
                self._finish_cancel(pending)
            finally:
                self.lock.release()
        else:
            self._thread(self._finish_cancel, pending)

    def _finish_cancel(self, pending: Attempt | None) -> None:
        with self.lock:
            if pending is None or self.attempt is not pending:
                return
            self.generation += 1
            self._stop_attempt()
            if self.state == "waiting":
                self.state = "signed_out"
            self._publish()

    def start(self, label: str = "HappyRanch Linux") -> None:
        if (type(label) is not str or len(label.encode("utf-8")) > 128
                or any(not c.isprintable() for c in label)):
            raise AccountError("label")
        with self.lock:
            if self.closed or self.signing_out:
                return
            self.cancel()
            self.generation += 1
            self.state, self.notice = "waiting", ""
            if self.record is None:
                self.record = self._new_record(label)
            self.record["label"] = label
            key = Ed25519PrivateKey.from_private_bytes(_store.decode64(self.record["private_key"]))
            owner = self
            class Callback(BaseHTTPRequestHandler):
                def setup(self) -> None:
                    self.request.settimeout(2)
                    super().setup()

                def log_message(self, *_args: object) -> None:
                    pass

                def send_error(self, _code: int, *_args: object) -> None:
                    owner._neutral(self, False)

                def handle_callback(self) -> None:
                    owner._callback(self, attempt)

                do_GET = do_POST = do_HEAD = do_PUT = do_DELETE = do_OPTIONS = handle_callback

            server = HTTPServer(("127.0.0.1", 0), Callback)
            server.timeout = 0.2
            attempt = Attempt(self.generation, key, server)
            self.attempt = attempt
            self._publish()  # GTK can render/Cancel while the provider is busy
            self._save()  # preserve installation identity even before exchange
            if not self._current(attempt):
                self._finish_cancel(attempt)
                return
            self._publish()
        try:
            status, reply = self._request("/auth/native/start", dict(challenge_method="S256",
                challenge=_store.encode64(hashlib.sha256(attempt.verifier.encode("ascii")).digest()),
                state=attempt.state, installation_key=attempt.public_key, label=label, platform="linux",
                callback=attempt.callback))
            if (status != 201 or set(reply) != {"status", "start_id", "browser_url", "expires_at"}
                    or reply["status"] != "started" or type(reply["start_id"]) is not str
                    or re.fullmatch(START_ID, reply["start_id"]) is None
                    or reply["browser_url"] != self.origin + "/signin/native/" + reply["start_id"]):
                raise AccountError("protocol")
            deadline = timestamp(reply["expires_at"])
            if not time.time() < deadline <= time.time() + 15 * 60 + 1:
                raise AccountError("protocol")
            with self.lock:
                if not self._current(attempt):
                    return
                attempt.start_id, attempt.deadline = reply["start_id"], deadline
                self._thread(self._listen, attempt)
                launch_browser(reply["browser_url"])
        except Exception as exc:
            with self.lock:
                if self._current(attempt):
                    category = exc.category if isinstance(exc, AccountError) else "protocol"
                    self.state = "sign_in_again" if category == "denied" else category
                    self._stop_attempt()
                    self._publish()

    def _current(self, attempt: Attempt) -> bool:
        return (not self.closed and not self.signing_out and not attempt.cancelled.is_set() and self.attempt is attempt
                and attempt.generation == self.generation)

    def _thread(self, operation: object, *args: object) -> bool:
        with self.control:
            if self.closed:
                return False
            self.threads = [thread for thread in self.threads if thread.is_alive()]
            thread = threading.Thread(target=operation, args=args, daemon=True)
            self.threads.append(thread)
            thread.start()
            return True

    def _listen(self, attempt: Attempt) -> None:
        try:
            while True:
                with self.lock:
                    if not self._current(attempt):
                        return
                    if time.time() >= attempt.deadline:
                        self.state = "sign_in_again"
                        self._stop_attempt()
                        self._publish()
                        return
                attempt.server.handle_request()
        except (OSError, ValueError):
            pass  # cancellation closes this listener
        finally:
            attempt.server.server_close()

    def _callback(self, handler: object, attempt: Attempt) -> None:
        accepted = False
        with self.lock:
            try:
                path = urlsplit(handler.path)
                params = parse_qsl(path.query, keep_blank_values=True, strict_parsing=True)
                values = dict(params)
                if (handler.command != "GET" or path.path != CALLBACK_PATH or path.fragment
                        or path.scheme or path.netloc or "%" in handler.path or "+" in handler.path
                        or len(params) != 2 or set(values) != {"code", "state"}
                        or handler.headers.get_all("Host") != [f"127.0.0.1:{attempt.server.server_port}"]
                        or not self._current(attempt) or attempt.consumed
                        or time.time() >= attempt.deadline or not attempt.start_id):
                    raise ValueError()
                _store.decode64(values["code"])
                if not secrets.compare_digest(values["state"], attempt.state):
                    raise ValueError()
                attempt.consumed, accepted = True, True
            except Exception:
                pass
        self._neutral(handler, accepted)
        if accepted:
            self._thread(self._exchange, attempt, values["code"])

    def _neutral(self, handler: object, accepted: bool) -> None:
        body = b"<!doctype html><title>HappyRanch</title><p>You can return to HappyRanch.</p>"
        handler.send_response(200 if accepted else 400)
        for key, value in (("Cache-Control", "no-store"), ("Pragma", "no-cache"),
                           ("Referrer-Policy", "no-referrer"), ("Content-Type", "text/html; charset=utf-8"),
                           ("Content-Security-Policy", "default-src 'none'"), ("Content-Length", str(len(body)))):
            handler.send_header(key, value)
        handler.end_headers()
        if handler.command != "HEAD":
            try:
                handler.wfile.write(body)
            except OSError:
                pass

    def _exchange(self, attempt: Attempt, code: str) -> None:
        with self.lock:
            if not self._current(attempt):
                return
        frame = ("\n".join(("HappyRanch.NativeExchange.v1", self.environment, self.origin, "POST",
            "/auth/native/exchange", attempt.start_id, code, attempt.verifier, attempt.state,
            attempt.callback, attempt.public_key)) + "\n").encode("ascii")
        try:
            status, reply = self._request("/auth/native/exchange", dict(start_id=attempt.start_id,
                code=code, verifier=attempt.verifier, state=attempt.state,
                signature=_store.encode64(attempt.key.sign(frame))))
            if status != 200:
                raise AccountError("protocol")
            value = session_json(reply)
            with self.lock:
                if not self._current(attempt):
                    return
                self.record["session"] = value
                self._save()
                if attempt.cancelled.is_set():
                    self._clear_session()
                    self.state = "signed_out"
                    self._stop_attempt()
                    self._publish()
                    return
                if self.closed:
                    return
                self.usable, self.state = True, "signed_in"
                self._stop_attempt()
                self._publish()
        except AccountError as exc:
            with self.lock:
                if self._current(attempt):
                    self.state = "unavailable" if exc.category == "unavailable" else "sign_in_again"
                    self._stop_attempt()  # a consumed code is never replayed
                    self._publish()

    def _refresh(self, previous: dict) -> None:
        with self.lock:
            while self.refreshing:
                self.lock.wait()
            if self.closed or self.signing_out or self.record is None or self.record["session"] is None:
                raise AccountError("denied")
            current = self.record["session"]
            if current["access_token"] != previous["access_token"]:
                return  # delayed 401 of a retired access token uses the winner
            self.refreshing = True
            generation = self.generation
        issued, invalidated = False, False
        try:
            with self.lock:
                if generation != self.generation or self.record is None or self.record["session"] is not current:
                    raise AccountError("denied")
                # Confirm key-only custody before presenting a one-use refresh.
                # A crash, lost response or later provider outage cannot leave
                # an issued predecessor restorable. Failure here issues nothing.
                try:
                    self.store.save(_store.SecretRecord(self.record, session=None))
                except _store.StoreError:
                    self.saved = False
                    raise AccountError("unavailable") from None
                invalidated, self.saved = True, False
                if self.closed:
                    raise AccountError("denied")
                issued = True
            status, reply = self._request("/auth/native/refresh", {"refresh_token": current["refresh_token"]})
            if status != 200:
                raise AccountError("protocol")
            value = session_json(reply, current)
            with self.lock:
                if generation != self.generation:
                    raise AccountError("denied")
                self.record["session"] = value
                self._save()  # save/readback before waiters; no stale predecessor remains
                self._publish()
        except AccountError as exc:
            if exc.category == "protocol" and exc.status == 0:
                exc = AccountError("unavailable")  # invalid successor is an ambiguous rotation
            with self.lock:
                if generation == self.generation and self.record is not None:
                    if invalidated:
                        if issued and exc.status == 503:
                            self._save()  # definite nonconsumption may retain the predecessor
                        else:
                            self.generation += 1
                            self.record["session"], self.saved = None, True
                    self.state = "sign_in_again" if exc.category == "denied" else "unavailable"
                    self.usable = False
                    self._publish()
            raise exc from None
        finally:
            with self.lock:
                self.refreshing = False
                self.lock.notify_all()

    def recheck(self) -> bool:
        with self.lock:
            if self.closed or self.signing_out or self.record is None or self.record["session"] is None:
                return False
            value, generation = self.record["session"], self.generation
        try:
            try:
                status, reply = self._request("/auth/native/sessions", access=value["access_token"])
            except AccountError as exc:
                if exc.category != "denied":
                    raise
                self._refresh(value)
                with self.lock:
                    if self.closed or self.signing_out:
                        return False
                    if self.record is None or self.record["session"] is None:
                        raise AccountError("denied")
                    value = self.record["session"]
                status, reply = self._request("/auth/native/sessions", access=value["access_token"])
            if status != 200 or set(reply) != {"sessions"} or type(reply["sessions"]) is not list:
                raise AccountError("protocol")
            with self.lock:
                if generation != self.generation or self.closed or self.signing_out:
                    return False
                self.usable, self.state = True, "signed_in"
                self._publish()
            return True
        except AccountError as exc:
            with self.lock:
                if generation == self.generation and not self.signing_out and not self.closed:
                    self.usable = False
                    if exc.category == "denied":
                        self._clear_session()
                    self.state = "sign_in_again" if exc.category == "denied" else "unavailable" if exc.category == "unavailable" else "protocol"
                    self._publish()
            return False

    def retry(self) -> None:
        with self.lock:
            session = self.record is not None and self.record["session"] is not None
        if session:
            self.recheck()
        else:
            self.start()

    def sign_out(self) -> None:
        # Drain an already-issued refresh before selecting logout's winning
        # access generation. Block new refresh/access admission while draining.
        with self.lock:
            if self.closed:
                return
            if self.signing_out:
                while self.signing_out:
                    self.lock.wait()
                return
            self.signing_out = True
            while self.refreshing:
                self.lock.wait()
            self.generation += 1
            self._stop_attempt()
            value = self.record["session"] if self.record else None
            self.usable = False
        confirmed = True
        try:
            if value is not None:
                # Only expired access needs a refresh. No refresh replay/retry.
                if timestamp(value["access_expires_at"]) <= time.time():
                    with self.lock:
                        # Logout owns this rotation while admission is sealed.
                        # Confirm key-only custody before issuing its predecessor,
                        # even if the provider fails before final deletion.
                        self.store.save(_store.SecretRecord(self.record, session=None))
                        self.saved = False
                    status, reply = self._request("/auth/native/refresh", {"refresh_token": value["refresh_token"]})
                    if status != 200:
                        raise AccountError("protocol")
                    value = session_json(reply, value)
                status, _reply = self._request("/auth/native/logout", {}, value["access_token"])
                confirmed = status == 204
        except (AccountError, _store.StoreError):
            confirmed = False
        finally:
            with self.lock:
                try:
                    self.store.delete()  # includes key; fresh readback inside delete
                    self.removal_uncertain = False
                except _store.StoreError:
                    self.removal_uncertain = True
                self.record, self.saved = None, False
                self.state, self.notice = "signed_out", "" if confirmed else "local_sign_out"
                self.signing_out = False
                self._publish()
                self.lock.notify_all()

    def request_close(self) -> None:
        """Seal admission/publication without waiting for a custody provider."""
        with self.control:
            self.closed = True
            pending = self.attempt
            if pending is not None:
                pending.cancelled.set()

    def close(self) -> None:
        self.request_close()
        with self.lock:
            # Keep this epoch alive until an issued rotation has durably saved
            # its successor or invalidated its predecessor (including ambiguity).
            while self.refreshing:
                self.lock.wait()
            self.generation += 1
            self._stop_attempt()
        with self.control:
            threads = tuple(self.threads)
        for thread in threads:
            if thread is not threading.current_thread():
                thread.join()
