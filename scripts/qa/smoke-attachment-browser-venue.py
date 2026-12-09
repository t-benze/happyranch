#!/usr/bin/env python3
"""Own a disposable read-only attachment venue for two first-case browser smokes.

Run through a durable happyranch job. Never supplies live homes or orgs.
Dependencies and a production web build must already exist in this worktree.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import signal
import subprocess
import time


def process_start(pid: int) -> str | None:
    try:
        stat = pathlib.Path(f"/proc/{pid}/stat").read_text()
    except FileNotFoundError:
        return None
    return stat.rsplit(")", 1)[1].split()[19]


def interrupted(signum: int, frame: object) -> None:
    raise KeyboardInterrupt(f"signal {signum}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scratch", required=True, type=pathlib.Path, help="new directory beneath task TMPDIR")
    parser.add_argument("--media", required=True, type=pathlib.Path)
    args = parser.parse_args()
    scratch = args.scratch.resolve()
    task_tmp = pathlib.Path(os.environ["TMPDIR"]).resolve()
    if scratch == task_tmp or not scratch.is_relative_to(task_tmp):
        parser.error("scratch must be a new child of task TMPDIR")
    scratch.mkdir(mode=0o700)
    repo = pathlib.Path(__file__).resolve().parents[2]
    command = [str(repo / ".venv/bin/python"), str(repo / "web/scripts/attachment-transport-venue.py"),
               str(scratch / "venue"), str(repo / "web/dist"), str(args.media.resolve())]
    receipt: dict = {"venue_command": command, "browsers": {}, "scope": "venue launch and first main case only"}
    signal.signal(signal.SIGTERM, interrupted)
    with (scratch / "venue.log").open("wb") as log:
        venue = subprocess.Popen(command, cwd=repo, stdout=log, stderr=log, start_new_session=True)
        receipt["venue_pid"] = venue.pid
        try:
            venue_json = scratch / "venue/venue.json"
            for _ in range(600):
                if venue_json.exists():
                    break
                if venue.poll() is not None:
                    raise RuntimeError(f"Venue exited {venue.returncode}; see {scratch / 'venue.log'}")
                time.sleep(0.1)
            else:
                raise TimeoutError("Venue did not become ready in 60s; see venue.log")
            daemon_pid = json.loads(venue_json.read_text())["pid"]
            receipt["daemon_pid"] = daemon_pid
            receipt["daemon_start"] = process_start(daemon_pid)
            if receipt["daemon_start"] is None:
                raise RuntimeError("Synthetic daemon disappeared before browser startup")
            for browser in ("chrome", "firefox"):
                argv = ["node", "web/scripts/attachment-transport-browser-cases.mjs", "--venue", str(venue_json),
                        "--browser", browser, "--out", str(scratch / browser),
                        "--tmp", str(scratch / f"{browser}-profile"), "--group", "main", "--smoke"]
                with (scratch / f"{browser}.stdout").open("wb") as stdout, (scratch / f"{browser}.stderr").open("wb") as stderr:
                    child = subprocess.Popen(argv, cwd=repo, stdout=stdout, stderr=stderr)
                    try:
                        code = child.wait(timeout=180)
                    except subprocess.TimeoutExpired:
                        raise RuntimeError(f"{browser} smoke timed out; see its stdout/stderr") from None
                    finally:
                        if child.poll() is None:
                            child.terminate()  # Harness handles TERM through its ordinary cleanup.
                            child.wait(timeout=15)
                receipt["browsers"][browser] = {"argv": argv, "exit_code": code}
                print((scratch / f"{browser}.stdout").read_text(), end="", flush=True)
                print(f"{browser} smoke exit {code}", flush=True)
        finally:
            # Signal only the still-owned venue group, never a runtime PID file.
            # SIGINT lets the Python supervisor execute its daemon teardown.
            if venue.poll() is None:
                os.killpg(venue.pid, signal.SIGINT)
            try:
                receipt["venue_exit_code"] = venue.wait(timeout=45)
                if receipt.get("daemon_start") is not None:
                    if process_start(receipt["daemon_pid"]) == receipt["daemon_start"]:
                        receipt["teardown"] = "synthetic daemon still present; quiescence NOT VERIFIED"
                        raise RuntimeError("Synthetic daemon survived venue teardown")
                    receipt["teardown"] = "synthetic daemon exited (original PID/start identity gone)"
            except subprocess.TimeoutExpired:
                os.killpg(venue.pid, signal.SIGKILL)
                venue.wait()
                receipt["teardown"] = "forced; descendant quiescence NOT VERIFIED"
                raise RuntimeError("Venue exceeded graceful teardown deadline; see smoke-receipt.json") from None
            finally:
                (scratch / "smoke-receipt.json").write_text(json.dumps(receipt, indent=2) + "\n")
    return int(any(row["exit_code"] != 0 for row in receipt["browsers"].values()))


if __name__ == "__main__":
    raise SystemExit(main())
