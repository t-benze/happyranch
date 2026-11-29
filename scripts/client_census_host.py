"""Paused real Linux adapter host. Coordination uses inherited pipes only."""
from __future__ import annotations

import argparse
import base64
import importlib.util
import json
import os
from pathlib import Path
import selectors
import subprocess
import sys
import time
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
GUI = None
GUI_FACTS: dict = {}


def phase(name: str, **facts: object) -> None:
    print(json.dumps(dict(phase=name, pid=os.getpid(), webkit=GUI_FACTS, **facts)), flush=True)
    with selectors.DefaultSelector() as selector:
        selector.register(sys.stdin, selectors.EVENT_READ)
        if not selector.select(25) or sys.stdin.readline().strip() != "continue":
            raise RuntimeError("census coordinator absent")


def oracle(binary: Path) -> None:
    # Reuse the existing, independently proven Linux oracle unmodified. It is a
    # descendant of the REAL adapter root, not a peer of the observer.
    child = subprocess.Popen([str(binary), "-test.run=^TestListenerCensusOracle$"],
                             env={"HR_LISTENER_ORACLE": "1"}, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(child.stdout, selectors.EVENT_READ)
            assert selector.select(5) and child.stdout.readline() == b"READY\n", "oracle did not start"
        phase("oracle", oracle_pid=child.pid)
    finally:
        child.stdin.close()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)
    assert child.returncode == 0, "oracle teardown failed"
    child.stdout.close()
    phase("oracle-removed")


def run(prefix: Path, fixture: Path, case: str, oracle_binary: Path) -> None:
    global GUI, GUI_FACTS
    from client_census_webkit import start
    GUI, GUI_FACTS = start()
    spec = importlib.util.spec_from_file_location("census_real_adapter", ROOT / "packaging/linux/desktop/client_session.py")
    client = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(client)
    oracle(oracle_binary)
    manifest = json.loads(fixture.read_text())
    now = int(time.time())
    encoded = client._codec.encode(home_id="synthetic-home", control_plane_id="synthetic-control",
                                   connector_id="census-connector", ca_der=base64.b64decode(manifest["caDER"]),
                                   dial_ip="192.168.1.40", home_endpoint=manifest["target"],
                                   join_key="ab" * 24, issued_at=now, expires_at=now + 240)
    invite = client.decode_invite(encoded.invite_text)
    session = client.ClientSession(prefix)
    original_mux = client._pipe.PipeMux

    class ObservedMux(original_mux):
        def send(self, kind: int, sid: int, payload: bytes, deadline: float | None = None, *, wait: bool = True) -> None:
            if kind == client._pipe.LAUNCH:
                phase("launch", helper_pid=self.process.pid)
                if case == "version-mismatch":
                    # Negative INPUT only: production framing writer unchanged.
                    fields = json.loads(payload)
                    fields["version"] = 1
                    payload = json.dumps(fields).encode()
                elif case == "failed-join":
                    fields = json.loads(payload)
                    fields["fingerprint"] = "0" * 64
                    payload = json.dumps(fields).encode()
                super().send(kind, sid, payload, deadline, wait=wait)
                phase("hrp1-version-handshake", wire_magic="HRP1", launch_version=1 if case == "version-mismatch" else 2)
            else:
                super().send(kind, sid, payload, deadline, wait=wait)

    client._pipe.PipeMux = ObservedMux
    try:
        if case == "refused-target":
            # Exercise the Go closed launch boundary using a deliberately bad
            # target through the shipping adapter's actual _launch method.
            values = {name: getattr(invite, name) for name in invite.__slots__}
            values["home_endpoint"] = "127.0.0.1:8443"
            session._launch(SimpleNamespace(**values), False)
        else:
            session.join(invite)
        assert case == "joined", "shipping pre-trust case unexpectedly joined"
        phase("joined", helper_pid=session._process.pid)
        call = client._runtime.RemoteCall(session.dial, session.release, lambda: "synthetic-census")
        try:
            response = call.send("GET", "/census", {}, b"", deadline=time.monotonic() + 20)
            assert response.status == 200
            content = bytearray()
            while not content.endswith(b"\n\n") and len(content) < 14:
                part = response.read1(14 - len(content))
                assert part, "SSE ended before complete event"
                content.extend(part)
            assert content == b"data: census\n\n", "peer response differed"
            phase("successful-stream-open", helper_pid=session._process.pid, exact_event=True)
            response.close()
        finally:
            call.close()
        end = time.monotonic() + 5
        while not fixture.with_name(fixture.name + ".aborted").exists() and time.monotonic() < end:
            time.sleep(.02)
        assert fixture.with_name(fixture.name + ".aborted").exists(), "peer did not observe abort"
        phase("stream-abort", peer_observed_close=True)
    except client.ClientError:
        if case == "joined":
            raise
        assert session._process is not None and session._process.poll() == 0, "helper not cleanly reaped after refusal"
        phase(case + "-refusal", helper_reaped=True)
    finally:
        session.stop()
    assert session._process.poll() == 0
    assert not list(Path(os.environ["XDG_RUNTIME_DIR"]).iterdir()), "private scratch survived"
    phase("teardown", helper_reaped=True, scratch_removed=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prefix", type=Path, required=True)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--case", choices=("joined", "version-mismatch", "refused-target", "failed-join"), required=True)
    parser.add_argument("--oracle-binary", type=Path, required=True)
    args = parser.parse_args()
    run(args.prefix, args.fixture, args.case, args.oracle_binary)
