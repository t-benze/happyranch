"""Managed admission through real HRID sockets; synthetic state/upstream only.

Run: PYTHONPATH=$PWD uv run --frozen pytest scripts/test_managed_admission.py -v
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import socket
import tempfile
import threading
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from runtime.remote_access import managed_provider as managed
from runtime.remote_access import supervisor as supervisor_module
from runtime.remote_access.diy_provider import DiyProviderAdapter, DiyProviderConfig
from runtime.remote_access.forwarding import ForwardingHarness
from runtime.remote_access.models import Header, RemoteRequest
from runtime.remote_access.network import NetworkConfig
from runtime.remote_access.pairing import PairingManager, PinnedPairingManager
from runtime.remote_access.policy import PolicyEnvelope, RoutePolicyConsumer
from runtime.remote_access.revocation import RevocationIncomplete
from runtime.remote_access.streams import StreamClosed, StreamRegistry
from runtime.remote_access.supervisor import ConnectorConfig, ConnectorSupervisor
from scripts.test_identity_ingress import exchange, frame

HTTP_PATH = "/api/v1/orgs"
STREAM_PATH = "/api/v1/orgs/synthetic/threads/THR-1/tail"
READY = SimpleNamespace(evaluate=lambda now: SimpleNamespace(ready=True))


def request(path=HTTP_PATH, *, credential="", body=None, headers=()):
    fields = ["Host: local", "Connection: close"]
    if credential:
        fields.append("X-HappyRanch-Device-Credential: " + credential)
    fields.extend(headers)
    if body is not None:
        fields.append("Content-Length: " + str(len(body)))
    return (("POST" if body is not None else "GET") + " " + path + " HTTP/1.1\r\n"
            + "\r\n".join(fields) + "\r\n\r\n").encode() + (body or b"")


def result(raw):
    header, body = raw.split(b"\r\n\r\n", 1)
    try:
        payload = json.loads(body)
    except json.JSONDecodeError:
        payload = body
    return int(header.split(b" ")[1]), payload


def call(path, node, route=HTTP_PATH, **kwargs):
    return exchange(str(path), frame(node.encode()) + request(route, **kwargs))


def policy_now():
    now = datetime.now(timezone.utc)
    artifact = json.loads(Path("runtime/remote_access/route_policy.json").read_text())
    consumer = RoutePolicyConsumer.from_envelope(PolicyEnvelope(
        schema_version=1, artifact_version=artifact["version"], artifact=artifact,
        issued_at=now - timedelta(seconds=1), max_age_seconds=3600, revision=1, state="active",
    ), now=now)
    # Isolate transport attribution from the separately locked route contract.
    # The shipped policy denies all WS routes. Only this synthetic consumer
    # permits an already-allowed route, to reach WS registration/closure.
    consumer.upgrade_semantics["websocket"]["allowed_templates"] = ["GET " + STREAM_PATH]
    return consumer


@contextmanager
def running(monkeypatch, *, control="protected-control", state_path=None, helper=False):
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="hr-admit-") as directory:
        root = Path(directory)
        path = root / "ingress.sock"
        token = root / "daemon.token"
        token.write_text("synthetic-daemon-bearer")
        token.chmod(0o600)
        monkeypatch.delenv("CREDENTIALS_DIRECTORY", raising=False)
        monkeypatch.setattr(managed, "INGRESS_SOCKET", path)
        monkeypatch.setattr(managed.pwd, "getpwnam", lambda name: SimpleNamespace(pw_uid=os.geteuid()))
        if helper:
            from runtime.remote_access import helper_control, release_verifier
            monkeypatch.setattr(helper_control, "CONTROL_SOCKET", str(root / "control.sock"))
            # Protected-record observation only; no live root record or verifier.
            monkeypatch.setattr(release_verifier, "_read", lambda *a, **kw: json.dumps({
                "user": "synthetic", "uid": os.getuid(), "data_home": "/opt/synthetic-release",
                "unit": release_verifier.UNIT, "fragment_path": release_verifier.FRAGMENT,
            }).encode())
        config = ConnectorConfig(
            tenant_id="tenant", home_id="home", connector_id="connector", daemon_port=12345,
            daemon_token_path=str(token), policy_path="synthetic-unused",
            state_path=str(state_path or root / "trust.json"),
            system=helper,
            managed=managed.ManagedProviderConfig(profile=managed.LINUX_IDENTITY_PROFILE,
                                                   control_plane_id=control),
        )
        supervisor = ConnectorSupervisor(config=config, readiness=READY, policy=policy_now())
        assert supervisor._start_provider(), "managed listener must start"
        try:
            yield path, supervisor
        finally:
            supervisor.shutdown()


def approve(supervisor, path, node="node-a", secret="synthetic-invite"):
    manager = supervisor._provider._pairing
    now = datetime.now(timezone.utc)
    manager.issue_invite_record(hashlib.sha256(secret.encode()).hexdigest(), now + timedelta(minutes=4))
    status, pending = result(call(path, node, "/pair/invite", body=secret.encode(), headers=(
        "X-HappyRanch-Node-ID: forged", "X-Tailscale-Control-Plane: forged",
    )))
    assert status == 200 and pending["state"] == "pending-approval", "pinned redemption must reach pending"
    state = supervisor.state_store.load().pending_approval
    assert (state.control_plane_id, state.stable_node_id) == ("protected-control", node)
    assert not supervisor.state_store.load().devices
    device = manager.approve_pending(state.generation, ("protected-control", node))
    assert device is not None
    return device, pending["completion_handle"]


def grant(supervisor, path, node="node-a", secret="synthetic-invite"):
    # Allow additional devices without the first-device assertion in approve.
    manager = supervisor._provider._pairing
    now = datetime.now(timezone.utc)
    manager.issue_invite_record(hashlib.sha256(secret.encode()).hexdigest(), now + timedelta(minutes=4))
    status, pending = result(call(path, node, "/pair/invite", body=secret.encode()))
    assert status == 200 and pending["state"] == "pending-approval", "pinned redemption must reach pending"
    record = supervisor.state_store.load().pending_approval
    assert (record.control_plane_id, record.stable_node_id) == ("protected-control", node)
    device = manager.approve_pending(record.generation, ("protected-control", node))
    assert device is not None
    status, completed = result(call(path, node, "/pair/complete", body=pending["completion_handle"].encode()))
    assert status == 200
    return device, completed["credential"]


@pytest.mark.parametrize("method,suffix", [
    ("GET", ""), ("POST", ""), ("PUT", "/SYNTH_NAME"),
    ("DELETE", "/SYNTH_NAME"), ("POST", "/key-status"),
    ("GET", "/operations/00000000-0000-0000-0000-000000000001"),
])
def test_org_secrets_local_only_unclassified_denied(monkeypatch, method, suffix):
    forwarder = ForwardingHarness()
    monkeypatch.setattr(supervisor_module, "HttpLoopbackForwarder", lambda *a, **kw: forwarder)
    with running(monkeypatch) as (path, supervisor):
        _, credential = grant(supervisor, path)
        # This control proves the genuine pinned identity reaches route policy.
        assert result(call(path, "node-a", credential=credential))[0] == 200
        assert len(forwarder.streams) == 1
        raw = request("/api/v1/orgs/synthetic/secrets" + suffix, credential=credential)
        raw = method.encode() + raw[raw.index(b" "):]
        response = exchange(str(path), frame(b"node-a") + raw)
        assert result(response) == (403, {"error": "unclassified_denied"})
        assert credential.encode() not in response
        # HTTP also uses open_stream so revocation can close an in-flight hop.
        assert len(forwarder.streams) == 1, "Secrets must not reach the daemon hop"
        assert not forwarder.forwarded


def test_ceremony_pin_bearer_and_restart(monkeypatch, tmp_path):
    monkeypatch.setattr(supervisor_module, "HttpLoopbackForwarder", lambda *a, **kw: ForwardingHarness())
    state_path = tmp_path / "state" / "trust.json"
    with running(monkeypatch, state_path=state_path) as (path, supervisor):
        assert isinstance(supervisor._provider._pairing, PinnedPairingManager)
        assert supervisor._pairing_manager is None, "identity path must never construct legacy manager"
        _, handle = approve(supervisor, path)
        for node in ("wrong-node", "node-a\t"):
            raw = call(path, node, "/pair/complete", body=handle.encode(), headers=("X-HappyRanch-Node-ID: node-a",))
            assert result(raw) == (403, {"error": "pairing_denied"})
            assert handle.encode() not in raw and node.encode() not in raw
        status, completed = result(call(path, "node-a", "/pair/complete", body=handle.encode()))
        assert status == 200
        credential = completed["credential"]
        assert result(call(path, "node-a", "/pair/complete", body=handle.encode()))[0] == 403
        raw = call(path, "wrong-node", credential=credential, headers=(
            "X-HappyRanch-Node-ID: node-a", "X-HappyRanch-Control-Plane-ID: protected-control",
        ))
        assert result(raw)[0] == 403, "valid bearer must not authorize another HRID node"
        assert credential.encode() not in raw and b"wrong-node" not in raw
        assert b"200 OK" in call(path, "node-a", credential=credential)
        assert result(call(path, "node-a", "/auth/bootstrap", credential=credential))[0] == 403
        assert result(call(path, "node-a", "/pair", body=b"synthetic-legacy-code"))[0] == 403
        assert supervisor.registry.open_count() == 0
    with running(monkeypatch, state_path=state_path) as (path, restarted):
        assert b"200 OK" in call(path, "node-a", credential=credential), "completed grants survive restart"
    with running(monkeypatch, state_path=state_path, control="other-control") as (path, _):
        raw = call(path, "node-a", credential=credential,
                   headers=("X-HappyRanch-Control-Plane-ID: protected-control",))
        assert result(raw)[0] == 403, "configured control plane must match the persisted pin"


@pytest.mark.parametrize("node", ["n" * 257, "node\tvalue", "node\x01value", "node\x7fvalue"],
                         ids=["too-many-chars", "tab", "c0", "del"])
def test_frame_accepted_pairing_refused(monkeypatch, node):
    monkeypatch.setattr(supervisor_module, "HttpLoopbackForwarder", lambda *a, **kw: ForwardingHarness())
    with running(monkeypatch) as (path, supervisor):
        _, credential = grant(supervisor, path)
        manager = supervisor._provider._pairing
        secret = "synthetic-refused-invite"
        manager.issue_invite_record(hashlib.sha256(secret.encode()).hexdigest(),
                                    datetime.now(timezone.utc) + timedelta(minutes=4))
        raw = call(path, node, "/pair/invite", body=secret.encode())
        code, payload = result(raw)
        assert code == 403, "valid HRID must map pin validation to clean denial"
        assert payload == {"error": "pairing_denied"}
        assert node.encode() not in raw and secret.encode() not in raw
        assert supervisor.state_store.load().invite_record is None, "matched invalid redemption consumes invite"
        raw = call(path, node, credential=credential)
        assert result(raw)[0] == 403 and node.encode() not in raw and credential.encode() not in raw


def test_unicode_pairing_bound(monkeypatch):
    monkeypatch.setattr(supervisor_module, "HttpLoopbackForwarder", lambda *a, **kw: ForwardingHarness())
    with running(monkeypatch) as (path, supervisor):
        node = "界" * 256  # 768 UTF-8 bytes: both frame and pin bounds permit it.
        _, credential = grant(supervisor, path, node=node)
        assert b"200 OK" in call(path, node, credential=credential)


def test_old_config_missing_control_plane_refuses_without_fallback(monkeypatch, tmp_path):
    monkeypatch.setattr(supervisor_module, "HttpLoopbackForwarder", lambda *a, **kw: ForwardingHarness())
    with running(monkeypatch, control=None) as (path, supervisor):
        config_path = tmp_path / "config.json"
        supervisor.config.to_file(config_path)
        raw = json.loads(config_path.read_text())
        del raw["managed"]["control_plane_id"]
        config_path.write_text(json.dumps(raw))
        loaded = ConnectorConfig.from_file(config_path)
        assert loaded.managed.control_plane_id is None
        loaded.to_file(config_path)
        assert json.loads(config_path.read_text())["managed"]["control_plane_id"] is None
        assert supervisor._pairing_manager is None
        for route, args in [("/pair/invite", {"body": b"synthetic-invite"}),
                            ("/pair/complete", {"body": b"0" * 64}),
                            (HTTP_PATH, {"credential": "hrpair_synthetic"})]:
            assert result(call(path, "node-a", route, **args)) == (503, {"error": "control_plane_id_missing"})
        assert supervisor._pairing_manager is None
        loaded.managed = replace(loaded.managed, control_plane_id="protected-control")
        loaded.to_file(config_path)
        assert ConnectorConfig.from_file(config_path).managed.control_plane_id == "protected-control"


class ControlledHandle:
    status = 200
    headers = ()

    def __init__(self, label, *, fail_close=False):
        self.label = label
        self.events = queue.Queue()
        self.started = threading.Event()
        self.closed = False
        self.fail_close = fail_close
        if label == "instant":
            self.events.put(b"ok\n")
            self.events.put(None)

    def receive(self):
        self.started.set()
        event = self.events.get(timeout=8)
        if self.closed:
            raise StreamClosed(self.label)
        return event

    def close(self):
        self.closed = True
        self.events.put(None)
        if self.fail_close:
            raise OSError("synthetic-close-failure")


class ControlledForwarder(ForwardingHarness):
    def __init__(self):
        super().__init__()
        self.handles = queue.Queue()
        self.delayed = threading.Event()
        self.release = threading.Event()
        self.fail_close = False

    def open_stream(self, method, path, query, headers, body, bearer, stream_id):
        # Keep the existing real outbound credential-leak check.
        self.forward_once(method, path, query, headers, body, bearer)
        assert all(h.name != "x-happyranch-device-credential" for h in headers)
        label = next((h.value for h in headers if h.name == "x-case"), "instant")
        handle = ControlledHandle(label, fail_close=self.fail_close)
        self.handles.put(handle)
        if label == "a-late":
            self.delayed.set()
            assert self.release.wait(5)
        return handle


def connect(path, node, credential, kind, label):
    client = socket.socket(socket.AF_UNIX)
    client.settimeout(4)
    client.connect(str(path))
    headers = ["X-Case: " + label]
    if kind == "sse":
        headers.append("Accept: text/event-stream")
    elif kind == "websocket":
        headers.append("Upgrade: websocket")
    client.sendall(frame(node.encode()) + request(HTTP_PATH if kind == "http" else STREAM_PATH,
                                                 credential=credential, headers=headers))
    return client


def read_all(client):
    chunks = []
    while chunk := client.recv(4096):
        chunks.append(chunk)
    return b"".join(chunks)


@pytest.mark.parametrize("operation", ["revoke", "remove"])
def test_supervisor_revoke_preserves_other_device_http_ws_sse(monkeypatch, operation):
    transport = ControlledForwarder()
    monkeypatch.setattr(supervisor_module, "HttpLoopbackForwarder", lambda *a, **kw: transport)
    with running(monkeypatch) as (path, supervisor):
        device_a, credential_a = grant(supervisor, path)
        _, credential_b = grant(supervisor, path, "node-b", "synthetic-invite-b")
        provider = supervisor._provider
        registry = supervisor.registry
        clients = {}
        handles = {}
        try:
            for owner, node, credential in [("a", "node-a", credential_a), ("b", "node-b", credential_b)]:
                for kind in ("http", "websocket", "sse"):
                    label = owner + "-" + kind
                    clients[label] = connect(path, node, credential, kind, label)
                    handle = transport.handles.get(timeout=3)
                    assert handle.label == label and handle.started.wait(3)
                    handles[label] = handle
                    if kind != "http":
                        assert b"200 OK" in clients[label].recv(4096)
            assert registry.open_count() == 6
            clients["a-late"] = connect(path, "node-a", credential_a, "http", "a-late")
            assert transport.delayed.wait(3)
            # Real external core persists revocation with a different registry;
            # only the shipping supervisor reconciliation can close these sockets.
            if operation == "remove":
                # The shipped CLI accessor deletes the row in another process.
                external = ConnectorSupervisor(config=supervisor.config)
                external.pairing_manager().remove_device(device_a)
                assert device_a not in supervisor.state_store.load().devices
            else:
                external = PinnedPairingManager(state_store=supervisor.state_store,
                    identity=supervisor._configured_identity(), registry=StreamRegistry())
                assert external.revoke_device(device_a).complete
            assert not any(handle.closed for handle in handles.values())
            supervisor._reconcile_revocation()
            assert all(handles["a-" + kind].closed for kind in ("http", "websocket", "sse")), "all revoked-device transports must close"
            assert supervisor._reconciled_revocation_epoch == supervisor.state_store.load().revocation_epoch
            transport.release.set()
            assert result(read_all(clients["a-late"]))[0] == 403, "stale in-flight registration must be fenced"
            assert result(read_all(clients["a-http"]))[0] == 403
            assert read_all(clients["a-websocket"]) == b""
            assert read_all(clients["a-sse"]) == b""
            assert supervisor._provider is provider and supervisor.registry is registry
            assert registry.open_count() == 3 and not registry.sealed
            for kind in ("http", "websocket", "sse"):
                handle = handles["b-" + kind]
                assert not handle.closed
                handle.events.put(b"data: survivor\n\n")
                if kind == "http":
                    handle.events.put(None)
                    response = read_all(clients["b-http"])
                    assert b"200 OK" in response and b"survivor" in response
                else:
                    assert b"survivor" in clients["b-" + kind].recv(4096)
            assert b"200 OK" in call(path, "node-b", credential=credential_b)
            assert result(call(path, "node-a", credential=credential_a))[0] == 403
        finally:
            transport.release.set()
            supervisor.shutdown()
            for client in clients.values():
                client.close()


def test_removed_device_first_registration_is_fenced(monkeypatch):
    transport = ControlledForwarder()
    monkeypatch.setattr(supervisor_module, "HttpLoopbackForwarder", lambda *a, **kw: transport)
    with running(monkeypatch) as (path, supervisor):
        device_a, credential_a = grant(supervisor, path)
        _, credential_b = grant(supervisor, path, "node-b", "synthetic-invite-b")
        client_b = connect(path, "node-b", credential_b, "sse", "b-sse")
        handle_b = transport.handles.get(timeout=3)
        assert handle_b.started.wait(3) and b"200 OK" in client_b.recv(4096)
        client_a = connect(path, "node-a", credential_a, "http", "a-late")
        try:
            assert transport.delayed.wait(3)
            handle_a = transport.handles.get(timeout=3)
            assert supervisor.registry.open_count() == 1, "A has no registered owner yet"
            external = ConnectorSupervisor(config=supervisor.config)
            external.pairing_manager().remove_device(device_a)
            supervisor._reconcile_revocation()
            handle_a.events.put(None)
            transport.release.set()
            assert result(read_all(client_a))[0] == 403, "removed first registration must be fenced"
            assert handle_a.closed
            assert not handle_b.closed
            handle_b.events.put(b"data: survivor\n\n")
            assert b"survivor" in client_b.recv(4096)
            assert b"200 OK" in call(path, "node-b", credential=credential_b)
        finally:
            transport.release.set()
            supervisor.shutdown()
            client_a.close()
            client_b.close()


@pytest.mark.parametrize("phase", ["invite", "pending", "delivery"])
def test_diagnose_preserves_live_pairing_ceremony(monkeypatch, phase):
    monkeypatch.setattr(supervisor_module, "HttpLoopbackForwarder", lambda *a, **kw: ForwardingHarness())
    with running(monkeypatch) as (path, supervisor):
        manager = supervisor._provider._pairing
        secret = "synthetic-diagnostic-invite"
        manager.issue_invite_record(hashlib.sha256(secret.encode()).hexdigest(),
                                    datetime.now(timezone.utc) + timedelta(minutes=4))
        if phase != "invite":
            status, pending = result(call(path, "node-a", "/pair/invite", body=secret.encode()))
            assert status == 200
        if phase == "delivery":
            record = supervisor.state_store.load().pending_approval
            assert manager.approve_pending(record.generation, ("protected-control", "node-a"))
        state_path = Path(supervisor.config.state_path)
        anchor_path = Path(str(state_path) + ".anchor")
        before = (state_path.read_bytes(), anchor_path.read_bytes())
        observer = ConnectorSupervisor(config=supervisor.config, policy=policy_now(),
            readiness=SimpleNamespace(evaluate=lambda now: SimpleNamespace(ready=True, gates={})),
            manager=SimpleNamespace(status=lambda unit: SimpleNamespace(
                active_state="active", sub_state="running", running=True)))
        assert observer.diagnose()["provider"]["type"] == "managed"
        assert (state_path.read_bytes(), anchor_path.read_bytes()) == before, "diagnose must not recover live ceremony state"
        if phase == "invite":
            status, pending = result(call(path, "node-a", "/pair/invite", body=secret.encode()))
            assert status == 200, "the original invite must still redeem"
        if phase != "delivery":
            record = supervisor.state_store.load().pending_approval
            assert manager.approve_pending(record.generation, ("protected-control", "node-a")), "pending approval must remain usable"
        status, completed = result(call(path, "node-a", "/pair/complete", body=pending["completion_handle"].encode()))
        assert status == 200, "the original delivery handle must still complete"
        assert b"200 OK" in call(path, "node-a", credential=completed["credential"])


def test_supervisor_reconcile_reports_incomplete_cleanup(monkeypatch):
    transport = ControlledForwarder()
    transport.fail_close = True
    monkeypatch.setattr(supervisor_module, "HttpLoopbackForwarder", lambda *a, **kw: transport)
    with running(monkeypatch, helper=True) as (path, supervisor):
        device, credential = grant(supervisor, path)
        _, credential_b = grant(supervisor, path, "node-b", "synthetic-invite-b")
        client = connect(path, "node-a", credential, "sse", "a-sse")
        client_b = None
        try:
            assert transport.handles.get(timeout=3).started.wait(3)
            assert b"200 OK" in client.recv(4096)
            transport.fail_close = False
            client_b = connect(path, "node-b", credential_b, "sse", "b-sse")
            handle_b = transport.handles.get(timeout=3)
            assert handle_b.started.wait(3) and b"200 OK" in client_b.recv(4096)
            external = PinnedPairingManager(state_store=supervisor.state_store,
                identity=supervisor._configured_identity(), registry=StreamRegistry())
            external.revoke_device(device)
            for _ in range(2):
                with pytest.raises(RevocationIncomplete):
                    supervisor._reconcile_revocation()
            epoch = supervisor.state_store.load().revocation_epoch
            provider, registry = supervisor._provider, supervisor.registry
            # run() now admits only the fixed, custodied home config. Provision
            # that real foreground boundary in this fixture's private root;
            # keep the already-serving transport/trust store and its identities.
            from runtime.remote_access import installer
            from runtime.remote_access.home_activation import CONTROL_URL
            io = installer.ManagedInstaller(root=path.parent, root_owner=(os.getuid(), os.getgid()))
            monkeypatch.setattr(io, "_account", lambda **kw: (os.getuid(), os.getgid()))
            files = io._generated_configs()
            raw = json.loads(files["connector.json"])
            raw.update(tenant_id=supervisor.config.tenant_id, home_id=supervisor.config.home_id,
                       connector_id=supervisor.config.connector_id)
            raw["managed"]["control_plane_id"] = supervisor.config.managed.control_plane_id
            sidecar = json.loads(files["sidecar.json"])
            sidecar.update(RoleIdentity="home-sidecar-" + raw["home_id"], ControlURL=CONTROL_URL,
                control_tls={"dial_ip": "192.168.1.2", "ca_sha256": "a" * 64},
                home_binding={"home_id": raw["home_id"], "connector_id": raw["connector_id"],
                    "control_plane_id": raw["managed"]["control_plane_id"], "activation_generation": 1})
            folder = path.parent / "etc/happyranch"
            folder.mkdir(parents=True)
            folder.parent.chmod(0o755)
            folder.chmod(0o755)
            for name, data in (("connector.json", raw), ("sidecar.json", sidecar)):
                member = folder / name
                member.write_text(json.dumps(data))
                member.chmod(0o640)
            managed_config = raw.pop("managed")
            supervisor.config = ConnectorConfig(**raw, managed=managed.ManagedProviderConfig(**managed_config))
            supervisor._config_path = Path("/etc/happyranch/connector.json")
            monkeypatch.setattr(installer, "ManagedInstaller", lambda: io)
            notifications = []
            supervisor._notify_fn = notifications.append

            def serving_pass(seconds):
                assert not handle_b.closed
                handle_b.events.put(b"data: survivor\n\n")
                assert b"survivor" in client_b.recv(4096)
                assert b"200 OK" in call(path, "node-b", credential=credential_b)
                assert result(call(path, "node-a", credential=credential))[0] == 403

            assert supervisor.run(max_iterations=2, wait_fn=serving_pass) == 0, "per-device cleanup must not escape the serving loop"
            assert supervisor._provider is provider and supervisor.registry is registry
            assert supervisor._reconciled_revocation_epoch < epoch, "failed cleanup must remain unacknowledged"
            assert sum("cleanup incomplete" in message for message in notifications) == 2, "each serving pass must retry and report incomplete cleanup"
            with pytest.raises(RevocationIncomplete):
                supervisor._reconcile_revocation()
            assert supervisor.state_store.load().devices[device].revoked
            assert read_all(client) == b""
        finally:
            supervisor.shutdown()
            client.close()
            if client_b is not None:
                client_b.close()


def test_legacy_diy_credential_unaffected(monkeypatch):
    transport = ControlledForwarder()
    monkeypatch.setattr(supervisor_module, "HttpLoopbackForwarder", lambda *a, **kw: transport)
    with running(monkeypatch) as (_, supervisor):
        supervisor.config.managed = None
        supervisor.config.diy = DiyProviderConfig(network=NetworkConfig())
        pairing = supervisor.pairing_manager()
        assert isinstance(pairing, PairingManager)
        issued = pairing.issue_pairing_code("legacy-device")
        adapter = DiyProviderAdapter(config=supervisor.config.diy, readiness=READY, pairing=pairing,
            identity=supervisor._configured_identity(), ctx_factory=supervisor.build_diy_ctx_factory())
        adapter._ready = True  # Drive the retained DIY request boundary, no tailnet resolver/service.
        now = datetime.now(timezone.utc)
        paired = adapter.handle_request(RemoteRequest("POST", "/pair", body=issued.code.encode()), now)
        credential = json.loads(paired.response.body)["credential"]
        assert credential.startswith("hrpair_")
        req = RemoteRequest("GET", HTTP_PATH, headers=(Header("x-happyranch-device-credential", credential),))
        allowed = adapter.handle_request(req, now).allowed
        assert allowed, "legacy credential must remain accepted through the gateway"
        assert not adapter.handle_request(replace(req, headers=()), now).allowed


@pytest.mark.parametrize("case", [
    "selected", "all", "lost", "quiet", "read", "sealed", "opening", "failed",
    "worker-eof", "worker-eof-all", "worker-read", "worker-read-all",
    "worker-open", "worker-open-all", "worker-failed", "headers", "header-error", "before",
])
def test_managed_sse_revocation_on_wire(monkeypatch: pytest.MonkeyPatch, case: str) -> None:
    """Exercise the real reader, ingress worker and control acknowledgement together."""
    from contextlib import ExitStack
    import http.client
    import select
    import time

    from runtime.remote_access import forwarding, helper_control, httpd, streams
    from scripts.test_invite_control import DIGEST, serving_control

    worker_first = case.startswith("worker-")
    opening = case in {"opening", "headers", "header-error"}
    both = case in {"all", "lost", "failed"} or case.endswith("-all")
    failed = case in {"failed", "worker-failed"}
    owners = {"a", "b"} if both else {"a"}
    affected = owners | ({"late"} if opening else set())
    workers = {}
    registered = {}
    upstream = {}
    clients = {}
    seals = {}
    seal_times = {}
    receipts = []
    finishing = threading.Event()
    before_registration = threading.Event()
    resume = threading.Event()
    joins = []
    late_open = []
    reading = {name: threading.Event() for name in ("a", "b")}
    lines = dict.fromkeys(reading, 0)
    held = threading.Event()
    sealed = threading.Event()
    returned = threading.Event()
    released_after_return = []
    parse = httpd.parse_request
    finish = httpd.BaseConnectorHandler.finish
    register = streams.StreamRegistry.open
    readline = http.client.HTTPResponse.readline
    receive = streams._TrackedStream.receive
    close_inner = streams._TrackedStream._close_inner
    send = helper_control._send

    def observe_worker(handler: httpd.BaseConnectorHandler) -> RemoteRequest:
        parsed = parse(handler)
        if label := handler.headers.get("X-Case"):
            workers[label] = threading.current_thread()
        return parsed

    def observe_registration(registry: StreamRegistry, stream_id: str, handle: streams.StreamHandle,
                             **kwargs: object) -> streams._TrackedStream:
        name = next((k for k, t in workers.items() if t is threading.current_thread()), None)
        if name == "before" and registry is supervisor.registry:
            before_registration.set()
            assert resume.wait(4)
        tracked = register(registry, stream_id, handle, **kwargs)
        if name in affected and registry is supervisor.registry:
            registered[name] = tracked
        return tracked

    def hold_finish(handler: httpd.BaseConnectorHandler) -> None:
        if worker_first and threading.current_thread() is workers.get("a"):
            # Past pump cleanup, still inside the actual socketserver worker.
            finishing.set()
            assert resume.wait(4)
        finish(handler)

    def observe_line(response: http.client.HTTPResponse, limit: int = -1) -> bytes:
        name = next((k for k, t in workers.items() if t is threading.current_thread()), None)
        if name in reading:
            lines[name] += 1
            if lines[name] == 5:  # both two-line control events already read
                reading[name].set()
        return readline(response, limit)

    def observe_read(handle: streams._TrackedStream) -> bytes | None:
        data = receive(handle)
        if case in {"read", "sealed"} and data == b"data: held\n":
            held.set()
            # Force the gap between a completed receive and the actual write.
            # A correct acknowledgement waits for the pump, so bound this pause.
            if case == "sealed":
                sealed.wait(2)
            else:
                released_after_return.append(returned.wait(.35))
        return data

    def at_close(handle: streams._TrackedStream) -> None:
        # Outside the lifecycle lock, after this exact wrapper's seal. Never
        # wait for another device here: revoke-all processes them serially.
        name = next((k for k, device in devices.items() if device == handle.device_id), None)
        if name in owners and name not in seals:
            state, generation = supervisor.state_store.snapshot()
            seals[name] = (handle._sealed, state.devices[handle.device_id].revoked, generation)
            seal_times[name] = time.monotonic()
            if worker_first and name == "a":
                assert workers[name] is threading.current_thread()
            elif case in {"headers", "header-error"}:
                # Both wrappers are sealed, neither transport interrupted yet.
                late_sealed = registered["late"]._sealed
                progress("b", b"data: during-cleanup\n\n")
                upstream["late"].sendall(head if case == "headers" else b"invalid\r\n\r\n")
                workers["late"].join(1)
                late_open.append((late_sealed, workers["late"].is_alive()))
            elif case == "sealed":
                # Let the pump attempt delivery while *both* sockets are
                # still intact. Shutdown alone cannot protect this interval.
                sealed.set()
                workers[name].join(.5)
            elif case not in {"quiet", "read"}:
                upstream[name].sendall(f"data: post-{name}\n\n".encode())
        close_inner(handle)

    def terminal(connection: socket.socket, value: dict) -> None:
        if value.get("result") == "ok" or "error" in value:
            peers = [side[k] for side in (clients, upstream) for k in affected]
            ready = select.select(peers, [], [], 0)[0]
            receipts.append((value.get("result", value.get("error")), supervisor.registry.open_count(),
                             sorted(k for k in affected if workers[k].is_alive()), len(ready)))
            print(case, "terminal at", time.monotonic(), receipts[-1])
            if case == "lost" and value.get("result") == "ok":
                connection.shutdown(socket.SHUT_RDWR)
                return
        send(connection, value)

    def drain(peer: socket.socket) -> bytes:
        data = bytearray()
        try:
            while part := peer.recv(4096):
                data.extend(part)
        except ConnectionResetError:
            pass
        return bytes(data)

    def accept() -> socket.socket:
        peer = stack.enter_context(listener.accept()[0])
        peer.settimeout(3)
        with peer.makefile("rb") as incoming:
            line = incoming.readline()
            assert line.startswith(b"GET ")
            http.client.parse_headers(incoming)
        return peer

    def progress(name: str, marker: bytes) -> None:
        if name == "a" and case.startswith("worker-read"):
            upstream[name].sendall(b"%x\r\n" % len(marker) + marker + b"\r\n")
        else:
            upstream[name].sendall(marker)
        received = bytearray()
        while not received.endswith(marker):
            chunk = clients[name].recv(4096)
            assert chunk
            received.extend(chunk)

    with ExitStack() as stack:
        listener = stack.enter_context(socket.socket())
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        listener.settimeout(3)
        # Only the synthetic loopback target replaces the installed verifier.
        forwarder = forwarding.HttpLoopbackForwarder(forwarding.LoopbackTarget(*listener.getsockname()))
        monkeypatch.setattr(supervisor_module, "HttpLoopbackForwarder", lambda *a, **kw: forwarder)
        monkeypatch.setattr(httpd, "parse_request", observe_worker)
        monkeypatch.setattr(httpd.BaseConnectorHandler, "finish", hold_finish)
        monkeypatch.setattr(StreamRegistry, "open", observe_registration)
        monkeypatch.setattr(http.client.HTTPResponse, "readline", observe_line)
        monkeypatch.setattr(streams._TrackedStream, "receive", observe_read)
        control, supervisor, path = stack.enter_context(serving_control(monkeypatch))
        listeners = (supervisor._control_listener._thread, supervisor._provider._thread)
        devices, credentials = {}, {}
        head = b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n"
        for name in ("a", "b"):
            devices[name], credentials[name] = grant(supervisor, path, "node-" + name, "synthetic-" + name)
            clients[name] = stack.enter_context(connect(path, "node-" + name, credentials[name], "sse", name))
            upstream[name] = accept()
            # Connection: close detaches HTTPConnection.sock during getresponse.
            if name == "a" and case.startswith("worker-open"):
                continue  # malformed response head after the control snapshot
            if name == "a" and case.startswith("worker-read"):
                upstream[name].sendall(head[:-2] + b"Transfer-Encoding: chunked\r\n\r\n")
            else:
                upstream[name].sendall(head)
            progress(name, b"data: start\n\n")
            progress(name, b"data: progress\n\n")
            assert reading[name].wait(2)
        assert supervisor.registry.open_count() == 2
        if both:
            control.reserve_invite(control.status().generation, DIGEST, int(time.time()) + 240,
                                   time.monotonic() + 5, lambda: None)
            assert result(call(path, "node-c", "/pair/invite", body=b"synthetic-invite-secret"))[0] == 200
        snapshot = control.status()
        assert bool(snapshot.pending) == both
        stack.callback(resume.set)
        if opening:
            clients["late"] = stack.enter_context(connect(path, "node-a", credentials["a"], "sse", "late"))
            upstream["late"] = accept()
            assert registered["late"].device_id == devices["a"] and supervisor.registry.open_count() == 3
        if case == "before":
            clients["before"] = stack.enter_context(connect(path, "node-a", credentials["a"], "sse", "before"))
            assert before_registration.wait(2)
            assert supervisor.registry.open_count() == 2
        if case in {"read", "sealed"}:
            upstream["a"].sendall(b"data: held\n\n")
            assert held.wait(2)
        if failed:
            close = forwarding.HttpStreamHandle.close

            def fail_close(handle: forwarding.HttpStreamHandle) -> None:
                close(handle)
                if both or threading.current_thread() is workers["a"]:
                    raise OSError("synthetic physical close failure")

            monkeypatch.setattr(forwarding.HttpStreamHandle, "close", fail_close)
        monkeypatch.setattr(streams._TrackedStream, "_close_inner", at_close)
        monkeypatch.setattr(helper_control, "_send", terminal)
        if worker_first:
            if case.startswith("worker-open"):
                upstream["a"].sendall(b"invalid\r\n\r\n")
                # This ordinary daemon failure precedes revocation. Account
                # for its entire redacted response before measuring the tail.
                with http.client.HTTPResponse(clients["a"]) as response:
                    response.begin()
                    assert response.status == 403
                    assert json.loads(response.read()) == {"error": "daemon_unavailable"}
            elif case.startswith("worker-read"):
                upstream["a"].sendall(b"bad-chunk-size\r\n")
            else:
                upstream["a"].shutdown(socket.SHUT_WR)
            assert finishing.wait(2)
            assert supervisor.registry.open_count() == 1 and workers["a"].is_alive()
            join = workers["a"].join

            def observe_join(timeout: float | None = None) -> None:
                # Release on a real independent wait, or in the caller's
                # finally on premature return. Never depend on a sleep.
                if not resume.is_set():
                    child = registered["a"]._registry
                    denied, generation = supervisor.state_store.snapshot()
                    joins.append((workers["a"] is not threading.current_thread(),
                                  not child._lock.locked(), not supervisor.registry._lock.locked(),
                                  denied.devices[devices["a"]].revoked, generation))
                    resume.set()
                join(timeout)

            monkeypatch.setattr(workers["a"], "join", observe_join)
        outcome = "ok"
        start = time.monotonic()
        try:
            if both:
                committed = control.revoke_all(snapshot.generation, start + 5, lambda: None)
            else:
                selected = next(d for d in snapshot.devices if d.record_id == devices["a"])
                control.mutate("RevokeSelected", snapshot, selected, start + 5, lambda: None)
        except helper_control.Refused as error:
            outcome = error.category
        finally:
            elapsed = time.monotonic() - start
            returned.set()
            resume.set()
        if case == "before":
            assert result(read_all(clients["before"])) == (403, {"error": "revocation_stream_closed"})
            assert not select.select([listener], [], [], 0)[0]
        state, generation = supervisor.state_store.snapshot()
        assert set(seals) == owners
        for name, (closed, denied, at) in seals.items():
            assert closed
            if worker_first and name == "a":
                assert not denied and at == snapshot.generation and seal_times[name] < start
            else:
                assert denied and snapshot.generation < at <= generation and seal_times[name] >= start
        assert {k for k, device in devices.items() if state.devices[device].revoked} == owners
        assert state.invite_record is state.pending_approval is state.delivery is None
        # Observe both sockets through EOF/reset. Include bytes sent before the
        # reply but still queued, and writes racing the return to the caller.
        tails = {}
        for name in sorted(affected):
            if not workers[name].is_alive() or select.select([clients[name]], [], [], .5)[0]:
                tail = drain(clients[name])
                tails[name] = len(tail)
                if name == "late":
                    print(case, "late HTTP 403", tail.startswith(b"HTTP/1.1 403"))
        print(case, "seals", seals, "observed at", seal_times, "joins", joins, "late", late_open,
              "return", outcome, start + elapsed, "elapsed", round(elapsed, 3),
              "generation", generation, "client tail bytes", tails, "held past return", released_after_return)
        assert outcome == ("unavailable" if case == "lost" or failed else "ok")
        assert elapsed < 2
        if case in {"headers", "header-error"}:
            assert late_open == [(True, False)]
        if case == "read":
            assert released_after_return == [False]
        if worker_first:
            workers["a"].join(2)  # after recording liveness at the terminal reply
        for name in affected:
            assert drain(upstream[name]) == b""
            assert not workers[name].is_alive()
        if case == "all" or case.endswith("-all"):
            assert committed == generation
        if failed:
            with pytest.raises(RevocationIncomplete) as incomplete:
                supervisor._reconcile_revocation()
            assert set(incomplete.value.stream_ids) == {registered[k].stream_id for k in owners}
        for name in owners:
            for route in (HTTP_PATH, STREAM_PATH):
                headers = ("Accept: text/event-stream",) if route == STREAM_PATH else ()
                assert result(call(path, "node-" + name, route, credential=credentials[name], headers=headers))[0] == 403
        if not both:
            progress("b", b"data: survivor\n\n")
            with connect(path, "node-b", credentials["b"], "http", "fresh") as fresh:
                accept().sendall(b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok")
                assert result(read_all(fresh)) == (200, b"ok")
            upstream["b"].shutdown(socket.SHUT_WR)
            assert drain(clients["b"]) == b""
        for worker in workers.values():
            worker.join(2)
            assert not worker.is_alive()
        assert supervisor.registry.open_count() == 0
    assert not path.parent.exists()
    assert not any(thread.is_alive() for thread in listeners)
    assert receipts == [("unavailable" if failed else "ok", 0 if both else 1, [], 2 * len(affected))]
    assert tails == dict.fromkeys(affected, 0)
    if worker_first:
        assert len(joins) == 1 and all(joins[0][:4]) and snapshot.generation < joins[0][4] <= generation
