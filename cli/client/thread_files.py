"""Bounded private thread transfers and reconciliation of original operation IDs."""
from __future__ import annotations

import base64
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
import time
from uuid import UUID, uuid4

import httpx

from cli.client.client import OpcClient

CHUNK_BYTES = 2_097_152
MAX_BYTES = 1_000_000_000
LEGACY_BYTES = 10 * 1024 * 1024
RETRIES = 3
TRANSFER_TIMEOUT = httpx.Timeout(120.0, connect=10.0)


class TransferError(Exception):
    def __init__(self, message: str, exit_code: int = 4) -> None:
        super().__init__(message)
        self.exit_code = exit_code


def identifier(value: str) -> str:
    try:
        if str(UUID(value)) != value:
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        raise TransferError("expected a canonical operation/send UUID", 2) from None
    return value


def control_for(payload: dict, *, agent: str, thread_id: str | None) -> dict:
    if payload.get("invocation_token") is not None:
        proof = dict(kind="invocation", agent_id=agent, thread_id=thread_id,
                     invocation_token=payload["invocation_token"])
    elif agent != "founder":
        proof = dict(kind="task", agent_id=agent, task_id=payload.get("task_id"),
                     session_id=payload.get("session_id"))
    else:
        proof = dict(kind="founder")
    return {"version": 1, "proof": proof}


def proof_headers(control: dict) -> dict[str, str]:
    raw = json.dumps(control, separators=(",", ":"), ensure_ascii=False).encode()
    if len(raw) > 4096:
        raise TransferError("file proof exceeds the protocol limit", 2)
    return {"X-HappyRanch-File-Proof": base64.urlsafe_b64encode(raw).decode().rstrip("=")}


def refusal(response: httpx.Response) -> str:
    # Never render response bodies, URLs or exception reprs: they may echo proof.
    try:
        detail = response.json().get("detail", {})
        code = detail.get("code", "request_refused")
        if not isinstance(code, str) or re.fullmatch(r"[a-z_]{1,80}", code) is None:
            code = "request_refused"
        suffix = f" max_bytes={MAX_BYTES}" if code == "attachment_too_large" else ""
        return f"HTTP {response.status_code} {code}{suffix}"
    except (ValueError, AttributeError):
        return f"HTTP {response.status_code} request_refused"


def require(response: httpx.Response) -> dict:
    if not response.is_success:
        raise TransferError(refusal(response), 3)
    try:
        result = response.json()
        if not isinstance(result, dict):
            raise ValueError
        return result
    except ValueError:
        raise TransferError("invalid server receipt; check original operation status", 5) from None


def backoff(response: httpx.Response, attempt: int) -> None:
    try:
        delay = float(response.headers.get("Retry-After", 2 ** attempt))
        if not 0 <= delay <= 30:
            raise ValueError
    except ValueError:
        # Do not retry earlier than a server-requested long/unknown delay.
        raise TransferError("server busy; Retry-After requires a later explicit retry") from None
    time.sleep(delay)


def stream_refusal(response: httpx.Response) -> str:
    """Bound error-body ingress too, including an invalid upstream response."""
    body = bytearray()
    for chunk in response.iter_raw(4096):
        if len(body) + len(chunk) > 65_536:
            return f"HTTP {response.status_code} request_refused"
        body.extend(chunk)
    return refusal(httpx.Response(response.status_code, content=bytes(body)))


def precheck(paths: list[Path], *, limit: int) -> None:
    for path in paths:
        try:
            path.name.encode("utf-8")
        except UnicodeEncodeError:
            raise TransferError("attachment filename must be valid UTF-8", 2) from None
        try:
            if not path.is_file():
                raise OSError
            size = path.stat().st_size
        except OSError:
            raise TransferError("attachment source must be a readable regular file", 2) from None
        if size > limit:
            raise TransferError(f"attachment_too_large: max_bytes={limit}", 2)


def _matches_naming_receipt(result: dict, send_id: str, thread_id: str | None) -> bool:
    destination = result.get("thread_id")
    sequence = result.get("message_seq")
    if (result.get("send_id") != send_id or not isinstance(destination, str)
            or type(sequence) is not int or not 1 <= sequence <= 9_007_199_254_740_991):
        return False
    if thread_id is not None:
        return destination == thread_id
    # next_thread_id pads positive numbers to a minimum of three digits.
    return re.fullmatch(r"THR-(?:00[1-9]|0[1-9][0-9]|[1-9][0-9]{2,})", destination) is not None


class ThreadFiles:
    def __init__(self, client: OpcClient, slug: str, control: dict) -> None:
        self.client, self.slug, self.control = client, slug, control
        self.headers = proof_headers(control)
        self.base = f"/api/v1/orgs/{slug}/thread-file-operations/"
        self.operations: list[str] = []
        self.not_admitted: set[str] = set()
        self.naming_receiver: str | None = None
        self.naming_task = False

    def pin_naming_receiver(self, receiver: str, comparison: str, *, task: bool = False) -> None:
        self.naming_receiver, self.naming_task = receiver, task
        base = f"{receiver}/threads/compose-as-agent" if task else receiver
        self.base = f"{base}/thread-file-operations/"
        self.headers["X-HappyRanch-Naming-Comparison"] = comparison

    def request(self, method: str, path: str, *, retry_busy: bool = True, **kwargs: object) -> httpx.Response:
        begin_id = path.removeprefix(self.base) if method == "PUT" and path.startswith(self.base) else None
        for attempt in range(RETRIES + 1):
            headers = {**self.headers, **({"Content-Type": "application/octet-stream"} if "content" in kwargs else {})}
            # A new Begin attempt can be admitted even after an earlier busy reply.
            if begin_id in self.operations:
                self.not_admitted.discard(begin_id)
            options = {"follow_redirects": False} if self.naming_receiver else {}
            response = self.client.request(method, path, headers=headers, timeout=TRANSFER_TIMEOUT, **options, **kwargs)
            if begin_id in self.operations and refusal(response) in ("HTTP 429 upload_busy", "HTTP 422 invalid_metadata"):
                self.not_admitted.add(begin_id)
            if not retry_busy or response.status_code != 429 or refusal(response) != "HTTP 429 upload_busy":
                return response
            if attempt == RETRIES:
                raise TransferError("HTTP 429 upload_busy: retry limit reached")
            backoff(response, attempt)
        raise AssertionError("unreachable")

    def capabilities(self) -> dict | None:
        try:
            response = self.request("GET", f"/api/v1/orgs/{self.slug}/thread-file-capabilities")
        except httpx.HTTPError:
            raise TransferError("capability check failed; no upload attempted") from None
        if response.status_code in (404, 405):
            return None
        return require(response)

    def enabled(self) -> bool:
        data = self.capabilities()
        if data is None:
            return False
        if data.get("large_uploads_enabled") is not True or data.get("capacity_configured") is not True:
            return False
        if (data.get("version"), data.get("chunk_bytes"), data.get("max_file_bytes"), data.get("max_files")) != (1, CHUNK_BYTES, MAX_BYTES, 5):
            raise TransferError("unsupported file capabilities; no upload attempted", 2)
        return True

    def status(self, operation_id: str, *, send: bool = False) -> dict:
        identifier(operation_id)
        path = (f"/api/v1/orgs/{self.slug}/thread-message-operations/{operation_id}/status" if send
                else self.base + operation_id + "/status")
        if send and self.naming_receiver:
            route = f"threads/compose-as-agent/status/{operation_id}" if self.naming_task else f"thread-message-operations/{operation_id}/status"
            path = f"{self.naming_receiver}/{route}"
        result = require(self.request("POST", path, json=self.control))
        if send and self.naming_receiver and result.get("send_id") != operation_id:
            raise TransferError("unattributable send status; delivery unknown", 5)
        return result

    def cancel(self, operation_id: str) -> dict:
        identifier(operation_id)
        try:
            response = self.request("POST", self.base + operation_id + "/cancel", json=self.control)
            if response.status_code < 500:
                return require(response)
        except httpx.HTTPError:
            pass
        try:
            status = self.status(operation_id)
            if status.get("state") in ("cancelled", "failed", "expired"):
                return status
        except (TransferError, httpx.HTTPError):
            pass
        raise TransferError("cancel result unknown; check original operation status", 5)

    def recovery_receipt(self, *, state: str = "unknown", send_id: str | None = None) -> None:
        result = dict(version=1, state=state, operation_ids=[op for op in self.operations if op not in self.not_admitted])
        if send_id is not None:
            result["send_id"] = send_id
            result["check_status"] = "threads message-status " + send_id
        else:
            result["check_status"] = "threads attachments status <operation-uuid>"
        if self.naming_receiver:
            result["naming_generation"] = self.naming_receiver.rsplit("/", 1)[1]
            result["check_status"] += " --naming-generation " + result["naming_generation"]
        print(json.dumps(result))

    def cancel_all(self) -> bool:
        results = []
        for operation_id in self.operations:
            if operation_id in self.not_admitted:
                continue
            try:
                data = self.cancel(operation_id)
                state = data.get("state")
                confirmed = state in ("cancelled", "failed", "expired")
                results.append(dict(operation_id=operation_id, cancel="confirmed" if confirmed else "unconfirmed", state=state))
            except (Exception, KeyboardInterrupt):
                results.append(dict(operation_id=operation_id, cancel="unknown"))
        if results:
            print(json.dumps(dict(version=1, operations=results)))
        return all(result["cancel"] == "confirmed" for result in results)

    def _effect(self, method: str, operation_id: str, suffix: str, *, states: tuple[str, ...],
                next_index: int | None = None, **kwargs: object) -> dict:
        """Only an identical chunk may replay after status proves it unapplied."""
        for attempt in range(2):
            try:
                response = self.request(method, self.base + operation_id + suffix, **kwargs)
                if response.status_code < 500:
                    data = require(response)
                    if data.get("state") not in states:
                        raise TransferError("upload stopped; check operation status", 5)
                    return data
            except (httpx.HTTPError, TransferError) as exc:
                if isinstance(exc, TransferError) and exc.exit_code != 5:
                    raise
            try:
                data = self.status(operation_id)
            except (TransferError, httpx.HTTPError):
                raise TransferError("operation result unknown; check status with the original ID", 5) from None
            if data.get("state") in states and (next_index is None or data.get("next_index") == next_index):
                return data
            if (next_index is not None and attempt == 0 and data.get("state") in states
                    and data.get("next_index") == next_index - 1):
                continue
            raise TransferError("operation stopped; check original status; no automatic retry",
                                3 if data.get("state") in ("failed", "cancelled", "expired") else 5)
        raise TransferError("chunk result unknown; check operation status", 5)

    def upload(self, path: Path, destination: dict) -> dict:
        precheck([path], limit=MAX_BYTES)
        try:
            # Nonblocking open avoids hanging if a regular path became a FIFO.
            with os.fdopen(os.open(path, os.O_RDONLY | os.O_NONBLOCK), "rb") as source:
                opened = os.fstat(source.fileno())
                if not stat.S_ISREG(opened.st_mode):
                    raise TransferError("attachment source must be a regular file", 2)
                size = opened.st_size
                if size > MAX_BYTES:
                    raise TransferError(f"attachment_too_large: max_bytes={MAX_BYTES}", 2)
                original_stat = (opened.st_dev, opened.st_ino, size, opened.st_mtime_ns)
                operation_id = str(uuid4())
                self.operations.append(operation_id)
                self._effect("PUT", operation_id, "", states=("checking",), json={
                    **self.control, "destination": destination, "display_name": path.name,
                    "content_type": mimetypes.guess_type(path.name)[0], "size_bytes": size})
                identities = []
                for phase, state, label in (("check", "checking", "checking"), ("store", "storing", "storing")):
                    source.seek(0)
                    hasher, count = hashlib.sha256(), 0
                    print(f"{label} bytes=0/{size}", file=sys.stderr)
                    index = 0
                    while chunk := source.read(CHUNK_BYTES):
                        count += len(chunk)
                        if count > size:
                            raise TransferError("source_changed: length changed between upload passes")
                        hasher.update(chunk)
                        self._effect("PUT", operation_id, f"/{phase}/{index}", states=(state,),
                                     next_index=index + 1, content=chunk)
                        index += 1
                        if index % 16 == 0:
                            print(f"{label} bytes={count}/{size}", file=sys.stderr)
                    identity = (count, hasher.hexdigest())
                    current = os.fstat(source.fileno())
                    current_stat = (current.st_dev, current.st_ino, current.st_size, current.st_mtime_ns)
                    if current_stat != original_stat or count != size or (identities and identity != identities[0]):
                        raise TransferError("source_changed: identity/length/SHA-256 changed between upload passes")
                    identities.append(identity)
                    print(f"{label} bytes={count}/{size}", file=sys.stderr)
                    if phase == "check":
                        self._effect("POST", operation_id, "/checked", states=("storing",),
                                     json={**self.control, "byte_count": count, "sha256": identity[1]})
                print("Finalizing", file=sys.stderr)
                ready = self._effect("POST", operation_id, "/finalize", states=("ready",), json=self.control)
                if (ready.get("size_bytes"), ready.get("sha256")) != identities[0]:
                    raise TransferError("server Ready identity mismatch; check operation status", 5)
                print("Ready (message not yet sent)", file=sys.stderr)
                return ready
        except OSError:
            raise TransferError("source_changed or unreadable during upload") from None

    def post_message(self, path: str, payload: dict, *, thread_id: str | None = None) -> httpx.Response:
        commit = payload.get("file_commit")
        if not commit:
            return self.client.post(path, json=payload)
        send_id = identifier(commit["send_id"])
        self.operations = list(commit["operation_ids"])
        print("Sending", file=sys.stderr)
        try:
            # A pinned final POST consumes its comparison before capacity
            # admission. Never replay it, even on upload_busy.
            response = self.request("POST", path, json=payload, retry_busy=self.naming_receiver is None)
            if (self.naming_receiver and response.status_code == 409
                    and refusal(response) == "HTTP 409 naming_comparison_required"):
                raise TransferError("Delivery unknown: comparison unavailable", 5)
            if response.status_code < 500 and not (self.naming_receiver and response.is_redirect):
                # A malformed successful reply is also uncertain.
                if response.is_success:
                    result = require(response)
                    if self.naming_receiver:
                        if not _matches_naming_receipt(result, send_id, thread_id):
                            raise TransferError("invalid send receipt; check original send status", 5)
                    elif (result.get("send_id") != send_id or not isinstance(result.get("thread_id"), str)
                            or type(result.get("message_seq")) is not int or result["message_seq"] < 1):
                        raise TransferError("invalid send receipt; check original send status", 5)
                    print("Sent", file=sys.stderr)
                else:
                    raise TransferError(refusal(response), 3)
                return response
        except (httpx.HTTPError, KeyboardInterrupt, TransferError) as exc:
            if isinstance(exc, TransferError) and exc.exit_code != 5:
                self.recovery_receipt(state="refused" if exc.exit_code == 3 else "not_admitted", send_id=send_id)
                raise
            interrupted = isinstance(exc, KeyboardInterrupt)
        else:
            interrupted = False
        # The original request may still complete. Reconcile before any SIGINT cancellation.
        for operation_id in commit["operation_ids"]:
            try:
                self.status(operation_id)
            except (TransferError, httpx.HTTPError, KeyboardInterrupt):
                print("Operation status unavailable", file=sys.stderr)
        try:
            status = self.status(send_id, send=True)
        except (TransferError, httpx.HTTPError, KeyboardInterrupt):
            if interrupted and not self.naming_receiver:
                self.cancel_all()
            self.recovery_receipt(send_id=send_id)
            if self.naming_receiver:
                raise TransferError("Delivery unknown: check the original send status", 5) from None
            raise TransferError("send result unknown; use threads message-status with the original ID", 5) from None
        if self.naming_receiver:
            # status() checked the original send ID. Missing fields cannot
            # establish failure, even when the state label says failed.
            match status:
                case {"state": "committed"} if _matches_naming_receipt(status, send_id, thread_id):
                    pass
                case {"state": "failed", "thread_id": None, "message_seq": None}:
                    pass
                case _:
                    self.recovery_receipt(send_id=send_id)
                    raise TransferError("Delivery unknown: check the original send status", 5)
        if status.get("state") == "committed":
            print(json.dumps(status))
            print("Sent (confirmed by status)", file=sys.stderr)
            raise SystemExit(0)
        cancelled = self.cancel_all() if interrupted and not self.naming_receiver else False
        self.recovery_receipt(state=status.get("state", "unknown"), send_id=send_id)
        # A delayed send may still commit even after upload cancellation.
        exit_code = 3 if status.get("state") == "failed" else 5
        if interrupted:
            exit_code = 130 if cancelled and status.get("state") == "failed" else 5
        raise TransferError("send stopped; check original send status; no automatic resend", exit_code)


def download(client: OpcClient, *, slug: str, thread_id: str, attachment_id: str,
             output: Path, agent: str, invocation_token: str | None) -> int:
    """Verify the server's exact representation before replacing the destination."""
    path = f"/api/v1/orgs/{slug}/threads/{thread_id}/attachments/{attachment_id}"
    params = {"agent": agent}
    control = control_for({"invocation_token": invocation_token} if invocation_token else {}, agent=agent, thread_id=thread_id)
    transfer = ThreadFiles(client, slug, control)
    # Preserve old-daemon invocation reads; new routes use the header carrier
    # even when the large-upload switch is off.
    legacy = transfer.capabilities() is None
    if legacy and invocation_token:
        params["invocation_token"] = invocation_token
    headers = {"Accept-Encoding": "identity", **({} if legacy else transfer.headers)}
    for attempt in range(RETRIES + 1):
        temporary = None
        try:
            with client.attachment_stream(path, params=params, headers=headers, timeout=TRANSFER_TIMEOUT) as response:
                if response.status_code in (429, 503):
                    code = stream_refusal(response)
                    if code in ("HTTP 429 attachment_stream_busy", "HTTP 503 attachment_reads_busy"):
                        if attempt == RETRIES:
                            raise TransferError("attachment reads busy: retry limit reached")
                        response.close()
                        backoff(response, attempt)
                        continue
                    raise TransferError(code, 3)
                if response.status_code != 200:
                    raise TransferError(stream_refusal(response), 3)
                length, etag = response.headers.get("Content-Length", ""), response.headers.get("ETag", "")
                match = re.fullmatch(r'"sha256-([0-9a-f]{64})"', etag)
                if (not length.isdecimal() or len(length) > 10 or match is None
                        or response.headers.get("Content-Encoding", "identity") != "identity"):
                    raise TransferError("download refused: missing exact byte count/SHA-256 identity")
                expected = int(length)
                if expected > MAX_BYTES:
                    raise TransferError(f"download exceeds max_bytes={MAX_BYTES}")
                digest, count = hashlib.sha256(), 0
                with tempfile.NamedTemporaryFile(mode="wb", dir=output.parent, prefix=".happyranch-", delete=False) as target:
                    temporary = Path(target.name)
                    for chunk in response.iter_raw(64 * 1024):
                        count += len(chunk)
                        if count > expected:
                            raise TransferError("download refused: byte count mismatch")
                        digest.update(chunk)
                        target.write(chunk)
                    if count != expected or digest.hexdigest() != match[1]:
                        raise TransferError("download refused: byte count/SHA-256 mismatch")
                    target.flush()
                    os.fsync(target.fileno())
                os.replace(temporary, output)
                temporary = None
                return count
        except httpx.HTTPError:
            if attempt == RETRIES:
                raise TransferError("download interrupted: retry limit reached; no complete file saved") from None
            time.sleep(2 ** attempt)
        except OSError:
            raise TransferError("cannot write download destination; no complete file saved") from None
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
    raise TransferError("download interrupted")
