#!/usr/bin/env python3
"""Synthetic provider. Callback credentials are read only inside venue N."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from urllib.parse import quote
from urllib.request import Request, urlopen


def main() -> int:
    run = Path("/run/hr-qa")
    if not (run / "qualified.json").is_file() or Path("/proc/1/comm").read_text().strip() != "bwrap":
        return 91
    manifest = json.loads((run / "qualified.json").read_text())
    if os.readlink("/proc/self/ns/pid") == manifest["namespaces"]["pid"]:
        return 91
    if "--version" in sys.argv or "--help" in sys.argv:
        print("private-qa-provider 1.0")
        return 0
    prompt = sys.stdin.read() + "\n" + "\n".join(sys.argv[1:])
    if manifest["nonce"] not in prompt:
        return 92
    root = Path(manifest["active_runtime"]) / "orgs" / manifest["org"]
    database = root / "happyranch.db"
    connection = sqlite3.connect("file:" + quote(str(database), safe="/") + "?mode=ro", uri=True)
    connection.row_factory = sqlite3.Row
    try:
        invocation = connection.execute("SELECT i.* FROM thread_invocations i JOIN threads t ON t.id=i.thread_id "
            "WHERE t.subject=? AND i.agent_name=? AND i.status='pending' ORDER BY i.id DESC LIMIT 1",
            (manifest["nonce"], manifest["agent"])).fetchone()
        if invocation is not None and "Your invocation_token for this turn is: " + invocation["invocation_token"] in prompt:
            home = Path(manifest["live"])
            port = int((home / "daemon.port").read_text())
            payload = {"thread_id": invocation["thread_id"], "invocation_token": invocation["invocation_token"],
                       "speaker": manifest["agent"], "body_markdown": "Private synthetic QA reply.",
                       "in_response_to_seq": invocation["triggering_seq"]}
            request = Request(f"http://127.0.0.1:{port}/api/v1/orgs/{manifest['org']}/threads/{invocation['thread_id']}/reply",
                              data=json.dumps(payload).encode(), headers={"Content-Type": "application/json",
                              "Authorization": "Bearer " + (home / "daemon.token").read_text().strip()})
            with urlopen(request, timeout=10) as response:
                if response.status != 200:
                    return 93
        else:
            task = None
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:
                task = connection.execute("SELECT id,current_session_id FROM tasks WHERE brief=? AND assigned_agent=? "
                    "AND status='in_progress' ORDER BY id DESC LIMIT 1", (manifest["nonce"], manifest["agent"])).fetchone()
                if task is not None and task["current_session_id"]:
                    break
                time.sleep(0.05)
            if task is None or not task["current_session_id"]:
                return 94
            marker = {"task_id": task["id"], "stub_start": Path("/proc/self/stat").read_text().rsplit(")", 1)[1].split()[19],
                      "session_sha256": hashlib.sha256(task["current_session_id"].encode()).hexdigest(),
                      "stub_pid": os.getpid(), "native_scope": "happyranch-session-" in Path("/proc/self/cgroup").read_text()}
            (run / (task["id"] + ".json")).write_text(json.dumps(marker))
            if manifest.get("scenario_phase") == "unfinished":
                # Only the copied daemon is force-killed. This synthetic
                # provider exits naturally after its original daemon vanishes.
                deadline = time.monotonic() + 180
                while time.monotonic() < deadline:
                    try:
                        os.kill(manifest["producer_daemon_pid"], 0)
                    except ProcessLookupError:
                        break
                    time.sleep(0.05)
                else:
                    return 95
        print(json.dumps({"type": "result", "result": "Private synthetic QA action completed."}))
        return 0
    finally:
        connection.close()


if __name__ == "__main__":
    raise SystemExit(main())
