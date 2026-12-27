"""Check direct, first-response viewer isolation on four disposable loopback daemons.

Run from the repository root with a built web/dist and a private TMPDIR.
"""
from __future__ import annotations

import hashlib
import http.client
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

NAME = "thread-viewer-v1.html"
POLICY = (
    "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
    "img-src data:; font-src data:; connect-src 'none'; frame-src 'none'; worker-src 'none'; "
    "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'; sandbox allow-scripts"
)
SHA256 = "81d6d43b80ec5b1772aee0ed3450935201b5b8667a23128b3bad01bbafa284a3"


def get(port: int, path: str):
    client = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        client.request("GET", path)
        response = client.getresponse()
        return response.status, response.headers, response.read()
    finally:
        client.close()


def check(home: Path, scenario: str, expected: bytes) -> None:
    dist = home / "dist"
    if scenario != "absent":
        dist.mkdir()
        for name in ("index.html", "theme-boot.js"):
            shutil.copyfile(Path("web/dist") / name, dist / name)
        if scenario != "missing":
            data = (Path("web/dist") / NAME).read_bytes()
            (dist / NAME).write_bytes(data if scenario == "built" else b"?" + data[1:])

    env = {"HOME": str(home), "PATH": os.environ["PATH"], "LANG": "C.UTF-8", "TMPDIR": str(home),
           "HAPPYRANCH_DAEMON_HOME": str(home), "HAPPYRANCH_DAEMON_PORT": "0", "HAPPYRANCH_WEB_DIST": str(dist)}
    with (home / "daemon.log").open("wb") as log:
        daemon = subprocess.Popen([sys.executable, "-m", "runtime.daemon"], env=env, stdout=log, stderr=log)
        try:
            for _ in range(120):
                if daemon.poll() is not None:
                    raise RuntimeError("disposable daemon stopped")
                if (home / "daemon.port").exists():
                    port = int((home / "daemon.port").read_text())
                    try:
                        parent = get(port, "/")
                        break
                    except ConnectionRefusedError:
                        pass
                time.sleep(0.1)
            else:
                raise TimeoutError("daemon not ready")
            status, headers, body = get(port, "/" + NAME)
            assert parent[0] == 200 and parent[1].get_content_type() == "text/html"
            controls = [parent]
            if scenario == "absent":
                assert b"web UI not built" in parent[2]
            else:
                assert parent[2] == Path("web/dist/index.html").read_bytes()
                asset = get(port, "/theme-boot.js")
                assert asset[0] == 200 and asset[2] == Path("web/dist/theme-boot.js").read_bytes()
                assert asset[1].get_content_type() in {"text/javascript", "application/javascript"}
                controls.append(asset)
            for _, other, _ in controls:
                assert "Connection-Allowlist" not in other and "Content-Security-Policy" not in other
            print(scenario, "HTTP", status, "bytes", len(body), "controls", len(controls))
            if scenario == "built":
                assert status == 200 and body == expected and hashlib.sha256(body).hexdigest() == SHA256
                assert headers.get_all("Server-Timing") == [f'viewer;desc="{SHA256}"']
                assert headers.get_all("Permissions-Policy") == ["fullscreen=()"]
                assert headers.get_all("Cache-Control") == ["no-store"]
                assert headers.get_all("Referrer-Policy") == ["no-referrer"]
                assert headers.get_content_type() == "text/html"
                assert headers.get_all("Content-Security-Policy") == [POLICY]
                assert headers.get_all("Connection-Allowlist") == ["();report-to=localcheck"]
            else:
                assert 400 <= status < 600 and not body
        finally:
            daemon.terminate()
            daemon.wait(timeout=20)


def main() -> int:
    expected = Path("web/public", NAME).read_bytes()
    assert hashlib.sha256(expected).hexdigest() == SHA256
    failed = []
    for scenario in ("built", "missing", "changed", "absent"):
        with tempfile.TemporaryDirectory(dir=os.environ["TMPDIR"]) as scratch:
            try:
                check(Path(scratch), scenario, expected)
                print(scenario, "OK", SHA256 if scenario == "built" else "HTTP error, empty body")
            except AssertionError as exc:
                print(scenario, "FAIL", traceback.extract_tb(exc.__traceback__)[-1].line)
                failed.append(scenario)
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
