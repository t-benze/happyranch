"""Standalone Linux source launch and wire checks. No installed service."""
from __future__ import annotations

import base64
from contextlib import ExitStack, contextmanager, redirect_stderr
import fcntl
import http.client
import io
import json
import os
from pathlib import Path
import pwd
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
import uuid


class SourceHomeTests(unittest.TestCase):
    def test_dispatch(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            # A rejected spelling must not even reach preflight.
            uv = root / "uv"
            uv.write_text("#!/bin/sh\ntouch \"$HOME/uv-called\"\nexit 1\n")
            uv.chmod(0o700)
            for args in ("start --home --home", "start --home=no", "start x --home",
                         "stop --home", "status --home", "start --hom"):
                result = subprocess.run(["scripts/daemon.sh", *args.split()],
                                        env={"PATH": f"{root}:/usr/bin:/bin", "HOME": work},
                                        capture_output=True, timeout=5)
                self.assertFalse((root / "uv-called").exists(), args)
                self.assertEqual(result.returncode, 2, args)

            if not Path("/opt/happyranch-desktop/bin/happyranch-source-home-v1").exists():
                result = subprocess.run(["scripts/daemon.sh", "start", "--home"],
                                        env={"PATH": f"{root}:/usr/bin:/bin", "HOME": work},
                                        capture_output=True, timeout=5)
                self.assertEqual(result.returncode, 1)
                self.assertIn(b"matching installed companion", result.stderr)
                self.assertFalse((root / "uv-called").exists())

    def test_names(self):
        from types import SimpleNamespace
        with venue() as (root, _, bus, arms, children):
            from runtime.daemon.source_home import Launch, _selection
            from runtime.runtime import RuntimeDir
            from runtime.config import Settings
            registry = root / ".happyranch/runtimes.yaml"
            home = registry.parent
            original = registry.read_text()
            source = root / "distinct-source"
            release = root / ".local/share/happyranch"
            RuntimeDir.init(release / "runtime")
            self.assertEqual(_selection()[0][-1], source)
            registry.write_text(f"active: {source}\n" + original)
            self.assertEqual(_selection()[0][-1], source)
            registry.unlink()
            self.assertEqual(_selection()[0][-1], home / "runtime")
            (home / "runtime").symlink_to(release / "runtime")
            with self.assertRaises((ValueError, OSError)):
                _selection()
            (home / "runtime").unlink()
            alias = root / "alias"
            alias.symlink_to(release)
            for bad in (release / "runtime", alias / "runtime", str(source) + "/../distinct-source"):
                for active in ("", f"active: {bad}\n"):
                    registry.write_text(active + f"registered: [{bad}]\n")
                    with self.assertRaises((ValueError, OSError)):
                        _selection()
            registry.write_text(original)
            for name in ("daemon.token", "daemon.lock", "daemon.pid", "daemon.port", "daemon.log",
                         "daemon.lock.pid", "config.yaml", "runtimes.yaml"):
                leaf = home / name
                leaf.unlink(missing_ok=True)
                for link in (leaf.symlink_to, leaf.hardlink_to):
                    link(release / "daemon.token")
                    with self.assertRaises((ValueError, OSError)):
                        _selection()
                    leaf.unlink()
            registry.write_text(original)
            with patch.dict(os.environ, HAPPYRANCH_DAEMON_HOME=str(release)):
                with self.assertRaises(ValueError):
                    _selection()
            with patch.dict(os.environ, XDG_DATA_HOME=str(source)):
                with self.assertRaises(ValueError):
                    _selection()
            launch_state = Launch.__new__(Launch)
            launch_state._initial = _selection()
            settings = Settings()
            for host in ("", "localhost", "*", "::1", "0.0.0.0", "192.168.1.1"):
                with patch.dict(os.environ, HAPPYRANCH_DAEMON_BIND_HOST=host):
                    with self.assertRaises(ValueError):
                        launch_state.before_bind(settings, SimpleNamespace(runtime=RuntimeDir(source)))
            with patch.dict(os.environ, HAPPYRANCH_DAEMON_BIND_HOST="0.0.0.0"):
                self.assertIn("No local launch attempted", launch(bus))
            self.assertFalse(children or arms)
            print("L3 active/first/default, aliases, links, redirected home and six bind refusals")

    def test_packaged_selection(self) -> None:
        for active in (True, False):
            with self.subTest(active=active), venue() as (root, _, bus, arms, children):
                source = root / "distinct-source"
                release = root / ".local/share/happyranch"
                registry = release / "runtimes.yaml"
                other = root / "unused"
                registry.write_text((f"active: {source}\nregistered: [{other}, {source}]\n"
                                     if active else f"registered: [{source}]\n"))
                before = snapshot(source)
                self.assertIn("No local launch attempted", launch(bus))
                self.assertFalse(children or arms)
                self.assertEqual(snapshot(source), before)
                print("L3 packaged", "active" if active else "first", "shared runtime untouched")

    def test_registered_history(self) -> None:
        from runtime.daemon.source_home import _selection
        from runtime.remote_access.source_proof import SourceRefused
        from runtime.runtime import RuntimeDir
        for active in (True, False):
            with self.subTest(active=active), venue() as (root, _, bus, arms, children):
                registry = root / ".happyranch/runtimes.yaml"
                release = root / ".local/share/happyranch/runtimes.yaml"
                source = root / "distinct-source"
                other = RuntimeDir.init(root / "disjoint").root
                missing = root / "removed"
                alias = root / "alias"
                alias.symlink_to(source)
                for conflict in (alias, source / "orgs", root):
                    release.write_text(f"registered: [{conflict}]\n")
                    with self.assertRaises((ValueError, OSError)):
                        _selection()
                release.write_text(f"registered: [{other}]\n")
                for bad in (f"registered: [{missing}, {source}]",
                            f"active: {missing}\nregistered: [{source}, {missing}]",
                            f"registered: [{source}, {alias}]"):
                    registry.write_text(bad)
                    with self.assertRaises((ValueError, OSError)):
                        _selection()
                registry.write_text((f"active: {source}\nregistered: [{missing}, {source}]\n"
                                     if active else f"registered: [{source}, {missing}]\n"))
                before = snapshot(other)
                self.assertIn("Local daemon ready.", launch(bus))
                arm, = arms
                self.assertTrue(arm.resolve())
                self.assertEqual(direct(registry.parent), (401, 401, 200))
                self.assertEqual(snapshot(other), before)
                self.assertIn(str(missing), registry.read_text())
                release.write_text(f"registered: [{source}]\n")
                with self.assertRaises(SourceRefused):
                    arm.resolve()
                self.assertTrue(arm._lost.is_set())
                print("L2/L3", "active" if active else "first", "stale history, S 200, drift refused")

    def test_config_entry(self) -> None:
        with venue() as (root, env, *_):
            config = root / ".happyranch/config.yaml"
            release = root / ".local/share/happyranch/config.yaml"
            release.write_text("queue_workers: 19\n")
            trace = root / "settings-trace"
            with (root / "sitecustomize.py").open("a") as script:
                script.write('''
import atexit
trace = root / "settings-trace"
def opened(event, args):
    if event != "open" or args[2] & os.O_PATH:
        return
    name = str(args[0])
    if name.endswith("/config.yaml") or name == "config.yaml":
        with trace.open("a") as f:
            print("pathname", file=f)
    elif name.startswith("/proc/self/fd/") and os.readlink(name).endswith("/config.yaml"):
        with trace.open("a") as f:
            print("descriptor", file=f)
sys.addaudithook(opened)
@atexit.register
def values():
    module = sys.modules.get("runtime.config")
    if module:
        with trace.open("a") as f:
            for s in (module.settings, module.Settings(), module.Settings(queue_workers=11)):
                print(s.queue_workers, s.daemon_bind_host, s.daemon_port, file=f)
''')
            for args in (("runtime.daemon.source_home",),
                         ("runtime.daemon", "--reader-guarded-start=online-team-move@3", "--source-home-v1")):
                for case in ("linked", "oversize", "valid"):
                    with self.subTest(entry=args[0], case=case):
                        trace.write_text("")
                        config.unlink(missing_ok=True)
                        if case == "linked":
                            config.symlink_to(release)
                        elif case == "oversize":
                            config.write_text("#" * ((1 << 20) + 1))
                        else:
                            config.write_text("queue_workers: 9\ndaemon_port: 17777\ndaemon_bind_host: localhost\n")
                        result = subprocess.run([sys.executable, "-B", "-m", *args],
                                                env=dict(env, HAPPYRANCH_DAEMON_BIND_HOST="127.0.0.1"),
                                                stdin=subprocess.DEVNULL, capture_output=True, timeout=12)
                        # The direct child also needs a live Arm frame. No frame here.
                        if case != "valid":
                            self.assertNotEqual(result.returncode, 0)
                            self.assertEqual(trace.read_text(), "")
                        else:
                            self.assertEqual(result.returncode, int(len(args) > 1))
                            lines = trace.read_text().splitlines()
                            self.assertNotIn("pathname", lines)
                            self.assertIn("descriptor", lines)
                            self.assertEqual(lines[-3:], ["9 127.0.0.1 0"] * 2 + ["11 127.0.0.1 0"])
                        print("L3 fresh", args[0], case, "settings reads and precedence checked")

    def test_default_modes(self) -> None:
        for mask in (0o002, 0o022):
            with self.subTest(mask=oct(mask)), venue() as (root, _, bus, arms, children):
                home = root / ".happyranch"
                (home / "runtimes.yaml").unlink()
                os.umask(mask)
                for attempt in ("first", "retry"):
                    self.assertIn("Local daemon ready.", launch(bus))
                    arm = arms[-1]
                    self.assertTrue(arm.resolve())
                    for name in ("runtime", "runtime/orgs", "runtime/happyranch.yaml", "runtimes.yaml",
                                 "daemon.lock", "daemon.lock.pid", "daemon.pid", "daemon.port", "daemon.log"):
                        self.assertEqual((home / name).stat().st_mode & 0o077, 0, name)
                    arm.close()
                    with os.fdopen(os.pidfd_open(arm._pid), "rb") as pid:
                        signal.pidfd_send_signal(pid.fileno(), signal.SIGTERM)
                    self.assertEqual(children[-1].wait(10), 0)
                    self.assertTrue((home / "daemon.lock.pid").is_file())
                    print("L2", oct(mask), attempt, "local-ready, private modes and clean exit")

    def test_lifetime(self):
        with venue() as (root, _, bus, arms, children):
            from runtime.remote_access.source_proof import SourceRefused
            from runtime.remote_access import source_launcher as client
            owner, = client._call(bus, "GetNameOwner")
            with patch.object(client, "PROFILE", "old-companion"):
                self.assertIn("No local launch attempted", launch(bus))
                arms[-1].close()
            for cut in ("wrong-sender", "expiry", "cancel", "early"):
                client._call(bus, "Arm", owner)
                arm = arms[-1]
                with self.assertRaises(SourceRefused):
                    arm.reply()
                if cut == "expiry":
                    arm._deadline = time.monotonic() - 1
                if cut == "cancel":
                    arm.close()
                with self.assertRaises(SourceRefused):
                    if cut == "early":
                        arm.resolve()
                    else:
                        arm.verify(":99.99" if cut == "wrong-sender" else bus.get_unique_name())
                self.assertTrue(arm._lost.is_set())
                with self.assertRaises(SourceRefused):
                    arm.verify(bus.get_unique_name())
            self.assertFalse(children)
            home = root / ".happyranch"
            (home / "runtimes.yaml").unlink()
            # A valid, newly provisioned default. Closing the sender must latch
            # loss even if the original listener and its local health survive.
            self.assertIn("Local daemon ready.", launch(bus))
            arm = arms[-1]
            port = arm.resolve()
            self.assertTrue((home / "runtime/happyranch.yaml").is_file())
            bus.close_sync(None)
            with self.assertRaises(SourceRefused):
                arm.resolve()
            self.assertTrue(arm._lost.is_set())
            conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
            try:
                conn.request("GET", "/api/v1/health")
                self.assertEqual(conn.getresponse().status, 200)
            finally:
                conn.close()
            print("V1/C2 wrong sender, expiry, cancel, replay, early access and bus loss, local 200")

    def test_late_health(self):
        with venue() as (root, _, bus, arms, children):
            from runtime.remote_access import source_proof as proof
            probe = proof._probe

            reached = []

            def delayed(*args):
                probe(*args)  # genuine HTTP success, then lose the launch budget
                reached.append(True)
                arms[-1]._deadline = time.monotonic() - 1

            with patch.object(proof, "_probe", delayed):
                self.assertIn("Local launch unknown", launch(bus))
            self.assertEqual(reached, [True])
            self.assertEqual(direct(root / ".happyranch"), (401, 401, 200))
            self.assertTrue(arms[-1]._lost.is_set())
            with self.assertRaises(proof.SourceRefused):
                arms[-1].resolve()
            print("L4 deadline crossed at real health, late ready fenced with local S intact")

    def test_final_health_check(self) -> None:
        with venue() as (root, _, bus, arms, children):
            from runtime.remote_access import source_proof as proof
            probe = proof._probe
            expired = []

            def after_health(*args: object) -> None:
                probe(*args)
                expire_at_last_check(arms[-1], expired)

            with patch.object(proof, "_probe", after_health):
                outcome = launch(bus)
            self.assertEqual(expired, [True])
            self.assertIn("Local launch unknown", outcome)
            self.assertEqual(direct(root / ".happyranch"), (401, 401, 200))
            self.assertTrue(arms[-1]._lost.is_set())
            with self.assertRaises(proof.SourceRefused):
                arms[-1].resolve()
            print("L4 real health then expiry during final process check, no local-ready")

    def test_connected_expiry(self) -> None:
        from runtime.remote_access.forwarding import HttpLoopbackForwarder, LoopbackTarget
        from runtime.remote_access.source_proof import SourceRefused
        for attempt in ("first", "renewed"):
            with self.subTest(attempt=attempt), venue() as (root, _, bus, arms, children):
                self.assertIn("Local daemon ready.", launch(bus))
                arm, = arms
                forwarder = HttpLoopbackForwarder(LoopbackTarget("127.0.0.1", 0), verifier=arm)
                token = (root / ".happyranch/daemon.token").read_text()
                counter = root / "received"

                def read() -> int:
                    return forwarder.forward_once("GET", ROUTE, None, (), None, token).status

                if attempt == "renewed":
                    self.assertEqual(read(), 200)
                before = counter.stat().st_size
                confirm = arm.confirm
                expired = []

                def late(local: int, port: int) -> None:
                    expire_at_last_check(arm, expired)
                    confirm(local, port)

                with patch.object(arm, "confirm", late):
                    try:
                        read()
                    except SourceRefused:
                        refused = True
                    else:
                        refused = False
                self.assertEqual(expired, [True])
                self.assertEqual(counter.read_bytes()[before:], b"")
                self.assertTrue(refused and arm._lost.is_set())
                with self.assertRaises(SourceRefused):
                    read()
                self.assertEqual(direct(root / ".happyranch"), (401, 401, 200))
                print("P1", attempt, "expiry in connected confirm, bytes=0, continued refusal, S 200")

    def test_channel_loss(self):
        with venue() as (root, _, bus, arms, children):
            from runtime.remote_access.source_proof import SourceRefused
            self.assertIn("Local daemon ready.", launch(bus))
            arm, = arms
            arm._channel.shutdown(socket.SHUT_RDWR)
            with self.assertRaises(SourceRefused):
                arm.resolve()
            self.assertTrue(arm._lost.is_set())
            self.assertEqual(direct(root / ".happyranch"), (401, 401, 200))
            print("C2 writer lost, local S intact")

    def test_replaced_evidence(self):
        with venue() as (root, _, bus, arms, children):
            from runtime.remote_access.source_proof import SourceRefused, _inodes
            self.assertIn("Local daemon ready.", launch(bus))
            arm, = arms
            home = root / ".happyranch"
            # Retain the same bytes and PID on a different object.
            pid = home / "daemon.pid"
            other = home / "other"
            other.write_bytes(pid.read_bytes())
            with self.assertRaises(ValueError):
                _inodes(arm._pid, (other.stat().st_dev, other.stat().st_ino))
            self.assertTrue(arm.resolve())
            other.replace(pid)
            with self.assertRaises(SourceRefused):
                arm.resolve()
            self.assertTrue(arm._lost.is_set())
            self.assertEqual(direct(home), (401, 401, 200))
            print("L4 wrong lock inode, same-value marker replacement, access fenced with local S intact")

    def test_source_attempt(self):
        with venue() as (root, env, bus, arms, children):
            home = root / ".happyranch"
            # Plain launch uses the same S and no source bus. Force is required
            # because this fixture also uses the (mapped) default home.
            def shell(*args):
                return subprocess.run(["scripts/daemon.sh", *args], env=env,
                                      capture_output=True, timeout=25).returncode
            self.assertEqual(shell("start"), 0)
            try:
                self.assertEqual(shell("status"), 0)
                self.assertEqual(shell("stop"), 1)
                self.assertEqual(direct(home), (401, 401, 200))
            finally:
                self.assertEqual(shell("stop", "--force"), 0)
            self.assertFalse(arms)
            self.assertTrue((home / "daemon.lock.pid").is_file())
            self.assertEqual(launch(bus), "Local daemon ready. Home refused (activation unavailable in this version).")
            arm, = arms
            port = arm.resolve()
            self.assertEqual(direct(home), (401, 401, 200))
            self.assertEqual(port, int((home / "daemon.port").read_text()))
            self.assertEqual(len(children), 1)
            self.assertEqual(arm._pid, int((home / "daemon.pid").read_text()))
            with open(home / "daemon.lock", "rb") as lock, self.assertRaises(BlockingIOError):
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.assertIn("No local launch attempted", launch(bus))
            self.assertEqual(len(children), 1)
            print("L1/L2/L4 same S, real uv owner, flock, 401/401/200 and contention")
            self.wire(root, arm)
            self.crash(home, arm, children[0], port)

    def wire(self, root, arm):
        from runtime.remote_access import managed_provider as managed, supervisor
        from runtime.remote_access.forwarding import HttpLoopbackForwarder, LoopbackTarget
        from runtime.remote_access.policy import PolicyEnvelope, RoutePolicyConsumer
        from runtime.remote_access.readiness import ConnectorReadiness
        from runtime.remote_access.source_proof import SourceRefused
        from runtime.remote_access.thread_uploads import UploadBody, UploadSlot
        from scripts.test_managed_admission import call, grant, result
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)
        artifact = json.loads(Path("runtime/remote_access/route_policy.json").read_text())
        policy = RoutePolicyConsumer.from_envelope(PolicyEnvelope(
            schema_version=1, artifact_version=artifact["version"], artifact=artifact,
            issued_at=now, max_age_seconds=3600, revision=1, state="active"), now=now)
        token = root / ".happyranch/daemon.token"
        config = supervisor.ConnectorConfig(
            tenant_id="tenant", home_id="source", connector_id="source", daemon_port=None,
            daemon_token_path=str(token), policy_path="unused", state_path=str(root / "trust.json"),
            managed=managed.ManagedProviderConfig(profile=managed.LINUX_IDENTITY_PROFILE,
                                                  control_plane_id="protected-control"))
        host = supervisor.ConnectorSupervisor(config=config, policy=policy)
        ready = ConnectorReadiness(daemon_port=None, release_verifier=arm, policy=policy,
                                   configured_identity=host._configured_identity(), state_store=host.state_store,
                                   credential_provider=host.credential_provider())
        forwarder = HttpLoopbackForwarder(LoopbackTarget("127.0.0.1", 0), verifier=arm)
        counter = root / "received"
        self.assertTrue(counter.stat().st_size)
        with ExitStack() as cleanup:
            folder = cleanup.enter_context(tempfile.TemporaryDirectory(prefix="hr-source-", dir="/tmp"))
            path = Path(folder) / "ingress.sock"
            # Fixture boundary for the future installed supervisor selector.
            cleanup.enter_context(patch.object(managed, "INGRESS_SOCKET", path))
            cleanup.enter_context(patch.object(pwd, "getpwnam", return_value=pwd.getpwuid(os.getuid())))
            cleanup.enter_context(patch.object(host, "build_readiness", return_value=ready))
            cleanup.enter_context(patch.object(supervisor, "HttpLoopbackForwarder", return_value=forwarder))
            before = counter.stat().st_size
            self.assertTrue(host._start_provider())
            cleanup.callback(host.shutdown)
            self.assertEqual(counter.stat().st_size, before)
            _, device = grant(host, path)
            self.assertGreater(host.state_store.anchored_generation(), 0)
            self.assertEqual(result(call(path, "wrong-node", ROUTE, credential=device))[0], 403)
            self.assertEqual(result(call(path, "node-a", ROUTE, credential="bad"))[0], 403)
            self.assertEqual(counter.stat().st_size, before)
            confirm = arm.confirm
            confirmed = []

            def deny(local_port, port):
                confirm(local_port, port)
                confirmed.append(local_port)
                raise SourceRefused()

            def capability():
                proof = base64.urlsafe_b64encode(b'{"version":1,"proof":{"kind":"founder"}}').decode().rstrip("=")
                return result(call(path, "node-a", "/api/v1/orgs/alpha/thread-file-capabilities",
                                   credential=device, headers=("X-HappyRanch-File-Proof: " + proof,)))

            for attempt in ("first", "renewed"):
                before = counter.stat().st_size
                with patch.object(arm, "confirm", deny):
                    self.assertEqual(result(call(path, "node-a", ROUTE, credential=device)),
                                     (503, {"error": "daemon_unavailable"}))
                    self.assertEqual(capability(), (503, {"error": "daemon_unavailable"}))
                    slot = UploadSlot(chunk=True)
                    try:
                        with self.assertRaises(SourceRefused):
                            forwarder.open_upload("PUT", ROUTE, None, (), token.read_text(),
                                                  "upload", UploadBody(None, "chunk"), slot)
                    finally:
                        slot.release()
                self.assertEqual(len(confirmed), 3)
                confirmed.clear()
                self.assertEqual(counter.stat().st_size, before)
                raw = call(path, "node-a", ROUTE, credential=device)
                self.assertEqual(result(raw)[0], 200)
                self.assertTrue(b"S-private-record" in raw)
                self.assertFalse(token.read_bytes() in raw or device.encode() in raw)
                # The pre-parse byte counter saw only the positive request.
                sizes = counter.read_text().splitlines()
                self.assertEqual(len(counter.read_bytes()[before:].splitlines()), 1)
                self.assertGreater(int(sizes[-1]), 0)
                status, data = capability()
                self.assertEqual(status, 200)
                self.assertTrue(data["streaming_reads"])
                print("P1/P3", attempt, "confirmed GET/upload denial bytes=0, allowed GET bytes", sizes[-1],
                      "upload capability", status)

    def crash(self, home, arm, child, port):
        from runtime.remote_access.forwarding import HttpLoopbackForwarder, LoopbackTarget
        from runtime.remote_access.source_proof import SourceRefused
        forwarder = HttpLoopbackForwarder(LoopbackTarget("127.0.0.1", 0), verifier=arm)
        resolve = arm.resolve
        with socket.socket() as replacement:
            replacement.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            replacement.settimeout(2)

            def replace_after_resolve():
                self.assertEqual(resolve(), port)
                pidfd = os.pidfd_open(arm._pid)
                try:
                    self.assertEqual(resolve(), port)
                    signal.pidfd_send_signal(pidfd, signal.SIGKILL)
                finally:
                    os.close(pidfd)
                child.wait(5)
                replacement.bind(("127.0.0.1", port))
                replacement.listen()
                return port

            with patch.object(arm, "resolve", replace_after_resolve), self.assertRaises(SourceRefused):
                forwarder.forward_once("GET", ROUTE, None, (), None, (home / "daemon.token").read_text())
            with replacement.accept()[0] as peer:
                peer.settimeout(2)
                self.assertEqual(len(peer.recv(8192)), 0)
            with self.assertRaises(SourceRefused):
                resolve()
            with socket.create_connection(replacement.getsockname(), timeout=2) as control:
                control.sendall(b"control")
                with replacement.accept()[0] as peer:
                    self.assertEqual(peer.recv(7), b"control")
            print("C2 crash after resolve, replacement bytes=0, control=7, stale resolve refused")


ROUTE = "/api/v1/orgs/alpha/tasks/TASK-901"


def expire_at_last_check(arm, expired: list[bool]) -> None:
    live = arm._live
    calls = 0

    def check() -> None:
        nonlocal calls
        calls += 1
        if calls == 2:  # after the kernel socket and lock observations
            arm._deadline = time.monotonic() + 0.01
            time.sleep(0.025)
            expired.append(True)
        live()

    arm._live = check


def snapshot(root: Path) -> dict[Path, tuple[int, int, int]]:
    return {p: (s.st_ino, s.st_size, s.st_ctime_ns)
            for p in (root, *root.rglob("*")) for s in [p.stat()]}


def direct(home):
    result = []
    for bearer in (None, "wrong", (home / "daemon.token").read_text().strip()):
        conn = http.client.HTTPConnection("127.0.0.1", int((home / "daemon.port").read_text()), timeout=3)
        try:
            conn.request("GET", ROUTE, headers={} if bearer is None else {"Authorization": "Bearer " + bearer})
            response = conn.getresponse()
            result.append(response.status)
            if response.status == 200:
                assert b"S-private-record" in response.read()
        finally:
            conn.close()
    return tuple(result)


def launch(bus):
    from runtime.remote_access import source_launcher as launcher
    output = io.StringIO()
    call = launcher._call

    def mapped(bus, method, *args, **kwargs):
        result = call(bus, method, *args, **kwargs)
        # The private test helper is the current unprivileged user.
        if method == "GetConnectionUnixUser" and result == (os.getuid(),):
            return (0,)
        return result

    with redirect_stderr(output), patch.object(launcher, "_call", mapped):
        assert launcher._launch(bus) == 1
    return output.getvalue().strip()


@contextmanager
def venue():
    with ExitStack() as stack:
        from runtime import config_input
        stack.enter_context(patch.object(config_input, "source_yaml", None))
        stack.callback(os.umask, os.umask(0o022))
        root = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        home = root / ".happyranch"
        home.mkdir(mode=0o700)
        release = root / ".local/share/happyranch"
        release.mkdir(mode=0o700, parents=True)
        (release / "daemon.token").write_text("synthetic-release")
        env = dict(HOME=str(root), TMPDIR=str(root), PATH=os.environ["PATH"],
                   PYTHONPATH=f"{root}:{Path.cwd()}", UV_FROZEN="1", UV_OFFLINE="1",
                   UV_PYTHON="/usr/bin/python3", UV_CACHE_DIR=str(root / "uv"),
                   HAPPYRANCH_DAEMON_PORT="0", HAPPYRANCH_DAEMON_START_TIMEOUT="15")
        stack.enter_context(patch.dict(os.environ, env, clear=True))
        row = pwd.getpwuid(os.getuid())
        stack.enter_context(patch.object(pwd, "getpwall", return_value=[
            pwd.struct_passwd((*row[:5], str(root), row[6]))]))
        # Scratch can sit below group-writable workspace ancestors. Map only
        # the synthetic passwd home's outer ancestry, never the tested names.
        ancestry = """
import os
from pathlib import Path
outer = {(s.st_dev, s.st_ino) for p in Path(os.environ["HOME"]).parents for s in [p.stat()]}
real_stat = os.fstat
def mapped(fd):
    s = real_stat(fd)
    if (s.st_dev, s.st_ino) in outer:
        return os.stat_result((s.st_mode & ~0o022, s.st_ino, s.st_dev, s.st_nlink, 0, *s[5:]))
    return s
"""
        scope = {}
        exec(ancestry, scope)
        stack.enter_context(patch.object(os, "fstat", scope["mapped"]))
        (root / "sitecustomize.py").write_text(ancestry + "os.fstat = mapped\n" + '''
import os, pwd, sys
from pathlib import Path
root = Path(os.environ["HOME"])
row = pwd.getpwuid(os.getuid())
pwd.getpwall = lambda: [pwd.struct_passwd((*row[:5], str(root), row[6]))]
def observe(event, args):
    if event == "open" and "/.local/share/happyranch" in str(args[0]):
        (root / "release-contact").touch()
        raise PermissionError
sys.addaudithook(observe)
if "runtime.daemon" in sys.orig_argv:
    from uvicorn.protocols.http.auto import AutoHTTPProtocol
    deliver = AutoHTTPProtocol.data_received
    def count(self, data):
        with (root / "received").open("a") as f:
            print(len(data), file=f)
        deliver(self, data)
    AutoHTTPProtocol.data_received = count
''')
        sys.path.append("/usr/lib/python3/dist-packages")
        from scripts.test_remote_access_helper import connect, own, GLib, Gio
        from runtime.remote_access import source_launcher as launcher, source_proof as proof
        from runtime.runtime import RuntimeDir
        from runtime.models import TaskStatus, TaskRecord
        from runtime.infrastructure.database import Database
        from scripts.test_thread_file_lifecycle import seed
        # seed's standalone module sets its own throwaway environment on import.
        os.environ.clear()
        os.environ.update(env)
        runtime = RuntimeDir.init(root / "distinct-source")
        db = Database(seed(runtime, "alpha") / "happyranch.db")
        from runtime.infrastructure.workflow_task_ownership import install_task_ownership
        install_task_ownership(db, org_slug="alpha")
        db.insert_task(TaskRecord(id="TASK-901", assigned_agent="keeper", team="engineering",
                                  status=TaskStatus.COMPLETED, brief="S-private-record"))
        db.close()
        (home / "runtimes.yaml").write_text(f"registered: [{runtime.root}]\n")
        config = root / "bus.conf"
        config.write_text('<busconfig><type>session</type><apparmor mode="disabled"/>'
                          '<listen>unix:abstract=hr-source-' + uuid.uuid4().hex +
                          '</listen><auth>EXTERNAL</auth><policy context="default"><allow own="*"/>'
                          '<allow send_destination="*"/><allow receive_sender="*"/></policy></busconfig>')
        daemon = subprocess.Popen(["/usr/bin/dbus-daemon", "--config-file=" + str(config),
                                   "--print-address", "--nofork"], stdout=subprocess.PIPE, text=True)
        stack.callback(daemon.communicate, timeout=3)
        stack.callback(daemon.terminate)
        address = daemon.stdout.readline().strip()
        assert address.startswith("unix:")
        server, client = connect(address), connect(address)
        stack.callback(server.close_sync, None)
        stack.callback(lambda: None if client.is_closed() else client.close_sync(None))
        own(server, launcher.BUS)
        arms, children = [], []

        def request(connection, sender, path, interface, method, parameters, invocation):
            try:
                if method == "Arm":
                    arm = proof.Arm(server, sender)
                    arms.append(arm)
                    invocation.return_value(GLib.Variant("(sss)", arm.reply()))
                elif method == "Enable":
                    invocation.return_value(GLib.Variant("(s)", ("unavailable",)))
                else:
                    arms[-1].verify(sender)
                    invocation.return_value(GLib.Variant("(s)", ("local-ready",)))
            except Exception:
                invocation.return_dbus_error("ai.happyranch.Refused", "verification refused")

        xml = f'''<node><interface name="{launcher.INTERFACE}">
            <method name="Arm"><arg type="s" direction="out"/><arg type="s" direction="out"/>
            <arg type="s" direction="out"/></method>
            <method name="Verify"><arg type="s" direction="out"/></method>
            <method name="Enable"><arg type="s" direction="out"/></method>
            </interface></node>'''
        server.register_object(launcher.OBJECT, Gio.DBusNodeInfo.new_for_xml(xml).interfaces[0],
                               request, None, None)
        loop = GLib.MainLoop()
        worker = threading.Thread(target=loop.run, daemon=True)
        worker.start()
        stack.callback(worker.join, 3)
        stack.callback(loop.quit)

        class Owned(subprocess.Popen):
            def __init__(self, args, **kwargs):
                super().__init__(args, **kwargs)
                if "--source-home-v1" in args:
                    children.append(self)

        stack.enter_context(patch.object(subprocess, "Popen", Owned))
        try:
            yield root, env, client, arms, children
        finally:
            for arm in arms:
                arm.close()
            for child in children:
                if child.poll() is None:
                    os.killpg(child.pid, signal.SIGTERM)
                    child.wait(10)
            assert not (root / "release-contact").exists()
            assert (release / "daemon.token").read_text() == "synthetic-release"
            if (home / "daemon.log").exists() and (home / "daemon.token").exists():
                log = (home / "daemon.log").read_bytes()
                assert (home / "daemon.token").read_bytes() not in log
                assert all(arm._nonce.encode() not in log for arm in arms)
