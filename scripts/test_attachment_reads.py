"""P1R standalone socket checks; no daemon, tailnet or lab workflow.

Run: PYTHONPATH=$PWD uv run --frozen pytest scripts/test_attachment_reads.py -v -s
"""
from __future__ import annotations

import http.client
import hashlib
import json
import socket
import socketserver
import threading
import time
import select
import multiprocessing
import tracemalloc
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest

from runtime.remote_access.authorization import AuthorizationVerifier, AuthorizationVerdict, DeviceAuthorization, TrustState
from runtime.remote_access.credentials import StaticDaemonCredentialProvider
from runtime.remote_access.forwarding import HttpLoopbackForwarder, LoopbackTarget
from runtime.remote_access.gateway import ConnectorGateway, GatewayContext
from runtime.remote_access.httpd import BaseConnectorHandler, serve_decision
from runtime.remote_access.identity import ConnectorIdentity, DeviceProof, ProofVerdict, SingleUseGuard, StaticProofVerifier
from runtime.remote_access.policy import PolicyEnvelope, RoutePolicyConsumer
from runtime.remote_access.revocation import RevocationCoordinator
from runtime.remote_access.stripping import CredentialScanner
from runtime.remote_access import attachment_reads

LIMIT = 10_485_760
ATTACHMENT = "/api/v1/orgs/synthetic/threads/THR-1/attachments/file"
BEARER = "synthetic-attachment-bearer"
HEAD_LIMIT = 65_536


def wait_for(predicate, timeout=3):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    assert predicate(), "bounded wait expired"


class Upstream(socketserver.ThreadingTCPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, action):
        self.action = action
        self.requests = []
        self.errors = []
        self.seen = threading.Event()
        self.release = threading.Event()
        owner = self

        class Handler(socketserver.StreamRequestHandler):
            def handle(self):
                request = self.rfile.readline()
                headers = {}
                while line := self.rfile.readline():
                    if line == b"\r\n":
                        break
                    key, value = line.decode().split(":", 1)
                    headers[key.lower()] = value.strip()
                owner.requests.append((request, headers))
                assert headers["authorization"] == "Bearer " + BEARER
                owner.seen.set()
                try:
                    owner.action(self.request, owner)
                except (BrokenPipeError, ConnectionResetError):
                    pass
                except Exception as exc:
                    owner.errors.append(type(exc).__name__)

        super().__init__(("127.0.0.1", 0), Handler)


def response(size, framing="length", *, status=200, declared=None, pattern=b"x", extra=b"", finish_chunked=True):
    def action(sock, owner):
        headers = b"HTTP/1.1 " + str(status).encode() + b" synthetic\r\nConnection: close\r\n"
        if framing == "length":
            headers += b"Content-Length: " + str(size if declared is None else declared).encode() + b"\r\n"
        elif framing == "chunked":
            headers += b"Transfer-Encoding: chunked\r\n"
        sock.sendall(headers + extra + b"\r\n")
        block = (pattern * (65536 // len(pattern) + 1))[:65536]
        remaining = size
        while remaining:
            payload = block[:min(len(block), remaining)]
            if framing == "chunked":
                sock.sendall(f"{len(payload):x}\r\n".encode() + payload + b"\r\n")
            else:
                sock.sendall(payload)
            remaining -= len(payload)
        if framing == "chunked" and finish_chunked:
            sock.sendall(b"0\r\nX-Trailer: done\r\n\r\n")
    return action


@contextmanager
def connector(action, *, pinned=False):
    from runtime.remote_access.supervisor import ConnectorConfig, ConnectorSupervisor
    from runtime.remote_access.state import InMemoryTrustStateStore
    upstream = Upstream(action)
    upstream_thread = threading.Thread(target=upstream.serve_forever, daemon=True)
    upstream_thread.start()
    now = datetime.now(timezone.utc)
    identity = ConnectorIdentity(tenant_id="tenant", home_id="home", connector_id="connector")
    trust = TrustState(identity, 1, 0)
    trust.apply_pairing(DeviceAuthorization("device", "tenant", "home", 1, now + timedelta(hours=1)))
    artifact = json.loads(Path("runtime/remote_access/route_policy.json").read_text())
    policy = RoutePolicyConsumer.from_envelope(PolicyEnvelope(
        schema_version=1, artifact_version=artifact["version"], artifact=artifact,
        issued_at=now - timedelta(seconds=1), max_age_seconds=3600, revision=1, state="active",
    ), now=now)
    supervisor = ConnectorSupervisor(config=ConnectorConfig(), state_store=InMemoryTrustStateStore(trust),
                                     policy=policy, notify_fn=lambda state: True)
    registry = supervisor.registry
    forwarder = HttpLoopbackForwarder(LoopbackTarget("127.0.0.1", upstream.server_address[1]))
    gateway = ConnectorGateway()

    def context(now):
        return GatewayContext(
            identity, DeviceProof(device_id="device", tenant_id="tenant", home_id="home", nonce="synthetic",
                                  issued_at=now - timedelta(seconds=1), expires_at=now + timedelta(minutes=5)),
            StaticProofVerifier(ProofVerdict(True)), SingleUseGuard(), AuthorizationVerifier(trust),
            policy, StaticDaemonCredentialProvider(BEARER), forwarder, registry, CredentialScanner(), now,
            pinned_admission=AuthorizationVerdict(True, device_id="device", authorization_epoch=1) if pinned else None,
        )

    class Handler(BaseConnectorHandler):
        def serve_request(self, request, now):
            try:
                serve_decision(self, gateway.decide(request, context(now)))
            except (BrokenPipeError, ConnectionResetError):
                pass  # expected when the cancellation case has closed its client

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server_thread = threading.Thread(target=server.serve_forever, daemon=True)
    server_thread.start()
    fixture = SimpleNamespace(server=server, upstream=upstream, registry=registry, trust=trust,
                              context=context, gateway=gateway, supervisor=supervisor, port=server.server_address[1])
    try:
        yield fixture
    finally:
        supervisor.shutdown()
        upstream.release.set()
        server.shutdown()
        server.server_close()
        upstream.shutdown()
        upstream.server_close()
        server_thread.join(2)
        upstream_thread.join(2)
        assert not upstream.errors, upstream.errors


def fetch(fixture, path=ATTACHMENT, *, method="GET", headers=None):
    connection = http.client.HTTPConnection("127.0.0.1", fixture.port, timeout=15)
    try:
        connection.request(method, path, headers=headers or {})
        result = connection.getresponse()
        return result.status, dict(result.getheaders()), result.read()
    finally:
        connection.close()


def sized_head(total, *, many=False, interim=b"", status=200, size=18):
    disposition = b"attachment; filename*=UTF-8''" + b"%E6%96%87" * 512 + b".bin"
    head = (interim + f"HTTP/1.1 {status} synthetic\r\nConnection: close\r\nContent-Length: {size}\r\n".encode()
            + b'ETag: "head-bound"\r\nContent-Range: bytes 0-17/100\r\nContent-Disposition: '
            + disposition + b"\r\n")
    remaining = total - len(head) - 2
    lines = 64 if many else 1
    for index in range(lines):
        prefix = f"X-Pad-{index}: ".encode()
        length = remaining // (lines - index)
        assert length >= len(prefix) + 2
        head += prefix + b"x" * (length - len(prefix) - 2) + b"\r\n"
        remaining -= length
    head += b"\r\n"
    assert len(head) == total
    return head, disposition.decode()


@pytest.mark.parametrize("many", [False, True], ids=["single", "many"])
@pytest.mark.parametrize("over", [False, True], ids=["exact", "one-over"])
def test_response_head_bound(many, over):
    head, disposition = sized_head(HEAD_LIMIT + int(over), many=many)
    eof = threading.Event()

    def action(sock, owner):
        sock.sendall(head + b"private-body-12345")
        sock.shutdown(socket.SHUT_WR)
        sock.settimeout(2)
        assert sock.recv(1) == b""
        eof.set()

    with connector(action) as fixture:
        status, headers, body = fetch(fixture)
        headers = {k.lower(): v for k, v in headers.items()}
        if over:
            assert status == 403
            assert json.loads(body) == {"error": "daemon_unavailable"}
            assert not {"etag", "content-range", "content-disposition", "x-pad-0"} & headers.keys()
            assert b"private-body" not in body
        else:
            assert status == 200 and body == b"private-body-12345"
            assert headers["content-disposition"] == disposition
            assert headers["etag"] == '"head-bound"'
        assert eof.wait(2)
        wait_for(lambda: fixture.registry.open_count() == 0 and attachment_reads._slots._value == 4)


@pytest.mark.parametrize("status", [200, 206, 304])
@pytest.mark.parametrize("interim_status", [100, 103])
@pytest.mark.parametrize("over", [False, True], ids=["exact", "one-over"])
def test_interim_heads_share_budget(status, interim_status, over):
    # Each individual head fits. Only the cumulative wire-byte boundary can
    # refuse the one-over cases; include both Continue and Early Hints.
    interim = f"HTTP/1.1 {interim_status} interim\r\nX-Interim: yes\r\n\r\n".encode() * 14
    head, disposition = sized_head(HEAD_LIMIT + int(over), interim=interim, status=status,
                                   size=0 if status == 304 else 18)

    def action(sock, owner):
        sock.sendall(head + (b"" if status == 304 else b"private-body-12345"))

    with connector(action) as fixture:
        actual, headers, body = fetch(fixture)
        headers = {k.lower(): v for k, v in headers.items()}
        if over:
            assert actual == 403
            assert json.loads(body) == {"error": "daemon_unavailable"}
            assert "content-disposition" not in headers
        else:
            assert actual == status
            assert body == (b"" if status == 304 else b"private-body-12345")
            assert headers["content-disposition"] == disposition
            assert headers["content-range"] == "bytes 0-17/100"
            assert headers["etag"] == '"head-bound"'
            assert "x-interim" not in headers
        wait_for(lambda: fixture.registry.open_count() == 0 and attachment_reads._slots._value == 4)


def test_largest_head_and_body_memory():
    head, _ = sized_head(HEAD_LIMIT, many=True, size=LIMIT)
    block = b"x" * 65536
    expected = hashlib.sha256()
    for _ in range(LIMIT // len(block)):
        expected.update(block)

    def action(sock, owner):
        sock.sendall(head)
        for _ in range(LIMIT // len(block)):
            sock.sendall(block)

    with connector(action) as fixture:
        connection = http.client.HTTPConnection("127.0.0.1", fixture.port, timeout=15)
        tracemalloc.start()
        try:
            connection.request("GET", ATTACHMENT)
            result = connection.getresponse()
            digest = hashlib.sha256()
            count = 0
            while fragment := result.read(65536):
                digest.update(fragment)
                count += len(fragment)
            _, peak = tracemalloc.get_traced_memory()
        finally:
            tracemalloc.stop()
            connection.close()
        assert result.status == 200 and count == LIMIT and digest.digest() == expected.digest()
        assert result.getheader("ETag") == '"head-bound"'
        wait_for(lambda: fixture.registry.open_count() == 0 and attachment_reads._slots._value == 4)
        print("P1R largest-head/body traced bytes:", {"peak": peak, "budget": 24 * 1024 * 1024,
              "includes": "real gateway/forwarder/httpd collection and delivery plus receiving client"})
        assert peak <= 24 * 1024 * 1024


@pytest.mark.parametrize("many", [False, True], ids=["single", "many"])
def test_other_response_heads_keep_standard_parser(many):
    head, disposition = sized_head(HEAD_LIMIT + 1, many=many)

    def action(sock, owner):
        sock.sendall(head + b"private-body-12345")

    with connector(action) as fixture:
        status, headers, body = fetch(fixture, "/api/v1/orgs")
        assert status == 200 and body == b"private-body-12345"
        assert {k.lower(): v for k, v in headers.items()}["content-disposition"] == disposition
        assert attachment_reads._slots._value == 4


@pytest.mark.parametrize("framing", ["length", "chunked", "close"])
def test_overflow(framing):
    with connector(response(LIMIT + 1, framing, extra=b"ETag: private\r\nX-Upstream: private\r\n")) as fixture:
        status, headers, body = fetch(fixture)
        assert status == 502
        assert body == b'{"error":"attachment_response_too_large"}'
        assert not {"etag", "x-upstream"} & {h.lower() for h in headers}
        wait_for(lambda: attachment_reads._slots._value == 4)


@pytest.mark.parametrize("framing", ["length", "chunked", "close"])
@pytest.mark.parametrize("pattern", [b"x", b"x\n"])
def test_exact_bound(framing, pattern):
    with connector(response(LIMIT, framing, pattern=pattern)) as fixture:
        status, _, body = fetch(fixture)
        assert status == 200
        assert body == pattern * (LIMIT // len(pattern))


def test_declared_overflow_reads_no_body(monkeypatch):
    from runtime.remote_access.forwarding import HttpAttachmentHandle
    reads = []
    original = HttpAttachmentHandle.receive_bytes

    def observe(self, size):
        reads.append(size)
        return original(self, size)

    monkeypatch.setattr(HttpAttachmentHandle, "receive_bytes", observe)
    eof = threading.Event()

    def action(sock, owner):
        sock.sendall(f"HTTP/1.1 200 OK\r\nContent-Length: {LIMIT + 1}\r\n\r\n".encode())
        sock.settimeout(2)
        assert sock.recv(1) == b""
        eof.set()

    with connector(action) as fixture:
        assert fetch(fixture)[0] == 502
        assert eof.wait(2)
        assert reads == []


@pytest.mark.parametrize("actual,declared", [(511, 512), (513, 512), (0, 1)])
def test_false_length_is_unavailable(actual, declared):
    with connector(response(actual, declared=declared)) as fixture:
        status, headers, body = fetch(fixture)
        assert status == 403
        assert json.loads(body) == {"error": "daemon_unavailable"}
        assert "etag" not in {h.lower() for h in headers}
        wait_for(lambda: attachment_reads._slots._value == 4)


def test_false_short_length_overflow():
    with connector(response(LIMIT + 1, declared=1)) as fixture:
        assert fetch(fixture)[0] == 502


@pytest.mark.parametrize("framing", [
    b"z\r\nbad\r\n0\r\n\r\n", b"4\r\nabc", b"3\r\nabcXX0\r\n\r\n",
    b"3\nabc\r\n0\r\n\r\n", b"0\r\n", b"0\r\ninvalid\r\n\r\n", b"0\r\n\r\njunk",
])
def test_bad_chunk_framing(framing):
    def action(sock, owner):
        sock.sendall(b"HTTP/1.1 200 OK\r\nTransfer-Encoding: chunked\r\n\r\n" + framing)

    with connector(action) as fixture:
        status, _, body = fetch(fixture)
        assert status == 403
        assert json.loads(body) == {"error": "daemon_unavailable"}
        wait_for(lambda: attachment_reads._slots._value == 4)


@pytest.mark.parametrize("status", [200, 206, 400, 404, 500])
def test_every_body_status_is_bounded(status):
    with connector(response(LIMIT + 1, "close", status=status)) as fixture:
        assert fetch(fixture)[0] == 502


@pytest.mark.parametrize("status", [204, 205, 304])
def test_bodyless_representation_length(status):
    with connector(response(0, status=status, declared=LIMIT + 1)) as fixture:
        actual, _, body = fetch(fixture)
        assert actual == status
        assert body == b""


def test_range_headers_and_full_200():
    headers = {"Range": "bytes=10-109", "If-Range": '"first"'}
    extra = b'Content-Range: bytes 10-109/1000\r\nETag: "first"\r\nContent-Type: video/mp4\r\nAccept-Ranges: bytes\r\n'
    with connector(response(100, status=206, extra=extra)) as fixture:
        status, forwarded, body = fetch(fixture, headers=headers)
        forwarded = {k.lower(): v for k, v in forwarded.items()}
        assert status == 206 and body == b"x" * 100
        assert forwarded["content-range"] == "bytes 10-109/1000"
        assert forwarded["etag"] == '"first"'
        assert forwarded["content-type"] == "video/mp4"
        assert forwarded["accept-ranges"] == "bytes"
        assert fixture.upstream.requests[0][1]["range"] == "bytes=10-109"
        assert fixture.upstream.requests[0][1]["if-range"] == '"first"'
    with connector(response(LIMIT + 1)) as fixture:
        assert fetch(fixture, headers=headers)[0] == 502


def open_client(fixture, *, path=ATTACHMENT, small_buffer=False):
    if small_buffer:
        fixture.server.socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
    client = socket.socket()
    if small_buffer:
        client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 4096)
    client.settimeout(3)
    client.connect(("127.0.0.1", fixture.port))
    client.sendall(f"GET {path} HTTP/1.1\r\nHost: synthetic\r\nConnection: close\r\n\r\n".encode())
    return client


def stalled(drip=False):
    def action(sock, owner):
        sock.sendall(f"HTTP/1.1 200 OK\r\nContent-Length: {LIMIT}\r\n\r\n".encode())
        owner.body_started.set()
        sock.settimeout(3)
        while not owner.release.wait(0.02):
            readable, _, _ = select.select([sock], [], [], 0)
            if readable and sock.recv(1) == b"":
                owner.peer_closed.set()
                return
            if drip:
                try:
                    sock.sendall(b"x")
                except (BrokenPipeError, ConnectionResetError):
                    owner.peer_closed.set()
                    return
    return action


@pytest.mark.parametrize("drip", [False, True])
@pytest.mark.parametrize("termination", ["disconnect", "disconnect-queued", "revoke", "stop"])
def test_collection_interrupts_blocked_read(drip, termination):
    with connector(stalled(drip)) as fixture:
        fixture.upstream.body_started = threading.Event()
        fixture.upstream.peer_closed = threading.Event()
        client = open_client(fixture)
        try:
            assert fixture.upstream.body_started.wait(2)
            wait_for(lambda: fixture.registry.open_count() == 1)
            time.sleep(0.05)  # reader is blocked; a large read(n) would hide the drip
            started = time.monotonic()
            if termination.startswith("disconnect"):
                if termination == "disconnect-queued":
                    client.sendall(b"ignored pipelined bytes")
                client.close()
            elif termination == "revoke":
                RevocationCoordinator(fixture.trust, fixture.registry).revoke(1)
            else:
                fixture.supervisor.shutdown()
            assert fixture.upstream.peer_closed.wait(2)
            wait_for(lambda: fixture.registry.open_count() == 0 and attachment_reads._slots._value == 4)
            assert time.monotonic() - started < 2
        finally:
            client.close()


def test_delivery_revocation():
    with connector(response(LIMIT)) as fixture:
        client = open_client(fixture, small_buffer=True)
        try:
            assert client.recv(1) == b"H"  # headers reached client: collection completed
            wait_for(lambda: fixture.registry.open_count() == 1)
            started = time.monotonic()
            RevocationCoordinator(fixture.trust, fixture.registry).revoke(1)
            assert time.monotonic() - started < 2
            assert attachment_reads._slots._value == 4
            received = 1
            while data := client.recv(65536):
                received += len(data)
            assert received < LIMIT
        finally:
            client.close()


@pytest.mark.parametrize("drip", [False, True])
@pytest.mark.parametrize("termination", ["disconnect", "revoke", "stop"])
def test_stalled_headers_are_interruptible(drip, termination):
    eof = threading.Event()
    progress = threading.Event()

    def action(sock, owner):
        drips = 0
        if drip:
            sock.sendall(b"HTTP/1.1 200 OK\r\nX-Drip: ")
        while not owner.release.wait(0.02):
            readable, _, _ = select.select([sock], [], [], 0)
            if readable and sock.recv(1) == b"":
                eof.set()
                return
            if drip:
                try:
                    sock.sendall(b"x")
                    drips += 1
                    if drips == 2:
                        progress.set()
                except (BrokenPipeError, ConnectionResetError):
                    eof.set()  # cancellation can race the next drip write
                    return

    with connector(action) as fixture:
        client = open_client(fixture)
        try:
            assert fixture.upstream.seen.wait(2)
            wait_for(lambda: fixture.registry.open_count() == 1)
            if drip:
                assert progress.wait(2)  # unfinished header has made real wire progress
            started = time.monotonic()
            if termination == "revoke":
                RevocationCoordinator(fixture.trust, fixture.registry).revoke(1)
            elif termination == "disconnect":
                client.close()
            else:
                fixture.supervisor.shutdown()
            assert eof.wait(2)
            wait_for(lambda: fixture.registry.open_count() == 0 and attachment_reads._slots._value == 4)
            assert time.monotonic() - started < 2
        finally:
            client.close()


@pytest.mark.parametrize("delivery", [False, True])
def test_pinned_device_revocation(delivery):
    action = response(LIMIT) if delivery else stalled(True)
    with connector(action, pinned=True) as fixture:
        fixture.upstream.body_started = threading.Event()
        fixture.upstream.peer_closed = threading.Event()
        client = open_client(fixture, small_buffer=delivery)
        try:
            if delivery:
                assert client.recv(1) == b"H"
            else:
                assert fixture.upstream.body_started.wait(2)
            wait_for(lambda: fixture.registry.open_count() == 1)
            started = time.monotonic()
            RevocationCoordinator(fixture.trust, fixture.registry).revoke_device("device", 2, persist=lambda: None)
            assert time.monotonic() - started < 2
            assert fixture.registry.open_count() == 0
            assert attachment_reads._slots._value == 4
            if not delivery:
                assert fixture.upstream.peer_closed.wait(2)
        finally:
            client.close()


def test_delivery_no_progress_timeout():
    with connector(response(LIMIT)) as fixture:
        client = open_client(fixture, small_buffer=True)
        try:
            assert client.recv(1) == b"H"
            started = time.monotonic()
            wait_for(lambda: attachment_reads._slots._value == 4, timeout=12)
            assert 9 <= time.monotonic() - started < 12
            assert fixture.registry.open_count() == 0
        finally:
            client.close()


def test_slow_progress_finishes():
    size = 1024 * 1024
    with connector(response(size)) as fixture:
        client = open_client(fixture, small_buffer=True)
        try:
            started = time.monotonic()
            data = bytearray()
            while fragment := client.recv(4096):
                data.extend(fragment)
                time.sleep(0.045)
            assert time.monotonic() - started > 10
            header, body = data.split(b"\r\n\r\n", 1)
            assert b"200" in header.split(b"\r\n")[0]
            assert body == b"x" * size
            wait_for(lambda: attachment_reads._slots._value == 4)
        finally:
            client.close()


def test_normalized_scope_and_denials():
    from runtime.remote_access.models import NormalizedTarget
    matcher_cases = [
        ("GET", ATTACHMENT, "http", True),
        ("GET", "/api/v1/orgs/synthetic/artifacts/nested/name", "http", True),
        ("GET", "/api/v1/orgs/synthetic/artifacts", "http", False),
        ("GET", ATTACHMENT + "/suffix", "http", False),
        ("HEAD", ATTACHMENT, "http", False),
        ("GET", ATTACHMENT, "sse", False),
        ("GET", ATTACHMENT, "websocket", False),
    ]
    for method, path, stream, expected in matcher_cases:
        target = NormalizedTarget(method, path, None, False, path)
        assert attachment_reads.guards_attachment(target, stream) is expected
    with connector(response(LIMIT + 1)) as fixture:
        assert fetch(fixture, ATTACHMENT.replace("attachments", "%61ttachments"))[0] == 502
        count = len(fixture.upstream.requests)
        for method, path in [("HEAD", ATTACHMENT), ("GET", "/api/v1/orgs/synthetic/artifacts"),
                             ("GET", "/api/v1/orgs/synthetic/artifacts/nested/name"),
                             ("POST", "/api/v1/orgs/synthetic/artifacts"),
                             ("PUT", "/api/v1/orgs/synthetic/artifacts/nested/name")]:
            assert fetch(fixture, path, method=method)[0] == 403
        assert len(fixture.upstream.requests) == count


def test_artifact_matcher_at_gateway_without_policy_change():
    from runtime.remote_access.allowlist import AllowEntry, AllowList
    path = "/api/v1/orgs/synthetic/artifacts/nested/name"
    with connector(response(LIMIT + 1)) as fixture:
        policy = fixture.context(datetime.now(timezone.utc)).policy
        policy.allowlist = AllowList(policy.allowlist.entries + (AllowEntry("GET", path),))
        assert fetch(fixture, path)[0] == 502


@pytest.mark.parametrize("provider", ["lab", "diy", "managed", "managed-pinned"])
def test_provider_handlers_fixed_overflow(provider):
    from runtime.remote_access.diy_provider import DiyProviderAdapter, DiyProviderConfig
    from runtime.remote_access.lab_provider import LabProviderAdapter, LabProviderConfig
    from runtime.remote_access.managed_provider import ManagedProviderAdapter, ManagedProviderConfig, LINUX_IDENTITY_PROFILE
    from runtime.remote_access.pairing import PinnedPairingManager
    from runtime.remote_access.state import InMemoryTrustStateStore
    from runtime.remote_access.network import NetworkConfig

    with connector(response(LIMIT + 1)) as fixture:
        identity = fixture.trust.connector_identity
        readiness = SimpleNamespace(evaluate=lambda now: SimpleNamespace(ready=True))
        factory = lambda credential, request, now: fixture.context(now)
        if provider == "lab":
            adapter = LabProviderAdapter(config=LabProviderConfig("127.0.0.1", lab_only=True),
                                         readiness=readiness, ctx_factory=fixture.context)
        elif provider == "diy":
            adapter = DiyProviderAdapter(config=DiyProviderConfig(network=NetworkConfig()), readiness=readiness, pairing=None,
                                         identity=identity, ctx_factory=factory)
        else:
            pinned = provider == "managed-pinned"
            pairing = (PinnedPairingManager(state_store=InMemoryTrustStateStore(fixture.trust),
                                            identity=identity, registry=fixture.registry) if pinned else None)
            adapter = ManagedProviderAdapter(
                config=ManagedProviderConfig(profile=LINUX_IDENTITY_PROFILE if pinned else "",
                                             control_plane_id="synthetic-control"),
                readiness=readiness, pairing=pairing, identity=identity, ctx_factory=factory,
            )
            fixture.server.pairing = pairing
            fixture.server.control_plane_id = "synthetic-control"
        # Host each actual provider handler on the existing private test socket.
        # Synthetic admitted principals isolate serving parity; real HRID and
        # credential admission are owned by test_managed_admission.py.
        adapter._ready = True
        fixture.server.RequestHandlerClass = adapter._handler_factory()
        status, _, body = fetch(fixture)
        assert status == 502
        assert body == b'{"error":"attachment_response_too_large"}'
        wait_for(lambda: attachment_reads._slots._value == 4)


def test_read_sizes_are_bounded(monkeypatch):
    from runtime.remote_access.forwarding import HttpAttachmentHandle
    sizes = []
    received = []
    original = HttpAttachmentHandle.receive_bytes

    def observe(self, size):
        sizes.append(size)
        assert 0 < size <= min(65536, LIMIT + 1 - self._count)
        fragment = original(self, size)
        received.append(len(fragment))
        return fragment

    monkeypatch.setattr(HttpAttachmentHandle, "receive_bytes", observe)
    with connector(response(LIMIT + 1, "close")) as fixture:
        assert fetch(fixture)[0] == 502
    assert sizes
    assert sum(received) == LIMIT + 1


def test_upstream_open_failure_releases_slot():
    with connector(response(0)) as fixture:
        fixture.upstream.shutdown()
        fixture.upstream.server_close()
        status, _, body = fetch(fixture)
        assert status == 403
        assert json.loads(body) == {"error": "daemon_unavailable"}
        assert fixture.registry.open_count() == 0
        assert attachment_reads._slots._value == 4


@pytest.mark.parametrize("sse", [False, True])
def test_other_responses_remain_unbounded(sse):
    size = LIMIT + 1
    prefix, suffix = (b"data: ", b"\n\n") if sse else (b'{"text":"', b'"}')

    def action(sock, owner):
        content_type = b"text/event-stream" if sse else b"application/json"
        sock.sendall(b"HTTP/1.1 200 OK\r\nContent-Type: " + content_type
                     + f"\r\nContent-Length: {size + len(prefix) + len(suffix)}\r\n\r\n".encode() + prefix)
        remaining = size
        while remaining:
            part = b"x" * min(65536, remaining)
            sock.sendall(part)
            remaining -= len(part)
        sock.sendall(suffix)

    with connector(action) as fixture:
        status, _, body = fetch(fixture, "/api/v1/orgs/synthetic/threads/THR-1/tail" if sse else "/api/v1/orgs",
                                headers={"Accept": "text/event-stream"} if sse else {})
        assert status == 200
        assert body == prefix + b"x" * size + suffix
        assert attachment_reads._slots._value == 4


def _rss_worker(pipe):
    def hold(sock, owner):
        response(LIMIT, "chunked", finish_chunked=False)(sock, owner)
        # Four complete maximum payloads, with legal trailer progress so the
        # existing ten-second upstream idle timeout cannot release them early.
        sock.sendall(b"0\r\nX-Hold: ")
        while not owner.release.wait(0.1):
            sock.sendall(b" ")
            readable, _, _ = select.select([sock], [], [], 0)
            if readable and sock.recv(1) == b"":
                return
        sock.sendall(b"\r\n\r\n")

    with connector(hold) as fixture:
        fixture.server.socket.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
        pipe.send(fixture.port)
        while command := pipe.recv():
            if command == "deliver":
                fixture.upstream.release.set()
            else:
                pipe.send((attachment_reads._slots._value, fixture.registry.open_count(),
                           len(fixture.upstream.requests)))


def _rss(pid):
    values = {}
    for line in Path(f"/proc/{pid}/smaps_rollup").read_text().splitlines()[1:]:
        key, value = line.split(":", 1)
        if key in {"Rss", "Pss", "Anonymous"}:
            values[key] = int(value.split()[0]) * 1024
    return values


@pytest.mark.skipif(not Path("/proc/self/smaps_rollup").exists(), reason="Linux RSS venue required")
def test_four_slots_wait_release_busy_and_rss():
    context = multiprocessing.get_context("spawn")
    parent, child = context.Pipe()
    process = context.Process(target=_rss_worker, args=(child,))
    process.start()
    clients = []
    stop = threading.Event()
    samples = []
    sampler = None
    try:
        assert parent.poll(10)
        port = parent.recv()
        fixture = SimpleNamespace(port=port)
        baseline = _rss(process.pid)

        def sample():
            while not stop.wait(0.002):
                samples.append(_rss(process.pid))

        def stats():
            parent.send("stats")
            assert parent.poll(2)
            return parent.recv()

        sampler = threading.Thread(target=sample)
        sampler.start()
        for _ in range(4):
            clients.append(open_client(fixture))
        wait_for(lambda: stats() == (0, 4, 4))
        time.sleep(0.5)  # four full maximum bodies await EOF
        clients.append(open_client(fixture))  # fifth must wait, holding no upstream/body
        started = time.monotonic()
        clients.append(open_client(fixture))
        time.sleep(0.2)
        assert stats() == (0, 4, 4)
        clients[0].close()
        wait_for(lambda: stats() == (0, 4, 5))  # one waiter succeeds after first slot release
        readable, _, _ = select.select(clients[4:], [], [], 11)
        assert len(readable) == 1
        assert 9.8 <= time.monotonic() - started < 12
        busy = readable[0]
        busy_response = http.client.HTTPResponse(busy)
        busy_response.begin()
        assert busy_response.status == 503
        assert busy_response.read() == b'{"error":"attachment_reads_busy"}'
        winner = next(client for client in clients[4:] if client is not busy)
        assert stats() == (0, 4, 5)
        parent.send("deliver")  # complete all four collections, then stall delivery
        for client in clients[1:4] + [winner]:
            assert client.recv(1) == b"H"
        held = _rss(process.pid)
        for client in clients:
            client.close()
        wait_for(lambda: stats()[:2] == (4, 0))
        peak = {key: max(item[key] for item in samples) for key in baseline}
        delta = peak["Rss"] - baseline["Rss"]
        print("P1R process memory bytes:", {"baseline": baseline, "peak": peak, "delivery": held,
              "peak_rss_delta": delta, "per_slot_delta": delta / 4,
              "includes": "Python allocator/thread/socket/framework overhead and bounded synthetic upstream; clients in parent"})
        assert delta <= 4 * 24 * 1024 * 1024
        stop.set()
        sampler.join(2)
        parent.send(None)
        process.join(5)
        assert process.exitcode == 0
    finally:
        stop.set()
        if sampler is not None:
            sampler.join(2)
        for client in clients:
            client.close()
        if process.is_alive():
            parent.send(None)
            process.join(5)
        if process.is_alive():
            process.terminate()
            process.join(3)
        parent.close()
        child.close()
