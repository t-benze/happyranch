#!/usr/bin/env python3
"""Manual combined client census; see linux-release-handbook.md for commands."""
from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import selectors
import shutil
import subprocess
import sys
import tempfile
import time

from client_census_sockets import check_clean, check_oracle, process_table, snapshot

ROOT = Path(__file__).resolve().parents[1]
ACCEPTANCE_LIMIT = "Census covers production HRP1/session/tsnet owners and the production outer TLS dial against a test upstream hosted outside the censused process tree (address supplied by the existing test-only override), plus the unmodified shipping binary through pre-trust phases; the admitted RFC1918:28443 destination check and real home-network path are covered by code review and the founder home-network run, not by this harness."


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build_receipt(argv: list[str], cwd: Path, result: subprocess.CompletedProcess) -> dict:
    row = dict(argv=argv, cwd=str(cwd), exit_code=result.returncode)
    for name in ("stdout", "stderr"):
        raw = getattr(result, name)
        row[name + "_bytes"] = len(raw)
        row[name + "_sha256"] = hashlib.sha256(raw).hexdigest()
        if result.returncode:
            row[name + "_tail"] = raw[-4096:].decode("utf-8", errors="replace")
    return row


def build_helpers(scratch: Path, report: dict, build_env: dict[str, str] | None = None) -> tuple[Path, Path]:
    go = str(Path(build_env["GOROOT"]) / "bin/go") if build_env is not None else shutil.which("go")
    if go is None:
        raise RuntimeError("existing Go toolchain unavailable")
    env = (dict(build_env) if build_env is not None else
           dict(os.environ, GOTOOLCHAIN="local", GOWORK="off", GOFLAGS="-mod=readonly"))
    commands = [([go, "version"], ROOT),
                ([sys.executable, "-I", "app/mac/tsnet-bridge/third_party/prepare_tailscale.py", "--go", go], ROOT),
                ([sys.executable, "-I", "app/mac/tsnet-bridge/third_party/prepare_tailscale.py", "--verify"], ROOT)]
    bridge = ROOT / "app/mac/tsnet-bridge"
    shipping, fixture = scratch / "shipping-helper", scratch / "test-helper"
    commands.extend([([go, "build", "-buildvcs=false", "-mod=readonly", "-trimpath", "-o", str(shipping), "."], bridge),
                     ([go, "test", "-c", "-trimpath", "-o", str(fixture), "."], bridge)])
    for argv, cwd in commands:
        result = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, timeout=600)
        report.setdefault("build_commands", []).append(build_receipt(argv, cwd, result))
        if result.returncode:
            raise RuntimeError("census helper build failed; see command receipt")
    return fixture, shipping


def host_run(argv: list[str], env: dict, fixture: dict, case: str, report: dict) -> None:
    child = subprocess.Popen(argv, cwd=ROOT, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE)
    known: dict[int, dict] = {}
    section = dict(case=case, argv=argv, root=child.pid, upstream_fixture_pid=fixture["pid"], phases=[])
    report.setdefault("runs", []).append(section)
    deadline = time.monotonic() + 100
    native_helper = None
    try:
        with selectors.DefaultSelector() as selector:
            selector.register(child.stdout, selectors.EVENT_READ)
            while True:
                if time.monotonic() >= deadline or not selector.select(max(.001, deadline-time.monotonic())):
                    raise TimeoutError("adapter census phase deadline")
                line = child.stdout.readline(65537)
                if not line:
                    break
                if len(line) > 65536:
                    raise RuntimeError("adapter phase record too large")
                event = json.loads(line)
                observed = snapshot(child.pid, known)
                row = dict(event=event, observation=observed)
                section["phases"].append(row) # Preserve the offending sockets before asserting.
                assert str(fixture["pid"]) not in observed["processes"], "fixture server inside censused tree"
                assert fixture["pid"] not in known, "fixture server was a censused descendant"
                if event["phase"] == "oracle":
                    oracle_pid = event["oracle_pid"]
                    assert str(oracle_pid) in observed["processes"], "oracle outside tree"
                    check_oracle({"listeners": [item for item in observed["listeners"] if item["pid"] == oracle_pid]}, sys.platform == "linux")
                    try:
                        check_clean(observed, fixture["upstream"])
                    except RuntimeError as error:
                        assert "PRODUCT DEFECT" in str(error)
                        row["zero_listener_guard_rejected_oracle"] = True
                    else:
                        raise AssertionError("zero-listener guard accepted the oracle")
                    check_clean({"listeners": [item for item in observed["listeners"] if item["pid"] != oracle_pid],
                                 "established_tcp": observed["established_tcp"]}, fixture["upstream"] if case == "joined" else None)
                else:
                    check_clean(observed, fixture["upstream"] if case == "joined" else None)
                    if sys.platform == "darwin":
                        if event["phase"] == "launch":
                            native_helper = event["helper_pid"]
                        if event["phase"] in ("launch", "joined", "successful-stream-open", "stream-abort"):
                            # The fixture passes real socketpairs as HRP1 stdin/
                            # stdout. Empty observations and host-only peers
                            # cannot establish helper-side libproc acceptance.
                            assert native_helper is not None and str(native_helper) in observed["processes"], "native helper missing from census"
                            peers = [item for item in observed["sockets"]
                                     if item["pid"] == native_helper and item.get("fd") in ("0", "1")
                                     and item["family"] == "unix" and not item["listener"]
                                     and item.get("unix_kernel", {}).get("resolved")
                                     and item["unix_kernel"]["source"] == "libproc/PROC_PIDFDSOCKETINFO"]
                            assert peers, "no kernel-proven inherited connected Unix socket on helper stdin/stdout"
                            row["inherited_connected_unix"] = peers
                    if event["phase"] == "successful-stream-open":
                        assert observed["established_tcp"], "production outer TLS dial was not observed"
                child.stdin.write(b"continue\n")
                child.stdin.flush()
        child.wait(timeout=5)
        stderr = child.stderr.read(131073)
        section.update(exit_code=child.returncode, stderr_bytes=len(stderr), stderr_sha256=hashlib.sha256(stderr).hexdigest())
        if not section["phases"]:
            # Bootstrap precedes creation of any client session/invite. Keep
            # bounded diagnostics for native/GTK startup aborts in this fixture.
            section["bootstrap_stderr"] = stderr[:4096].decode("utf-8", errors="replace")
        if child.returncode or len(stderr) > 131072:
            raise RuntimeError("client host failed; see exit code and stderr receipt")
        phases = {row["event"]["phase"] for row in section["phases"]}
        required = {"oracle", "oracle-removed", "launch", "teardown"}
        required |= {"joined", "successful-stream-open", "stream-abort", "hrp1-version-handshake"} if case == "joined" else {case + "-refusal"}
        assert phases >= required, "missing required census phase"
        end = time.monotonic() + 5
        while True:
            live = process_table()
            section["surviving_descendants"] = [pid for pid, row in known.items() if live.get(pid, {}).get("start") == row["start"]]
            if not section["surviving_descendants"] or time.monotonic() >= end:
                break
            time.sleep(.02)
        assert not section["surviving_descendants"], "censused descendant survived host teardown"
    finally:
        if child.poll() is None:
            child.stdin.close()
            try:
                child.wait(timeout=6)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=5)
        for stream in (child.stdin, child.stdout, child.stderr):
            if not stream.closed:
                stream.close()


def run(scratch: Path, report: dict, test_helper: Path | None = None,
        shipping_helper: Path | None = None, native_host: Path | None = None,
        build_env: dict[str, str] | None = None) -> None:
    if test_helper is None or shipping_helper is None:
        test_helper, shipping_helper = build_helpers(scratch, report, build_env)
    report["binaries"] = {name: dict(path=str(path), sha256=digest(path)) for name, path in
                          (("test", test_helper), ("shipping", shipping_helper))}
    fixture_path = scratch / "fixture.json"
    runtime = scratch / "fixture-runtime"
    runtime.mkdir(mode=0o700)
    upstream = subprocess.Popen([str(test_helper), "-test.run=^TestClientCensusUpstream$"],
        stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env={"HR_CLIENT_CENSUS_CONFIG": str(fixture_path), "XDG_RUNTIME_DIR": str(runtime), "TMPDIR": str(scratch)})
    try:
        end = time.monotonic() + 40
        while not fixture_path.exists() and upstream.poll() is None and time.monotonic() < end:
            time.sleep(.05)
        if not fixture_path.exists():
            raise RuntimeError("external upstream did not become ready")
        fixture = json.loads(fixture_path.read_text())
        report["fixture"] = fixture | {"caDER": "public synthetic CA omitted"}
        assert fixture["pid"] == upstream.pid and fixture["ppid"] == os.getpid(), "fixture is not runner's direct child"
        for case in ("joined", "version-mismatch", "refused-target", "failed-join"):
            prefix = scratch / case
            (prefix / "bin").mkdir(parents=True)
            executable = prefix / "bin/happyranch-home-bridge"
            # Actual bytes, no wrapper and no shipping binary rewrite.
            shutil.copy2(test_helper if case == "joined" else shipping_helper, executable)
            executable.with_name(executable.name + ".upstream").write_text(fixture["upstream"])
            own_runtime = prefix / "runtime"
            own_runtime.mkdir(mode=0o700)
            env = {"XDG_RUNTIME_DIR": str(own_runtime), "PATH": os.defpath}
            if native_host:
                argv = [str(native_host), str(executable), str(fixture_path), case, str(own_runtime), str(test_helper)]
            else:
                # The adapter itself is stdlib-only. Prefer existing system GI
                # over a project venv with no GTK, without installing anything.
                python = "/usr/bin/python3" if Path("/usr/bin/python3").exists() else sys.executable
                display = os.environ.get("WAYLAND_DISPLAY", "wayland-0")
                display_path = Path(display) if display.startswith("/") else Path(os.environ.get("XDG_RUNTIME_DIR", f"/run/user/{os.getuid()}")) / display
                if display_path.is_socket():
                    env["WAYLAND_DISPLAY"] = str(display_path)
                if os.environ.get("DISPLAY"):
                    env["DISPLAY"] = os.environ["DISPLAY"]
                argv = [python, "-B", str(ROOT / "scripts/client_census_host.py"),
                        "--prefix", str(prefix), "--fixture", str(fixture_path), "--case", case,
                        "--oracle-binary", str(test_helper)]
            host_run(argv, env, fixture, case, report)
    finally:
        upstream.stdin.close()
        try:
            upstream.wait(timeout=10)
        except subprocess.TimeoutExpired:
            upstream.kill()
            upstream.wait(timeout=5)
        report["fixture_exit_code"] = upstream.returncode
    assert upstream.returncode == 0, "external fixture teardown failed"
    report["acceptance_limit"] = ACCEPTANCE_LIMIT


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--test-helper", type=Path)
    parser.add_argument("--shipping-helper", type=Path)
    args = parser.parse_args()
    if bool(args.test_helper) != bool(args.shipping_helper):
        parser.error("supply both helper paths or neither")
    report: dict = {"platform": sys.platform, "acceptance_limit": ACCEPTANCE_LIMIT}
    code = 0
    try:
        with tempfile.TemporaryDirectory(prefix="hr-client-census-") as directory:
            run(Path(directory).resolve(), report, args.test_helper, args.shipping_helper)
        report["status"] = "PASS"
    except Exception as error:
        report.update(status="FAIL", error=f"{type(error).__name__}: {error}")
        code = 1
    data = (json.dumps(report, indent=2) + "\n").encode()
    path = args.output
    if len(data) > 1000000:
        path = path.with_suffix(path.suffix + ".gz")
        path.write_bytes(gzip.compress(data))
    else:
        path.write_bytes(data)
    print(json.dumps(dict(status=report["status"], artifact=str(path), sha256=digest(path))))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
