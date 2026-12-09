"""Disposable daemon with synthetic thread attachments for attachment-transport-browser-cases.mjs.

Usage (worktree root): python web/scripts/attachment-transport-venue.py SCRATCH DIST [MEDIA_DIR] [--shipping]
  Add --run-group shipping|main|memory|slow --browser chrome|firefox --out DIR --tmp PROFILE
  to run one group in this fresh venue and stop its daemon when the browser exits.

SCRATCH must not exist yet. Starts the ordinary daemon on a private loopback
port with its own home and runtime, writes fully materialized fixtures (never
touched again after the first read), records them in SCRATCH/venue.json and
then waits for the daemon. MEDIA_DIR may hold extra clips (*.mp4, *.webm, *.mp3).
--shipping enables uploads ONLY in this new synthetic org's file configuration.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import shutil
import sqlite3
import struct
import subprocess
import sys
import time
import urllib.request
import wave

ORG, THREAD = "synthetic", "THR-1"
TYPES = {".mp4": "video/mp4", ".webm": "video/webm", ".mp3": "audio/mpeg"}


def write_bytes(path: pathlib.Path, size: int) -> None:
    count = 0
    with path.open("wb") as out:
        while count < size:
            block = hashlib.sha256(count.to_bytes(8, "little")).digest() * 2048
            out.write(block[: size - count])
            count += len(block)


def write_wav(path: pathlib.Path, seconds: int) -> None:
    """48 kHz stereo 16-bit; one second of distinct samples per second of audio."""
    with wave.open(str(path), "wb") as out:
        out.setparams((2, 2, 48000, 0, "NONE", "not compressed"))
        for second in range(seconds):
            out.writeframesraw(struct.pack("<hh", second % 3000, -(second % 3000)) * 48000)


def digest(path: pathlib.Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scratch", type=pathlib.Path)
    parser.add_argument("dist", type=pathlib.Path)
    parser.add_argument("media", type=pathlib.Path, nargs="?")
    parser.add_argument("--shipping", action="store_true")
    parser.add_argument("--run-group", choices=("shipping", "main", "memory", "slow"))
    parser.add_argument("--browser", choices=("chrome", "firefox"))
    parser.add_argument("--out", type=pathlib.Path)
    parser.add_argument("--tmp", type=pathlib.Path)
    parser.add_argument("--cases")
    args = parser.parse_args()
    if args.run_group:
        if not all((args.browser, args.out, args.tmp)):
            parser.error("--run-group requires --browser, --out and --tmp")
        if args.shipping and args.run_group != "shipping":
            parser.error("transport groups require a fresh venue without --shipping")
    elif any((args.browser, args.out, args.tmp, args.cases)):
        parser.error("browser arguments require --run-group")
    shipping = args.shipping or args.run_group == "shipping"
    scratch, dist = args.scratch.resolve(), args.dist.resolve()
    media = args.media.resolve() if args.media else None
    scratch.mkdir(mode=0o700)
    home = scratch / "home"
    home.mkdir(mode=0o700)
    env = {"PATH": os.environ["PATH"], "HOME": str(home), "LANG": "C.UTF-8", "TMPDIR": str(scratch),
           "HAPPYRANCH_DAEMON_HOME": str(home), "HAPPYRANCH_DAEMON_PORT": "0", "HAPPYRANCH_WEB_DIST": str(dist)}
    log = (scratch / "daemon.log").open("wb")
    daemon = subprocess.Popen([sys.executable, "-m", "runtime.daemon"], env=env, stdout=log, stderr=log)
    try:
        for _ in range(300):
            if (home / "daemon.port").exists() and (home / "daemon.token").exists():
                break
            if daemon.poll() is not None:
                raise SystemExit("daemon did not start; see daemon.log")
            time.sleep(0.1)
        base = f"http://127.0.0.1:{(home / 'daemon.port').read_text().strip()}/api/v1"
        bearer = (home / "daemon.token").read_text().strip()

        def call(path: str, body: dict) -> None:
            request = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST", headers={
                "Authorization": f"Bearer {bearer}", "Content-Type": "application/json"})
            for attempt in range(50):
                try:
                    urllib.request.urlopen(request, timeout=60).read()
                    return
                except urllib.error.HTTPError:
                    raise
                except OSError:
                    if attempt == 49:
                        raise
                    time.sleep(0.1)

        call("/runtime", {"path": str(scratch / "rt")})
        org_body = {"slug": ORG}
        if shipping:
            # Use ordinary fresh-org creation. No live config, reload or restart.
            example = scratch / "example"
            (example / "org" / "agents" / "_pending").mkdir(parents=True)
            (example / "org" / "teams.yaml").write_text("teams: {}\n")
            (example / "org" / "config.yaml").write_text(
                "reviewer_agents: []\nlarge_thread_uploads_enabled: true\n"
                "private_thread_storage:\n  limit_bytes: 20000000000\n"
                "  warning_bytes: 19000000000\n  over_limit_policy: refuse_all_new_files\n"
                "private_thread_free_disk_floor_bytes: 4096\n")
            org_body["from_example"] = str(example)
        call("/orgs", org_body)
        org_root = scratch / "rt" / "orgs" / ORG
        folder = org_root / "threads" / THREAD / "attachments"
        folder.mkdir(parents=True)
        plan: list[tuple[str, str, str | None, object]] = [
            ("large", "large.bin", None, 1_000_000_000), ("mid", "mid.bin", None, 100_000_000),
            ("small", '资料 "Q4" (final)\'s 100%.bin', None, 5_000_001), ("slow", "slow.bin", None, 4_000_000),
            ("empty", "empty.txt", "text/plain", 0), ("html", "page.html", "text/html", 4096),
            ("doomed", "doomed.bin", None, 40_000_000), ("wav", "long.wav", "audio/wav", "wav"),
        ]
        for clip in sorted(media.iterdir()) if media else []:
            if clip.suffix in TYPES:
                plan.append((clip.stem, clip.name, TYPES[clip.suffix], clip))
        files: dict[str, dict] = {}
        rows = []
        for index, (label, name, content_type, what) in enumerate(plan, 1):
            attachment = f"TATT-{index:03d}"
            path = folder / attachment
            if what == "wav":
                write_wav(path, 5200)
            elif isinstance(what, pathlib.Path):
                shutil.copyfile(what, path)
            else:
                write_bytes(path, int(str(what)))
            files[label] = {"id": attachment, "name": name, "size": path.stat().st_size, "sha256": digest(path),
                            "blocks": path.stat().st_blocks * 512}
            rows.append((attachment, THREAD, name, files[label]["size"], content_type, "founder", "2026-12-05T00:00:00+00:00"))
        db = next(p for p in org_root.rglob("*.db") if sqlite3.connect(p).execute(
            "SELECT 1 FROM sqlite_master WHERE name='thread_scoped_attachments'").fetchone())
        with sqlite3.connect(db, timeout=30) as conn:
            conn.execute("INSERT INTO threads(id,subject,started_at,status,turn_cap,turns_used) VALUES(?,?,?,?,?,?)",
                         (THREAD, "Synthetic attachments", "2026-12-05T00:00:00+00:00", "open", 500, 0))
            conn.executemany("INSERT INTO thread_scoped_attachments(attachment_id,thread_id,display_name,size_bytes,"
                             "content_type,uploaded_by,created_at) VALUES(?,?,?,?,?,?,?)", rows)
        shared = b"shared generation bytes\n" * 1000
        boundary = "synthetic"
        body = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="shared.txt"\r\n\r\n').encode() + shared + f"\r\n--{boundary}--\r\n".encode()
        urllib.request.urlopen(urllib.request.Request(
            f"{base}/orgs/{ORG}/artifacts?agent=founder&name=shared.txt", data=body, method="POST",
            headers={"Authorization": f"Bearer {bearer}", "Content-Type": f"multipart/form-data; boundary={boundary}"}))
        files["shared"] = {"id": "shared.txt", "name": "shared.txt", "size": len(shared), "sha256": hashlib.sha256(shared).hexdigest()}
        inventory = None
        if shipping:
            # Seeding ordinary attachments invalidates the boot-time census.
            # Observe the daemon's next scheduled refresh; never repair its DB
            # or bypass the real Begin admission gate to make a UI case pass.
            seeded_at = time.time()
            for _ in range(360):
                if daemon.poll() is not None:
                    raise SystemExit("daemon exited during shipping inventory readiness")
                with sqlite3.connect(db, timeout=30) as conn:
                    inventory = conn.execute(
                        "SELECT complete,updated_at FROM thread_file_usage_v1 WHERE usage_id='@inventory'"
                    ).fetchone()
                if inventory and inventory[0] == 1 and inventory[1] >= seeded_at:
                    break
                time.sleep(0.25)
            else:
                raise SystemExit("shipping storage census not ready within 90s; see daemon.log")
        (scratch / "venue.json").write_text(json.dumps({
            "daemon": base.removesuffix("/api/v1"), "pid": daemon.pid, "org": ORG, "thread": THREAD,
            "db": str(db), "files": files, "shipping": shipping, "shipping_inventory": inventory,
            "run_group": args.run_group}, indent=1))
        print("venue ready", flush=True)
        if args.run_group:
            command = ["node", str(pathlib.Path(__file__).with_name("attachment-transport-browser-cases.mjs")),
                       "--venue", str(scratch / "venue.json"), "--browser", args.browser,
                       "--out", str(args.out.resolve()), "--tmp", str(args.tmp.resolve()),
                       "--group", args.run_group]
            if args.cases:
                command.extend(("--cases", args.cases))
            return subprocess.call(command)
        return daemon.wait()
    finally:
        if daemon.poll() is None:
            daemon.terminate()
            daemon.wait(30)


if __name__ == "__main__":
    raise SystemExit(main())
