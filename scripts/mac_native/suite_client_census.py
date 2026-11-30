"""Manual native client-listener suite for the existing string SUITE dispatcher."""
from __future__ import annotations

import hashlib
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]


def run(report: dict) -> None:
    # Import the same observer/fixture lifecycle used by Linux. No Jenkins API,
    # job configuration, installation, live daemon or production state access.
    sys.path.insert(0, str(ROOT / "scripts"))
    from client_census import ACCEPTANCE_LIMIT, build_receipt, run as census
    from scripts.mac_native.toolchain import PINS, parse_pins, provision

    section: dict = {"acceptance_limit": ACCEPTANCE_LIMIT,
        "native_owner": "equivalent fixture: Foundation.Process + shipping HomePipeTransport; --home-session-v1",
        "abstract_unix": "NOT APPLICABLE: Linux abstract namespace is unavailable on Darwin"}
    report["client_census"] = section
    with tempfile.TemporaryDirectory(prefix="hr-native-census-") as directory:
        scratch = Path(directory).resolve()
        native = scratch / "native-host"
        sources = [ROOT / "app/mac/Sources/HappyRanchSupervisor" / name for name in
                   ("ManagedEnrollmentKey.swift", "HomePipeTransport.swift")]
        sources.append(ROOT / "scripts/mac_native/client_census.swift")
        argv = ["/usr/bin/xcrun", "swiftc", "-parse-as-library", "-o", str(native), *map(str, sources)]
        result = subprocess.run(argv, cwd=ROOT, capture_output=True, timeout=180)
        section["native_compile"] = build_receipt(argv, ROOT, result)
        section["native_compile"]["sources"] = {
            str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in sources}
        if result.returncode:
            raise RuntimeError("native census fixture compile failed; see command receipt")
        section["native_host_sha256"] = hashlib.sha256(native.read_bytes()).hexdigest()
        attempts: list[dict] = []
        section["provisioning_attempts"] = attempts
        pins = parse_pins(PINS.read_text())
        build_env = provision(scratch / "toolchain", pins, time.monotonic() + 240, attempts)
        # Keep every helper build on the pinned Go/private caches, with writable
        # module trees so TemporaryDirectory and the outer job can remove them.
        build_env.update(GOTOOLCHAIN="local", GOWORK="off", GOFLAGS="-mod=readonly -modcacherw")
        section["helper_toolchain"] = {"go_version": pins["go"]["version"],
            **{key: build_env[key] for key in
               ("GOROOT", "GOPATH", "GOCACHE", "GOMODCACHE", "GOTOOLCHAIN", "GOWORK", "GOFLAGS")}}
        census(scratch, section, native_host=native, build_env=build_env)
    section["status"] = "PASS"
