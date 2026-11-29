"""Manual native client-listener suite for the existing string SUITE dispatcher."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]


def run(report: dict) -> None:
    # Import the same observer/fixture lifecycle used by Linux. No Jenkins API,
    # job configuration, installation, live daemon or production state access.
    sys.path.insert(0, str(ROOT / "scripts"))
    from client_census import ACCEPTANCE_LIMIT, run as census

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
        section["native_compile"] = dict(argv=argv, cwd=str(ROOT), exit_code=result.returncode,
            sources={str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest() for path in sources},
            stdout_bytes=len(result.stdout), stderr_bytes=len(result.stderr),
            stdout_sha256=hashlib.sha256(result.stdout).hexdigest(), stderr_sha256=hashlib.sha256(result.stderr).hexdigest())
        if result.returncode:
            raise RuntimeError("native census fixture compile failed (stderr digest recorded)")
        section["native_host_sha256"] = hashlib.sha256(native.read_bytes()).hexdigest()
        census(scratch, section, native_host=native)
    section["status"] = "PASS"
