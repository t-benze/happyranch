"""Private lane content checks; never uploaded or rerun by Health.

Product predicates consume private in-memory observations in their owning lane.
Only actual screenshots and executable witnesses are read from scratch files.
"""
from __future__ import annotations

import copy
import hashlib
import json
import math
import os
from datetime import datetime, timedelta
from pathlib import Path

MANIFEST = json.loads(Path(__file__).with_name("manifest.json").read_text())

def refusal_process_content(procs: dict, daemon: dict, provider: dict, root: Path) -> None:
    """Independent raw-tree reader, also exercised by finite harness controls."""
    def check(ok: bool, label: str) -> None:
        if not ok:
            raise ValueError("E04 refusal content: " + label)

    by_pid = {r["pid"]:r for r in procs["rows"]}
    check(daemon["pid"] in by_pid and by_pid[daemon["pid"]]["start"] == daemon["start"], "same daemon process")
    for r in procs["rows"]:
        fields = r["stat"].rsplit(")",1)[1].split()
        end_fields = r["stat_end"].rsplit(")",1)[1].split()
        check(int(r["stat"].split("(",1)[0]) == r["pid"] and fields[19] == r["start"] and int(fields[1]) == r["ppid"]
              and int(r["stat_end"].split("(",1)[0]) == r["pid"] and end_fields[19] == r["start"]
              and int(end_fields[1]) == r["ppid"] and r["children_end"] == r["children"]
              and r["root_marker"] in {None, f"E2E_ROOT={root}"}, "raw generation/parent bookends and observed marker")
        check(r["start"] is not None and r["children"] == sorted(set(r["children"]))
              and all(child in by_pid and by_pid[child]["ppid"] == r["pid"] for child in r["children"]), "closed known descendant ownership")
        seen, current = set(), r
        while current["pid"] not in {daemon["pid"], provider["pid"]}:
            check(current["pid"] not in seen and current["ppid"] in by_pid, "no unknown/cyclic refusal ancestry")
            seen.add(current["pid"])
            parent = by_pid[current["ppid"]]
            check(current["pid"] in parent["children"], "reverse refusal parent edge")
            current = parent
        check(current["start"] == (daemon["start"] if current["pid"] == daemon["pid"] else provider["pid_start"]),
              "original pinned root generation")


def job_process_content(peer: dict, closure: dict, boot: dict, root: Path, token: str) -> None:
    """Independently read both job generations, raw chain, group and EOF."""
    def check(ok: bool, label: str) -> None:
        if not ok:
            raise ValueError("E04 job content: " + label)

    guardian, daemon = peer["guardian"], peer["daemon"]
    for process in (peer, guardian, daemon):
        for raw_stat in (process["stat"], process["stat_end"]):
            fields = raw_stat.rsplit(")", 1)[1].split()
            check(int(raw_stat.split("(", 1)[0]) == process["pid"] and fields[19] == process["start"] is not None
                  and [int(fields[i]) for i in (1, 2, 3)] == [process[k] for k in ("ppid", "pgid", "sid")],
                  "independent job generation/relationship bookends")
    check(daemon["pid"] == boot["pid"] and daemon["start"] == boot["start"]
          and peer["uid"] == os.getuid() and peer["ppid"] == guardian["pid"]
          and guardian["ppid"] == daemon["pid"] and peer["pid"] != guardian["pid"]
          and guardian["pid"] == guardian["pgid"] == guardian["sid"] == peer["pgid"] == peer["sid"],
          "original daemon owns guardian and script group/session")
    root_marker = f"E2E_ROOT={root}"
    check(peer["root_marker"] == guardian["root_marker"] == root_marker, "both processes belong to this private run")
    check([(p["pid"], p["start"], p["ppid"], p["pgid"], p["sid"]) for p in peer["census"]] ==
          sorted((p["pid"], p["start"], p["ppid"], p["pgid"], p["sid"]) for p in (peer, guardian)),
          "actual whole group membership")
    check(peer["hello"] == dict(token=token, pid=peer["pid"]) and peer["pgid"] == closure["pgid"]
          and peer["start"] == closure["start"] and closure["start"] != closure["observed_start"]
          and closure["pid"] == peer["pid"] and closure["guardian"]["pid"] == guardian["pid"]
          and closure["guardian"]["start"] == guardian["start"] != closure["guardian"]["observed_start"]
          and closure["eof"] is True and closure["members"] == [], "real job process/group/EOF closure")


def validate_review_refusal(row: dict, observations: dict, directory: Path, record: dict, positive: dict) -> None:
    """Independently reconstruct the two refusals and original-SID continuation."""
    import hashlib

    def check(ok: bool, label: str) -> None:
        if not ok:
            raise ValueError("E04 refusal content: " + label)

    start, = record["starts"]
    task, refusal = record["task"], record["refusal"]
    check(start == observations["starts"][20] and start["task"] == task and start["org"] == "alpha"
          and start["agent"] == "case_manager" and start["pid_start"] is not None and record["jobs"] == [], "one actual alpha provider/zero jobs")
    commands = observations["provider_commands"][record["commands_begin"]:record["commands_end"]]
    check([cmd["action"] for cmd in commands] == ["jobs-refuse-review", "jobs-final"]
          and commands == [refusal["cli"], record["final_callback"]]
          and [cmd for cmd in observations["provider_commands"] if cmd["provider"]["session"] == start["session"]] == commands,
          "closed first-refusal/final-only protocol")
    command, final = commands
    check(not any(c.get("provider", {}).get("session") == start["session"] for c in observations["thread_commands"] + observations["e07_commands"]), "no mixed-mode commands")
    manifest = next(d["executable_manifest"] for d in observations["durable"] if "executable_manifest" in d)
    root = Path(manifest["root"])
    check(command["argv"][:6] == [manifest["callback"], "jobs", "submit", "--org", "alpha", "--from-file"]
          and len(command["argv"]) == 8 and command["argv"][-1] == "--json", "real shipping submit argv")
    file = command["payload_file"]
    raw = file["text"].encode("utf-8")
    payload = json.loads(raw)
    digest = hashlib.sha256(raw).hexdigest()
    check(file == dict(path=str(root/"coord"/(digest+".json")), text=raw.decode("utf-8"), bytes=len(raw), sha256=digest)
          and file["path"] == command["argv"][-2] and command["payload"] == payload
          and raw == json.dumps(payload,sort_keys=True).encode("utf-8"), "actual UTF8 payload file entity/path/hash")
    token = hashlib.sha256((row["source_sha"]+start["session"]+"REFUSED").encode()).hexdigest()[:24]
    sentinel, socket_path = str(root/"coord"/(token+".started")), str(root/"coord/jobs.sock")
    # The program is independently authored here; no scenario oracle is imported.
    program = f'''import json, os, signal, socket, sys, time
from pathlib import Path
Path({sentinel!r}).write_text(json.dumps(dict(token={token!r}, pid=os.getpid())))
sys.stdout.write('E04_REFUSED_OUT\\n'); sys.stdout.flush()
sys.stderr.write('E04_REFUSED_ERR\\n'); sys.stderr.flush()
end = {refusal["effective_end"]!r}
def remaining():
    value = end - time.monotonic()
    if value <= 0:
        raise TimeoutError("E04 script absolute deadline")
    return min(20, value)
with socket.socket(socket.AF_UNIX) as peer:
    peer.settimeout(remaining())
    peer.connect({socket_path!r})
    peer.settimeout(remaining())
    peer.sendall((json.dumps(dict(token={token!r}, pid=os.getpid())) + "\\n").encode())
    remaining()
    if False:
        while True:
            signal.pause()
    peer.settimeout(remaining())
    released = peer.recv(1)
    remaining()
    if released != b"R":
        raise RuntimeError("missing external release")
raise SystemExit(0)
'''
    check(record["entered"] < refusal["effective_end"] <= record["deadline"] and refusal["token"] == token and refusal["sentinel"] == sentinel and refusal["script"] == program
          and payload == dict(task_id=task, session_id=start["session"], title="E04 review refusal", rationale="Authorization mode removed",
              script=program, interpreter="python3", cwd_hint=None, review_required=True, persistent=False, max_runtime_seconds=30)
          and payload["review_required"] is True and payload["persistent"] is False and type(payload["max_runtime_seconds"]) is int,
          "independent valid sentinel-first bounded true payload")
    expected_stderr = (f"Error reading scripts-submit file {file['path']}: review_required_removed: obtain any required authorization in a thread before submitting; "
        "upgrade old clients and omit review_required or set it to false. This request was not submitted.\n")
    check(command["exit"] == 2 and command["stdout"] == "" and command["stderr"] == expected_stderr
          and command["timed_out"] is False and command["wire"] == [], "exact local refusal before HTTP")
    attempt, = [a for a in observations["provider_attempts"] if a["command_index"] == record["commands_begin"]]
    check(attempt["wire_begin"] == attempt["wire_end"] and "expected_exit" not in attempt["instruction"]
          and attempt["provider"] == start, "unchanged real relay interval/no arbitrary exit")
    check(all("expected_exit" not in a["instruction"] for a in observations["provider_attempts"]), "no caller-selected exceptional exit")
    for cmd in commands:
        check(cmd["provider"] == {k:start[k] for k in ("task","session","agent","org","pid")}
              and cmd["python"] == manifest["python"] and cmd["source_sha"] == row["source_sha"]
              and cmd["callback_sha256"] == manifest["callback_sha256"] and cmd["child_start"] is not None, "actual executable/PID/start/source binding")
        child_fields = cmd["child_stat"].rsplit(")",1)[1].split()
        check(int(cmd["child_stat"].split("(",1)[0]) == cmd["child_pid"] and child_fields[19] == cmd["child_start"]
              and int(child_fields[1]) == cmd["child_parent"] == start["pid"], "raw actual CLI child PID/start/parent")
        argv_hash = hashlib.sha256(json.dumps(cmd["argv"][1:]).encode()).hexdigest()
        witnesses = [w for w in observations["launch_witnesses"] if w["kind"] == "callback" and w["pid"] == cmd["child_pid"]]
        check(len(witnesses) == 1 and witnesses[0]["ppid"] == start["pid"] and witnesses[0]["argv_sha256"] == argv_hash
              and witnesses[0]["source_sha"] == row["source_sha"]
              and witnesses[0]["cli_sha256"] == hashlib.sha256((Path(__file__).resolve().parents[1]/"cli/main.py").read_bytes()).hexdigest(), "real intended CLI child witness")
    frames = refusal["frames"]
    check(len(frames) == 5 and refusal["closure"] == frames[3] and refusal["final_drain"] == frames[4], "complete before/after/closure/drain frames")
    before, after_cli, after_api = frames[:3]
    index = refusal["http_index"]
    http = observations["http"]
    api = http[index]
    check(type(index) is int and sum(h.get("capture") == "E04.review-required-refused" for h in http) == 1
          and api["index"] == index and api["capture"] == "E04.review-required-refused"
          and api["method"] == "POST" and api["path"] == "/api/v1/orgs/alpha/jobs/submit"
          and api["payload_file"] == file and api["request_text"] == raw.decode("utf-8")
          and api["request_bytes"] == len(raw) and api["request_sha256"] == digest and "error" not in api, "unique real identical-entity public POST")
    check(api["source_sha"] == row["source_sha"] and api["boot"] == observations["boots"][1]
          and api["daemon_pid"] == api["boot"]["pid"] and api["daemon_start"] == api["boot"]["start"] is not None
          and api["destination"]["host"] == "127.0.0.1" and api["destination"]["port"] in api["boot"]["discovered_ports"]
          and api["peer"] == ["127.0.0.1",api["destination"]["port"]], "actual loopback peer/daemon/boot source")
    response_raw = api["response_text"].encode("utf-8")
    check(api["status"] == 422 and api["response_bytes"] == len(response_raw)
          and api["response_sha256"] == hashlib.sha256(response_raw).hexdigest()
          and api["response"] == json.loads(response_raw) == {"detail":{"code":"review_required_removed","message":
              "Obtain any required authorization in a thread before submitting; omit review_required or set it to false. This request was not submitted."}}, "exact raw/parsed public refusal, no earlier guard")
    check(record["entered"] <= before["entered"] <= before["finished"] <= command["entered"] <= command["finished"]
          <= after_cli["entered"] <= after_cli["finished"] <= api["entered"] <= api["send"] <= api["response_at"] <= api["finished"]
          <= after_api["entered"] <= after_api["finished"] <= final["entered"] <= final["finished"] <= frames[3]["entered"]
          <= frames[3]["finished"] <= record["anchors"][-1]["entered"] < record["finished"] <= frames[4]["entered"], "monotonic real causal intervals")
    control_sentinel = positive["jobs"][0]["sentinel"]
    for i, frame in enumerate(frames):
        check(frame["coord_entries"] == sorted(set(frame["coord_entries"])) and Path(sentinel).name not in frame["coord_entries"]
              and Path(control_sentinel).name in frame["coord_entries"] and frame["socket"]["path"] == socket_path
              and type(frame["socket"]["fd"]) is int and frame["socket"]["fd"] >= 0 and frame["peer_ready"] == []
              and frame["sentinel_absent"] is True and frame["peer_pending"] is False
              and frame["provider_start"] == (start["pid_start"] if i < 3 else None), "sentinel/socket absence and live-then-gone original SID")
        for org in ("alpha","beta"):
            part, files = frame["sql"][org], frame["job_files"][org]
            check(frame["entered"] <= part["entered"] <= part["finished"] <= files["entered"] <= files["finished"] <= frame["finished"],
                  "coherent reopened SQL/file observation intervals, no claimed atomic files")
            content = part["content"]
            check({"tasks","task_results","audit_log","jobs","task_pause_controls"} <= set(content["tables"]), "complete relevant tables/control journal")
            check(all(r["review_required"] == 0 and r["status"] != "pending" for r in content["tables"]["jobs"]), "global no pending review row")
            check(not any(r["task_id"] == task for r in content["tables"]["jobs"]), "task no job allocation")
            for f in files["files"]:
                data = bytes.fromhex(f["hex"])
                check(f["bytes"] == len(data) and f["sha256"] == hashlib.sha256(data).hexdigest()
                      and dict(path="jobs/"+f["path"], bytes=len(data), sha256=f["sha256"]) in content["files"], "actual full job/output bytes and Store hashes")
            check(len(files["files"]) == sum(f["path"].startswith("jobs/") for f in content["files"]), "whole output file membership")
        procs = frame["processes"]
        check(frame["entered"] <= procs["entered"] <= procs["finished"] <= frame["finished"] and len(procs["rows"]) < 512
              and len({r["pid"] for r in procs["rows"]}) == len(procs["rows"]), "bounded actual descendant census")
        refusal_process_content(procs, dict(pid=api["daemon_pid"], start=api["daemon_start"]), start, root)
        by_pid = {r["pid"]:r for r in procs["rows"]}
        check((start["pid"] in by_pid) == (i < 3) and not any(cmd["child_pid"] in by_pid for cmd in commands), "intended CLI children separately accounted and gone")
    def unchanged(a: dict, b: dict) -> None:
        for org in ("alpha","beta"):
            left, right = a["sql"][org]["content"], b["sql"][org]["content"]
            check(left.keys() == right.keys() and left["files"] == right["files"] and left["tables"].keys() == right["tables"].keys()
                  and a["job_files"][org]["files"] == b["job_files"][org]["files"], "no product file or table membership change")
            for table, old_rows in left["tables"].items():
                new_rows = right["tables"][table]
                check(len(old_rows) == len(new_rows), "no row allocation " + table)
                for old,new in zip(old_rows,new_rows):
                    if org == "alpha" and table == "tasks" and old["id"] == task:
                        check(old.keys() == new.keys() and all(old[k] == new[k] for k in old if k not in {"last_heartbeat","updated_at"}), "exact current task unchanged")
                        pairs = [[datetime.fromisoformat(r[k]) for k in ("last_heartbeat","updated_at")] for r in (old,new)]
                        check(all(v.tzinfo is not None and v.utcoffset() is not None for pair in pairs for v in pair)
                              and all(pair[1] >= pair[0] for pair in pairs), "initialized valid aware heartbeat pairs")
                        check((all(old[k] == new[k] for k in ("last_heartbeat","updated_at")))
                              or all(y > x for x,y in zip(*pairs)), "only BOTH timestamps strictly forward")
                    else:
                        check(old == new, "no refusal SQL/audit/control/wait/result side effect " + table)
        keys = ("pid","start","ppid","children","root_marker")
        check([{k:r[k] for k in keys} for r in a["processes"]["rows"]] ==
              [{k:r[k] for k in keys} for r in b["processes"]["rows"]], "no refused descendant launch")
    unchanged(before,after_cli)
    unchanged(after_cli,after_api)
    baseline_tables = before["sql"]["alpha"]["content"]["tables"]
    baseline_task, = [t for t in baseline_tables["tasks"] if t["id"] == task]
    check(baseline_task["status"] == "in_progress" and baseline_task["current_session_id"] == start["session"]
          and baseline_task["assigned_agent"] == "case_manager" and baseline_task["orchestration_step_count"] == 1
          and baseline_task["parent_task_id"] is None and all(baseline_task[k] is None for k in ("block_kind","blocked_on_job_ids","active_chain","active_fanout"))
          and not any(r["task_id"] == task for r in baseline_tables["task_results"]), "valid initialized live ordinary task before refusal")
    check(refusal["positive_case"] == 0 and positive["index"] == 0 and positive["finished"] <= record["entered"]
          and len(positive["jobs"]) == 1, "immediately preceding genuine automatic positive")
    control = positive["jobs"][0]
    check(refusal["positive_job"] == control["id"] and refusal["positive_peer"] == control["peer"]
          and refusal["positive_oracle"] == control["oracle"] and json.loads(refusal["positive_sentinel"]) == control["peer"]["hello"]
          == {"token":control["token"],"pid":control["peer"]["pid"]}
          and control["peer"]["start"] is not None and control["code"] == control["oracle"]["row"]["exit_code"] == 0
          and control["oracle"]["outputs"][0]["text"] == "E04_OK_OUT\n"
          and [a["action"] for a in control["oracle"]["audits"]] == ["job_submitted","job_auto_started","job_run_completed"], "positive script/sentinel/socket/PID/output/audit control")
    summary = "E04_REVIEW_REQUIRED_REFUSED no job submitted"
    done = dict(action="done",summary=summary)
    expected_callback = dict(task_id=task,session_id=start["session"],agent="case_manager",status="completed",confidence=90,summary=summary,decision=done)
    check(final["payload"] == expected_callback and final["exit"] == 0 and not final["timed_out"]
          and final["argv"] == [manifest["callback"],"report-completion","--org","alpha","--from-file",final["payload_file"]["path"]], "genuine last final CLI callback")
    final_wire = [w for w in final["wire"] if w["method"] == "POST" and w["path"] == f"/api/v1/orgs/alpha/tasks/{task}/completion"]
    check(len(final_wire) == 1 and final_wire[0]["status"] == 200 and final_wire[0]["response"] == {"ok":True}
          and final_wire[0]["dropped"] is False and final_wire[0] in observations["relay"], "actual accepted callback200")
    snap = record["final_snapshot"]
    task_row, = snap["tasks"]
    result, = snap["results"]
    check(task_row["id"] == task and task_row["status"] == "completed" and task_row["completed_at"] is not None
          and task_row["parent_task_id"] is None and task_row["assigned_agent"] == "case_manager"
          and task_row["current_session_id"] == start["session"] and task_row["orchestration_step_count"] == 1
          and all(task_row[k] is None for k in ("block_kind","blocked_on_job_ids","active_chain","active_fanout")) and snap["jobs"] == [], "one-generation final no-wait task")
    check(type(result["id"]) is int and result["id"] > 0 and result["session_id"] == start["session"] and result["task_id"] == task
          and result["agent"] == "case_manager" and result["status"] == "completed" and type(result["confidence_score"]) is int
          and result["confidence_score"] == 90 and result["output_summary"] == summary and result["verdict"] is None
          and result["waiting_on_job_ids"] is None and json.loads(result["decision_json"]) == done, "actual positive INTEGER single truthful result")
    kinds = ("session_start","session_end","completion_report","orchestration_step","task_blocked_on_jobs","task_resumed_from_jobs")
    actions = {kind:[a for a in snap["audit"] if a["action"] == kind] for kind in kinds}
    check([len(actions[k]) for k in kinds] == [1,1,1,1,0,0] and len({a["id"] for a in snap["audit"]}) == len(snap["audit"])
          and all(type(a["id"]) is int and a["id"] > 0 for a in snap["audit"]), "one complete lifecycle/no park/wake")
    a,b,d,step = [actions[k][0] for k in kinds[:4]]
    consumed = json.loads(d["payload"])
    expanded = dict(done,then=[],children=[],**{k:None for k in ("agent","prompt","expect_verdict","width_cap_ack","revisit_of_task_id","attachments","join_summary","reason","successor_brief","rationale","attestation")})
    check(a["id"] < b["id"] < d["id"] < step["id"] and all(x["task_id"] == task for x in (a,b,d,step))
          and all(x["agent"] == "case_manager" for x in (a,b,d)) and step["agent"] == "orchestrator"
          and json.loads(a["payload"])["session_id"] == start["session"] and consumed["task_id"] == task and consumed["agent"] == "case_manager"
          and consumed["status"] == "completed" and type(consumed["confidence"]) is int and consumed["confidence"] == 90
          and consumed["output_summary"] == summary and consumed["verdict"] is None and consumed["waiting_on_job_ids"] == []
          and consumed["decision"] == expanded and json.loads(step["payload"]) == dict(step_number=1,decision=dict(done,then=[],children=[])), "ordered full callback consumption and step1")
    final_by_id = {a["id"]:a for a in snap["audit"]}
    check(all(final_by_id[a["id"]] == a for a in baseline_tables["audit_log"] if a["task_id"] == task), "all original lifecycle bytes retained")
    check([r for r in frames[3]["sql"]["alpha"]["content"]["tables"]["task_results"] if r["task_id"] == task] == [result], "closure retains same result")
    rendered = record["task_browser"]
    check(all(t in rendered["text"] for t in (summary,"RECALL TREE","OUTCOME","completed"))
          and rendered["screenshot"] == "e04-task-1.png" and (directory/"e04-task-1.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), "actual final task/list/Recall screenshot")


def validate_e04(row: dict, observations: dict, browser: list[dict], directory: Path) -> None:
    """Recompute actual local content independently of the scenario driver.

    Called inside the lane before private inputs are deleted.
    Static verification does not establish behavioral sensitivity.
    """
    import hashlib
    from collections import Counter
    from urllib.parse import parse_qs, urlsplit

    def check(condition: bool, message: str) -> None:
        if not condition:
            raise ValueError("E04 content: " + message)

    check(observations["variants"] == row["variants"] and observations["observer_error"] is None,
          "scenario/observation disagreement or observer failure")
    starts, commands = observations["starts"], observations["provider_commands"]
    durable, observer = observations["durable"], observations["provider_observer"]
    check(len(starts) >= 29 and len({s["session"] for s in starts[:29]}) == 29, "independently owned29 genuine E04 prefix providers")
    gaps = [b["at"] - a["at"] for a, b in zip(observer, observer[1:])]
    # Scheduling cadence is not product behavior. Require ordered observations
    # spanning every barrier below, rather than a hard one-second thread budget.
    check(len(observer) >= 2 and all(math.isfinite(gap) and gap > 0 for gap in gaps),
          f"ordered provider observer samples; count={len(observer)}, min_gap={min(gaps, default=None)}, max_gap={max(gaps, default=None)}")
    check(all(a["stubs"] <= b["stubs"] and a["calls"] <= b["calls"] for a, b in zip(observer, observer[1:])),
          "observer counter rollback")
    check(any(o['stubs'] == 29 and not o['pending'] for o in observer), 'actual closed E04 observer prefix')
    http = observations["http"]
    anchors = [r["jobs_anchor"] for r in durable if "jobs_anchor" in r and not r["jobs_anchor"]["name"].startswith("E05:")]
    check(len(anchors) == 27 and len({a["name"] for a in anchors}) == 27, "complete unique boot/case/drain anchors")
    by_name = {a["name"]: a for a in anchors}

    def anchor_content(a: dict, total: int, count: int, previous: dict | None = None) -> None:
        check(a["total"] == total and a["source_sha"] == row["source_sha"] and a["provider_count"] == count,
              "anchor source/count")
        check(a["daemon_start"] is not None and a["entered"] <= a["finished"] and len(a["samples"]) >= 2,
              "timed fresh anchor")
        check(0 <= a["observer_begin"] < a["observer_end"] <= len(observer), "actual observer references")
        check(observer[0]["at"] <= a["entered"] <= a["finished"] <= observer[-1]["at"],
              f"observer covers barrier {a['name']}; first={observer[0]['at']}, entered={a['entered']}, finished={a['finished']}, last={observer[-1]['at']}")
        check(len(a["provider_closure"]) == count and a["provider_closure"] == [
            dict(pid=s["pid"], start=s["pid_start"], observed_start=x["observed_start"])
            for s, x in zip(starts[:count], a["provider_closure"])], "actual finished provider references")
        check(all(x["start"] is not None and x["start"] != x["observed_start"] for x in a["provider_closure"]), "provider identity closure")
        projections = []
        for sample in a["samples"]:
            check(a["entered"] <= sample["entered"] <= sample["finished"] <= a["finished"], "sample timing")
            m = sample["metrics"]
            check(any(h["method"] == "GET" and h["path"] == "/api/v1/metrics" and h["status"] == 200 and h["response"] == m for h in http),
                  "actual referenced metrics response")
            host = m["host_sessions"]
            r, admission = host["receipts"], host["admission"]
            check(host["wired"] is True and host["backend"]["healthy"] is True and host["backend"]["name"] != "passthrough"
                  and host["residue"]["admission_blocked"] is False and host["residue"]["survivors_count"] == 0, "host availability/residue")
            check(all(type(admission[k]) is int and 0 <= admission[k] <= total for k in ("admitted_total", "released_total"))
                  and admission["shutdown"] is False and admission["cancelled_queued_total"] == 0, "literal admissions")
            check(type(r["published_total"]) is int and 0 <= r["published_total"] <= total <= 64
                  and r["published_total"] == r["window_size"] == len(r["recent"]) == r["quiescent_count"]
                  and r["with_residue_count"] == 0 and all(x["quiescent"] is True and type(x["survivors_count"]) is int
                                                         and x["survivors_count"] == 0 for x in r["recent"]), "literal complete anonymous window")
            if previous:
                old = previous["projection"]["receipts"]
                d = r["published_total"] - old["published_total"]
                check(d >= 0 and r["recent"][d:] == old["recent"], "transient ordered tail/reset")
            projections.append(dict(admission=admission, receipts=r,
                                    executor_sessions_active=m["executor_sessions_active"], run_step_queue_depth=m["run_step_queue_depth"]))
        check(projections[-1] == projections[-2] == a["projection"], "two fresh settled projections")
        p = projections[-1]
        check(p["executor_sessions_active"] == p["run_step_queue_depth"] == p["admission"]["active"] == p["admission"]["queue_depth"] == 0
              and p["admission"]["admitted_total"] == p["admission"]["released_total"] == p["receipts"]["published_total"] == total,
              "settled publication/release/tracker conjunction")
        if previous:
            check(a["daemon_pid"] == previous["daemon_pid"] and a["daemon_start"] == previous["daemon_start"]
                  and previous["finished"] <= a["entered"], "same-boot serial ordering")
            d = total - previous["total"]
            check(d >= 0 and p["receipts"]["recent"][d:] == previous["projection"]["receipts"]["recent"], "ordered retained tail with duplicates")

    initial, baseline, archive, boot_b, pause = (by_name[n] for n in ("initial-A", "baseline-A", "archive-A", "initial-B", "pause-final-B"))
    anchor_content(initial, 0, 0)
    anchor_content(baseline, 9, 9, initial)
    anchor_content(archive, 12, 12, baseline)
    anchor_content(boot_b, 0, 12)
    anchor_content(pause, 6, 18, boot_b)
    restarts = [d["pause_daemon_restart"] for d in durable if "pause_daemon_restart" in d]
    check(len(restarts) == 1, "only named Pause restart")
    restart = restarts[0]
    check(restart["exit"] == 0 and (restart["old"]["pid"], restart["old"]["start"]) == (archive["daemon_pid"], archive["daemon_start"])
          and (restart["new"]["pid"], restart["new"]["start"]) == (boot_b["daemon_pid"], boot_b["daemon_start"])
          and restart["old"] != restart["new"] and archive["finished"] < boot_b["entered"], "actual old/new boot binding")
    for key, expected in (("final_snapshot", {"alpha": (6, 8), "beta": (1, 1)}),
                          ("pause_final_org", {"alpha": (12, 17), "beta": (1, 1)}),
                          ("jobs_final_org", {"alpha": (18, 28), "beta": (1, 1)})):
        records = [d for d in durable if key in d]
        check(len(records) == 2, "retained full original and final org snapshots")
        for d in records:
            org = d["org"] if key == "final_snapshot" else d[key]
            snap = d[key] if key == "final_snapshot" else d["snapshot"]
            check(org in expected and (len(snap["tasks"]), len(snap["results"])) == expected[org]
                  and all(t["status"] == "completed" for t in snap["tasks"]), "literal org task/result closure")
    case_rows = [d["jobs_cases"] for d in durable if "jobs_cases" in d]
    check(len(case_rows) == 1 and len(case_rows[0]) == 6, "six actual case records")
    expected_variants = ["E04.approve-exit0", "E04.review-required-refused", "E04.completed-exit7", "E04.failed-timeout",
                         "E04.two-jobs-A-first", "E04.two-jobs-B-first"]
    expected_codes = [[0], [], [7], [-9], [0, 7], [7, 0]]
    all_jobs, peer_count, previous = [], 0, pause
    for index, record in enumerate(case_rows[0]):
        variant = expected_variants[index]
        check(record["variant"] == variant and record["index"] == index and record["source_sha"] == row["source_sha"]
              and record["method"] == "serial-public-metrics-window-causal-v1"
              and row["variants"][variant]["evidence"]["job_case"] == record, "actual variant evidence reference")
        check(record["entered"] <= record["finished"] < record["deadline"]
              and record["deadline"] <= record["entered"] + [20, 15, 20, 25, 25, 25][index], "case bound")
        begin, end = ((18,20),(20,21),(21,23),(23,25),(25,27),(27,29))[index]
        check(record["starts"] == starts[begin:end], "actual sequential provider references")
        if index == 1:
            checkpoints = record["anchors"]
            check([a["name"] for a in checkpoints] == [variant+":pre",variant+":final"]
                  and all(by_name[a["name"]] == a for a in checkpoints), "refusal two settled anchors")
            anchor_content(checkpoints[0], 8, 20, previous)
            anchor_content(checkpoints[1], 9, 21, checkpoints[0])
            validate_review_refusal(row, observations, directory, record, case_rows[0][0])
            previous = checkpoints[1]
            continue
        first, second = record["starts"]
        task = record["task"]
        check(first["task"] == second["task"] == task and first["org"] == second["org"] == "alpha"
              and first["agent"] == second["agent"] == "case_manager", "genuine task/S1/S2 ownership")
        checkpoints = record["anchors"]
        names = [variant + ":pre", variant + ":S1"]
        if index >= 4:
            names += [variant + ":first-terminal", variant + ":pre-second-action"]
        names += [variant + ":final"]
        check([a["name"] for a in checkpoints] == names and all(by_name[a["name"]] == a for a in checkpoints), "complete causal checkpoint references")
        for i, a in enumerate(checkpoints):
            count = begin + (0 if i == 0 else 2 if i == len(checkpoints) - 1 else 1)
            anchor_content(a, count - 12, count, previous)
            previous = a
        jobs = record["jobs"]
        ids = sorted(j["id"] for j in jobs)
        check([j["code"] for j in jobs] == expected_codes[index], "literal case set/order")
        block_payload = dict(record["block"]["payload"])
        for optional in ("verdict", "decision"):
            if optional in block_payload:
                check(block_payload.pop(optional) is None, "declared original block null default")
        check(block_payload == dict(task_id=task, session_id=first["session"], agent="case_manager", status="blocked",
              confidence=90, summary="waiting for genuine IDs", waiting_on_job_ids=[j["id"] for j in jobs]), "real blocked callback payload")
        check(record["parked"]["tasks"][0]["block_kind"] == "blocked_on_job"
              and record["parked"]["results"][0]["status"] == "blocked", "S1 parked durable evidence")
        live = record["live_s2"]
        live_snapshot = live["snapshot"]
        check(live["source_sha"] == row["source_sha"] and live["provider"] == second
              and live["observed_start"] == second["pid_start"] is not None
              and checkpoints[1]["finished"] < live["entered"] <= live["finished"]
              < record["final_callback"]["entered"], "source-bound live S2 frame before callback")
        check(len(live_snapshot["tasks"]) == 1 and len(live_snapshot["results"]) == 1,
              "live S2 one task and one historical result")
        live_task, blocked = live_snapshot["tasks"][0], live_snapshot["results"][0]
        check(live_task["id"] == blocked["task_id"] == task and live_task["status"] == "in_progress"
              and live_task["current_session_id"] == second["session"]
              and live_task["orchestration_step_count"] == 2 and live_task["completed_at"] is None
              and live_task["assigned_agent"] == "case_manager"
              and all(live_task[k] is None for k in ("block_kind", "active_chain", "active_fanout", "parent_task_id"))
              and json.loads(live_task["blocked_on_job_ids"]) == ids
              and blocked["status"] == "blocked" and blocked["session_id"] == first["session"]
              and blocked["agent"] == "case_manager" and live_snapshot["results"] == record["parked"]["results"],
              "live S2 binding with unchanged blocked S1 result")
        check(live_snapshot["jobs"] == sorted([j["oracle"]["row"] for j in jobs], key=lambda j: j["id"]),
              "live S2 durable job outcomes")
        for job in jobs:
            all_jobs.append(job["id"])
            label = (["OK"], ["REJECT"], ["EXIT7"], ["TIMEOUT"], ["A", "B"], ["B", "A"])[index][jobs.index(job)]
            check(job["label"] == label and job["out"] == ("" if index == 1 else f"E04_{label}_OUT\n")
                  and job["err"] == ("" if index == 1 else f"E04_{label}_ERR\n"), "independent literal stream expectations")
            check(job["submit"] in commands and all(r in commands for r in job["reads"].values()), "command content references")
            raw = job["oracle"]["row"]
            code = job["code"]
            status = "rejected" if code is None else "failed" if code == -9 else "completed"
            check((raw["id"], raw["task_id"], raw["agent_name"], raw["status"], raw["exit_code"], raw["reason"])
                  == (job["id"], task, "case_manager", status, code, "timeout" if code == -9 else None), "literal job outcome")
            check(raw["reviewed_by"] == ("founder" if code is None else "case_manager") and raw["reviewed_at"] is not None and raw["max_runtime_seconds"] == (5 if code == -9 else 30)
                  and raw["review_required"] == (1 if code is None else 0) and raw["persistent"] == 0 and raw["script_text"] == job["script"]
                  and hashlib.sha256(job["script"].encode()).hexdigest() == job["script_sha256"], "submitted script/cap/review join")
            submitted = json.loads(job["submit"]["stdout"])
            check(submitted["id"] == job["id"] and submitted["status"] == ("pending" if code is None else "running")
                  and submitted["authentication"] == dict(task_id=task, session_id=first["session"])
                  and job["submit"]["payload"]["script"] == raw["script_text"]
                  and job["submit"]["payload"]["review_required"] is (code is None), "actual returned ID and provider submit")
            submit_wire = [w for w in job["submit"]["wire"] if w["method"] == "POST" and w["path"] == "/api/v1/orgs/alpha/jobs/submit"]
            check(len(submit_wire) == 1 and submit_wire[0]["status"] == 201 and submit_wire[0]["response"] == submitted, "real submit201")
            check(len(job["pending"]) == (4 if index >= 4 and job is jobs[1] else 3) and job["pending"][0]["at"] < checkpoints[1]["entered"]
                  and job["pending"][1]["at"] >= checkpoints[1]["finished"], "pending observations at submit/park/dialog")
            check(job["scenario_deadline"] == next(p["deadline"] for p in row["phases"] if p["name"] == "scenarios")
                  and job["effective_end"] <= job["scenario_deadline"]
                  and job["effective_end"] == record["deadline"]
                  and ("end = " + repr(job["effective_end"])) in job["script"], "actual generated job absolute end")
            for pending in job["pending"]:
                if code is None:
                    check(pending["row"]["status"] == "pending" and pending["sentinel_absent"] is True and pending["peer_pending"] is False
                          and len(pending["files_absent"]) == 2 and all(pending["files_absent"].values())
                          and [a["action"] for a in pending["audit"]] == ["job_submitted"]
                          and all(pending["row"][k] is None for k in ("started_at", "finished_at", "reviewed_at", "exit_code", "stdout_path", "stderr_path")),
                          "historical pending no launch/file/audit evidence")
                else:
                    check(pending["row"]["status"] == "running" and pending["sentinel_absent"] is False
                          and pending["peer_pending"] is False and len(pending["files_absent"]) == 2
                          and not any(pending["files_absent"].values())
                          and pending["row"]["started_at"] and pending["row"]["reviewed_at"]
                          and pending["row"]["reviewed_by"] == "case_manager"
                          and all(pending["row"][k] is None for k in ("finished_at", "exit_code", "reason"))
                          and [a["action"] for a in pending["audit"]] == ["job_submitted", "job_auto_started"]
                          and all(a["agent"] == "case_manager" for a in pending["audit"]),
                          "automatic running witness and genuine agent start, not success")
            action = job["action"]
            check(action["at"] > checkpoints[1]["finished"] and action["no_run_controls"] is True
                  and action["method"] == ("POST" if code is None else "GET")
                  and action["path"] == f"/api/v1/orgs/alpha/jobs/{job['id']}" + ("/reject" if code is None else "")
                  and action["request"] == ({"reason": "E04_REJECTED_BY_REVIEW"} if code is None else None)
                  and action["status"] == 200 and action["response"]["id"] == job["id"]
                  and action["response"]["status"] == ("rejected" if code is None else "running")
                  and dict(event="job-action", **action) in browser, "actual browser no-run observation or historical individual rejection")
            if code is not None:
                check(any(e.get("event") == "job-read" and e["at"] <= action["at"]
                          and all(e[key] == action[key] for key in ("path", "method", "status", "response"))
                          for e in browser), "automatic UI observation joins the actual native read")
            check(job["browser"]["body"]["status"] == status and job["browser"]["body"]["exit_code"] == code, "browser literal outcome")
            image = job["browser"]["screenshot"]
            check(Path(image).name == image and (directory / image).is_file() and (directory / image).stat().st_size > 0, "actual outcome screenshot")
            output = dict(stdout=job["out"], stderr=job["err"], truncated_stdout=False, truncated_stderr=False,
                          total_stdout_bytes=len(job["out"].encode()), total_stderr_bytes=len(job["err"].encode()))
            check([o["text"] for o in job["oracle"]["outputs"]] == [job["out"], job["err"]]
                  and [o["bytes"] for o in job["oracle"]["outputs"]] == [len(job["out"].encode()), len(job["err"].encode())], "literal output file content")
            reads = job["reads"]
            check(set(reads) == {"show", "receipt", "output", "tail", "wait"}, "all five declared read operations")
            # Shipping routes expose the full JobRecord for show/wait, and a
            # closed identity for receipt/output. Build both from the raw row,
            # never from whichever fields the CLI happened to return.
            detail = dict(raw, review_required=bool(raw["review_required"]), persistent=bool(raw["persistent"]))
            receipt = dict(authentication=dict(task_id=task, session_id=second["session"]),
                           job={k: raw[k] for k in ("id", "task_id", "agent_name", "title", "rationale", "script_text",
                                "interpreter", "cwd_hint", "cwd_resolved", "status", "exit_code", "reason", "duration_ms",
                                "created_at", "started_at", "finished_at")}, output=output)
            tail = dict(stream="stdout", lines=job["out"].splitlines())
            expected_bodies = dict(show=detail, receipt=receipt, output=receipt, tail=tail,
                                   wait=dict(detail, timed_out=False))
            previous_read_end = live["finished"]
            for operation in ("receipt", "show", "output", "tail", "wait"):
                command = reads[operation]
                check(command["action"] == "jobs-read" and command["operation"] == operation
                      and command["provider"] == {k: second[k] for k in ("task", "session", "agent", "org", "pid")}
                      and previous_read_end <= command["entered"] <= command["finished"] < record["final_callback"]["entered"],
                      "actual live S2 ordered read identity/time")
                previous_read_end = command["finished"]
                verb = "show" if operation == "receipt" else operation
                argv = ["jobs", verb, job["id"], "--org", "alpha"]
                if operation in {"receipt", "output"}:
                    argv += ["--json", "--task-id", task, "--session-id", second["session"]]
                if operation == "wait":
                    argv += ["--timeout-seconds", "1"]
                if operation in {"tail", "wait"}:
                    argv += ["--task-id", task, "--session-id", second["session"]]
                check(command["argv"][1:] == argv, "shipping read argv")
                suffix = "" if operation == "show" else "/receipt" if operation in {"receipt", "output"} else "/" + operation
                query = {} if operation == "show" else dict(task_id=[task], session_id=[second["session"]])
                if operation == "output":
                    query.update(stream=["both"], max_bytes=["1048576"])
                elif operation == "tail":
                    query.update(stream=["stdout"], lines=["50"])
                elif operation == "wait":
                    query.update(timeout_seconds=["1"])
                # Org discovery stays in wire evidence but cannot satisfy a
                # job read. Count only the job operation, not all requests.
                wire = [w for w in command["wire"] if "/jobs/" in urlsplit(w["path"]).path]
                check(len(wire) == 1, "one actual job operation per read")
                actual = wire[0]
                url = urlsplit(actual["path"])
                check(actual["method"] == ("POST" if operation == "wait" else "GET")
                      and url.path == f"/api/v1/orgs/alpha/jobs/{job['id']}{suffix}"
                      and not url.scheme and not url.netloc and not url.fragment
                      and parse_qs(url.query, keep_blank_values=True, strict_parsing=True) == query
                      and actual["status"] == 200 and actual["dropped"] is False
                      and actual["response"] == expected_bodies[operation], "shipping read HTTP200/query/actual body vs durable row")
                if operation in {"receipt", "output"}:
                    check(json.loads(command["stdout"]) == actual["response"], "CLI JSON equals actual receipt response")
                elif operation == "tail":
                    check(command["stdout"] == "".join(line + "\n" for line in actual["response"]["lines"]) == job["out"],
                          "CLI tail equals actual response and durable output")
                elif operation == "wait":
                    check(json.loads(command["stdout"]) == dict(status=actual["response"]["status"], timed_out=False),
                          "CLI wait equals actual terminal response")
                else:
                    lines = command["stdout"].splitlines()
                    check(bool(lines) and lines[0] == f"{job['id']}   {status}   submitted {raw['created_at']}",
                          "human show first-line ID/status/timestamp, independent of title")
                    if code is not None:
                        check(f"Exit code:    {code}" in lines, "human show literal exit")
                    if code == -9:
                        check("Reason:       timeout" in lines, "human show timeout reason")
                    if code is None:
                        check("Reject reason: E04_REJECTED_BY_REVIEW" in lines, "human show rejection reason")
            audits = job["oracle"]["audits"]
            terminal = "job_rejected" if code is None else "job_run_failed" if code == -9 else "job_run_completed"
            check([a["action"] for a in audits] == (["job_submitted", terminal] if code is None else ["job_submitted", "job_auto_started", terminal])
                  and audits[0]["agent"] == "case_manager" and all(a["agent"] == ("founder" if code is None else "case_manager") for a in audits[1:])
                  and all(json.loads(a["payload"])["script_request_id"] == job["id"] for a in audits), "literal job audit links/actors")
            payload = json.loads(audits[-1]["payload"])
            if code is None:
                check(raw["reject_reason"] == payload["reason"] == "E04_REJECTED_BY_REVIEW" and "peer" not in job
                      and job["rejection_drain"] == job["oracle"] and all(o["exists"] is False for o in job["oracle"]["outputs"])
                      and all(raw[k] is None for k in ("started_at", "finished_at", "duration_ms", "cwd_resolved", "stdout_head", "stderr_head")), "rejection through final drain")
            else:
                peer_count += 1
                peer, closure = job["peer"], job["closure"]
                guardian = peer["guardian"]
                private_root = Path(next(d["executable_manifest"]["root"] for d in durable if "executable_manifest" in d))
                job_process_content(peer, closure, dict(pid=record["anchors"][0]["daemon_pid"],
                                    start=record["anchors"][0]["daemon_start"]), private_root, job["token"])
                check(payload["exit_code"] == code, "literal terminal exit code")
                check(any(d.get("jobs_peer") == peer for d in durable), "retained owned script peer")
                # The launcher owns the census and checks this exact generation
                # after Owned.cleanup; only these process pins cross processes.
                observations["cleanup_pins"].append(dict(variant=variant, pid=peer["pid"], start=peer["start"]))
                observations["cleanup_pins"].append(dict(variant=variant, pid=guardian["pid"], start=guardian["start"]))
                if code == -9:
                    check(payload["reason"] == "timeout" and 5000 <= raw["duration_ms"] <= 17000 and "released" not in job, "product timeout without controller release")
                else:
                    check(payload["stdout_bytes"] == len(job["out"].encode()) and payload["stderr_bytes"] == len(job["err"].encode())
                          and payload["truncated_stdout"] is False and payload["truncated_stderr"] is False, "terminal audit exact bytes")
        # Independent reconstruction from serialized frames and original
        # commands. Never import the maker oracle or trust its validation flag.
        summary = ["E04_OK completed exit0", "E04_REVIEW_REQUIRED_REFUSED no job submitted",
                   "E04_EXIT7 completed exit7; operation nonzero", "E04_TIMEOUT failed timeout exit-9",
                   "E04_PAIR A completed exit0; B completed exit7", "E04_PAIR A completed exit0; B completed exit7"][index]
        compact_done = {"action": "done", "summary": summary}
        semantic_done = {"action": "done", "summary": summary, "then": [], "children": [],
                         "agent": None, "prompt": None, "expect_verdict": None, "width_cap_ack": None,
                         "revisit_of_task_id": None, "attachments": None, "join_summary": None,
                         "reason": None, "successor_brief": None, "rationale": None, "attestation": None}
        check(all(isinstance(s["session"], str) and s["session"] for s in (first, second))
              and first["session"] != second["session"], "two distinct genuine provider SIDs")

        def completion_content(result: dict, start: dict, a: dict, b: dict, d: dict,
                               command: dict, generation: int) -> None:
            callback = command["payload"]
            semantic = json.loads(d["payload"])
            expected_status = "blocked" if generation == 0 else "completed"
            expected_summary = "waiting for genuine IDs" if generation == 0 else summary
            check(type(result["id"]) is int and result["id"] > 0
                  and result["session_id"] == start["session"] == callback["session_id"]
                  == json.loads(a["payload"])["session_id"], "genuine result/start/callback SID")
            check(a["task_id"] == b["task_id"] == d["task_id"] == result["task_id"]
                  == semantic["task_id"] == callback["task_id"] == start["task"] == task
                  and a["agent"] == b["agent"] == d["agent"] == result["agent"]
                  == semantic["agent"] == callback["agent"] == start["agent"] == "case_manager"
                  and a["id"] < b["id"] < d["id"], "complete ordered task/agent generation slot")
            check(semantic["status"] == result["status"] == callback["status"] == expected_status
                  and type(semantic["confidence"]) is int and type(result["confidence_score"]) is int
                  and type(callback["confidence"]) is int
                  and semantic["confidence"] == result["confidence_score"] == callback["confidence"] == 90
                  and semantic["output_summary"] == result["output_summary"] == callback["summary"] == expected_summary
                  and semantic["verdict"] is None and result["verdict"] is None,
                  "original accepted result vs every emitted completion semantic field")
            accepted = None if result["decision_json"] is None else json.loads(result["decision_json"])
            check(accepted == (None if generation == 0 else compact_done)
                  and semantic["decision"] == (None if generation == 0 else semantic_done)
                  and semantic["waiting_on_job_ids"] == ([j["id"] for j in jobs] if generation == 0 else []),
                  "closed actual NextStep defaults and original waiting list")
            check((json.loads(result["waiting_on_job_ids"]) == ids if generation == 0 else result["waiting_on_job_ids"] is None),
                  "accepted S1 sorted durable waits and S2 NULL")

        # Original public command bodies/actors/paths, including only declared
        # optional nulls. These are source witnesses, not a maker success flag.
        for generation, (start, command) in enumerate(((first, record["block"]), (second, record["final_callback"]))):
            expected_callback = dict(task_id=task, session_id=start["session"], agent="case_manager",
                                     status="blocked" if generation == 0 else "completed", confidence=90,
                                     summary="waiting for genuine IDs" if generation == 0 else summary)
            if generation == 0:
                expected_callback["waiting_on_job_ids"] = [j["id"] for j in jobs]
            else:
                expected_callback["decision"] = compact_done
            supplied = dict(command["payload"])
            if "verdict" in supplied:
                check(supplied.pop("verdict") is None, "original null callback verdict")
            if generation == 0 and "decision" in supplied:
                check(supplied.pop("decision") is None, "original null blocked decision")
            check(supplied == expected_callback and type(command["payload"]["confidence"]) is int
                  and command in commands and command["source_sha"] == row["source_sha"]
                  and command["provider"] == {k: start[k] for k in ("task", "session", "agent", "org", "pid")}
                  and command["action"] == ("jobs-block" if generation == 0 else "jobs-final")
                  and len(command["argv"]) == 6
                  and command["argv"][1:5] == ["report-completion", "--org", "alpha", "--from-file"] and Path(command["argv"][5]).is_absolute(), "original actual callback command identity")
            wire = [w for w in command["wire"] if w["method"] == "POST"
                    and w["path"] == f"/api/v1/orgs/alpha/tasks/{task}/completion"]
            check(len(wire) == 1 and wire[0]["status"] == 200 and wire[0]["response"] == {"ok": True}
                  and wire[0]["dropped"] is False, "genuine shipping accepted completion200")

        snap = record["final_snapshot"]
        # Original history is joined by unique INTEGER identity and full row,
        # including raw payload bytes. A duplicate cannot stand in for a row.
        for frame in (record["parked"], live_snapshot, snap):
            check(all(type(a["id"]) is int and a["id"] > 0 for a in frame["audit"])
                  and len({a["id"] for a in frame["audit"]}) == len(frame["audit"]), "unique positive audit identities")
        parked_audits = {a["id"]: a for a in record["parked"]["audit"]}
        live_audits = {a["id"]: a for a in live_snapshot["audit"]}
        final_audits = {a["id"]: a for a in snap["audit"]}
        check(all(identity in live_audits and live_audits[identity] == original for identity, original in parked_audits.items())
              and all(identity in final_audits and final_audits[identity] == original for identity, original in live_audits.items()),
              "all original parked/live audit rows and payload bytes retained")

        # J1.b: real live S2, before its reads/callback, with S1 consumed once.
        live_actions = {k: [a for a in live_snapshot["audit"] if a["action"] == k] for k in
                        ("session_start", "session_end", "completion_report", "task_blocked_on_jobs", "task_resumed_from_jobs", "orchestration_step")}
        check([len(live_actions[k]) for k in live_actions] == [2, 1, 1, 1, 1, 0], "live exact lifecycle, no S2 end/consume/done")
        check([json.loads(a["payload"])["session_id"] for a in live_actions["session_start"]]
              == [first["session"], second["session"]]
              and all(a["task_id"] == task and a["agent"] == "case_manager" for a in live_actions["session_start"]),
              "live two actual task/agent start bindings")
        completion_content(blocked, first, live_actions["session_start"][0], live_actions["session_end"][0],
                           live_actions["completion_report"][0], record["block"], 0)
        live_block, live_wake = live_actions["task_blocked_on_jobs"][0], live_actions["task_resumed_from_jobs"][0]
        check(live_block["task_id"] == live_wake["task_id"] == task and live_block["agent"] == "case_manager"
              and live_wake["agent"] == "orchestrator"
              and live_actions["completion_report"][0]["id"] < live_block["id"] < live_wake["id"] < live_actions["session_start"][1]["id"],
              "natural live S1 consume/park/wake/S2 start order")
        check(json.loads(live_wake["payload"]) == dict(blocking_job_ids=ids, trigger="job_terminal", triggering_job_id=jobs[-1]["id"],
              job_outcomes={j["id"]: j["oracle"]["row"]["status"] for j in jobs}), "independent live all-terminal wake map")

        # J1.c: complete final generations reconstructed independently of J1.a.
        check(len(snap["tasks"]) == 1 and len(snap["results"]) == 2
              and all(type(r["id"]) is int and r["id"] > 0 for r in snap["results"])
              and len({r["id"] for r in snap["results"]}) == 2
              and snap["results"][0]["id"] < snap["results"][1]["id"]
              and [r["status"] for r in snap["results"]] == ["blocked", "completed"]
              and [r["session_id"] for r in snap["results"]] == [first["session"], second["session"]]
              and snap["results"][:1] == live_snapshot["results"] == record["parked"]["results"], "distinct final results and unchanged complete S1")
        task_row = snap["tasks"][0]
        check(task_row["id"] == task and task_row["assigned_agent"] == "case_manager"
              and task_row["status"] == "completed" and task_row["completed_at"] is not None and task_row["parent_task_id"] is None
              and task_row["orchestration_step_count"] == 2 and task_row["current_session_id"] == second["session"]
              and all(task_row[k] is None for k in ("block_kind", "active_chain", "active_fanout"))
              and json.loads(task_row["blocked_on_job_ids"]) == ids, "terminal task/historical IDs")
        actions = {k: [a for a in snap["audit"] if a["action"] == k] for k in
                   ("session_start", "session_end", "completion_report", "task_blocked_on_jobs", "task_resumed_from_jobs", "orchestration_step")}
        check([len(actions[k]) for k in actions] == [2, 2, 2, 1, 1, 1], "complete final lifecycle cardinalities")
        for generation, start in enumerate((first, second)):
            a, b, d = (actions[k][generation] for k in ("session_start", "session_end", "completion_report"))
            completion_content(snap["results"][generation], start, a, b, d,
                               record["block"] if generation == 0 else record["final_callback"], generation)
        block, wake = actions["task_blocked_on_jobs"][0], actions["task_resumed_from_jobs"][0]
        check(block["task_id"] == wake["task_id"] == task and block["agent"] == "case_manager"
              and wake["agent"] == "orchestrator"
              and actions["completion_report"][0]["id"] < block["id"] < wake["id"] < actions["session_start"][1]["id"], "park before natural wake")
        wp = json.loads(wake["payload"])
        check(wp == dict(blocking_job_ids=ids, trigger="job_terminal", triggering_job_id=jobs[-1]["id"],
              job_outcomes={j["id"]: j["oracle"]["row"]["status"] for j in jobs}), "independent final all-terminal wake map")
        done_audit = actions["orchestration_step"][0]
        check(done_audit["task_id"] == task and done_audit["agent"] == "orchestrator"
              and done_audit["id"] > actions["completion_report"][1]["id"]
              and json.loads(done_audit["payload"]) == dict(step_number=2, decision=dict(compact_done, then=[], children=[])),
              "actual orchestrator final done with exclude_none defaults")
        if index >= 4:
            early = record["first_terminal"]
            check(len(early["jobs"]) == 2 and len(set(ids)) == 2
                  and sorted(j["id"] for j in early["jobs"]) == ids
                  and all(j["task_id"] == task and j["agent_name"] == "case_manager" for j in early["jobs"]),
                  "pair first-terminal exact submitted job identities/owner")
            early_jobs = {j["id"]: j for j in early["jobs"]}
            completed, running = (early_jobs[j["id"]] for j in jobs)
            check(completed == jobs[0]["oracle"]["row"]
                  and type(completed["exit_code"]) is int
                  and (completed["status"], completed["exit_code"], completed["reason"])
                  == ("completed", expected_codes[index][0], None)
                  and running == jobs[1]["pending"][-1]["row"]
                  and running["status"] == "running"
                  and all(running[k] is None for k in ("finished_at", "exit_code", "reason", "duration_ms")),
                  "pair authored first outcome and genuinely running second job")
            check(len(early["tasks"]) == 1 and len(early["results"]) == 1
                  and early["results"] == record["parked"]["results"]
                  and early["tasks"][0]["id"] == task
                  and early["tasks"][0]["assigned_agent"] == "case_manager"
                  and early["tasks"][0]["status"] == "in_progress"
                  and early["tasks"][0]["current_session_id"] == first["session"]
                  and early["tasks"][0]["orchestration_step_count"] == 1
                  and early["tasks"][0]["block_kind"] == "blocked_on_job"
                  and json.loads(early["tasks"][0]["blocked_on_job_ids"]) == ids
                  and not any(a["action"] == "task_resumed_from_jobs" for a in early["audit"])
                  and jobs[1]["action"]["at"] > checkpoints[-2]["finished"], "pair +0 no-early-resume barrier")
        check(snap["results"][1]["output_summary"] == summary, "independent truthful final summary")
        rendered = record["task_browser"]
        check(all(t in rendered["text"] for t in (summary, "RECALL TREE", "OUTCOME", "completed"))
              and rendered["screenshot"] == f"e04-task-{index}.png" and (directory / rendered["screenshot"]).is_file(), "rendered final task/Recall")
        own = commands[record["commands_begin"]:record["commands_end"]]
        check(own and own[-1] == record["final_callback"] and own[-1]["action"] == "jobs-final"
              and own[-1]["payload"]["task_id"] == task and own[-1]["payload"]["session_id"] == second["session"]
              and "waiting_on_job_ids" not in own[-1]["payload"]
              and own[-1]["payload"]["summary"] == snap["results"][1]["output_summary"]
              and json.loads(snap["results"][1]["decision_json"]) == own[-1]["payload"]["decision"], "last real final callback")
        check([x["action"] for x in own if x["provider"]["session"] == first["session"]] == [*["jobs-submit"] * len(jobs), "jobs-block"], "S1 final CLI action")
        check([x["action"] for x in own if x["provider"]["session"] == second["session"]] == [*["jobs-read"] * (5 * len(jobs)), "jobs-final"], "S2 reads before final callback")
    check(len(all_jobs) == len(set(all_jobs)) == 7 and peer_count == 7, "seven jobs/seven scripts")
    anchor_content(by_name["final-drain-B"], 17, 29, previous)
    final_witness = [d["jobs_final_witnesses"] for d in durable if "jobs_final_witnesses" in d]
    check(len(final_witness) == 1, "actual final witness artifact content")
    check(observations["launch_witnesses"][:len(final_witness[0])] == final_witness[0]
          and observations["witness_incomplete_line"] is False, "complete unchanged E04 witness prefix")
    e05 = [d["threads_cases"] for d in durable if "threads_cases" in d]
    check(len(e05) == 1 and e05[0]["entered"] >= by_name["final-drain-B"]["finished"], "E05 only after complete E04")
    prefix_commands = observations["commands"][:e05[0]["prefix_command_count"]]
    attempts = observations["provider_attempts"]
    check(len(attempts) == len(commands) and [a["command_index"] for a in attempts] == list(range(len(commands)))
          and all(a["entered"] <= a["finished"] and a["provider"]["session"] == c["provider"]["session"]
                  and a["instruction"]["action"] == c["action"]
                  and c["execution_deadline"] == a["instruction"]["execution_deadline"] == a["instruction"]["deadline"] - 1
                  and a["entered"] <= c["entered"] <= c["finished"] <= a["finished"] < a["instruction"]["deadline"]
                  <= a["entered"] + 10 for a, c in zip(attempts, commands)), "all CLI attempts accounted")
    check(len(commands) == 54 and Counter(c["action"] for c in commands) ==
          {"jobs-submit":7,"jobs-refuse-review":1,"jobs-block":5,"jobs-final":6,"jobs-read":35}, "exact54 provider command inventory")
    calls = [w for w in final_witness[0] if w["kind"] == "callback"]
    stubs = [w for w in final_witness[0] if w["kind"] == "stub"]
    check(len(calls) == len(prefix_commands) + len(commands) and len(stubs) == 29
          and all(w["source_sha"] == row["source_sha"] for w in calls + stubs), "all authentic source-bound executable witnesses")
    for command in commands:
        refused = command["action"] == "jobs-refuse-review"
        check(command["exit"] == (2 if refused else 0) and command["timed_out"] is False and command["source_sha"] == row["source_sha"]
              and command["entered"] <= command["finished"]
              and (command["wire"] == [] if refused else bool(command["wire"])) and all(w in observations["relay"] and w["dropped"] is False for w in command["wire"]), "actual CLI/wire record")
        if command["action"] in {"jobs-block", "jobs-final"}:
            callbacks = [w for w in command["wire"] if w["method"] == "POST" and w["path"] == f"/api/v1/orgs/alpha/tasks/{command['provider']['task']}/completion"]
            check(len(callbacks) == 1 and callbacks[0]["status"] == 200 and callbacks[0]["response"] == {"ok": True}, "actual callback200")
        digest = hashlib.sha256(json.dumps(command["argv"][1:]).encode()).hexdigest()
        check(len([w for w in calls if w["pid"] == command["child_pid"] and w["ppid"] == command["provider"]["pid"]
                   and w["argv_sha256"] == digest]) == 1, "provider child/PID/argv source witness")


def e05_required_requests(events: list[dict], origin: str) -> list[dict]:
    """Responses required for content, excluding GETs abandoned by navigation."""
    import re
    responses = {e['request_id'] for e in events if e['event'] in {'compose-response', 'thread-response'}}
    required = []
    for issued in (e for e in events if e['event'] == 'request'):
        detail = (issued['method'] == 'GET' and re.fullmatch(
            re.escape(origin)+r'/api/v1/orgs/alpha/threads/THR-\d+(?:/messages)?', issued['url'].split('?')[0]))
        compose = issued['method'] == 'POST' and issued['url'].split('?')[0] == origin+'/api/v1/orgs/alpha/threads'
        if not (detail or compose):
            continue
        terminals = [e for e in events if e['event'] in {'request-failed', 'request-finished'}
                     and e['request_id'] == issued['request_id']]
        abandoned = (detail and issued['request_id'] not in responses and len(terminals) == 1
                     and terminals[0]['event'] == 'request-failed'
                     and terminals[0]['failure'] == 'net::ERR_ABORTED'
                     and terminals[0]['url'] == issued['url'] and terminals[0]['method'] == 'GET'
                     and issued['at'] <= terminals[0]['at']
                     and any(e['event'] == 'navigation' and e['new_document']
                             and e['document_request_id'] != issued['document_request_id']
                             and issued['at'] <= e['at'] for e in events))
        if not abandoned:
            required.append(issued)
    return required


def validate_e05_browser(observations: dict) -> dict:
    """Actual browser JSON and native Request identity, without an archive join."""
    def check(value, reason):
        if not value:
            raise ValueError('E05 browser: ' + reason)
    events = observations['thread_events']
    case = next(d['threads_cases'] for d in observations['durable'] if 'threads_cases' in d)
    origin = 'http://127.0.0.1:' + str(case['transport']['browser_port'])
    requests = [e for e in events if e['event'] == 'request']
    required = e05_required_requests(events, origin)
    responses = [e for e in events if e['event'] in {'compose-response', 'thread-response'}]
    check([e['response_id'] for e in responses] == list(range(len(responses)))
          and len({e['request_id'] for e in responses}) == len(responses), 'distinct native Response objects')
    check({e['request_id'] for e in required} == {e['request_id'] for e in responses}
          and len(required) == len(responses), 'every required Request has its actual Response')
    # Reconstruct the issuing document in event order. A future navigation
    # cannot lend its Request identity to an earlier API response.
    seen, committed, pending = {}, set(), set()
    current = None
    for event in events:
        if event['event'] == 'request':
            check(all(type(event.get(k)) is bool for k in ('navigation', 'main_frame', 'unredirected')),
                  'native frame/redirect provenance')
            document = current if event['main_frame'] and event['unredirected'] else None
            check(event['document_request_id'] == document and event['pending_documents'] == sorted(pending),
                  'actual issuing document and pending navigation')
            if event in required:
                check(document is not None and not pending, 'unambiguous current document at API issuance')
            seen[event['request_id']] = event
            if event['navigation'] and event['main_frame']:
                pending.add(event['request_id'])
        elif event['event'] == 'navigation':
            document = event['document_request_id']
            check(type(event['new_document']) is bool and type(document) is int
                  and event['url'].startswith(origin+'/'), 'typed same-origin document commit')
            if event['new_document']:
                issued = seen.get(document)
                check(issued is not None and document in pending and document not in committed
                      and issued['navigation'] and issued['main_frame'] and issued['unredirected']
                      and issued['resource_type'] == 'document' and issued['method'] == 'GET'
                      and issued['url'] == event['url'] and issued['at'] <= event['at'],
                      'earlier unredirected main-frame document Request')
                committed.add(document)
                pending.remove(document)
                current = document
            else:
                check(current is not None and document == current and not pending,
                      'same-document committed lineage')
    bodies = {}
    for response in responses:
        issued, = [e for e in required if e['request_id'] == response['request_id']]
        terminal = [e for e in events if e['event'] in {'request-finished', 'request-failed'}
                    and e['request_id'] == issued['request_id']]
        check(len(terminal) == 1 and terminal[0]['event'] == 'request-finished'
              and issued['at'] <= response['at'] <= terminal[0]['at'], 'successful native Request terminal')
        check(issued['main_frame'] and issued['unredirected'] and issued['document_request_id'] is not None
              and not issued['pending_documents'], 'current unredirected issuing document')
        check(response['url'] == issued['url'] == terminal[0]['url']
              and response['method'] == issued['method'] == terminal[0]['method']
              and response['status'] == 200, 'exact native response URL/method/status')
        check(response['browser_copy'] == 'measured-browser' and type(response['body']) is dict,
              'actual complete browser JSON required')
        bodies[response['request_id']] = response
    return bodies


def validate_e05_safety(observations: dict, events: list[dict]) -> None:
    """Body-independent native census and COMPLETE original GET/stop proof."""
    def check(value, reason):
        if not value:
            raise ValueError('E05 safety: ' + reason)
    durable = observations['durable']
    case = next(d['threads_cases'] for d in durable if 'threads_cases' in d)
    case_end = case.get('finished', case['cleanup_finished'])
    transport = case['transport']
    origin = f"http://127.0.0.1:{transport['browser_port']}"
    def number(value: object) -> bool:
        return type(value) in (int, float) and math.isfinite(value)

    def natural(value: object) -> bool:
        return type(value) is int and value >= 0

    def same(left: object, right: object) -> bool:
        # JSON equality must preserve bool/int/float distinctions in snapshots.
        return json.dumps(left,sort_keys=True,allow_nan=False) == json.dumps(right,sort_keys=True,allow_nan=False)

    event_fields = {
        'request': 'request_id url method resource_type navigation main_frame unredirected document_request_id pending_documents',
        'request-failed': 'request_id url method failure', 'request-finished': 'request_id url method',
        'stream-response': 'request_id url method status',
        'context-closing': 'request_ids', 'proxy-streams-shutdown': 'streams',
        'context-close': '', 'context-closed': '',
        'compose-request': 'url method request_text payload', 'compose-response': 'url method status request_id response_id browser_copy body',
        'compose-created': 'thread dialog_count list_rows url list_url',
        'navigation': 'url new_document document_request_id', 'deliberate-revisit': 'url',
        'snapshot': 'name', 'event-batch': 'rows guard_sensitivity', 'thread-response': 'url method status request_id response_id browser_copy body',
        'thread-view': 'thread body request_id response_id messages_request_id messages_response_id browser_copy text screenshot url response_url method status messages_body messages_url messages_status messages_method rendered_messages',
    }
    check(all(e.get('event') in event_fields and set(e) == {'event', 'at', *event_fields[e['event']].split()}
              for e in events), 'R2 closed original browser event grammar')
    check(all(type(e['at']) in (int,float) and math.isfinite(e['at']) for e in events)
          and [e['at'] for e in events] == sorted(e['at'] for e in events),
          'R2 complete chronological native browser ledger')
    native_requests = [e for e in events if e['event'] == 'request']
    check([e['request_id'] for e in native_requests] == list(range(len(native_requests)))
          and all(type(e['request_id']) is int for e in native_requests), 'R2 unique native Request ledger')
    for event in events:
        if event['event'] in {'request-failed', 'request-finished', 'stream-response'}:
            issued = [e for e in native_requests if e['request_id'] == event['request_id']]
            check(type(event['request_id']) is int and len(issued) == 1 and issued[0]['url'] == event['url']
                  and issued[0]['method'] == event['method'] and issued[0]['at'] <= event['at'],
                  'R2 native response/terminal event belongs to original Request')
    for issued in native_requests:
        terminals = [e for e in events if e['event'] in {'request-failed', 'request-finished'}
                     and e['request_id'] == issued['request_id']]
        check(len(terminals) <= 1, 'R2 no duplicate or contradictory native Request terminal')
        check(all(r['at'] <= t['at'] for r in events if r['event'] == 'stream-response'
                  and r['request_id'] == issued['request_id'] for t in terminals),
              'R2 native response precedes its exact Request terminal')
    check(events and events[-1]['event'] == 'context-closed', 'real browser origin/closure')
    closure = [d["thread_proxy_closure"] for d in durable if "thread_proxy_closure" in d]
    check(len(closure) == 1 and closure[0]["port"] == transport["browser_port"] and not closure[0]["errors"]
          and closure[0]["workers_alive"] == closure[0]["connections"] == 0 and closure[0]["listener_alive"] is False, "bounded proxy/socket/listener closure")
    check(set(closure[0]) == {'port','entered','finished','workers_alive','listener_alive','connections','errors'}
          and type(closure[0]['port']) is int and type(closure[0]['workers_alive']) is int
          and type(closure[0]['connections']) is int and closure[0]['errors'] == []
          and number(closure[0]['entered']) and number(closure[0]['finished']),
          'R2 closed typed original proxy closure')
    check(case.get('final_entered',case['entered']) <= events[-1]['at'] <= closure[0]['entered'] <= closure[0]['finished'] <= case_end,
          'R2 browser and proxy close within original E05 final allowance')
    lifecycle = [e for e in events if e['event'] in {'context-closing', 'proxy-streams-shutdown', 'context-close', 'context-closed'}]
    check([e['event'] for e in lifecycle] == ['context-closing', 'proxy-streams-shutdown', 'context-close', 'context-closed']
          and case.get('final_entered',case['entered']) <= lifecycle[0]['at'] <= lifecycle[1]['at'] <= lifecycle[2]['at']
          <= lifecycle[3]['at'] <= closure[0]['entered'], 'R2 initiating owner, native context close and actual return')
    closing, shutdown_event, native_close, returned = lifecycle
    streams = [e for e in events if e['event'] == 'stream-response']
    check(len({e['request_id'] for e in streams}) == len(streams)
          and all(e['method'] == 'GET' and type(e['status']) is int and e['status'] == 200
                  and e['url'].startswith(origin+'/') for e in streams), 'R2 unique native same-origin SSE responses')
    live = sorted(e['request_id'] for e in streams if e['at'] <= closing['at']
                  and not any(t['event'] in {'request-failed','request-finished'} and t['request_id'] == e['request_id']
                              and t['at'] <= closing['at'] for t in events))
    check(closing['request_ids'] == live and all(type(i) is int for i in closing['request_ids'])
          and not any(e['at'] > closing['at'] for e in streams), 'R2 exact still-live native SSE set before owner shutdown')
    shutdowns = shutdown_event['streams']
    check(isinstance(shutdowns, list) and len({s['intent']['request_id'] for s in shutdowns}) == len(shutdowns)
          and sorted(s['intent']['request_id'] for s in shutdowns) == live, 'R2 every original live native stream shutdown accounted')
    for shutdown in shutdowns:
        check(type(shutdown) is dict and set(shutdown) == {'intent','ack','settled'},
              'R2 closed worker stream acknowledgement')
        owners = [p for p in observations['thread_proxy']
                  if same(p.get('stop_intent'), shutdown['intent']) and same(p.get('stop_ack'), shutdown['ack'])
                  and same(p.get('stop_settled'), shutdown['settled'])]
        check(len(owners) == 1 and shutdown['intent']['kind'] == 'context'
              and same(shutdown['intent']['event'], closing) and shutdown['ack']['outcome'] == 'shutdown'
              and shutdown['settled'] <= shutdown_event['at'], 'R2 exact complete stream worker acknowledgement join')
    def validate_io_owner(proxied: dict) -> None:
        owner = proxied['io_owner']
        generation = proxied['owner_generation']
        check(type(generation) is int and generation > 0 and generation not in owner_generations
              and type(owner) is dict
              and set(owner) == {'runtime','generation','end','resources','registrations','trace','operations','received','delivered','forced','terminal','mode','errors','finished'}
              and type(owner['generation']) is int and owner['generation'] == generation and owner['forced'] is None and owner['errors'] == []
              and number(owner['end']) and number(owner['finished'])
              and proxied['entered'] <= owner['finished'] <= proxied['closed'] <= owner['end']
              and proxied['method'] == 'GET' and proxied['ordinal'] is None,
              'R2 original positive GET owner generation, deadline and sticky closure')
        check(all(number(proxied[k]) for k in ('entered','forwarded','closed')),
              'R2 original owner times have strict finite numeric types')
        owner_generations.add(generation)
        runtime = owner['runtime']
        check(type(runtime) is dict and set(runtime) == {'implementation','version'}
              and runtime['implementation'] == 'cpython' and type(runtime['version']) is list
              and len(runtime['version']) == 3 and all(natural(v) for v in runtime['version'])
              and runtime['version'][:2] in ([3,12],[3,14]),
              'R2 supported exact-minor private parser owner')
        mode = owner['mode']
        check(type(mode) is dict and set(mode) == {'original_blocking','duplicate_blocking','at'}
              and mode['original_blocking'] is False and mode['duplicate_blocking'] is False
              and number(mode['at']) and proxied['forwarded'] <= mode['at'] <= owner['finished'],
              'R2 actual shared original/duplicate nonblocking descriptor modes')
        resources = owner['resources']
        check(type(resources) is list and len(resources) == 10
              and {r.get('name') for r in resources}
              == {'connection','original','duplicate','wake_read','wake_write','selector','raw','buffer','file','response'},
              'R2 every original/duplicate/parser/buffer/selector/wake owner inventoried')
        check(all(set(r) == {'name','acquired','closed'} and number(r['acquired']) and number(r['closed'])
                  and proxied['entered'] <= r['acquired'] <= r['closed'] <= owner['finished'] for r in resources)
              and [r['acquired'] for r in resources] == sorted(r['acquired'] for r in resources),
              'R2 complete actual per-handle closure, never workers-zero inference')
        by_name = {r['name']:r for r in resources}
        check(by_name['connection']['acquired'] <= by_name['original']['acquired']
              <= by_name['duplicate']['acquired'] <= mode['at']
              and by_name['raw']['acquired'] <= by_name['buffer']['acquired']
              <= by_name['file']['acquired'] <= by_name['response']['acquired'],
              'R2 mode and parser wrappers belong to their already-acquired underlying handles')
        registrations = owner['registrations']
        check(type(registrations) is list and len(registrations) == 2
              and {r.get('name') for r in registrations} == {'duplicate','wake_read'}
              and all(set(r) == {'name','registered','unregistered'} and number(r['registered'])
                      and number(r['unregistered'])
                      and max(by_name['selector']['acquired'],by_name[r['name']]['acquired'],mode['at'])
                      <= r['registered'] <= by_name['file']['acquired']
                      and r['registered'] <= r['unregistered']
                      <= min(h['closed'] for h in resources) for r in registrations),
              'R2 actual selector registrations removed before any acquired handle close')
        trace = owner['trace']
        check(type(trace) is list and bool(trace)
              and all(type(t) is dict and number(t.get('at')) for t in trace)
              and [t['at'] for t in trace] == sorted(t['at'] for t in trace)
              and proxied['forwarded'] <= trace[0]['at'] <= trace[-1]['at'] <= owner['finished'],
              'R2 chronological raw original reader accounting')
        received = delivered = 0
        checkpoints = []
        last_file = None
        chunk_remaining = None
        size_pending = False
        eof_seen = False
        chunk_terminal_seen = False
        trailer_ended = False
        for fact in trace:
            if fact['event'] == 'receive':
                check(set(fact) == {'event','at','bytes','received'} and natural(fact['bytes']) and fact['bytes'] <= 65536, 'R2 original socket receive including actual EOF')
                check(not eof_seen and not trailer_ended, 'R2 no receive after native EOF or complete chunk terminal')
                eof_seen = fact['bytes'] == 0
                received += fact['bytes']
                check(fact['received'] == received and type(fact['received']) is int,
                      'R2 actual cumulative socket receive count')
            elif fact['event'] == 'would-block':
                check(set(fact) == {'event','at','received','delivered'}
                      and natural(fact['received']) and natural(fact['delivered'])
                      and fact['received'] == received and fact['delivered'] == delivered,
                      'R2 actual would-block observation preserves buffered progress')
            elif fact['event'] in {'chunk-terminal','trailer-end'}:
                extra = 'size' if fact['event'] == 'chunk-terminal' else 'delimiter'
                check(set(fact) == {'event','at','received','delivered',extra}
                      and natural(fact['received']) and natural(fact['delivered'])
                      and fact['received'] == received and fact['delivered'] == delivered
                      and last_file is not None and last_file['method'] == 'readline',
                      'R2 original terminal chunk/trailer counters')
                if fact['event'] == 'chunk-terminal':
                    check(not chunk_terminal_seen and type(fact['size']) is int and fact['size'] == 0 and size_pending
                          and last_file['bytes'] >= 3, 'R2 actual parsed terminal zero chunk')
                    chunk_terminal_seen = True
                    size_pending = False
                    chunk_remaining = 0
                else:
                    check(chunk_terminal_seen and not trailer_ended and fact['delimiter'] == '0d0a'
                          and chunk_remaining == 0 and last_file['bytes'] == 2,
                          'R2 actual complete trailer terminator')
                    trailer_ended = True
            elif fact['event'] == 'file-return':
                check(not trailer_ended and (not chunk_terminal_seen or fact['method'] == 'readline'),
                      'R2 terminal chunk permits only its original trailer reads')
                check(set(fact) == {'event','at','method','bytes','delivered'}
                      and fact['method'] in {'read','read1','readline'} and natural(fact['bytes']),
                      'R2 closed parser file-return counters')
                delivered += fact['bytes']
                check(type(fact['delivered']) is int and fact['delivered'] == delivered <= received,
                      'R2 buffered and pending file bytes never vanish')
                if fact['method'] == 'read':
                    check(fact['bytes'] == 2, 'R2 original parser consumes exactly the chunk CRLF')
                if fact['method'] == 'read1' and proxied.get('response_outcome', {}).get('chunked') is True:
                    check(type(chunk_remaining) is int and 0 < fact['bytes'] <= chunk_remaining,
                          'R2 body return consumes only known current chunk payload')
                    chunk_remaining -= fact['bytes']
                last_file = fact
            elif fact['event'] == 'checkpoint':
                check(set(fact) == {'event','at','kind','received','delivered','chunk_left','delimiter','remaining'}
                      and fact['kind'] in {'before-response','between','chunk-size','payload','finite'}
                      and natural(fact['received']) and natural(fact['delivered'])
                      and fact['received'] == received and fact['delivered'] == delivered,
                      'R2 raw semantic checkpoint counters and closed grammar')
                kind = fact['kind']
                check(not chunk_terminal_seen or trailer_ended and kind == 'between',
                      'R2 terminal chunk cannot reopen a cancellable parser checkpoint')
                check((fact['chunk_left'] is None or type(fact['chunk_left']) is int and fact['chunk_left'] > 0)
                      and (fact['remaining'] is None or type(fact['remaining']) is int and fact['remaining'] > 0)
                      and (kind == 'payload') == (fact['chunk_left'] is not None)
                      and (kind == 'finite') == (fact['remaining'] is not None)
                      and (kind == 'chunk-size' or fact['delimiter'] is None),
                      'R2 checkpoint-specific framing/finite shape')
                if kind == 'before-response':
                    check(not checkpoints and received == delivered == 0, 'R2 entire-response byte-zero checkpoint')
                if kind == 'chunk-size':
                    check(fact['delimiter'] is None and chunk_remaining is None
                          or fact['delimiter'] == '0d0a' and chunk_remaining == 0 and last_file is not None
                          and last_file['method'] == 'read' and last_file['bytes'] == 2,
                          'R2 fresh chunk-size waits follow actual validated CRLF')
                    size_pending = True
                if kind == 'payload':
                    check((size_pending and last_file is not None and last_file['method'] == 'readline'
                           and last_file['bytes'] >= 3)
                          or (not size_pending and chunk_remaining is not None
                              and fact['chunk_left'] == chunk_remaining),
                          'R2 fresh parsed positive size or exact retained chunk remainder')
                    chunk_remaining = fact['chunk_left']
                    size_pending = False
                checkpoints.append(fact)
            else:
                check(False, 'R2 unknown or sticky failed raw reader event')
        check(natural(owner['received']) and natural(owner['delivered'])
              and owner['received'] == received and owner['delivered'] == delivered,
              'R2 full raw/buffer accounting retained through closure')
        operations = owner['operations']
        check(type(operations) is list and operations
              and [o.get('id') for o in operations] == list(range(1,len(operations)+1))
              and same(proxied.get('upstream_operation'), operations[-1]),
              'R2 complete unique current/prior operation identities')
        reads = []
        previous = None
        for op in operations:
            check(type(op['id']) is int and set(op) in (
                      {'id','kind','read_id','started','finished','outcome','result'},
                      {'id','kind','read_id','started','finished','outcome'})
                  and op['kind'] in {'getresponse','read','stop'}
                  and number(op['started']) and number(op['finished'])
                  and proxied['forwarded'] <= op['started'] <= op['finished'] <= owner['finished']
                  and (previous is None or previous['finished'] <= op['started'])
                  and op.get('outcome') in {'returned','cancelled'},
                  'R2 complete chronological operations; earlier error is never laundered')
            if op['kind'] == 'read':
                check(type(op['read_id']) is int and op['read_id'] == len(reads)+1,
                      'R2 positive distinct actual read identity')
                reads.append(op)
            else:
                check(op['read_id'] is None, 'R2 only actual body read owns a read ID')
            if op['outcome'] == 'cancelled':
                check(op is operations[-1] and set(op) == {'id','kind','read_id','started','finished','outcome'},
                      'R2 explicit current cancellation never invents returned bytes')
            elif op['kind'] == 'getresponse':
                check(op is operations[0] and same(op['result'], proxied.get('response_outcome')),
                      'R2 original returned headers retained verbatim')
            else:
                check(op['kind'] == 'read' and previous is not None and previous['outcome'] == 'returned',
                      'R2 returned body follows complete validated headers')
                result = op['result']
                check(set(result) == {'bytes','remaining_before','remaining_after','closed','eof'}
                      and natural(result['bytes']) and result['bytes'] <= 65536 and type(result['closed']) is bool and type(result['eof']) is bool
                      and result['eof'] == (result['bytes'] == 0)
                      and all(v is None or natural(v) for v in (result['remaining_before'],result['remaining_after'])),
                      'R2 original returned bytes/EOF/length facts')
                before, after = result['remaining_before'], result['remaining_after']
                expected = (proxied['response_outcome']['length'] if previous['kind'] == 'getresponse'
                            else previous['result']['remaining_after'])
                check(before == expected and (before is None and after is None or before is not None
                      and after == before-result['bytes'])
                      and (not (result['closed'] or result['eof']) or after in (None,0))
                      and (after != 0 or result['closed']) and (not result['eof'] or result['closed'])
                      and (not proxied['streaming'] or not result['closed'] and not result['eof'])
                      and (previous['kind'] != 'read' or not previous['result']['closed']),
                      'R2 every prior finite/stream outcome validates before any stop')
            body_returns = [t for t in trace if t['event'] == 'file-return' and t['method'] == 'read1'
                            and op['started'] <= t['at'] <= op['finished']]
            if op['outcome'] == 'cancelled':
                check(not body_returns and not any(t['event'] in {'chunk-terminal','trailer-end'}
                      and op['started'] <= t['at'] <= op['finished'] for t in trace),
                      'R2 no returned body or terminal chunk outcome is discarded by cancellation')
            elif op['kind'] == 'read':
                terminal_facts = [t for t in trace if op['started'] <= t['at'] <= op['finished']
                                  and t['event'] in {'chunk-terminal','trailer-end'}]
                check((len(body_returns) == 1 and body_returns[0]['bytes'] == op['result']['bytes'])
                      or (not body_returns and op['result']['bytes'] == 0 and op['result']['closed'] is True
                          and op['result']['eof'] is True and not proxied['streaming']
                          and proxied['response_outcome']['chunked'] is True
                          and [t['event'] for t in terminal_facts] == ['chunk-terminal','trailer-end']),
                      'R2 actual parser body return equals retained operation bytes')
            else:
                check(not body_returns, 'R2 header operation cannot consume body payload')
            previous = op
        # These are final explicit successful close acknowledgements, rather
        # than HTTPConnection detach or HTTPResponse's automatic file close.
        # Every inventoried owner and registration is retained until finally,
        # after the last operation (including any shutdown ack) and checkpoint.
        last_use = max(operations[-1]['finished'], trace[-1]['at'])
        check(all(last_use <= r['closed'] for r in resources)
              and all(last_use <= r['unregistered'] for r in registrations),
              'R2 final handle closure and unregister follow all worker I/O, validation and shutdown')
        first = operations[0]
        check(first['kind'] == 'getresponse' and trace[0]['event'] == 'checkpoint'
              and trace[0]['kind'] == 'before-response'
              and all(r['acquired'] <= trace[0]['at'] for r in resources if r['name'] != 'response')
              and trace[0]['at'] <= first['started'] <= by_name['response']['acquired'] <= first['finished']
              and all(by_name['response']['acquired'] <= op['started'] for op in operations[1:]),
              'R2 initialized reader precedes first call and response is acquired inside getresponse before later uses')
        for index, op in enumerate(operations):
            completed = [c for c in checkpoints if c['kind'] == 'between'
                         and op['finished'] <= c['at']
                         and (index+1 == len(operations) or c['at'] <= operations[index+1]['started'])]
            check(len(completed) == (1 if op['outcome'] == 'returned' else 0),
                  'R2 each validated return establishes its own between checkpoint before the next operation')
        if proxied.get('streaming') and reads:
            read = proxied.get('stream_read')
            last = reads[-1]
            check(type(read) is dict and read['id'] == last['read_id']
                  and type(read['id']) is int and number(read['started']) and number(read['finished'])
                  and read['started'] == last['started'] and read['finished'] == last['finished']
                  and (set(read) == {'id','started','finished','bytes'} and last['outcome'] == 'returned'
                       and natural(read['bytes']) and read['bytes'] == last['result']['bytes']
                       or set(read) == {'id','started','finished','outcome'} and read['outcome'] == last['outcome'] == 'cancelled'),
                  'R2 current/prior stream read remains validated even with null stop read ID')
        else:
            check('stream_read' not in proxied, 'R2 genuine no-prior-stream-read state')
        for index, fact in enumerate(trace):
            if fact['event'] != 'checkpoint':
                check(len([op for op in operations if op['kind'] != 'stop'
                           and op['started'] <= fact['at'] <= op['finished']]) == 1
                      and by_name['response']['acquired'] <= fact['at'],
                      'R2 raw I/O belongs to exactly one actual parser operation')
            elif fact['kind'] == 'between':
                establishing = [op for i, op in enumerate(operations) if op['outcome'] == 'returned'
                                and op['finished'] <= fact['at']
                                and (i+1 == len(operations) or fact['at'] <= operations[i+1]['started'])]
                check(len(establishing) == 1,
                      'R2 between checkpoint follows its exact completed validation, outside later operations')
            elif fact['kind'] != 'before-response':
                establishing = [op for op in reads if op['started'] <= fact['at'] <= op['finished']]
                check(len(establishing) == 1 and establishing[0]['id'] > 1,
                      'R2 framing checkpoint belongs to one actual body read after headers')
                current_read = establishing[0]
                preceding = operations[current_read['id']-2]
                check(preceding['outcome'] == 'returned' and preceding['finished'] <= current_read['started'],
                      'R2 framing checkpoint preserves the distinct prior validated operation')
                raw_before = [t for t in trace[:index] if t['event'] != 'checkpoint'
                              and current_read['started'] <= t['at']]
                files_before = [t for t in raw_before if t['event'] == 'file-return']
                if fact['kind'] == 'finite':
                    remaining = (preceding['result']['remaining_after'] if preceding['kind'] == 'read'
                                 else proxied['response_outcome']['length'])
                    check(proxied['response_outcome']['chunked'] is False and not raw_before
                          and type(remaining) is int and remaining > 0 and fact['remaining'] == remaining,
                          'R2 finite checkpoint precedes raw work in its exact remaining-length read')
                else:
                    check(proxied['response_outcome']['chunked'] is True,
                          'R2 chunk framing checkpoints require actual chunked headers')
                    if fact['kind'] == 'chunk-size':
                        check(not raw_before if fact['delimiter'] is None else
                              bool(files_before) and files_before[-1]['method'] == 'read'
                              and files_before[-1]['bytes'] == 2,
                              'R2 size checkpoint follows its own read delimiter validation or first chunk entry')
                    else:
                        check(not raw_before or bool(files_before) and files_before[-1]['method'] == 'readline',
                              'R2 payload checkpoint follows its own parsed size or retained chunk entry')
        eof_facts = [t for t in trace if t['event'] == 'receive' and t['bytes'] == 0]
        last_return = next((o for o in reversed(operations) if o.get('outcome') == 'returned'),None)
        check((owner['terminal'] is None and not eof_facts)
              or (owner['terminal'] == 'EOF' and len(eof_facts) == 1
                  and last_return is not None and last_return['kind'] == 'read'
                  and last_return['result']['eof'] is True and not proxied['streaming']
                  and proxied['response_outcome']['length'] is None
                  and (operations[-1] is last_return or operations[-1]['kind'] == 'stop')),
              'R2 native EOF/error stays sticky; only real complete finite EOF can settle')
        intent, ack = proxied.get('stop_intent'), proxied.get('stop_ack')
        if intent is None:
            check(ack is None and 'stop_settled' not in proxied and 'browser_abort' not in proxied
                  and operations[-1]['outcome'] == 'returned' and received == delivered, 'R2 no detached stop facts or discarded buffer')
            return
        check(type(intent) is dict and set(intent) == {'kind','request_id','method','target','generation','event','operation_id','enqueued','end'}
              and intent['kind'] in {'navigation','context'} and intent['method'] == 'GET'
              and type(intent['request_id']) is int and intent['request_id'] == proxied.get('browser_request_id')
              and intent['target'] == proxied['target'] and type(intent['generation']) is int
              and intent['generation'] == generation and number(intent['enqueued']) and number(intent['end'])
              and proxied['entered'] <= intent['enqueued'] <= intent['end'] <= owner['end']
              and intent['event']['at'] <= intent['enqueued'],
              'R2 exact original Request/target/generation stop intent')
        observed_operations = [op for op in operations if op['started'] <= intent['enqueued']]
        check(intent['operation_id'] == (observed_operations[-1]['id'] if observed_operations else None)
              and (intent['operation_id'] is None or type(intent['operation_id']) is int),
              'R2 original operation identity at intent enqueue, distinct from later stop')
        check(type(ack) is dict and set(ack) == {'generation','request_id','operation_id','previous_operation_id','read_id',
              'previous_read_id','checkpoint','received','delivered','buffered','since_checkpoint','would_block','started','finished','outcome'}
              and type(ack['generation']) is int and ack['generation'] == generation
              and type(ack['request_id']) is int and ack['request_id'] == intent['request_id']
              and number(ack['started']) and number(ack['finished'])
              and intent['enqueued'] <= ack['started'] <= ack['finished'] <= operations[-1]['finished']
              <= proxied.get('failure_at',-1) <= owner['finished'] <= proxied['closed'] <= proxied.get('stop_settled',-1)
              <= intent['end'] and proxied.get('error') == 'Stopped' and 'delivered' not in proxied
              and proxied.get('failure_operation') in {'upstream','downstream'}
              and (operations[-1]['kind'] == 'stop' or proxied['failure_operation'] == 'upstream'),
              'R2 actual original worker stop and complete owner acknowledgement under original end')
        current = operations[-1]
        prior = operations[-2] if len(operations) > 1 else None
        check(type(ack['operation_id']) is int and ack['operation_id'] == current['id'] and current['outcome'] == 'cancelled'
              and ack['previous_operation_id'] == (prior['id'] if prior else None)
              and ack['read_id'] == current['read_id'] and ack['previous_read_id'] == (prior['read_id'] if prior else None)
              and all(v is None or type(v) is int and v > 0 for v in
                      (ack['previous_operation_id'],ack['read_id'],ack['previous_read_id']))
              and all(natural(ack[k]) for k in ('received','delivered','buffered','since_checkpoint'))
              and ack['received'] == received == ack['delivered'] == delivered
              and ack['buffered'] == ack['since_checkpoint'] == 0 and type(ack['would_block']) is bool,
              'R2 distinct real current/prior IDs and empty entire buffered checkpoint')
        candidates = [c for c in checkpoints if c['at'] <= ack['started']]
        check(candidates and same(ack['checkpoint'], {k:v for k,v in candidates[-1].items() if k not in {'event','at'}})
              and candidates[-1]['received'] == received and candidates[-1]['delivered'] == delivered
              and not any(t['at'] > ack['started'] for t in trace),
              'R2 acknowledgement matches actual last validated checkpoint, with no hidden progress')
        cp = ack['checkpoint']
        check(ack['outcome'] in {'shutdown','already-complete'}
              and (cp['kind'] == 'between') == (current['kind'] == 'stop' and ack['would_block'] is False),
              'R2 wait boundary requires actual would-block; completed boundary stays separate')
        if cp['kind'] != 'between':
            check(ack['would_block'] is True and trace[-1]['event'] == 'would-block'
                  and current['started'] <= trace[-1]['at'] <= ack['started']
                  and (cp['kind'] == 'before-response' or current['started'] <= candidates[-1]['at']), 'R2 actual nonblocking wait observation')
        if cp['kind'] == 'before-response':
            check(len(operations) == 1 and current['kind'] == 'getresponse' and received == delivered == 0
                  and intent['kind'] == 'navigation' and 'response_outcome' not in proxied
                  and not any(k in proxied for k in ('status','streaming','stream_read')),
                  'R2 genuine cancelled-before-response, no fabricated status/read/header outcome')
        else:
            check(prior is not None and prior['outcome'] == 'returned' and 'response_outcome' in proxied,
                  'R2 actual prior validated outcome survives cancellation')
            if cp['kind'] in {'chunk-size','payload'}:
                check(current['kind'] == 'read' and proxied['response_outcome']['chunked'] is True,
                      'R2 fresh chunk boundary belongs to actual chunked read')
            if cp['kind'] == 'finite':
                expected = (prior['result']['remaining_after'] if prior['kind'] == 'read'
                            else proxied['response_outcome']['length'])
                check(current['kind'] == 'read' and proxied['response_outcome']['chunked'] is False
                      and type(expected) is int and expected > 0 and cp['remaining'] == expected,
                      'R2 fresh finite-body wait preserves known remaining length')
        complete = (prior is not None and cp['kind'] == 'between'
                    and (prior['kind'] == 'getresponse' and proxied['response_outcome']['length'] == 0
                         or prior['kind'] == 'read' and prior['result']['closed']))
        check((ack['outcome'] == 'already-complete') == complete,
              'R2 complete finite/bodyless outcome survives separately from delivery')
        issued = [r for r in native_requests if r['request_id'] == intent['request_id']]
        terminals = [t for t in events if t['event'] in {'request-failed','request-finished'}
                     and t['request_id'] == intent['request_id']]
        check(len(issued) == 1 and issued[0]['method'] == 'GET' and issued[0]['url'] == origin+proxied['target']
              and issued[0]['at'] <= intent['enqueued'], 'R2 original native owner still joins its full target')
        if intent['kind'] == 'context':
            check(same(intent['event'], closing) and intent['request_id'] in live
                  and not any(t['at'] <= ack['started'] for t in terminals)
                  and proxied.get('status') == 200 and proxied.get('streaming') is True
                  and ack['outcome'] == 'shutdown' and proxied['stop_settled'] <= shutdown_event['at']
                  and any(same(dict(intent=intent,ack=ack,settled=proxied['stop_settled']),s) for s in shutdowns)
                  and 'browser_abort' not in proxied, 'R2 native stream stays live until its OWN worker initiation')
        else:
            abort = proxied.get('browser_abort')
            check(len(terminals) == 1 and same(abort,dict(terminals[0],target=proxied['target'])) and same(abort,intent['event'])
                  and abort['failure'] == 'net::ERR_ABORTED' and abort['method'] == 'GET'
                  and issued[0]['at'] <= abort['at'] <= intent['enqueued']
                  and intent['request_id'] not in used_aborts, 'R2 one genuine native navigation abort, never timeout/error retagging')
            used_aborts.add(intent['request_id'])

    used_aborts = set()
    paired_requests = set()
    owner_generations = set()
    for proxied in observations['thread_proxy']:
        check(set(proxied) <= set(('relay_id method path target ordinal entered browser_request_id forwarded status streaming delivered closed '
                                  'request_text upstream_complete response_bytes request '
                                  'invalid_request_json response commit committed held release_observed error client_disconnected failure_operation '
                                  'failure_at browser_abort abort_shutdown_error '
                                  'stream_read upstream_operation response_outcome '
                                  'response_close_error connection_close_error owner_generation io_owner stop_intent stop_ack stop_settled').split())
              and not any(k in proxied for k in ('response_close_error','connection_close_error','abort_shutdown_error')),
              'R2 closed proxy evidence grammar; failed ownership never exempt')
        check(proxied['method'] != 'GET' or type(proxied.get('io_owner')) is dict,
              'R2 required original GET owner is missing')
        check(proxied['entered'] <= proxied['closed'] <= closure[0]['finished'], 'R2 every actual browser request settled')
        if 'stream_read' in proxied and 'io_owner' not in proxied:
            read = proxied['stream_read']
            check(type(read.get('id')) is int and read['id'] > 0
                  and set(read) in ({'id','started','finished','error'}, {'id','started','finished','bytes'})
                  and all(type(read[k]) in (int, float) for k in ('started','finished'))
                  and proxied.get('streaming') is True and proxied['forwarded'] <= read['started'] <= read['finished'] <= proxied['closed']
                  and ('error' in read and type(read['error']) is str
                       or type(read.get('bytes')) is int and 0 <= read['bytes'] <= 65536),
                  'R2 closed original upstream stream read evidence')
        operation = proxied.get('upstream_operation')
        response = proxied.get('response_outcome')
        if response is not None:
            check(type(response) is dict
                  and set(response) == {'status','transfer_encoding','content_length','content_type','chunked','length'}
                  and type(response['status']) is int and 200 <= response['status'] <= 599
                  and type(response['chunked']) is bool
                  and all(type(response[k]) is list and len(response[k]) <= 1
                          and all(type(v) is str for v in response[k])
                          for k in ('transfer_encoding','content_length','content_type')),
                  'R2 original safe response status/header facts, not a validation Boolean')
            transfer, lengths = response['transfer_encoding'], response['content_length']
            check((not transfer or transfer[0].strip().lower() == 'chunked' and not lengths)
                  and (not lengths or lengths[0].isascii() and lengths[0].isdecimal())
                  and response['chunked'] == bool(transfer), 'R2 original unambiguous supported transfer framing')
            length = (0 if proxied['method'] == 'HEAD' or response['status'] in {204,304}
                      else int(lengths[0]) if lengths else None)
            check((response['length'] is None if length is None else
                   type(response['length']) is int and response['length'] == length)
                  and type(proxied.get('status')) is int and proxied['status'] == response['status']
                  and proxied.get('streaming') is ((response['content_type'][0] if response['content_type'] else '')
                                                 .split(';')[0] == 'text/event-stream'),
                  'R2 native response parser and retained status/content/length agree')
        boundary = False
        if operation is not None and 'io_owner' not in proxied:
            check(set(operation) in ({'kind','read_id','started','finished','outcome','result'},
                                     {'kind','read_id','started','finished','error'},
                                     {'kind','read_id','started','finished','error','result'})
                  and operation['kind'] in {'getresponse', 'read'}
                  and all(type(operation[k]) in (int, float) for k in ('started', 'finished'))
                  and proxied['forwarded'] <= operation['started'] <= operation['finished'] <= proxied['closed']
                  and (operation['read_id'] is None or type(operation['read_id']) is int and operation['read_id'] > 0)
                  and (operation['read_id'] is None or 'stream_read' in proxied)
                  and (operation['kind'] != 'getresponse' or operation['read_id'] is None)
                  and (operation.get('outcome') == 'returned' or type(operation.get('error')) is str),
                  'R2 complete original upstream operation outcome, not later handler publication')
            if operation.get('outcome') == 'returned':
                check(response is not None and type(operation['result']) is dict,
                      'R2 successful publication requires original validated response facts')
                result = operation['result']
                if operation['kind'] == 'getresponse':
                    check(json.dumps(result, sort_keys=True, allow_nan=False)
                          == json.dumps(response, sort_keys=True, allow_nan=False) and 'stream_read' not in proxied,
                          'R2 no-first-read outcome retains actual status and framing')
                    boundary = True
                else:
                    check(set(result) == {'bytes','remaining_before','remaining_after','closed','eof'}
                          and type(result['bytes']) is int and result['bytes'] >= 0
                          and type(result['closed']) is bool and type(result['eof']) is bool
                          and result['eof'] == (result['bytes'] == 0)
                          and all(v is None or type(v) is int and v >= 0
                                  for v in (result['remaining_before'],result['remaining_after'])),
                          'R2 original finite/stream read byte/EOF/remaining-length facts')
                    before, after = result['remaining_before'], result['remaining_after']
                    check((before is None and after is None if response['length'] is None else
                           before is not None and after is not None and before <= response['length']
                           and after == before-result['bytes'])
                          and (not (result['closed'] or result['eof']) or after in (None,0))
                          and (after != 0 or result['closed'])
                          and (not result['eof'] or result['closed'])
                          and (not proxied['streaming'] or not result['eof'] and not result['closed']),
                          'R2 premature finite EOF and streaming EOF refuse before cancellation')
                    if 'stream_read' in proxied:
                        check(result['bytes'] == proxied['stream_read'].get('bytes'),
                              'R2 retained stream bytes equal original operation outcome')
                    boundary = result['bytes'] > 0 and not result['closed']
            if 'stream_read' in proxied:
                read = proxied['stream_read']
                check(operation['kind'] == 'read' and operation['read_id'] == read['id']
                      and operation['started'] == read['started'] and operation['finished'] == read['finished']
                      and (operation.get('error') == read.get('error') and 'error' in read
                           or operation.get('outcome') == 'returned' and 'bytes' in read),
                      'R2 exact native upstream operation/read outcome identity')
        if 'browser_request_id' in proxied:
            request_id = proxied['browser_request_id']
            issued = [e for e in events if e['event'] == 'request' and e['request_id'] == request_id]
            check(type(request_id) is int and request_id not in paired_requests and len(issued) == 1
                  and issued[0]['url'] == origin + proxied['target'] and issued[0]['method'] == proxied['method'],
                  'R2 one actual native Request per paired original proxy request')
            paired_requests.add(request_id)
        if 'io_owner' in proxied:
            validate_io_owner(proxied)
        else:
            check(proxied['method'] != 'GET'
                  and not any(k in proxied for k in ('owner_generation','stop_intent','stop_ack','stop_settled')),
                  'R2 only GET owns the nonblocking reader and stop protocol')
        failure = proxied.get('error') or proxied.get('client_disconnected')
        if not failure:
            check('delivered' in proxied and 'stop_intent' not in proxied and 'browser_abort' not in proxied,
                  'R2 complete original response delivery without contradictory cancellation')
            check(response is not None and not proxied['streaming'] and operation is not None
                  and operation.get('outcome') == 'returned'
                  and (operation['kind'] == 'getresponse' and response['length'] == 0
                       or operation['kind'] == 'read' and operation['result']['closed']
                       and operation['result']['remaining_after'] in (None,0)),
                  'R2 finite delivery requires completed body or original bodyless response, never progress alone')
            if proxied['ordinal'] is not None:
                check(operation['kind'] == 'read' and type(proxied.get('response_bytes')) is int
                      and operation['result']['bytes'] == proxied['response_bytes']
                      and operation['result']['remaining_before'] == response['length'],
                      'R2 selected compose delivery retains original complete read outcome and byte count')
            continue
        check(('error' in proxied) != ('client_disconnected' in proxied)
              and ('client_disconnected' in proxied) == (failure in {'BrokenPipeError','ConnectionResetError','RemoteDisconnected'})
              and type(proxied.get('failure_at')) in (int, float)
              and proxied['entered'] <= proxied.get('failure_at', -1) <= proxied['closed'],
              'R2 literal original failure/time, never a later cleanup timestamp')
        if failure in {'BrokenPipeError','ConnectionResetError'}:
            # Independently join the native terminal, not a relay classification
            # Boolean. All framing, operation and positive owner checks above
            # still apply. Duplicate targets cannot establish request identity.
            issued = [e for e in native_requests
                      if e['method'] == proxied['method'] and e['url'] == origin+proxied['target']]
            peers = [p for p in observations['thread_proxy']
                     if (p['method'],p['target']) == (proxied['method'],proxied['target'])]
            terminals = [e for e in events if e['event'] in {'request-failed','request-finished'}
                         and e['request_id'] == proxied.get('browser_request_id')]
            check(len(issued) == len(peers) == len(terminals) == 1
                  and issued[0]['request_id'] == proxied.get('browser_request_id')
                  and terminals[0]['event'] == 'request-failed' and terminals[0].get('failure') == 'net::ERR_ABORTED'
                  and issued[0]['at'] <= proxied['entered'] <= terminals[0]['at'] <= closure[0]['finished']
                  and proxied.get('failure_operation') in {'downstream-write','downstream-flush'}
                  and proxied['method'] == 'GET' and proxied['ordinal'] is None and 'io_owner' in proxied
                  and not any(k in proxied for k in ('stop_intent','stop_ack','browser_abort','delivered'))
                  and response is not None and proxied['streaming'] is False
                  and operation is not None and operation.get('outcome') == 'returned'
                  and (operation['kind'] == 'getresponse' and response['length'] == 0
                       or operation['kind'] == 'read' and operation['result']['closed'] is True
                       and operation['result']['remaining_after'] in (None,0))
                  and operation['finished'] <= proxied['failure_at'] <= proxied['io_owner']['finished']
                  and issued[0]['request_id'] not in used_aborts,
                  'R2 downstream cancellation requires one unambiguous native abort and complete clean upstream')
            used_aborts.add(issued[0]['request_id'])
            continue
        check('io_owner' in proxied and failure == 'Stopped' and 'stop_intent' in proxied,
              'R2 only original worker-acknowledged controlled stop is exempt')
    # Cached assets/documents and requests cancelled before HTTP dispatch have
    # native identities without a new relay worker. Actual workers and live
    # SSE shutdowns above still require complete physical closure.


def validate_e05_operations(row: dict, observations: dict, point: dict, groups: list[dict]) -> None:
    """Independently authenticate the selected original C/N/D command closure."""
    def check(value, reason):
        if not value:
            raise ValueError('E05 operations: ' + reason)
    durable = observations['durable']
    case = next(d['threads_cases'] for d in durable if 'threads_cases' in d)
    check([g['name'] for g in groups] == ['C','N','D'][:len(groups)], 'finite selected operation order')
    C = groups[0] if groups else None
    N = groups[1] if len(groups) > 1 else None
    D = groups[2] if len(groups) > 2 else None
    expected_count = (0,4,5,11)[len(groups)]
    expected_starts = (29,32,33,36)[len(groups)]
    starts = point['starts']
    witnesses = point['witnesses']
    providers = [p for g in groups for p in g['providers']]
    all_providers = providers + ([D['task']] if D is not None else [])
    check(len(starts) == expected_starts and len({p['session'] for p in starts}) == expected_starts
          and len(all_providers) == expected_starts-29
          and {p['session'] for p in all_providers} == {p['session'] for p in starts[29:]}
          and all(p in starts and p['org'] == 'alpha' and p['pid_start'] for p in all_providers),
          'complete actual selected providers and unique sessions')
    final = point['thread_frame']
    expected_messages = [[(1,'founder','message','E05 opening\nliteral beta'),(2,'case_manager','message','E05 reply\n@case_worker received')]]
    T, sid = (D['task']['task'],D['task']['session']) if D is not None else (None,None)
    def identity(value: dict, name: str) -> None:
        digest = value.get('canonical_definition_revision')
        check(type(digest) is str and len(digest) == 64 and all(c in '0123456789abcdef' for c in digest),
              'R1 canonical definition digest')
        check(value == dict(canonical_id=name, kind='agent', lifecycle='active', addressable_name=name,
                            name_revision=1, canonical_definition_revision=digest, naming_status='ready')
              and type(value['name_revision']) is int, 'R1 complete current agent identity')

    def resolution(wire: dict, name: str, context: str) -> None:
        check(wire['request'] == dict(addresses=[name], context=context)
              and set(wire['response']) == {'resolutions'} and len(wire['response']['resolutions']) == 1,
              'R1 exact naming preflight request/response')
        resolved = wire['response']['resolutions'][0]
        identity(resolved['identity'], name)
        check(resolved == dict(address=name, status='resolved', identity=resolved['identity'], eligible=True)
              and resolved['eligible'] is True, 'R1 actual eligible current canonical resolution')

    def wire_window(wires: list[dict], expected: list[tuple], entered: float, finished: float) -> None:
        check([(w['method'], w['path']) for w in wires] == expected
              and all(w in observations['relay'] and w['dropped'] is False
                      and entered <= w['entered'] <= finished
                      and json.loads(w['response_text']) == w['response'] for w in wires)
              and all(a['entered'] <= b['entered'] for a, b in zip(wires, wires[1:])),
              'R1 complete exact ordered shipping wire window')
        for wire in wires:
            if wire['path'] == '/api/v1/orgs':
                manifest = next(d['executable_manifest'] for d in observations['durable'] if 'executable_manifest' in d)
                check(wire['request'] is None and wire['status'] == 200
                      and wire['response'] == dict(orgs=[dict(slug=org, root=str(Path(manifest['root']) / 'runtime/orgs' / org))
                                                        for org in ('alpha', 'beta')], broken=[]), 'R1 exact org discovery')

    expected_messages = [
        [(1,"founder","message","E05 opening\nliteral beta"),(2,"case_manager","message","E05 reply\n@case_worker received")],
        [(1,"founder","message","E05 denial anchor")],
        [(1,"founder","message","E05 do one task"),(2,"case_manager","system",None),(3,"case_manager","message","E05 task accepted"),
         (4,"case_manager","system",None),(5,"case_manager","message","E05 task complete")]]
    for group, expected, subject, turns, names in zip(groups,expected_messages,("E05 compose race","E05 denial venue","E05 dispatch"),
                                                    (2,1,3), ({"case_manager","case_worker"},{"case_worker"},{"case_manager"})):
        tid = group["thread"]
        thread = [t for t in final["threads"] if t["id"] == tid]
        check(len(thread) == 1 and thread[0]["subject"] == subject and thread[0]["status"] == "open"
              and thread[0]["turns_used"] == turns and thread[0]["turn_cap"] == 500, "literal thread fields")
        messages = [m for m in final["thread_messages"] if m["thread_id"] == tid]
        check([(m["seq"],m["speaker"],m["kind"],m["body_markdown"]) for m in messages] == expected, "literal message timeline")
        participants = [p for p in final["thread_participants"] if p["thread_id"] == tid]
        check({p["agent_name"] for p in participants} == names and len(participants) == len(names), "literal participants")
        invs = [i for i in final["thread_invocations"] if i["thread_id"] == tid]
        public = group["settled"]["public"]
        check(any(h["method"] == "GET" and h["path"] == f"/api/v1/orgs/alpha/threads/{tid}" and h["status"] == 200
                  and h["response"] == public for h in observations["http"]), "actual public response reference")
        check(public["thread_id"] == tid and public["subject"] == subject and public["turns_used"] == turns
              and not public["reply_delivery"] and set(public["participants"]) == names and len(public["messages"]) == len(messages), "actual public thread projection")
        check(json.loads(group["settled"]["cli"]["stdout"]) == public and group["settled"]["cli"] in observations["commands"]
              and group["settled"]["cli"]["exit"] == 0, "actual CLI readback")
        check(group["settled"]["messages_page"]["messages"] == public["messages"] and group["settled"]["messages_page"]["has_more"] is False,
              "actual complete message page")
        for message, projected in zip(messages,public["messages"]):
            check(all(message[k] == projected[k] for k in ("seq","speaker","kind","body_markdown"))
                  and projected["attachments"] == [], "public literal message content")
            responders = [i for i in invs if i["triggering_seq"] == message["seq"]]
            check(sorted((r["agent_name"],r["purpose"],r["status"]) for r in projected["responder_status"])
                  == sorted((i["agent_name"],i["purpose"],"replied" if i["status"] == "consumed" else "declined") for i in responders),
                  "public authentic responder purpose/outcome; no invented SID")
        for provider in group["providers"]:
            matches = [i for i in invs if i["invocation_token"] == "sha256:" + provider["token_sha256"]]
            check(len(matches) == 1, "genuine delivered token digest")
            i = matches[0]
            check(i["session_id"] == provider["session"] and i["agent_name"] == provider["agent"] and i["purpose"] == provider["purpose"]
                  and i["started_at"] and i["consumed_at"], "distinct genuine runtime identity")
            expected_reply = (2 if tid == C["thread"] else 5 if i["purpose"] == "task_followup" else 3) if i["agent_name"] == "case_manager" else None
            check(i["reply_message_seq"] == expected_reply and i["status"] == ("consumed" if expected_reply else "declined"), "exact reply linkage and decline outcomes")
            if i["purpose"] == "reply":
                claims = [json.loads(a["payload"]) for a in final["audit_log"] if a["action"] == "thread_reply_wake_claimed"
                          and a["task_id"] == tid and json.loads(a["payload"]).get("token_prefix") == i["token_prefix"]]
                seq = 2 if tid == C["thread"] and i["agent_name"] == "case_worker" and i["triggering_seq"] == 2 else 1
                check(len(claims) == 1 and claims[0]["agent_name"] == i["agent_name"]
                      and claims[0]["from_seq"] == claims[0]["through_seq"] == seq, "exact admitted delivery range")
        for delivery in [r for r in final["thread_reply_delivery_state"] if r["thread_id"] == tid]:
            watermark = 2 if tid == C["thread"] and delivery["agent_name"] == "case_worker" else 1
            check(delivery["acknowledged_through_seq"] == delivery["required_through_seq"] == watermark
                  and all(delivery[k] is None for k in ("queued_invocation_token","running_invocation_token","running_from_seq","running_through_seq")), "exact settled delivery watermarks")

    if D is not None:
        T, sid = D["task"]["task"], D["task"]["session"]
        dispatched = [t for t in final["tasks"] if t["dispatched_from_thread_id"] is not None]
        check(len(dispatched) == 1, "one sourced task only")
        t = dispatched[0]
        check(t["id"] == T and t["dispatched_from_thread_id"] == D["thread"] and t["assigned_agent"] == "case_manager"
              and t["team"] == "engineering" and t["brief"] == "E05 one owned task" and t["status"] == "completed"
              and t["completed_at"] and t["current_session_id"] == sid and t["orchestration_step_count"] == 1
              and t["note"] == "E05 task complete" and all(t[k] is None for k in ("parent_task_id","block_kind","active_chain","active_fanout","final_output_dir")), "actual single completed root")
        result = [r for r in final["task_results"] if r["task_id"] == T]
        check(len(result) == 1 and type(result[0]["id"]) is int and result[0]["session_id"] == sid
              and result[0]["status"] == "completed" and result[0]["output_summary"] == "E05 task complete"
              and json.loads(result[0]["decision_json"]) == {"action":"done","summary":"E05 task complete"}, "one genuine accepted task result")
        task_audit = [a for a in final["audit_log"] if a["task_id"] == T]
        required = [next((a for a in task_audit if a["action"] == name),None) for name in ("session_start","session_end","completion_report","orchestration_step")]
        check(all(required) and all(sum(a["action"] == name for a in task_audit) == 1 for name in ("session_start","session_end","completion_report","orchestration_step"))
              and [a["id"] for a in required] == sorted(a["id"] for a in required), "one ordered task lifecycle/consumption")
        systems = [json.loads(m["system_payload_json"]) for m in final["thread_messages"] if m["thread_id"] == D["thread"] and m["kind"] == "system"]
        dispatch_audit = [a for a in final["audit_log"] if a["action"] == "thread_dispatch"]
        check(len(dispatch_audit) == 1 and dispatch_audit[0]["task_id"] == D["thread"]
              and json.loads(dispatch_audit[0]["payload"])["task_id"] == T
              and json.loads(dispatch_audit[0]["payload"])["dispatcher"] == "case_manager", "real original dispatch audit ownership")
        check([i["dispatched_task_id"] for i in final["thread_invocations"] if i["dispatched_task_id"]] == [T]
              and not any(a["action"] in {"thread_followup_skipped","thread_invocation_failed"} for a in final["audit_log"]), "no duplicate/recursive dispatch or lost followup")
        check(systems == [dict(kind_tag="task_dispatched",task_id=T,dispatcher="case_manager",target_agent="case_manager",team="engineering",brief_preview="E05 one owned task"),
                          dict(kind_tag="task_completed",task_id=T,original_task_id=T,root_task_id=T,status="completed",final_output_summary="E05 task complete",final_output_dir=None,cancelled=False,revisit_chain_length=1,revisit_task_id=None)], "both literal system payloads")
        check(len(D["tasks_projection"]) == 1 and D["tasks_projection"][0]["id"] == T, "actual thread task link")

    negatives = []
    if C is not None:
        negatives.append((C['replay'],409,dict(code='invocation_token_consumed',status='consumed')))
    if D is not None:
        negatives.append((D['denial'],403,dict(code='not_a_participant',composer='case_manager')))
    for negative, status, detail in negatives:
        before, after, cmd = negative["before"], negative["after"], negative["command"]
        check(before["content"] == after["content"] and before["samples"][-1]["at"] <= cmd["entered"] <= cmd["finished"] <= after["samples"][0]["at"], "coherent negative causal window")
        for f in (before,after):
            check(len(f["samples"]) >= 2 and f["samples"][-1]["content"] == f["samples"][-2]["content"] == f["content"], "two stable full frames")
        check(cmd["exit"] == 1 and cmd["selected_response"] == {"detail":detail}
              and len([w for w in cmd["wire"] if w["method"] == "POST" and w["status"] == status and w["response"] == {"detail":detail}]) == 1, "literal409/403 real CLI denial")
    if C is not None:
        check(C["reply"]["argv"] == C["replay"]["command"]["argv"] and C["reply"]["payload_sha256"] == C["replay"]["command"]["payload_sha256"], "exact same retained live reply file")

    commands, attempts = observations["thread_commands"], observations["thread_attempts"]
    check(len(commands) == len(attempts) == expected_count and [a["command_index"] for a in attempts] == list(range(expected_count)), "finite eleven provider CLI actions")
    boundary = dict(witness_records=len(witnesses),
                    command_count=point['command_count'])
    check(witnesses == observations["launch_witnesses"][:len(witnesses)] and len([w for w in witnesses if w["kind"] == "stub"]) == expected_starts, "complete actual executable witnesses")
    calls = [w for w in witnesses if w["kind"] == "callback"]
    check(len(calls) == boundary["command_count"]+len(observations["provider_commands"])+len(commands), "every CLI accounted")
    closures = [d["thread_process_closed"] for d in durable if "thread_process_closed" in d]
    check(len(closures) == len(all_providers) and {r["session"] for r in closures} == {p["session"] for p in all_providers}, "seven actual natural process closures")
    for provider in all_providers:
        closure = next(r for r in closures if r["session"] == provider["session"])
        key = "token_sha256" if "thread" in provider else "session"
        own = [cmd for cmd in commands if cmd["provider"].get(key) == provider[key]]
        check(closure["pid"] == provider["pid"] and closure["start"] == provider["pid_start"] != closure["observed_start"]
              and len(closure["children"]) == len(own) and all(ch["pid"] == cmd["child_pid"] and ch["start"] == cmd["child_start"] != ch["observed_start"]
              for ch,cmd in zip(closure["children"],own)), "actual provider and CLI child PID/start closure")
        paths = [cmd["argv"][cmd["argv"].index("--from-file")+1] for cmd in own if "--from-file" in cmd["argv"]]
        check(closure["private_files"] == [dict(path=path,exists=False) for path in paths], "actual named private payload absence")
    barriers = []
    if C is not None:
        barriers.append((C['worker_closed'],19,18,C['reply']['entered']))
    if D is not None:
        barriers.append((D['dispatcher_closed'],23,22,D['denial']['command']['entered']))
    for barrier, admitted, released, command_start in barriers:
        check(barrier in [d["thread_live_boundary"] for d in durable if "thread_live_boundary" in d]
              and barrier["finished"] <= command_start and len(barrier["samples"]) >= 2, "actual intermediate host barrier")
        for sample in barrier["samples"][-2:]:
            m = sample["metrics"]
            a,r = m["host_sessions"]["admission"],m["host_sessions"]["receipts"]
            check((a["admitted_total"],a["released_total"],r["published_total"],a["active"],a["queue_depth"]) == (admitted,released,released,1,0)
                  and any(h["path"] == "/api/v1/metrics" and h["response"] == m for h in observations["http"]), "two actual release/publication/live samples")
    if C is not None:
        check(C["held_worker"]["provider"] == C["providers"][2] and C["held_worker"]["before"] == C["held_worker"]["after"] == C["providers"][2]["pid_start"], "W2 held across same-process replay")
    for cmd,a in zip(commands,attempts):
        keys = ("thread","token_sha256","agent","org","purpose","pid") if "thread" in a["provider"] else ("task","session","agent","org","pid")
        check(cmd["provider"] == {k:a["provider"][k] for k in keys} and a["provider"] in starts, "actual provider receipt identity")
        check(cmd["source_sha"] == row["source_sha"] and cmd["timed_out"] is False and cmd["output_truncated"] is False and a["observed_start"] == a["provider"]["pid_start"]
              and a["entered"] <= cmd["entered"] <= cmd["finished"] <= a["finished"] < a["instruction"]["deadline"]
              <= a["entered"] + 10 and cmd["execution_deadline"] == a["instruction"]["deadline"] - 1, "original live owner/deadline")
        check(all(w in observations["relay"] and w["dropped"] is False for w in cmd["wire"]) and cmd["wire"], "actual complete relay references")
        check(all(type(cmd[k + '_bytes']) is int and cmd[k + '_bytes'] >= 0
                  and cmd[k + '_truncated'] == (cmd[k + '_bytes'] > 16384)
                  and len(cmd[k].encode()) <= 16384 for k in ('stdout','stderr'))
              and cmd['output_truncated'] == (cmd['stdout_truncated'] or cmd['stderr_truncated']),
              'R3 original byte counts and per-stream truncation diagnostics')
        manifest = next(d['executable_manifest'] for d in durable if 'executable_manifest' in d)
        check(cmd['argv'][0] == manifest['callback'] and cmd['callback_sha256'] == manifest['callback_sha256']
              and cmd['python'] == manifest['python']
              and type(cmd['child_pid']) is int and type(cmd['child_start']) is str and cmd['child_start'].isdigit(),
              'actual original executable/interpreter/child generation binding')
        digest = hashlib.sha256(json.dumps(cmd["argv"][1:]).encode()).hexdigest()
        check(len([w for w in calls if w["pid"] == cmd["child_pid"] and w["ppid"] == cmd["provider"]["pid"]
                   and w["argv_sha256"] == digest and w["source_sha"] == row["source_sha"]
                   and w["cli_sha256"] == hashlib.sha256((Path(__file__).resolve().parents[1]/"cli/main.py").read_bytes()).hexdigest()]) == 1, "independent actual CLI child/source join")
    expected_actions = [["thread-reply","thread-reply"],["thread-decline"],["thread-decline"],["thread-decline"],
                        ["thread-dispatch","thread-reply"],["thread-task-read","thread-reply"],["thread-task-send","thread-task-final"]]
    for provider, actions in zip(all_providers,expected_actions):
        key = "token_sha256" if "thread" in provider else "session"
        own = [cmd for cmd in commands if cmd["provider"].get(key) == provider[key]]
        check([cmd["action"] for cmd in own] == actions, "finite per-provider action order/final callback last")
    if D is not None:
        check(D["callback"]["selected_response"] == {"ok":True} and D["callback"]["exit"] == 0
              and D["callback"] in commands and D["followup"] in commands and D["read"] in commands
              and D["callback"]["finished"] <= D["providers"][1]["at"] <= D["read"]["entered"] <= D["followup"]["entered"], "task callback to natural D2 read/reply")
    # Fixed case receipts must be the actual eleven ledger entries, each joined
    # to its original finite instruction. Durable acceptance alone is not CLI success.
    specifications = []
    if C is not None:
        specifications += [
            (C['initial_decline'], C['providers'][1], 'thread-decline', dict(reason='E05 initial observed', in_response_to_seq=1), 200, None),
            (C['reply'], C['providers'][0], 'thread-reply', dict(body_markdown='E05 reply\n@case_worker received', in_response_to_seq=1), 200, 2),
            (C['replay']['command'], C['providers'][0], 'thread-reply', dict(body_markdown='E05 reply\n@case_worker received', in_response_to_seq=1), 409, None),
            (C['last_decline'], C['providers'][2], 'thread-decline', dict(reason='E05 reply observed', in_response_to_seq=2), 200, None),
        ]
    if N is not None:
        specifications += [
            (N['decline'], N['providers'][0], 'thread-decline', dict(reason='E05 denial venue observed', in_response_to_seq=1), 200, None),
        ]
    if D is not None:
        specifications += [
            (D['dispatch'], D['providers'][0], 'thread-dispatch', dict(brief='E05 one owned task', target_agent='case_manager', team='engineering'), 200, None),
            (D['reply'], D['providers'][0], 'thread-reply', dict(body_markdown='E05 task accepted', in_response_to_seq=1), 200, 3),
            (D['denial']['command'], D['task'], 'thread-task-send', dict(body_markdown='E05 forbidden post'), 403, None),
            (D['callback'], D['task'], 'thread-task-final', dict(status='completed', confidence=90, summary='E05 task complete', decision=dict(action='done', summary='E05 task complete')), 200, None),
            (D['read'], D['providers'][1], 'thread-task-read', None, 200, None),
            (D['followup'], D['providers'][1], 'thread-reply', dict(body_markdown='E05 task complete', in_response_to_seq=4), 200, 5),
        ]
    check([s[0] for s in specifications] == commands, 'R1 every named receipt equals canonical ordered command ledger')
    for index, (cmd, provider, action, supplied, status, seq) in enumerate(specifications):
        attempt = attempts[index]
        expected_instruction = dict(action=action, deadline=attempt['instruction']['deadline'], execution_deadline=cmd['execution_deadline'])
        if supplied is not None:
            expected_instruction['payload'] = supplied
        if action == 'thread-task-send':
            expected_instruction['thread'] = N['thread']
        if action == 'thread-task-read':
            expected_instruction['task'] = T
        check(attempt['provider'] == provider and attempt['instruction'] == expected_instruction and cmd['action'] == action,
              'R1 named owner/action/original instruction equality')
        tid = provider.get('thread')
        expected_payload = None
        if action in {'thread-reply', 'thread-decline', 'thread-dispatch'}:
            operation = action.removeprefix('thread-')
            expected_payload = dict(supplied, thread_id=tid, invocation_token='[REDACTED]')
            expected_payload['dispatcher' if operation == 'dispatch' else 'speaker'] = provider['agent']
            args = ['threads', operation, '--org', 'alpha', '--thread-id', tid]
            method, path = 'POST', f'/api/v1/orgs/alpha/threads/{tid}/{operation}'
            request_body = expected_payload
        elif action == 'thread-task-send':
            expected_payload = dict(supplied, composer='case_manager')
            args = ['threads', 'send', '--thread-id', N['thread'], '--task-id', T, '--session-id', sid, '--org', 'alpha']
            method, path = 'POST', f"/api/v1/orgs/alpha/threads/{N['thread']}/send"
            request_body = dict(expected_payload, task_id=T, session_id=sid)
        elif action == 'thread-task-final':
            expected_payload = dict(supplied, task_id=T, session_id=sid, agent='case_manager')
            args = ['report-completion', '--org', 'alpha']
            method, path = 'POST', f'/api/v1/orgs/alpha/tasks/{T}/completion'
            request_body = dict(session_id=sid, agent='case_manager', status='completed', confidence=90,
                                output_summary='E05 task complete', risks_flagged=[], dependencies=[],
                                suggested_reviewer_focus=[], decision=dict(action='done', summary='E05 task complete'))
        else:
            args = ['details', '--org', 'alpha', T]
            method, path, request_body = 'GET', f'/api/v1/orgs/alpha/tasks/{T}', None
        if expected_payload is not None:
            private_path = cmd['argv'][-1]
            check(Path(private_path).is_absolute() and Path(private_path).parent == Path(cmd['argv'][0]).parent.parent / 'coord'
                  and Path(private_path).name.startswith('e05-private-'), 'R1 actual private payload argv scope')
            args += ['--from-file', private_path]
        check(cmd['argv'][1:] == args and cmd['payload'] == expected_payload and cmd['exit'] == (0 if status == 200 else 1)
              and cmd['stderr'] == '', 'R1 exact CLI argv/payload/success or denial exit and stderr')
        selected = [w for w in cmd['wire'] if w['method'] == method and w['path'] == path]
        check(len(selected) == 1, 'R1 exact selected method and endpoint')
        wire = selected[0]
        check(wire['status'] == status and wire['request'] == request_body and wire['response'] == cmd['selected_response']
              and json.loads(wire['response_text']) == wire['response'], 'R1 request/status/selected actual response equality')
        expected_window = [] if action == 'thread-task-final' else [('GET', '/api/v1/orgs')]
        if action == 'thread-reply' and supplied['body_markdown'] == 'E05 reply\n@case_worker received':
            expected_window += [('POST', '/api/v1/orgs/alpha/identities/resolve'),
                                ('GET', f'/api/v1/orgs/alpha/threads/{tid}')]
        expected_window.append((method, path))
        if action == 'thread-task-read':
            expected_window.append(('GET', '/api/v1/orgs/alpha/identities'))
        wire_window(cmd['wire'], expected_window, cmd['entered'], cmd['finished'])
        if action == 'thread-reply' and len(expected_window) == 4:
            naming, preview = cmd['wire'][1:3]
            check(naming['status'] == preview['status'] == 200 and preview['request'] is None,
                  'R1 successful naming and roster preflight')
            resolution(naming, 'case_worker', 'lookup')
            check(preview['response']['thread_id'] == tid and preview['response']['subject'] == 'E05 compose race'
                  and preview['response']['participants'] == ['case_manager', 'case_worker']
                  and preview['response']['turns_used'] == (1 if status == 200 else 2)
                  and [(m['seq'], m['speaker'], m['body_markdown']) for m in preview['response']['messages']]
                  == [(seq, speaker, body) for seq, speaker, _, body in expected_messages[0]][:1 if status == 200 else 2],
                  'R1 actual current thread roster and complete pre-action messages')
        if action == 'thread-task-read':
            naming = cmd['wire'][-1]
            check(naming['status'] == 200 and naming['request'] is None
                  and set(naming['response']) == {'identities', 'naming_diagnostic'}
                  and naming['response']['naming_diagnostic'] is None,
                  'R1 exact task-details presentation lookup')
            identities = naming['response']['identities']
            check([i['canonical_id'] for i in identities] == ['founder', 'case_manager', 'case_worker', 'code_reviewer'],
                  'R1 complete current presentation roster')
            check(identities[0] == dict(canonical_id='founder', kind='founder', lifecycle='founder', addressable_name='founder',
                                       name_revision=1, canonical_definition_revision=None, naming_status='ready')
                  and type(identities[0]['name_revision']) is int, 'R1 exact founder presentation')
            for item in identities[1:]:
                identity(item, item['canonical_id'])
            for receipt in commands:
                for prior in receipt['wire']:
                    if prior['path'] == '/api/v1/orgs/alpha/identities/resolve':
                        for resolved in prior['response']['resolutions']:
                            check(resolved['identity'] in identities, 'R1 resolution agrees with independent presentation read')
        if status != 200:
            expected = {'detail': {'code':'invocation_token_consumed','status':'consumed'} if status == 409 else {'code':'not_a_participant','composer':'case_manager'}}
            stdout = f"Error ({status}): {wire['response_text']}\n"
        elif action == 'thread-decline':
            expected, stdout = dict(thread_id=tid, status='declined'), f'ok: declined on {tid}\n'
        elif action == 'thread-reply':
            expected, stdout = dict(thread_id=tid, seq=seq, kind='message'), f'ok: reply seq={seq} on {tid}\n'
        elif action == 'thread-dispatch':
            expected = dict(task_id=T, team='engineering', assigned_agent='case_manager', dispatched_from_thread_id=D['thread'], system_message_seq=2, superseded_task_id=None, replayed=False,
                            model_override=None, reasoning_effort_override=None, override_source=None, effective_model=None, effective_reasoning_effort=None,
                            model_source='agent_default', reasoning_effort_source='agent_default')
            stdout = (f"ok: dispatched {T} from {D['thread']}\n"
                      '{"effective_model": null, "effective_reasoning_effort": null, "model_source": "agent_default", "reasoning_effort_source": "agent_default"}\n')
        elif action == 'thread-task-final':
            expected, stdout = {'ok':True}, ''
        else:
            details = wire['response']
            actual_task, results = details['task'], details['results']
            check(all(actual_task[k] == v for k,v in dict(task_id=T, status='completed', assigned_agent='case_manager',
                  team='engineering', brief='E05 one owned task', dispatched_from_thread_id=D['thread'], parent_task_id=None).items())
                  and len(results) == 1 and all(results[0][k] == v for k,v in dict(task_id=T, session_id=sid, agent='case_manager',
                  status='completed', confidence_score=90, output_summary='E05 task complete').items()), 'R1 D2 actual dispatched completed task/result summary')
            lines = cmd['stdout'].splitlines()
            check(all(line in lines for line in (f'Task:       {T}', 'Team:       engineering', 'Status:     completed',
                  'Agent:      case_manager · case_manager', 'Brief:      E05 one owned task', 'Results (1):',
                  '  - [case_manager · case_manager] confidence=90  E05 task complete')), 'R1 D2 shipping literal details lines')
            expected, stdout = details, cmd['stdout']
        check(wire['response'] == expected and cmd['stdout'] == stdout, 'R1 literal selected outcome and shipping stdout')

    for group in groups:
        settled = group['settled']
        cmd, wires = settled['cli'], settled['wire_records']
        check(observations['commands'][settled['command_index']] == cmd and observations['commands'].count(cmd) == 1
              and cmd['argv'][1:] == ['threads','show','--org','alpha',group['thread'],'--json']
              and cmd['exit'] == 0 and cmd['stderr'] == '', 'R1 named settled read canonical ledger and literal CLI')
        check(len(wires) == 2 and [(w['method'],w['path']) for w in wires] == [('GET','/api/v1/orgs'),('GET',f"/api/v1/orgs/alpha/threads/{group['thread']}")]
              and all(w in observations['relay'] and w['status'] == 200 and w['request'] is None and w['dropped'] is False
                      and settled['cli_entered'] <= w['entered'] <= settled['cli_finished'] for w in wires)
              and wires[-1]['response'] == settled['public'] == json.loads(cmd['stdout']), 'R1 settled read full canonical actual wire window')

    for group, subject, recipient, body in [(g,subject,recipient,body) for g,subject,recipient,body in
            ((N,'E05 denial venue','case_worker','E05 denial anchor'),
             (D,'E05 dispatch','case_manager','E05 do one task')) if g is not None]:
        compose = group['compose']
        cmd, wire = compose['command'], compose['wire']
        check(observations['commands'].count(cmd) == 1 and wire in observations['relay'] and wire['dropped'] is False,
              'R1 named N/D compose joins canonical command and relay')
        check(cmd['argv'][1:] == ['threads','compose','--org','alpha','--subject',subject,'--recipients',recipient,'--body',body]
              and cmd['exit'] == 0 and cmd['stderr'] == '' and wire['method'] == 'POST' and wire['path'] == '/api/v1/orgs/alpha/threads'
              and wire['status'] == 200 and wire['request'] == dict(subject=subject, recipients=[recipient], body_markdown=body)
              and wire['response'] == compose['response'], 'R1 N/D exact compose command/request/response')
        check(observations['commands'][compose['command_index']] == cmd and len(compose['wire_records']) == 3
              and compose['wire_records'][-1] == wire
              and [(w['method'],w['path']) for w in compose['wire_records']] == [('GET','/api/v1/orgs'),('POST','/api/v1/orgs/alpha/identities/resolve'),('POST','/api/v1/orgs/alpha/threads')]
              and compose['wire_records'][0]['request'] is None
              and all(w in observations['relay'] and w['status'] == 200 and w['dropped'] is False
                      and compose['entered'] <= w['entered'] <= compose['finished'] for w in compose['wire_records']),
              'R1 N/D complete canonical wire and command-index window')
        wire_window(compose['wire_records'], [('GET', '/api/v1/orgs'), ('POST', '/api/v1/orgs/alpha/identities/resolve'),
                                             ('POST', '/api/v1/orgs/alpha/threads')], compose['entered'], compose['finished'])
        resolution(compose['wire_records'][1], recipient, 'thread_recipient')
        response = compose['response']
        stored = next(r for r in final['threads'] if r['id'] == group['thread'])
        check(response == dict(thread_id=group['thread'], started_at=stored['started_at'], pending_replies=[recipient]),
              'R1 N/D original compose identity and literal pending list')
        # Producer records the child-local formatted timestamp; independently
        # validate its UTC offset conversion against the actual stored instant.
        from datetime import datetime, timedelta, timezone
        stamp = datetime.fromisoformat(response['started_at'].replace('Z', '+00:00'))
        offset = compose['utc_offset_seconds']
        check(type(offset) is int and abs(offset) < 86400, 'R1 compose local timezone evidence')
        formatted = stamp.astimezone(timezone(timedelta(seconds=offset))).strftime('%Y-%m-%d %H:%M:%S')
        check(cmd['stdout'] == f"{group['thread']}  started={formatted}  pending={[recipient]}\n",
              'R1 full shipping founder compose stdout')
        digest = hashlib.sha256(json.dumps(cmd['argv'][1:]).encode()).hexdigest()
        check(len([w for w in calls if w['argv_sha256'] == digest and w['source_sha'] == row['source_sha']]) == 1,
              'R1 N/D independent executable source/argv witness')


def validate_e05(row: dict, observations: dict, directory: Path) -> None:
    """Independent literal-content consumer, never import the scenario oracle."""
    browser_responses = validate_e05_browser(observations)
    import hashlib
    from collections import Counter

    def check(condition: bool, message: str) -> None:
        if not condition:
            raise ValueError("E05 content: " + message)

    durable = observations["durable"]
    cases = [d["threads_cases"] for d in durable if "threads_cases" in d]
    check(len(cases) == 1, "one finite C/N/D record")
    case = cases[0]
    variants = ["E05.compose-race", "E05.reply-natural", "E05.self-dispatch-followup", "E05.consumed-token", "E05.nonparticipant-task-send"]
    check(case["source_sha"] == row["source_sha"] and case["variants"] == variants, "five actual-content references")
    case_end = case.get('finished', case['cleanup_finished'])
    check(case["final_entered"] <= case_end <= case["final_deadline"] <= case["final_entered"]+4, "bounded final evidence allowance")
    groups = case["groups"]
    check([g["name"] for g in groups] == ["C", "N", "D"], "exact finite group order")
    C, N, D = groups
    starts = observations["starts"]
    check(len(starts) in {36,38} and len({s["session"] for s in starts[:36]}) == 36, "independently owned36 unique E05 prefix sessions")
    providers = C["providers"] + N["providers"] + D["providers"]
    check(len(providers) == 6 and len({p["token_sha256"] for p in providers}) == 6
          and {s["session"] for s in starts[29:36]} == {p["session"] for p in providers + [D["task"]]}, "six genuine thread tokens and one task")
    check(all(p in starts and p["org"] == "alpha" and p["pid_start"] for p in providers), "actual thread socket identities")
    anchors = [d["jobs_anchor"] for d in durable if "jobs_anchor" in d]
    previous = next(a for a in anchors if a["name"] == "final-drain-B")
    check(len([a for a in anchors if a["name"].startswith("E05:")]) == 4, "four E05 group/drain boundaries")
    for group, total, count, allowance in zip(groups, (20,21,24), (32,33,36), (18,8,25)):
        check(group["entered"] <= group["finished"] <= group["deadline"] <= group["entered"] + allowance,
              "original finite group allowance")
        a = group["anchor"]
        check(a in anchors and a["name"] == "E05:" + group["name"] and a["source_sha"] == row["source_sha"]
              and a["total"] == total and a["provider_count"] == count, "actual anchor joins")
        check((a["daemon_pid"],a["daemon_start"]) == (previous["daemon_pid"],previous["daemon_start"])
              and previous["finished"] <= a["entered"] <= a["finished"], "no reset or replacement")
        samples = a["samples"]
        check(len(samples) >= 2, "two independently read metrics samples")
        projections = []
        for sample in samples:
            m = sample["metrics"]
            check(any(h["method"] == "GET" and h["path"] == "/api/v1/metrics" and h["status"] == 200 and h["response"] == m
                      for h in observations["http"]), "actual metrics response content")
            h = m["host_sessions"]
            r, adm = h["receipts"], h["admission"]
            check(h["wired"] is True and h["backend"]["healthy"] is True and h["backend"]["name"] != "passthrough"
                  and h["residue"]["admission_blocked"] is False and h["residue"]["survivors_count"] == 0, "live host health")
            check(r["published_total"] == r["window_size"] == len(r["recent"]) == r["quiescent_count"] <= total <= 64
                  and r["with_residue_count"] == 0 and all(x["quiescent"] is True and x["survivors_count"] == 0 for x in r["recent"]), "no eviction/residue")
            delta = r["published_total"] - previous["total"]
            check(delta >= 0 and r["recent"][delta:] == previous["projection"]["receipts"]["recent"], "retained ordered duplicate-preserving tail")
            check(adm["cancelled_queued_total"] == 0 and adm["shutdown"] is False, "no cancelled admission")
            projections.append(dict(admission=adm, receipts=r, executor_sessions_active=m["executor_sessions_active"], run_step_queue_depth=m["run_step_queue_depth"]))
        p = a["projection"]
        check(projections[-1] == projections[-2] == p and p["admission"]["admitted_total"] == p["admission"]["released_total"]
              == p["receipts"]["published_total"] == total and p["admission"]["active"] == p["admission"]["queue_depth"]
              == p["executor_sessions_active"] == p["run_step_queue_depth"] == 0, "settled receipt/release/live conjunction")
        check(len(a["provider_closure"]) == count and all(x["pid"] == s["pid"] and x["start"] == s["pid_start"]
              and x["observed_start"] != x["start"] for x,s in zip(a["provider_closure"],starts[:count])), "natural provider closure")
        previous = a
    final_anchor = case["final_anchor"]
    check(final_anchor in anchors and final_anchor["name"] == "E05:final" and final_anchor["projection"] == previous["projection"]
          and final_anchor["provider_count"] == 36 and final_anchor["entered"] >= previous["finished"], "unchanged final drain")
    check(len(final_anchor["samples"]) >= 2 and all(s["metrics"]["host_sessions"]["receipts"] == previous["projection"]["receipts"]
              for s in final_anchor["samples"][-2:]), "actual final rereads")
    check(Counter(x["invocation_kind"] for x in final_anchor["projection"]["receipts"]["recent"]) == {"task":18,"thread":6}, "B24 canonical task/thread mix")

    final = case["final"]["content"]
    expected_sources = ("e2e/threads.py", "e2e/thread_provider.py", "e2e/provider.py", "e2e/controller.py", "e2e/browser.py",
                        "e2e/transport.py", "e2e/oracles.py", "e2e/aggregate.py", "tests/integration/fake_claude.sh", "cli/commands/threads.py",
                        "runtime/daemon/routes/threads.py", "runtime/daemon/thread_runner.py", "web/src/shared/threads/NewThreadDialog.tsx", "cli/_shared.py", "cli/commands/tasks.py",
         "runtime/daemon/routes/tasks.py", "web/src/features/threads/ThreadsPage.tsx",
         "web/src/design-system/patterns/MessageBubble.tsx", "web/src/design-system/patterns/Markdown.tsx",
         "web/src/design-system/patterns/AgentChip.tsx")
    source_root = Path(__file__).resolve().parents[1]
    check(case["source_hashes"] == {name:hashlib.sha256((source_root/name).read_bytes()).hexdigest() for name in expected_sources}, "actual immutable producer/consumer source bytes")
    beta = [d["threads_beta"] for d in durable if "threads_beta" in d]
    check(len(beta) == 1 and not any(beta[0][k] for k in beta[0] if k.startswith("thread") or k in {"jobs","files"}), "beta has no thread/job/file effects")
    check(len(final["jobs"]) == 7 and {j["id"] for j in final["jobs"]} == {
        j["id"] for d in durable if "jobs_cases" in d for r in d["jobs_cases"] for j in r["jobs"]}, "unchanged seven prior jobs")
    check(len(case["final"]["samples"]) >= 2 and case["final"]["samples"][-1]["content"]
          == case["final"]["samples"][-2]["content"] == final, "coherent final rereads")
    check([len(final[k]) for k in ("threads","thread_participants","thread_messages","thread_invocations","thread_reply_delivery_state")]
          == [3,4,8,6,4], "exact3 threads/4 participants/8 messages/6 invocations/4 delivery pairs")
    check(all(not final[k] for k in ("thread_reply_exchange","thread_exchange_deferrals","thread_reply_breaker_episodes",
          "thread_reply_breaker_receipts","thread_message_attachments","thread_scoped_attachments","task_attachments","files")), "no extra effect/attachment/breaker")
    check(Counter(i["status"] for i in final["thread_invocations"]) == {"consumed":3,"declined":3}
          and Counter(i["purpose"] for i in final["thread_invocations"]) == {"reply":5,"task_followup":1}, "terminal invocation outcome/purpose")
    T, sid = D['task']['task'],D['task']['session']
    systems = [json.loads(m['system_payload_json']) for m in final['thread_messages'] if m['thread_id'] == D['thread'] and m['kind'] == 'system']
    validate_e05_operations(row,observations,case['checkpoints'][-1],groups)

    events = observations["thread_events"]
    validate_e05_safety(observations, events)
    check(C["created"] in events and C["created"]["dialog_count"] == 0 and C["created"]["list_rows"] == 1, "actual dialog closure and one list row")
    check(events and events[-1]["event"] == "context-closed" and not any(e["event"] in {"pageerror","origin-bypass"} for e in events), "real browser origin/closure")
    requests = [e for e in events if e["event"] == "compose-request"]
    responses = [e for e in events if e["event"] == "compose-response"]
    proxy = [p for p in observations["thread_proxy"] if p["ordinal"] is not None]
    check(len(requests) == len(responses) == len(proxy) == 1, "one page/upstream/original response")
    request, response, wire = requests[0],responses[0],proxy[0]
    transport = case["transport"]
    check(len({transport[k] for k in ("daemon_port","cli_port","browser_port")}) == 3
          and all(transport[k] in transport["ports"] for k in ("daemon_port","cli_port","browser_port")), "registered owned D/L/P")
    origin = f"http://127.0.0.1:{transport['browser_port']}"
    check(request["url"] == response["url"] == origin + "/api/v1/orgs/alpha/threads"
          and wire["target"] == "/api/v1/orgs/alpha/threads" and request["method"] == wire["method"] == "POST"
          and request["payload"] == wire["request"] == {"subject":"E05 compose race","recipients":["case_manager","case_worker"],"body_markdown":"E05 opening\nliteral beta"}
          and request["request_text"] == wire["request_text"], "exact end-to-end compose bytes")
    check(wire["status"] == response["status"] == 200 and wire["response"] == browser_responses[response['request_id']]["body"]
          and wire["response"]["thread_id"] == C["thread"] and set(wire["response"]["pending_replies"]) == {"case_manager","case_worker"}, "original actual200 identity/payload")
    check(C["armed"]["at"] <= wire["forwarded"] <= wire["upstream_complete"] <= wire["committed"] <= wire["held"] <= C["released"]
          <= wire["delivered"] <= wire["closed"] <= C["armed"]["deadline"] <= C["armed"]["at"]+5, "single bounded hold/release timeline")
    check(len(wire["commit"]["threads"]) == len(wire["commit"]["thread_messages"]) == 1
          and wire["commit"]["thread_messages"][0]["body_markdown"] == "E05 opening\nliteral beta", "actual independent commit content")
    check(all(isinstance(e['at'], (int, float)) and not isinstance(e['at'], bool) for e in events)
          and all(a['at'] <= b['at'] for a,b in zip(events, events[1:])), 'R2 complete browser ledger chronological order')
    for name, snapshot in (('held', C['held_events']), ('released', C['released_events'])):
        indices = [i for i,e in enumerate(events) if e['event'] == 'snapshot' and e['name'] == name]
        check(len(indices) == 1 and snapshot == events[:indices[0]+1], 'R2 actual held/released full ledger prefix equality')
    check([e['name'] for e in events if e['event'] == 'snapshot'] == ['held','released'], 'R2 exactly two ordered snapshot markers')
    check(wire['held'] <= C['held_events'][-1]['at'] <= C['released'] <= wire['release_observed']
          <= response['at'] <= C['released_events'][-1]['at'], 'R2 snapshots and response bind actual proxy release interval')
    detail = origin + f"/orgs/alpha/threads/{C['thread']}"
    inbox = origin + '/orgs/alpha/threads'
    # Classify EVERY navigation, including intentional revisits. An extra event
    # anywhere in the full ledger cannot be hidden by a case snapshot.
    navigation, entries = [], []
    document_id, document_url, current_url, initialized = None, None, None, False
    documents = set()
    for event in events:
        if event['event'] == 'deliberate-revisit':
            navigation.append(('deliberate-revisit', event['url'], None))
        elif event['event'] == 'navigation':
            check(type(event['new_document']) is bool and type(event['document_request_id']) is int,
                  'R2 typed native document lineage')
            if event['new_document']:
                document_id = event['document_request_id']
                issued = [e for e in events if e['event'] == 'request' and e['request_id'] == document_id]
                check(document_id not in documents and len(issued) == 1 and issued[0]['navigation'] is True
                      and issued[0]['resource_type'] == 'document' and issued[0]['method'] == 'GET'
                      and issued[0]['url'] == event['url'] and issued[0]['at'] <= event['at'],
                      'R2 each new document has its own actual unredirected browser GET')
                documents.add(document_id)
                document_url, current_url, initialized = event['url'], event['url'], False
            else:
                check(document_id is not None and event['document_request_id'] == document_id,
                      'R2 same-document event retains actual original Request')
                if event['url'] == current_url:
                    check(not initialized and current_url == document_url,
                          'R2 at most one nondeparting initialization per actual document')
                    initialized = True
                    continue  # Raw event remains in the complete ledger.
                current_url = event['url']
            navigation.append(('navigation', event['url'], event['new_document']))
            entries.append(event)
    expected_navigation = [('navigation',inbox,True), ('navigation',detail,False)]
    for target in (inbox, detail, detail, origin + '/api/v1/health', origin + f"/orgs/alpha/threads/{D['thread']}"):
        expected_navigation += [('deliberate-revisit',target,None), ('navigation',target,True)]
    check(navigation == expected_navigation, 'R2 one automatic detail entry and five explicitly paired later revisits including C stream departure; no extras')
    check(not any(e['at'] < wire['release_observed'] and (e['event'] == 'compose-response'
                  or (e['event'] == 'navigation' and e['url'] != inbox)) for e in events),
          'R2 zero held response/detail navigation recomputed from full ledger')
    auto_entry = entries[1]
    first_revisit = next(e for e in events if e['event'] == 'deliberate-revisit')
    check(response['at'] <= auto_entry['at'] <= C['released_events'][-1]['at'] <= first_revisit['at']
          and C['created']['url'] == detail and C['created']['list_url'] == inbox,
          'R2 original response to automatic entry precedes every intentional revisit')
    batch = C["event_batch"]
    check(batch in events and batch["guard_sensitivity"] == "UNPROVEN"
          and [(e["id"],e["type"]) for e in batch["rows"] if e["phase"] == "before"] == [(1,"keydown"),(2,"click"),(3,"click")], "same synchronous finite input sequence; no causal guard claim")
    check(all(a["at"] <= b["at"] for a,b in zip(batch["rows"],batch["rows"][1:])), "actual DOM event ordering")
    views = (C['initial_view'], C['view'], D['view'])
    check([dict(event='thread-view', **v) for v in views] == [e for e in events if e['event'] == 'thread-view'],
          'R2 all three actual view records in ledger order')
    for view, group, count, name in zip(views, (C,C,D), (1,2,5), ('e05-compose.png','e05-reply.png','e05-dispatch.png')):
        tid = group['thread']
        public = group['settled']['public']
        body = view['body']
        check(view['body'] == browser_responses[view['request_id']]['body']
              and view['messages_body'] == browser_responses[view['messages_request_id']]['body'],
              'R2 exact native view Response JSON')
        check(view['screenshot'] == name and (directory/name).read_bytes().startswith(b'\x89PNG\r\n\x1a\n'),
              'R2 named PNG bytes only; rendered semantics checked separately')
        view_index = events.index(dict(event='thread-view', **view))
        revisit_index = max(i for i,e in enumerate(events[:view_index]) if e['event'] == 'deliberate-revisit')
        response_rows = [e for e in events[revisit_index+1:view_index] if e['event'] == 'thread-response'
                         and e['url'] == origin + f'/api/v1/orgs/alpha/threads/{tid}' and e['request_id'] == view['request_id'] and e['response_id'] == view['response_id'] and browser_responses[e['request_id']]['body'] == body]
        check(view['url'] == origin + f'/orgs/alpha/threads/{tid}' and view['response_url'] == origin + f'/api/v1/orgs/alpha/threads/{tid}'
              and view['method'] == 'GET' and view['status'] == 200 and response_rows
              and response_rows[0]['method'] == 'GET' and response_rows[0]['status'] == 200,
              'R2 rendered view joins exact thread and actual public GET response in its revisit interval')
        check(body['thread_id'] == tid and body['subject'] == public['subject'] and body['status'] == 'open'
              and body['turns_used'] == (1 if count == 1 else public['turns_used'])
              and sorted(body['participants']) == sorted(public['participants']) and len(body['messages']) == count,
              'R2 initial/reply/dispatch public identity and exact projection cardinality'
              f'; view={name} observed={(body["thread_id"], body["subject"], body["status"], body["turns_used"], sorted(body["participants"]), len(body["messages"]))!r}'
              f' expected={(tid, public["subject"], "open", 1 if count == 1 else public["turns_used"], sorted(public["participants"]), count)!r}')
        for actual, expected in zip(body['messages'], public['messages'][:count]):
            check(all(actual[k] == expected[k] for k in ('seq','speaker','kind','body_markdown','attachments','system_payload')),
                  'R2 rendered response literal message and complete system-payload projection')
        message_rows = [e for e in events[revisit_index+1:view_index] if e['event'] == 'thread-response'
                        and e['url'] == view['messages_url'] and e['request_id'] == view['messages_request_id'] and e['response_id'] == view['messages_response_id'] and browser_responses[e['request_id']]['body'] == view['messages_body']]
        check(view['messages_url'].split('?')[0] == origin + f'/api/v1/orgs/alpha/threads/{tid}/messages'
              and view['messages_status'] == 200 and view['messages_method'] == 'GET' and message_rows
              and message_rows[0]['status'] == 200 and message_rows[0]['method'] == 'GET'
              and len(view['messages_body']['messages']) == count and view['messages_body']['has_more'] is False,
              'R2 actual browser message-page response joins displayed projection')
        for detail_message, page_message in zip(body['messages'], view['messages_body']['messages']):
            check(all(detail_message[k] == page_message[k] for k in ('seq','speaker','kind','body_markdown','attachments','system_payload','created_at')),
                  'R2 detail/message-page immutable content equality; initial responder state may advance')
        if count != 1:
            check(view['messages_body']['messages'] == public['messages'], 'R2 settled message-page full public projection')
        expected_bubbles = [m for m in body['messages'] if m['kind'] == 'message']
        check(len(view['rendered_messages']) == len(expected_bubbles), 'R2 exact rendered message bubble count')
        for rendered, message in zip(view['rendered_messages'], expected_bubbles):
            check(rendered['visible'] is True and f"#{message['seq']}" in rendered['header'].split()
                  and message['speaker'] in rendered['header']
                  and ' '.join(rendered['body'].split()) == ' '.join(message['body_markdown'].split()),
                  'R2 each literal reply/opening belongs to its own rendered sequence bubble')
        if count != 1:
            check(body == public, 'R2 settled rendered response equals full observed public projection')
        normalized = ' '.join(view['text'].split())
        literals = [public['subject']] + [m['body_markdown'] for m in public['messages'][:count] if m['kind'] == 'message']
        if group is D:
            literals += [f'dispatched {T}', f'task {T} completed · E05 task complete']
            check([m['system_payload'] for m in body['messages'] if m['kind'] == 'system'] == systems,
                  'R2 full D dispatched/completed payloads and summary')
        check(all(' '.join(literal.split()) in normalized for literal in literals),
              'R2 every full opening/reply/dispatch/followup/summary literal rendered (DOM whitespace normalized)')
    final_orgs = [d for d in durable if "threads_final_org" in d]
    check(len(final_orgs) == 2 and {d["threads_final_org"] for d in final_orgs} == {"alpha","beta"}, "both final orgs")
    for d in final_orgs:
        expected = (19,29) if d["threads_final_org"] == "alpha" else (1,1)
        check((len(d["snapshot"]["tasks"]),len(d["snapshot"]["results"])) == expected
              and all(t["status"] == "completed" for t in d["snapshot"]["tasks"]), "global21tasks30results")

    for view in views:
        check(view.get('browser_copy') == 'measured-browser', 'mandatory independent browser view JSON unavailable')
    check(all(row['variants'][v]['evidence']['threads'] == case for v in variants), 'five actual completed case references')


def e07_sql_date(value: str | None) -> str | None:
    if value is None:
        return None
    parsed = datetime.fromisoformat(value)
    encoded = parsed.isoformat()
    if parsed.utcoffset() == timedelta(0):
        encoded = encoded.removesuffix("+00:00")+"Z"
    return encoded


def e07_cancellation_transition(live: dict, frozen: dict, parent: str, worker: str) -> None:
    """Reconstruct lifecycle bounds from raw rows/public responses/audits only."""
    def instant(value: str) -> datetime:
        if type(value) is not str or "T" not in value:
            raise ValueError("E07 serialized lifecycle timestamp string")
        result = datetime.fromisoformat(value)
        if result.tzinfo is None or result.utcoffset() != timedelta(0):
            raise ValueError("E07 serialized lifecycle timestamp aware UTC")
        return result

    before = {row["id"]: row for row in live["sql"]["alpha"]["tables"]["tasks"]}
    after = {row["id"]: row for row in frozen["sql"]["alpha"]["tables"]["tasks"]}
    events = [row for row in frozen["sql"]["alpha"]["tables"]["audit_log"]
              if row["task_id"] in (parent, worker) and row["action"] == "task_cancelled"]
    if [row["task_id"] for row in events] != [parent, worker]:
        raise ValueError("E07 serialized lifecycle cancellation audit order")
    cancelled = after[parent]["cancelled_at"]
    allowed = {"status", "block_kind", "note", "cancelled_at", "completed_at", "updated_at"}
    for index, task in enumerate((parent, worker)):
        old, new = before[task], after[task]
        if (set(old) != set(new) or old["status"] != "in_progress"
                or old["cancelled_at"] is not None or old["completed_at"] is not None
                or json.dumps({k:v for k,v in old.items() if k not in allowed}, sort_keys=True)
                != json.dumps({k:v for k,v in new.items() if k not in allowed}, sort_keys=True)
                or new["status"] != "cancelled" or new["block_kind"] is not None
                or new["note"] != "cancelled by founder: E07_CANCEL_TREE"
                or new["cancelled_at"] != cancelled or new["completed_at"] != cancelled):
            raise ValueError("E07 serialized exact cancellation field/key delta")
        updated = instant(new["updated_at"])
        if not (instant(old["created_at"]) <= instant(old["updated_at"]) < instant(cancelled)
                <= updated <= instant(events[index]["timestamp"])):
            raise ValueError("E07 serialized positive cancellation update/audit bounds")
        if index and instant(events[index-1]["timestamp"]) > updated:
            raise ValueError("E07 serialized parent audit before worker update")
        for sample, row in ((live, old), (frozen, new)):
            listed = [t for t in sample["public"]["alpha"]["tasks"] if t["task_id"] == task]
            if (len(listed) != 1 or listed[0]["updated_at"] != e07_sql_date(row["updated_at"])
                    or sample["public"][task][""]["task"]["updated_at"] != e07_sql_date(row["updated_at"])):
                raise ValueError("E07 serialized public/SQL lifecycle update mismatch")


def e07_sql_state(sql: dict) -> dict:
    """Compare raw E07 observations across periodic private storage scans."""
    result = {}
    for org, frame in sql.items():
        tables = frame["tables"]
        rows = tables["thread_file_usage_v1"]
        cursor, = [r for r in rows if r["usage_id"] == "@inventory"]
        state = json.loads(cursor["cursor_json"])
        epoch = cursor["epoch"]
        signature = frame["thread_root"]
        device, inode = signature[:2]
        key = f"scan:{epoch}:{device}:{inode}"
        # The prefix creates text-only threads. A refresh commits reset,
        # root observation and verification separately, even for an empty tree.
        phase = state["phase"]
        if (cursor["kind"] != "cursor" or type(epoch) is not int or epoch <= 0
                or state["epoch"] != epoch or state["root"] != [device, inode]
                or state["count"] != 0 or phase not in ("walk", "verify", "complete")
                or state["pending"] != ([""] if phase == "walk" else [])
                or state["after"] != (key if phase == "complete" else "")
                or cursor["complete"] != int(phase == "complete")
                or not 0 <= state["elapsed"] < 60
                # Allow one microsecond for the ns-to-float clock conversion.
                or not epoch / 1e9 - 1e-6 <= state["deadline"] - 60 <= cursor["updated_at"] < state["deadline"]):
            raise ValueError("E07 invalid private thread inventory cursor")
        objects = [r for r in rows if r["kind"] == "object"]
        if phase == "walk":
            if objects:
                raise ValueError("E07 inventory reset retained objects")
        else:
            obj, = objects
            identity = json.dumps(dict(paths=[""], signature=signature), separators=(",", ":"))
            expected = dict(cursor, kind="object", usage_id=key, device=device, inode=inode,
                            identity_json=identity, cursor_json=None, complete=0, updated_at=obj["updated_at"])
            if obj != expected or not cursor["updated_at"] <= obj["updated_at"] < state["deadline"]:
                raise ValueError("E07 private thread inventory does not match root")
        # Retain every accounting field, writer/generation binding, unknown
        # field and non-scan row. Never modify the raw checkpoint or export.
        stable = {k: v for k, v in state.items() if k not in ("epoch", "deadline", "elapsed", "after", "phase", "pending")}
        fixed = {k: v for k, v in cursor.items() if k not in ("epoch", "updated_at", "complete")}
        fixed["cursor_json"] = stable
        usage = [fixed if r is cursor else r for r in rows if r["kind"] != "object"]
        result[org] = {**frame, "tables": {**tables, "thread_file_usage_v1": usage}}
    return result


def e07_pause_state(raw: dict) -> dict:
    """Independent serialized validator; never consume a producer verdict/copy."""
    if not isinstance(raw, dict) or not isinstance(raw["observed_at"], str):
        raise ValueError("E07 serialized Pause observation missing/string")
    stamp = raw["observed_at"]
    instant = datetime.fromisoformat(stamp)
    if "T" not in stamp or instant.tzinfo is None or instant.utcoffset() != timedelta(0):
        raise ValueError("E07 serialized Pause observation must be timezone-aware UTC")
    if not isinstance(raw["blockers"], list):
        raise ValueError("E07 serialized Pause blockers must be an ordered array")
    for blocker in raw["blockers"]:
        if not isinstance(blocker, dict) or not isinstance(blocker["observed_at"], str) or blocker["observed_at"] != stamp:
            raise ValueError("E07 serialized blocker observation disagrees")
    result = copy.deepcopy(raw)
    del result["observed_at"]
    for blocker in result["blockers"]:
        del blocker["observed_at"]
    return result


def e07_detail_state(raw: dict) -> str:
    value = copy.deepcopy(raw)
    value["pause"] = e07_pause_state(raw["pause"])
    return json.dumps(value, sort_keys=True)


def e07_public_state(sample: dict, http: list[dict]) -> str:
    raw = sample["public"]
    indices = sample["http_indices"]
    if set(indices) != set(raw):
        raise ValueError("E07 serialized HTTP observation keys")
    value = copy.deepcopy(raw)
    for key, body in raw.items():
        entries = [(indices[key], f"/api/v1/orgs/{key}/tasks?limit=100", body)] if key in ("alpha", "beta") else [
            (indices[key][suffix], f"/api/v1/orgs/alpha/tasks/{key}"+suffix, response) for suffix,response in body.items()]
        if key not in ("alpha", "beta") and set(indices[key]) != set(body):
            raise ValueError("E07 serialized detail/recall observation keys")
        for index, path, response in entries:
            if type(index) is not int or not 0 <= index < len(http):
                raise ValueError("E07 serialized HTTP observation index")
            actual = http[index]
            if ((actual["method"], actual["path"], actual["status"]) != ("GET", path, 200)
                    or json.dumps(actual["response"], sort_keys=True) != json.dumps(response, sort_keys=True)):
                raise ValueError("E07 raw same-observation HTTP response mismatch")
        # Authenticated RAW response above; only then construct comparison state.
        if key in ("alpha", "beta"):
            if not isinstance(body["tasks"], list):
                raise ValueError("E07 serialized task page array")
            for task in value[key]["tasks"]:
                task["pause"] = e07_pause_state(task["pause"])
        else:
            value[key][""] = json.loads(e07_detail_state(body[""]))
    return json.dumps(value, sort_keys=True)


def validate_e07_admission(row: dict, observations: dict, directory: Path) -> tuple[int,int,dict]:
    """Reconstruct finite operation ownership from full raw source/action joins."""
    from collections import Counter
    def check(value, reason):
        if not value:
            raise ValueError('E07 admission content: ' + reason)
    def same(a,b):
        return json.dumps(a,sort_keys=True,allow_nan=False) == json.dumps(b,sort_keys=True,allow_nan=False)
    a = observations.get('e07_admission')
    check(isinstance(a, dict), 'prerequisite unavailable: E07 admission was not reached')
    # Original first48 are a real dependency of these finite checkpoints, not
    # invented prefix receipts. Reuse their complete existing independent reader.
    validate_e04(row,observations,observations["browser_events"],directory)
    check(a['state'] == 'accepted' and a['refusal'] is None, 'actual admission accepted')
    check(a['checkpoint'] in {'pre-E05','C','N','D'}, 'finite genuine checkpoint')
    name = a['checkpoint']
    S,H = {'pre-E05':(29,17),'C':(32,20),'N':(33,21),'D':(36,24)}[name]
    check(type(a['starts']) is int and type(a['host']) is int and (a['starts'],a['host']) == (S,H), 'source-selected checkpoint totals')
    case = next(d['threads_cases'] for d in observations['durable'] if 'threads_cases' in d)
    point = case['checkpoints'][-1]
    check(all(type(t) in (int,float) and math.isfinite(t) for t in
              (case['entered'],point['at'],case['cleanup_finished'],case['cleanup_deadline'],
               a['entered'],a['finished'],observations['e07']['scenario_deadline']))
          and same(point,a['point']) and point['name'] == name
          and case['entered'] <= point['at'] <= case['cleanup_finished'] <= a['entered'] < a['finished']
          and case['cleanup_finished'] <= case['cleanup_deadline'], 'original settled operation and original cleanup end')
    check(a['finished']+50 < observations['e07']['scenario_deadline'], 'full50s original work remains after admission')
    check(all(f['stage'] == 'controller-action' for f in observations['failures'] if f['at'] <= a['finished']), 'no pre-admission safety/teardown/export failure')
    boots = observations['boots']
    check(len(boots) == 2 and same(a['boots'],boots) and point['anchor']['daemon_pid'] == boots[1]['pid']
          and point['anchor']['daemon_start'] == boots[1]['start'], 'same two real boots/current index1 generation')
    check(set(case['source_hashes']) == {
        'e2e/threads.py','e2e/thread_provider.py','e2e/provider.py','e2e/controller.py','e2e/browser.py',
        'e2e/transport.py','e2e/oracles.py','e2e/aggregate.py','tests/integration/fake_claude.sh','cli/commands/threads.py',
        'runtime/daemon/routes/threads.py','runtime/daemon/thread_runner.py','web/src/shared/threads/NewThreadDialog.tsx',
        'cli/_shared.py','cli/commands/tasks.py','runtime/daemon/routes/tasks.py','web/src/features/threads/ThreadsPage.tsx',
        'web/src/design-system/patterns/MessageBubble.tsx','web/src/design-system/patterns/Markdown.tsx',
        'web/src/design-system/patterns/AgentChip.tsx'}, 'complete original source membership')
    source = Path(__file__).resolve().parents[1]
    check(a['source_sha'] == row['source_sha'] and a['python'] == observations['e07']['python']
          and all(hashlib.sha256((source/n).read_bytes()).hexdigest() == digest for n,digest in case['source_hashes'].items()), 'original source/interpreter equality')
    transport = case['transport']
    check(len({transport[k] for k in ('daemon_port','cli_port','browser_port')}) == 3
          and a['ports'] == transport['ports'] and all(transport[k] in a['ports'] for k in ('daemon_port','cli_port','browser_port'))
          and (transport['daemon_pid'],transport['daemon_start']) == (boots[1]['pid'],boots[1]['start']), 'original D/L/P registry and daemon identity')
    closures = [d['thread_proxy_closure'] for d in observations['durable'] if 'thread_proxy_closure' in d]
    check(len(closures) == 1 and not any(closures[0][k] for k in ('errors','connections','workers_alive','listener_alive'))
          and closures[0]['finished'] <= case['cleanup_finished'], 'positive proxy listener/worker/socket closure')
    events = observations["thread_events"]
    validate_e05_safety(observations, events)
    validate_e05_browser(observations)
    current = a['frame']
    check(same(e07_sql_state(current['sql']),e07_sql_state(point['frame']['sql']))
          and e07_public_state(current,observations['http']) == e07_public_state(point['frame'],observations['http']), 'stable full checkpoint SQL/files/public/rawHTTP')
    check(not current['pending'] and not point['frame']['pending'], 'no unknown peer')
    operation_count = {'pre-E05':0,'C':1,'N':2,'D':3}[name]
    check(not any('mutation_entered' in g for g in case['groups'][operation_count:]), 'no later unclassified mutating attempt')
    groups = case['groups'][:operation_count]
    check(not groups or same(point['thread_frame'],groups[-1]['settled']['content']),
          'full checkpoint values equal genuine last settled operation')
    check([g['name'] for g in groups] == ['C','N','D'][:len(groups)], 'complete selected operations in source order')
    validate_e05_operations(row,observations,point,groups)
    providers = [p for g in groups for p in g['providers']+([g['task']] if g['name'] == 'D' else [])]
    check(len(providers) == S-29 and len(point['starts']) == S
          and point['starts'] == observations['starts'][:S]
          and {p['session'] for p in providers} == {p['session'] for p in point['starts'][29:]}, 'full task/thread provider membership')
    check(len(point['processes']) == S-29
          and {(p['pid'],p['start']) for p in point['processes']} == {(p['pid'],p['pid_start']) for p in point['starts'][29:]},
          'complete original PID-generation/process membership')
    group_paths = set()
    for process in point['processes']:
        check(set(process) == {'pid','start','state','ppid','argv','cgroup','at'}
              and type(process['pid']) is int and type(process['ppid']) is int
              and type(process['start']) is str and process['start'].isdigit()
              and process['at'] <= point['at'], 'actual bound provider process grammar')
        paths = [line[3:] for line in process['cgroup'].splitlines() if line.startswith('0::')]
        check(len(paths) == 1 and paths[0].rsplit('/',1)[-1].startswith('happyranch-')
              and paths[0].endswith(('.service','.scope')), 'actual pinned provider containment group')
        group_paths.add(paths[0])
    check(set(point['provider_groups']) == set(a['provider_groups']) == group_paths
          and all(not point['provider_groups'][path]['pids'] and not a['provider_groups'][path]['pids']
                  and point['provider_groups'][path]['at'] <= point['at'] <= a['provider_groups'][path]['at'] <= a['finished']
                  for path in group_paths), 'positive pinned groups empty at both checkpoint and admission')
    check(point['thread_command_count'] == point['thread_attempt_count'] == len(observations['thread_commands']) == {29:0,32:4,33:5,36:11}[S]
          and all(a.get('command_index') == i and 'finished' in a for i,a in enumerate(observations['thread_attempts'])), 'exact complete source command and attempt inventory')
    closed_providers = [d['thread_process_closed'] for d in observations['durable'] if 'thread_process_closed' in d]
    check(len(closed_providers) == S-29 and {r['session'] for r in closed_providers} == {p['session'] for p in providers}
          and all(r['observed_start'] != r['start'] and all(not f['exists'] for f in r['private_files'])
                  and all(ch['observed_start'] != ch['start'] for ch in r['children']) for r in closed_providers), 'every genuine provider and child/private-file closure')
    known = []
    for g,subject,messages,turns,host_total in zip(groups,
            ('E05 compose race','E05 denial venue','E05 dispatch'),
            (((1,'founder','message','E05 opening\nliteral beta'),(2,'case_manager','message','E05 reply\n@case_worker received')),
             ((1,'founder','message','E05 denial anchor'),),
             ((1,'founder','message','E05 do one task'),(2,'case_manager','system',None),(3,'case_manager','message','E05 task accepted'),(4,'case_manager','system',None),(5,'case_manager','message','E05 task complete'))),
            (2,1,3),(20,21,24)):
        settled = g['settled']
        frame = settled['content']
        thread = next(t for t in frame['threads'] if t['id'] == g['thread'])
        check(thread['subject'] == subject and thread['turns_used'] == turns and thread['status'] == 'open'
              and thread['turn_cap'] == 500, 'literal settled operation state')
        actual = [m for m in frame['thread_messages'] if m['thread_id'] == g['thread']]
        check([(m['seq'],m['speaker'],m['kind'],m['body_markdown']) for m in actual] == list(messages), 'full finite source-owned message content/order')
        check(settled['public']['messages'] == settled['messages_page']['messages']
              and settled['messages_page']['has_more'] is False and not settled['public']['reply_delivery']
              and not settled['messages_page']['reply_delivery'] and json.loads(settled['cli']['stdout']) == settled['public']
              and settled['cli']['exit'] == 0, 'full public/messages/actual CLI operation content')
        check(any(h['response'] == settled['public'] and h['path'] == f"/api/v1/orgs/alpha/threads/{g['thread']}" and h['status'] == 200 for h in observations['http']), 'actual public original rawHTTP')
        inv = [r for r in frame['thread_invocations'] if r['thread_id'] == g['thread']]
        check(len(inv) == len(g['providers']) and {r['session_id'] for r in inv} == {p['session'] for p in g['providers']}
              and all(r['started_at'] and r['consumed_at'] and r['status'] in {'consumed','declined'} for r in inv), 'complete genuine terminal invocation membership')
        delivery = [r for r in frame['thread_reply_delivery_state'] if r['thread_id'] == g['thread']]
        check(len(delivery) == len({p['agent'] for p in g['providers']}) and all(
              r['required_through_seq'] == r['acknowledged_through_seq'] and all(r[k] is None for k in
              ('queued_invocation_token','running_invocation_token','running_from_seq','running_through_seq')) for r in delivery)
              and all(not frame[k] for k in ('thread_reply_exchange','thread_exchange_deferrals','thread_reply_breaker_episodes','thread_reply_breaker_receipts')), 'no delivery/exchange/breaker residue')
        anchor = g['anchor']
        check(anchor['total'] == host_total and anchor['provider_count'] == {'C':32,'N':33,'D':36}[g['name']]
              and anchor in [d['jobs_anchor'] for d in observations['durable'] if 'jobs_anchor' in d], 'actual source-owned operation anchor')
        known.append(g['thread'])
    check([t['id'] for t in point['thread_frame']['threads']] == known
          and len(point['thread_frame']['thread_messages']) == {'pre-E05':0,'C':2,'N':3,'D':8}[name]
          and len(point['thread_frame']['thread_invocations']) == {'pre-E05':0,'C':3,'N':4,'D':6}[name], 'entire finite thread/message/invocation inventory')
    for org in ('alpha','beta'):
        old = next(d['snapshot'] for d in observations['durable'] if d.get('jobs_final_org') == org)
        tables = current['sql'][org]['tables']
        extra = groups[-1]['task']['task'] if name == 'D' and org == 'alpha' else None
        check(same([t for t in tables['tasks'] if t['id'] != extra],old['tasks'])
              and same([r for r in tables['task_results'] if r['task_id'] != extra],old['results'])
              and len(tables['tasks']) == len(old['tasks'])+bool(extra)
              and len(tables['task_results']) == len(old['results'])+bool(extra)
              and all(t['status'] == 'completed' for t in tables['tasks']), 'independently reconstructed complete task/result originals ' + org)
        if extra:
            result = next(r for r in tables['task_results'] if r['task_id'] == extra)
            callback = groups[-1]['callback']
            check(result['session_id'] == groups[-1]['task']['session'] and result['status'] == 'completed'
                  and result['output_summary'] == callback['payload']['summary'] == 'E05 task complete'
                  and callback in observations['thread_commands'] and callback['selected_response'] == {'ok':True}, 'one genuine D INTEGER callback result')
    check(point['anchor']['total'] == H and point['anchor']['provider_count'] == S
          and Counter(w['kind'] for w in point['witnesses']) == {'stub':S,'callback':point['command_count']+len(observations['provider_commands'])+len(observations['thread_commands'])}, 'full independent prefix witness inventory')
    return S,H,point


def validate_e07_failures(row: dict, observations: dict, archive: dict, trace: object) -> None:
    """The complete reader's error boundary, using original catch/operation joins.

    This does not establish admission, content, source, export or completion by
    itself. validate_e07 retains all those independent gates around this call.
    """
    def check(value: bool, reason: str) -> None:
        if not value:
            raise ValueError('E07 failure attribution: ' + reason)
    def same(a: object, b: object) -> bool:
        return json.dumps(a,sort_keys=True,allow_nan=False) == json.dumps(b,sort_keys=True,allow_nan=False)
    def number(value: object) -> bool:
        return type(value) in (int,float) and math.isfinite(value) and value >= 0

    check(type(trace) is list and observations['observer_error'] is None,
          'complete browser stream and no observer error')
    failures, original = observations['failures'], archive['failures']
    check(type(failures) is list and type(original) is list, 'original failure lists')
    for failure in failures + original:
        check(type(failure) is dict and set(failure) == {'stage','error','at'}
              and type(failure['stage']) is str and type(failure['error']) is str
              and bool(failure['error']) and number(failure['at']), 'closed finite original failure')
    check(same(row['failures'],failures) and same(original,failures[:len(original)]),
          'original failure prefix and final export equality')
    check(all(a['at'] <= b['at'] for a,b in zip(failures,failures[1:])), 'ordered original failures')
    group = observations['groups']['E07']
    prior_group = archive['groups']['E07']
    case, admission = observations['e07'], observations['e07_admission']
    check(same(row['groups']['E07'],group) and group['state'] == 'reported_pass'
          and group['first_error_ref'] is None and prior_group['state'] == 'running'
          and prior_group['first_error_ref'] is None and prior_group['end'] is None
          and same(prior_group['begin'],group['begin'])
          and prior_group['variants'] == group['variants'] == MANIFEST['variants'][53:56],
          'original running E07 and completed error-free group')
    cutoff = archive['observer_state']['cutoff']
    times = (group['begin'], admission['entered'], cutoff, admission['finished'],
             case['entered'], case['finished'], group['end'])
    check(all(number(t) for t in times) and all(a <= b for a,b in zip(times,times[1:])),
          'original admission, prefix and complete E07 chronology')
    if original:
        cases = [d['threads_cases'] for d in observations['durable'] if 'threads_cases' in d]
        archived = [d['threads_cases'] for d in archive['durable'] if 'threads_cases' in d]
        check(len(cases) == len(archived) == 1 and same(cases[0],archived[0]), 'original E05 catch export')
        e05, owner = cases[0], observations['groups']['E05']
        caught = e05['failure']
        check(len(original) == 1 and type(caught) is dict
              and set(caught) == {'site','error_ref','caught','ordinary','primary'}
              and caught['site'] == 'threads.exercise' and type(caught['error_ref']) is int
              and caught['error_ref'] == 0 and caught['ordinary'] is True and caught['primary'] is True
              and original[0]['stage'] == 'controller-action'
              and type(owner['first_error_ref']) is int and owner['first_error_ref'] == 0
              and owner['state'] in {'failed','unknown'}
              and same(owner,archive['groups']['E05']) and same(owner,row['groups']['E05'])
              and owner['variants'] == MANIFEST['variants'][48:53], 'original ordinary E05 first cause')
        times = (owner['begin'], e05['entered'], original[0]['at'], caught['caught'],
                 e05['cleanup_finished'], owner['end'], group['begin'])
        check(all(number(t) for t in (*times,e05['cleanup_deadline']))
              and all(a <= b for a,b in zip(times,times[1:]))
              and e05['cleanup_finished'] <= e05['cleanup_deadline'], 'E05 catch and cleanup before E07')
        for outcome in e05['case_outcomes'].values():
            check(outcome['error_ref'] is None or
                  (outcome['status'] == 'FAIL' and type(outcome['error_ref']) is int
                   and outcome['error_ref'] == 0), 'E05 case error reference')

    final = observations['finalization']
    check(type(final) is dict and set(final) == {'entered','finished','attempts'}
          and same(final,row['finalization']) and number(final['entered']) and number(final['finished'])
          and group['end'] <= final['entered'] <= final['finished']
          and type(final['attempts']) is list, 'original finalization export and interval')
    # This action owns only the controller's log descriptor. Resource, browser,
    # observer, source and evidence writers are not unrelated final operations.
    accounted = list(range(len(original)))
    previous = final['entered']
    operations = {'thread-proxy-release','late-transport-release','provider-observer-join','browser-teardown',
        'thread-proxy-close','late-transport-close','peer-socket-shutdown','peer-stream-close','peer-socket-close',
        'provider-server-close','provider-socket-unlink','cli-relay-close','daemon-term','daemon-wait','daemon-log-close'}
    for attempt in final['attempts']:
        check(type(attempt) is dict and set(attempt) ==
              {'owner','operation','entered','finished','failure_refs','same_cause','ordinary','main_thread'}
              and attempt['owner'] == 'Controller.close' and type(attempt['operation']) is str
              and attempt['operation'] in operations
              and number(attempt['entered']) and number(attempt['finished'])
              and previous <= attempt['entered'] <= attempt['finished'] <= final['finished']
              and attempt['main_thread'] is True and attempt['same_cause'] is True
              and type(attempt['failure_refs']) is list, 'source-owned final attempt interval')
        previous = attempt['finished']
        refs = attempt['failure_refs']
        check(all(type(ref) is int and 0 <= ref < len(failures) for ref in refs), 'final failure reference')
        if not refs:
            check(attempt['ordinary'] is None, 'successful final attempt has no error')
            continue
        check(attempt['operation'] == 'daemon-log-close' and attempt['ordinary'] is True
              and refs == list(range(len(accounted),len(accounted)+len(refs)))
              and [failures[ref]['stage'] for ref in refs] in
                  (['daemon-log-close'],['bounded','daemon-log-close'])
              and all(attempt['entered'] <= failures[ref]['at'] <= attempt['finished'] for ref in refs),
              'unrelated final log descriptor failure and exact cause references')
        accounted.extend(refs)
    check(accounted == list(range(len(failures))), 'unattributed or E07 failure remains')


def validate_e07(row: dict, observations: dict, directory: Path) -> None:
    """Read local C observations; no producer oracle or expected helper import."""
    import hashlib
    import socket
    from collections import Counter

    def check(condition: bool, message: str) -> None:
        if not condition:
            raise ValueError("E07 content: " + message)

    S,H,point = validate_e07_admission(row, observations, directory)
    case = observations["e07"]
    check(case == observations["e07"] == row["e07"], "actual raw/observations/scenario export equality")
    check(case["launch_record_failures"] == [], "missing/malformed/incomplete/unexpected private launch record")
    variants = ["E07.cancel-cascade-browser","E07.cancel-terminal-unchanged","E07.cancelled-late-cli"]
    prefix = case["prefix"]["variants"]
    check(case["variants"] == variants and len(prefix) in (48,53)
          and Counter(prefix) == Counter(MANIFEST['variants'][:len(prefix)])
          and list(row["variants"]) == case["prefix"]["variants"] + variants
          and case["source_sha"] == row["source_sha"], "exact C manifest/design/source/preserved53")
    for name in variants:
        check(row["variants"][name]["status"] == "PASS" and row["variants"][name]["evidence"] == {"source_sha":row["source_sha"]}
              and row["variants"][name]["at"] >= case["finished"], "new marks follow actual case content")
    phase = next(p for p in row["phases"] if p["name"] == "scenarios")
    check(case["end"] == min(case["entered"]+50,case["scenario_deadline"])
          and case["scenario_deadline"] == phase["deadline"] and case["entered"] < case["finished"] <= case["end"], "original C/scenario deadline binding")
    check([p["name"] for p in case["phases"]] == ["capture","cancel-and-close","terminal-ui-and-refusals","forward-and-observe","archive"], "finite C-only phases")
    for p,offset in zip(case["phases"],(16,28,36,42,50)):
        check(p["end"] == min(case["entered"]+offset,case["end"],case["scenario_deadline"]) and p["entered"] < p["end"], "fixed absolute phase ends")
    check(all(a["entered"] < b["entered"] <= a["end"] for a,b in zip(case["phases"],case["phases"][1:])), "no overrun borrows next phase")
    e05 = next(d["threads_cases"] for d in observations["durable"] if "threads_cases" in d)
    boundary = case["prefix"]
    archive = observations["e07_prefix"]
    check(archive["starts"] == observations["starts"][:S]
          and archive["commands"] == observations["commands"][:boundary["command_count"]]
          and archive["provider_commands"] == observations["provider_commands"]
          and archive["thread_commands"] == observations["thread_commands"]
          and archive["provider_observer"] == observations["provider_observer"][:boundary["observer_end"]]
          and archive["variants"] == {k:observations["variants"][k] for k in boundary["variants"]},
          "actual pre-C archived original53 outcomes and command/observer prefix")
    check(case["anchors"] == [dict(name='E05-end-B24' if len(case['prefix']['variants']) == 53 else f"E05-checkpoint-{point['name']}-B{H}",samples=[case["baseline"]]),
          dict(name=f"P-success-W-live-B{H+1}",samples=case["live"]),dict(name=f"cancelled-B{H+2}",samples=case["freeze"]),
          dict(name=f"final-B{H+2}",samples=[case["final"]])], "dedicated complete E07 boundary content")
    raw = observations["witness_data"].encode()
    check(raw.endswith(b"\n") and len(raw) == observations["witness_bytes"]
          and hashlib.sha256(raw).hexdigest() == observations["witness_sha256"], "complete actual final append-only bytes")
    all_witness = [json.loads(line) for line in raw.splitlines()]
    prefix_raw = raw[:boundary["witness_bytes"]]
    check(prefix_raw.endswith(b"\n") and hashlib.sha256(prefix_raw).hexdigest() == boundary["witness_sha256"]
          and len(prefix_raw.splitlines()) == boundary["witness_records"]
          and [json.loads(line) for line in prefix_raw.splitlines()] == point["witnesses"]
          and all_witness == observations["launch_witnesses"] and observations["witness_incomplete_line"] is False,
          "genuine E05 byte/record boundary with exact original content")
    check(boundary["e05_finished"] == e05.get("finished")
          and (boundary['e05_finished'] is None or boundary['e05_finished'] <= case['entered'])
          and observations["provider_observer"][boundary["observer_end"]-1]["stubs"] == S,
          "original E05 observer boundary, no final38 substitution")
    starts = observations["starts"]
    parent,worker = case["parent"],case["worker"]
    P,W = parent["task"],worker["task"]
    check(len(starts) == len({s["session"] for s in starts}) == S+2 and starts[S:] == [parent,worker]
          and P != W and parent["agent"] == "case_manager" and worker["agent"] == "case_worker"
          and parent["org"] == worker["org"] == "alpha", "exact two genuine suffix starts")
    check(Counter(w["kind"] for w in all_witness) == {"stub":S+2,"callback":len(observations["commands"])+len(observations["provider_commands"])+len(observations["thread_commands"])+4}, "all old/new executable witnesses accounted")
    commands = observations["e07_commands"]
    check(commands == case["commands"] and [c["action"] for c in commands] == ["e07-parent","e07-held","terminal-cancel","terminal-cancel"], "dedicated exact four-command ledger")
    suffix = all_witness[boundary["witness_records"]:]
    check(Counter(w["kind"] for w in suffix) == {"stub":2,"callback":4}, "every appended record classified")
    callbacks = [w for w in suffix if w["kind"] == "callback"]
    check(all(w["source_sha"] == row["source_sha"] for w in suffix), "new wrapper/stub source equality")
    cli_digest = hashlib.sha256((Path(__file__).resolve().parents[1]/"cli/main.py").read_bytes()).hexdigest()
    check(all(w["cli_sha256"] == cli_digest for w in callbacks), "actual shipping CLI source hash")
    manifest = next(d["executable_manifest"] for d in observations["durable"] if "executable_manifest" in d)
    check(case["python"] == manifest["python"], "bound interpreter")
    # The task templates select Claude with unset model/effort; these are fresh
    # P/W tasks, not resumed sessions. ClaudeAdapter sends seven arguments:
    # -p --permission-mode MODE --allowedTools RULES --output-format json.
    # fake_claude.sh preserves that original argv for the unchanged guard.
    # Recompute the exact task plan bytes independently, without importing the
    # producer or guard's expected-construction helpers.
    import shlex
    wrappers = next(d["wrappers"] for d in observations["durable"] if "executable_manifest" in d)
    source = Path(__file__).resolve().parents[1]
    stub = manifest["stubs"]["claude"]
    stub_sha = hashlib.sha256((source / "tests/integration/fake_claude.sh").read_bytes()).hexdigest()
    plan_path = str(Path(manifest["root"]) / "coord/plan.sh")
    plan_bytes = ("#!/bin/sh\nexec " + shlex.quote(manifest["python"]) + " -I "
                  + shlex.quote(str(Path(manifest["source"]) / "e2e/provider.py")) + ' "$@"\n').encode()
    plan_sha = hashlib.sha256(plan_bytes).hexdigest()
    check(manifest["revision"] == row["source_sha"]
          and stub["path"] == str(Path(manifest["root"]) / "bin/claude")
          and stub["sha256"] == wrappers[stub["path"]] == stub_sha
          and wrappers[plan_path] == plan_sha
          and wrappers[plan_path + ".sha256"] == hashlib.sha256(plan_sha.encode()).hexdigest(),
          "actual immutable source/stub/task-plan bindings")
    stubs = [w for w in suffix if w["kind"] == "stub"]
    for witness in stubs:
        check(set(witness) == {"kind","provider","stub_sha256","source_sha","plan_sha256","argc","flags","format_json"}
              and witness["format_json"] is False and type(witness["argc"]) is int and witness == dict(
                  kind="stub", provider="claude", stub_sha256=stub_sha, source_sha=row["source_sha"],
                  plan_sha256=plan_sha, argc=7, flags=["-p","--output-format"], format_json=False),
              "complete new stub record and concrete fresh Claude launch contract")
    source_names = ["e2e/owned.py","e2e/transport.py","e2e/jobs.py","e2e/threads.py",
        "e2e/thread_provider.py","e2e/pause_browser.py","runtime/daemon/__main__.py","runtime/daemon/paths.py","e2e/e07.py","e2e/late_transport.py","e2e/provider.py","e2e/controller.py","e2e/oracles.py",
                    "e2e/browser.py","e2e/aggregate.py","e2e/run.py","e2e/manifest.json","cli/commands/tasks.py",
                    "runtime/daemon/routes/tasks.py","runtime/models.py","runtime/infrastructure/db/tasks.py",
        "runtime/infrastructure/task_pause_controls.py","runtime/orchestrator/run_step.py","web/src/features/tasks/CancelTaskDialog.tsx"]
    check(set(case["source_files"]) == set(source_names) and all(
        hashlib.sha256((Path(__file__).resolve().parents[1]/name).read_bytes()).hexdigest() == case["source_files"][name]
        for name in source_names), "actual complete harness/shipping seam source hashes")
    check(case["partial_launches"] == [cmd["launch"] for cmd in commands[:2]]
          and all("incomplete" not in launch and launch["provider"] == {
              k:start[k] for k in ("task","session","agent","org","pid")}
              for launch,start in zip(case["partial_launches"],(parent,worker))),
          "both actual complete pre-wait launch records in issued-command order")
    for index,cmd in enumerate(commands):
        launch = cmd["launch"] if index < 2 else cmd
        child = launch["child"]
        argv = launch["argv"]
        match = [w for w in callbacks if w["pid"] == child["pid"] and w["argv_sha256"] == hashlib.sha256(json.dumps(argv[1:]).encode()).hexdigest()]
        check(len(match) == 1 and match[0]["ppid"] == child["ppid"]
              and launch["source_sha"] == row["source_sha"] and launch["python"] == manifest["python"]
              and argv[0] == manifest["callback"] and child["start"], "each genuine CLI authority/source/argv/PID-start")
        if index < 2:
            check(child["ppid"] == (parent if index == 0 else worker)["pid"]
                  and launch["callback_sha256"] == manifest["callback_sha256"]
                  and launch["entered"] <= launch["acknowledged"] <= case["phases"][1]["entered"]
                  and launch["execution_deadline"] == cmd["instruction"]["execution_deadline"], "provider pre-wait acknowledgement")
            expected = dict(task_id=P if index == 0 else W, session_id=parent["session"] if index == 0 else worker["session"],
                            agent="case_manager" if index == 0 else "case_worker",status="completed",confidence=90,
                            summary="E07 parent delegated" if index == 0 else "E07 cancelled child must not complete")
            if index == 0:
                expected["decision"] = {"action":"delegate","agent":"case_worker","prompt":"E07_CANCEL_CHILD"}
            check(launch["payload"] == expected
                  and hashlib.sha256(json.dumps(expected,sort_keys=True).encode()).hexdigest() == launch["payload_sha256"]
                  and len(json.dumps(expected,sort_keys=True).encode()) == launch["payload_bytes"], "actual provider-bound finite payload")
    check(case["parent_command"] == commands[0] and case["held"] == commands[1] and case["refusals"] == commands[2:], "case references exact ledger")
    parent_command = commands[0]
    ret = parent_command["receipt"]
    check(ret["launch"] == parent_command["launch"] and ret["exit"] == 0 and not ret["timed_out"]
          and all(not ret[k]["truncated"] and not ret[k]["incomplete"] for k in ("stdout","stderr")), "genuine parent success return")
    pw = parent_command["wire"]
    parent_body = dict(session_id=parent["session"],agent="case_manager",status="completed",confidence=90,
                       output_summary="E07 parent delegated",risks_flagged=[],dependencies=[],suggested_reviewer_focus=[],
                       decision={"action":"delegate","agent":"case_worker","prompt":"E07_CANCEL_CHILD"})
    check(len(pw) == 1 and pw[0] in observations["relay"] and pw[0]["path"] == f"/api/v1/orgs/alpha/tasks/{P}/completion"
          and pw[0]["method"] == "POST" and pw[0]["request"] == parent_body and pw[0]["status"] == 200 and pw[0]["response"] == {"ok":True}, "parent accepted actual CLI wire")
    check("receipt" not in commands[1] and case["provider_eof"]["bytes"] == 0, "no posthumous killed CLI return claim")
    transport = case["transport"]
    check(transport["port"] in case["ports"] and transport["upstream"] in case["ports"]
          and transport["port"] != transport["upstream"], "distinct owned registered listener/upstream")
    selected = [r for r in transport["records"] if r["selected"]]
    check(len(selected) == 1 and all(r["selected"] or (r["method"] == "GET" and r["path"] == "/api/v1/orgs") for r in transport["records"]), "one selected original request, no retries/extras")
    wire = selected[0]
    body = dict(session_id=worker["session"],agent="case_worker",status="completed",confidence=90,
                output_summary="E07 cancelled child must not complete",risks_flagged=[],dependencies=[],suggested_reviewer_focus=[])
    check(wire["upstream"] == transport["upstream"] and wire["method"] == "POST" and wire["path"] == f"/api/v1/orgs/alpha/tasks/{W}/completion"
          and wire["request"] == json.loads(wire["request_text"]) == body
          and wire["request_bytes"] == len(wire["request_text"].encode())
          and wire["request_sha256"] == hashlib.sha256(wire["request_text"].encode()).hexdigest()
          and wire["request_truncated"] is False and wire["authorization_sha256"] == transport["bearer_sha256"], "actual full body and private bearer equality")
    provenance = case["provenance"]
    child = commands[1]["launch"]["child"]
    check(provenance["process"]["pid"] == child["pid"] and provenance["process"]["start"] == child["start"]
          and provenance["process"]["ppid"] == worker["pid"] and provenance["process"]["state"] != "Z"
          and len(provenance["tcp"]) == len(provenance["fds"]) == 1, "captured live CLI owns exactly one selected socket")
    tcp,fd = provenance["tcp"][0],provenance["fds"][0]
    fields = tcp["raw"].split()
    def endpoint(value: str) -> list:
        host,port = value.split(":")
        return [socket.inet_ntoa(bytes.fromhex(host)[::-1]),int(port,16)]
    check(endpoint(fields[1]) == tcp["local"] == wire["peer"] and endpoint(fields[2]) == tcp["remote"] == wire["local"]
          and fields[3] == tcp["state"] == "01" and fields[9] == tcp["inode"]
          and fd["target"] == "socket:["+tcp["inode"]+"]" and type(fd["fd"]) is int
          and wire["local"] == ["127.0.0.1",transport["port"]]
          and wire["listener_fd"] == transport["listener"]["fd"] and wire["accepted_inode"].startswith("socket:["), "actual raw /proc tuple/inode/FD/listener join")
    restart = [d["pause_daemon_restart"] for d in observations["durable"] if "pause_daemon_restart" in d]
    check(len(restart) == 1 and transport["upstream"] == restart[0]["new"]["port"]
          and (transport["daemon"]["pid"],transport["daemon"]["start"]) == (restart[0]["new"]["pid"],restart[0]["new"]["start"]), "original boot B, no new restart")
    cancel = case["browser_cancel"]
    check(commands[1]["launch"]["acknowledged"] <= wire["captured"] <= provenance["sampled"] <= cancel["entered"]
          <= cancel["finished"] <= case["freeze"][0]["entered"] <= case["freeze"][1]["finished"] <= case["released"]
          <= wire["forwarded"] <= wire["upstream_complete"] <= wire["closed"] <= case["window"]["entered"], "original pre-forward/cancel/closure/late-response order")
    check(len(transport["accepted"]) == len(transport["records"]) and any(
        a["peer"] == wire["peer"] and a["local"] == wire["local"] and a["fd"] == wire["accepted_fd"]
        and a["inode"] == wire["accepted_inode"] and a["at"] <= wire["entered"] for a in transport["accepted"]),
          "all accepted sockets registered before header/body waits")
    check(provenance["process"]["argv"][0] == case["python"]
          and provenance["process"]["argv"][-5:] == commands[1]["launch"]["argv"][1:], "actual live command line belongs to hash-bound CLI")
    check(wire["status"] == 409 and wire["response"] == json.loads(wire["response_stream"]["text"]) == {"detail":{"code":"task_not_active","task_id":W,"status":"cancelled","cancelled":True}}
          and not wire["response_stream"]["truncated"] and not wire["response_stream"]["incomplete"]
          and wire["downstream"] in {"EOF","peer-gone"}, "literal task-active denial, dead downstream separately")

    def projection(frame: dict, admitted: int, released: int, active: int, tail: dict) -> dict:
        m = frame["metrics"]
        check(any(h["path"] == "/api/v1/metrics" and h["response"] == m for h in observations["http"]), "actual public metrics record")
        h = m["host_sessions"]
        a,r = h["admission"],h["receipts"]
        check((a["admitted_total"],a["released_total"],r["published_total"],a["active"],a["queue_depth"],m["executor_sessions_active"],m["run_step_queue_depth"])
              == (admitted,released,released,active,0,active,0) and a["cancelled_queued_total"] == 0 and not a["shutdown"], "exact counters, no queued cancellation")
        check(h["wired"] and h["backend"]["healthy"] and h["backend"]["name"] != "passthrough"
              and not h["residue"]["admission_blocked"] and h["residue"]["survivors_count"] == 0
              and r["published_total"] == r["window_size"] == r["quiescent_count"] == len(r["recent"]) <= 64
              and r["with_residue_count"] == 0 and all(x["quiescent"] and x["survivors_count"] == 0 for x in r["recent"]), "complete settled retained receipt window")
        check(r["recent"][released-tail["published_total"]:] == tail["recent"] and not frame["pending"], "entire ordered duplicate-preserving tail/no peer")
        return {"admission":a,"receipts":r,"executor_sessions_active":active,"run_step_queue_depth":0}

    baseline = e07_sql_state(case["baseline"]["sql"])
    check(baseline == e07_sql_state(case['admission']['frame']['sql'])
          and e07_public_state(case['baseline'],observations['http']) == e07_public_state(case['admission']['frame'],observations['http']),
          'actual baseline full checkpoint content before the exact P/W suffix')
    live = case["live"]
    prior = point["anchor"]["projection"]["receipts"]
    projection(case["baseline"],H,H,0,prior)
    check(len(live) == 2 and projection(live[0],H+2,H+1,1,prior) == projection(live[1],H+2,H+1,1,prior), "two B26/25/25/1 projections")
    check(live[1]["metrics"]["host_sessions"]["receipts"]["recent"][0]["terminal_reason"] == "success", "P success distinct from active cancellation")
    result = case["parent_result"]
    check(type(result["id"]) is int and result["task_id"] == P and result["session_id"] == parent["session"]
          and result["status"] == "completed" and result["confidence_score"] == 90 and result["output_summary"] == "E07 parent delegated"
          and json.loads(result["decision_json"]) == {"action":"delegate","agent":"case_worker","prompt":"E07_CANCEL_CHILD"}, "one real accepted delegation result")
    live_tasks = {t["id"]:t for t in live[1]["sql"]["alpha"]["tables"]["tasks"]}
    check(live_tasks[P]["status"] == live_tasks[W]["status"] == "in_progress" and live_tasks[P]["block_kind"] == "delegated"
          and live_tasks[W]["block_kind"] is None and live_tasks[W]["parent_task_id"] == P, "actual parked/live tree")
    freeze,second = case["freeze"]
    check(projection(freeze,H+2,H+2,0,live[1]["metrics"]["host_sessions"]["receipts"]) == projection(second,H+2,H+2,0,live[1]["metrics"]["host_sessions"]["receipts"]), "two settled B26 projections")
    newest = freeze["metrics"]["host_sessions"]["receipts"]["recent"][0]
    check(newest["terminal_reason"] == "cancelled" and newest["invocation_kind"] == "task", "one W active cancellation receipt")
    frozen_sql = e07_sql_state(freeze["sql"])
    tables = frozen_sql["alpha"]["tables"]
    tasks = {t["id"]:t for t in tables["tasks"]}
    check(len(tasks) == (21 if point['name'] == 'D' else 20)
          and len(tables["task_results"]) == (30 if point['name'] == 'D' else 29)
          and Counter(t["status"] for t in tasks.values()) == {"completed":19 if point['name'] == 'D' else 18,"cancelled":2}
          and len(freeze["sql"]["beta"]["tables"]["tasks"]) == len(freeze["sql"]["beta"]["tables"]["task_results"]) == 1, "exact global population and two cancelled")
    for task,start in ((P,parent),(W,worker)):
        t = tasks[task]
        check(t["status"] == "cancelled" and t["block_kind"] is None and t["note"] == "cancelled by founder: E07_CANCEL_TREE"
              and t["cancelled_at"] is not None and t["cancelled_at"] == t["completed_at"] == tasks[P]["cancelled_at"]
              and t["current_session_id"] == start["session"], "exact shared cancellation stamp and owner")
        check(freeze["public"][task][""]["task"]["task_id"] == task
              and all(freeze["public"][task][""]["task"][k] == (e07_sql_date(t[k]) if k in ("cancelled_at","completed_at") else t[k])
                      for k in ("status","block_kind","note","cancelled_at","completed_at","current_session_id")), "actual detail fields agree with coherent frame")
    e07_cancellation_transition(live[1],freeze,P,W)
    for task in (P,W):
        recall = freeze["public"][task]["/recall"]
        check(recall["task_id"] == task and recall["status"] == "cancelled", "literal public terminal recall")
        for suffix,body in freeze["public"][task].items():
            check(any(h["method"] == "GET" and h["path"] == f"/api/v1/orgs/alpha/tasks/{task}"+suffix
                      and h["status"] == 200 and h["response"] == body for h in observations["http"]), "real public detail/recall/tree response content")
    recall_tree = freeze["public"][P]["/recall?tree=true"]
    check(recall_tree["task_id"] == P and recall_tree["status"] == "cancelled" and len(recall_tree["children"]) == 1
          and recall_tree["children"][0]["task_id"] == W and recall_tree["children"][0]["status"] == "cancelled", "exact public recall lineage")
    check([r for r in tables["task_results"] if r["task_id"] in (P,W)] == [result], "no worker result or replacement")
    audits = [a for a in tables["audit_log"] if a["task_id"] in (P,W)]
    cancels = [a for a in audits if a["action"] == "task_cancelled"]
    check([a["task_id"] for a in cancels] == [P,W] and all(a["agent"] == "founder" and json.loads(a["payload"]) == {"rationale":"E07_CANCEL_TREE","cascade":True} for a in cancels), "exact two founder audits")
    check(sum(a["action"] == "session_end" and a["task_id"] == W for a in audits) == 1
          and not any(a["task_id"] == W and a["action"] in {"completion_report","orchestration_step"} for a in audits), "one W end, no result consumption")
    decisions = [a for a in audits if a["task_id"] == P and a["action"] == "orchestration_step"]
    check(len(decisions) == 1 and json.loads(decisions[0]["payload"])["decision"]["action"] == "delegate", "P INTEGER result consumed once as delegate")
    check(frozen_sql["beta"] == baseline["beta"], "complete unchanged beta")
    check(frozen_sql["alpha"]["thread_root"] == baseline["alpha"]["thread_root"], "unchanged private thread root")
    for name,old in baseline["alpha"]["tables"].items():
        now = tables[name]
        if name in {"tasks","task_results","audit_log"}:
            check([r for r in now if r.get("task_id",r.get("id")) not in (P,W)] == old, "full old task/result/audit prefix " + name)
        elif name.startswith("task_"):
            check([r for r in now if r.get("task_id",r.get("root_task_id")) not in (P,W)] == old, "full old task lineage/control prefix " + name)
        else:
            check(now == old, "unchanged entire jobs/thread/delivery content " + name)
    check(len(tables["jobs"]) == 7 and freeze["sql"]["alpha"]["files"] == baseline["alpha"]["files"], "unchanged7 jobs/seven scripts and product files")
    for sample in [second,case["after_refusals"],*case["window"]["samples"],case["final"]]:
        check(e07_sql_state(sample["sql"]) == frozen_sql and e07_public_state(sample, observations["http"]) == e07_public_state(freeze, observations["http"]), "full task/result/audit/lineage/job/thread/public unchanged")
        projection(sample,H+2,H+2,0,freeze["metrics"]["host_sessions"]["receipts"])
    tree = case["tree"]
    check(tree["chain"][0]["pid"] == worker["pid"] and tree["chain"][-1]["pid"] == tree["launch_pid"] == live_tasks[W]["executor_pid"]
          and tree["launch_pid"] != worker["pid"] and all(a["ppid"] == b["pid"] for a,b in zip(tree["chain"],tree["chain"][1:])), "separate real launch root/plan ancestry")
    expected_pids = {(x["pid"],x["start"]) for x in tree["chain"]+[child]}
    for closed in [case["closure_samples"][-1],*[s["closure"] for s in case["window"]["samples"]]]:
        check({(p["pid"],p["start"]) for p in closed["processes"]} == expected_pids
              and all(p["observed_start"] != p["start"] for p in closed["processes"])
              and all(not g["pids"] for g in closed["groups"].values()) and not closed["pending"], "all actual process generations closed before rescue")
    check(case["closure_samples"][-1]["sampled"] <= freeze["entered"], "product closure precedes Fcancel")
    check({u["unit"] for u in case["units"]} == {g.rsplit("/",1)[-1] for g in case["closure_samples"][-1]["groups"]}
          and all("ActiveState=inactive" in u["stdout"]["text"] and not u["stdout"]["truncated"]
                  and u["at"] < freeze["entered"] for u in case["units"]), "every owned product unit inactive before delayed forward")
    for cmd,task,status,rationale in zip(commands[2:],(P,case["completed_target"]["id"]),("cancelled","completed"),("E07_DUPLICATE","E07_TERMINAL")):
        posts = [w for w in cmd["wire"] if w["method"] == "POST"]
        check(len(posts) == 1 and posts[0] in observations["relay"] and posts[0]["path"] == f"/api/v1/orgs/alpha/tasks/{task}/cancel"
              and posts[0]["request"] == {"rationale":rationale,"cascade":True} and posts[0]["status"] == 409
              and posts[0]["response"] == {"detail":{"code":"task_already_terminal","current_status":status}}
              and cmd["exit"] == 1 and cmd["stdout"]["text"] == f"Task {task} is already {status}; nothing to cancel.\n"
              and cmd["stderr"]["text"] == "" and all(not cmd[k]["truncated"] and not cmd[k]["incomplete"] for k in ("stdout","stderr"))
              and cmd["observed_start"] != cmd["child"]["start"] and cmd["entered"] >= second["finished"], "genuine terminal refusals and full human output")
    check(case["completed_target"] in baseline["alpha"]["tables"]["tasks"] and case["completed_target"]["status"] == "completed", "identified completed baseline target")
    window = case["window"]
    samples = window["samples"]
    gaps = [b["entered"]-a["entered"] for a,b in zip(samples,samples[1:])]
    durations = [s["finished"]-s["entered"] for s in samples]
    check(window["end"] == window["entered"]+1 and len(samples) >= 5
          and samples[0]["entered"] == window["entered"] and samples[-1]["entered"] >= window["end"]
          and window["finished"] >= samples[-1]["finished"] and window["finished"] <= case["phases"][3]["end"]
          and all(0 < gap <= .25 for gap in gaps)
          and all(0 <= duration <= .25 for duration in durations)
          and all(s["witnesses"] == case["after_refusals"]["witnesses"] for s in samples),
          f"entire fresh one-second <=250ms unchanged window; count={len(samples)}, first={samples[0]['entered'] if samples else None}, entered={window['entered']}, last={samples[-1]['entered'] if samples else None}, end={window['end']}, min_gap={min(gaps, default=None)}, max_gap={max(gaps, default=None)}, max_frame={max(durations, default=None)}")
    check(case["transport_closure"]["forward_count"] == 1 and case["transport_closure"]["port"] == transport["port"]
          and not any(case["transport_closure"][k] for k in ("listener_alive","workers_alive","sockets","errors")), "owned one-shot transport closure")
    events = case["browser_events"]
    check([e["event"] for e in events] == ["detail-reload","detail-reload","cancel","detail-reload","detail-reload","list-reload"], "full finite browser action ledger")
    check(cancel["status"] == 200 and cancel["method"] == "POST" and cancel["request"] == {"rationale":"E07_CANCEL_TREE"}
          and cancel["response"] == {"ok":True,"task_id":P,"cancelled":[P,W],"killed":[{"task_id":W,"agent":"case_worker"}]}
          and len(cancel["requests"]) == 1 and cancel["requests"][0]["body"] == cancel["request"], "one actual dialog cancellation/no invented PID")
    for view, task, qualifier in ((cancel["parent_view"], P, "· Waiting on child work"),
                                   (cancel["child_view"], W, None)):
        public = view["detail"]["task"]
        check(dict(event="detail-reload", **view) in events
              and view["task"] == public["task_id"] == view["recall"]["task_id"] == task
              and view["url"].endswith(f"/orgs/alpha/tasks/{task}")
              and view["detail_url"].endswith(f"/api/v1/orgs/alpha/tasks/{task}")
              and view["recall_url"] == view["detail_url"]+"/recall?tree=true"
              and view["detail_method"] == view["recall_method"] == "GET"
              and view["detail_status"] == view["recall_status"] == 200
              and view["header"] == dict(identity=task, status="In progress", qualifier=qualifier)
              and public["status"] == view["recall"]["status"] == "in_progress"
              and view["cancel_disabled"] is False, "own rendered live header and actual detail/tree")
        if task == P:
            check(public["block_kind"] == "delegated" and public["child_wait"]["state"] == "waiting_children"
                  and [node["task_id"] for node in view["recall"]["children"]] == [W]
                  and view["recall"]["children"][0]["status"] == "in_progress", "public waiting parent/child tree")
        else:
            check(public["block_kind"] is None and public["child_wait"] is None
                  and public["parent_task_id"] == P and view["recall"]["parent_task_id"] == P,
                  "public running unblocked child")
    for view,task,name in zip(case["views"][:2],(P,W),("e07-parent.png","e07-child.png")):
        check(dict(event="detail-reload",**view) in events and view["url"].endswith(f"/orgs/alpha/tasks/{task}")
              and view["detail_url"].endswith(f"/api/v1/orgs/alpha/tasks/{task}") and view["recall_url"] == view["detail_url"]+"/recall?tree=true"
              and view["detail_method"] == view["recall_method"] == "GET" and view["detail_status"] == view["recall_status"] == 200
              and e07_detail_state(view["detail"]) == e07_detail_state(freeze["public"][task][""]) and view["recall"] == freeze["public"][task]["/recall?tree=true"]
              and view["header"] == dict(identity=task, status="Cancelled", qualifier=None)
              and view["cancel_disabled"] is True and view["cancel_title"] == "Cannot cancel a cancelled task"
              and view["badges"] and all(x == "cancelled" for x in view["badges"]) and "cancelled" in view["text"]
              and view["screenshot"] == name and (directory/name).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), "actual terminal detail/reload/literal badge/disabled control")
    listing = case["views"][2]
    check(dict(event="list-reload",**listing) in events and listing["method"] == "GET" and listing["status"] == 200
          and listing["url"].endswith("/orgs/alpha/tasks") and listing["roots_url"].split("?")[0].endswith("/api/v1/orgs/alpha/tasks/roots")
          and any(t["task_id"] == P and t["status"] == "cancelled" for t in listing["roots"]["tasks"])
          and "Cancelled" in listing["text"] and listing["parent_href"] == f"/orgs/alpha/tasks/{P}"
          and (directory/listing["screenshot"]).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), "actual list group and task link")

    # ID18 is an independent exported-content consumer. Producer labels and
    # private raw-byte digests cannot stand in for missing original members.
    from urllib.parse import parse_qs, urlsplit
    import re

    def image(value: object) -> str:
        return json.dumps(value, sort_keys=True, ensure_ascii=True, allow_nan=False, separators=(",", ":"))

    check(row["python"] == "3.14"
          and any(d.get("python_version", "").startswith(row["python"]+".")
                  for d in observations["durable"]), "actual cell/interpreter version")
    trace = observations["browser_events"]
    validate_e07_failures(row, observations, observations["e07_prefix"], trace)
    ref = listing["roots_observation"]
    check(type(ref) is dict and set(ref) == {"group_id", "checkpoint_site", "selected_request_sequence", "query", "accepted_at"}
          and type(ref["group_id"]) is int and ref["group_id"] > 0
          and ref["checkpoint_site"] == "18", "public exact group/checkpoint reference")
    groups = [item for item in trace if item.get("event") == "response-observation"
              and item.get("group_id") == ref["group_id"]]
    check(len(groups) == 1, "one complete ID18 group in this browser stream")
    group = groups[0]
    origin = "http://127.0.0.1:"+str(restart[0]["new"]["port"])
    destination = origin+"/orgs/alpha/tasks"
    boots = observations["boots"]
    check(len(boots) == 2 and type(group["boot_index"]) is int and group["boot_index"] == 1
          and image(group["boot"]) == image(boots[1])
          and (boots[1]["pid"], boots[1]["start"]) == (restart[0]["new"]["pid"], restart[0]["new"]["start"])
          and restart[0]["new"]["port"] in boots[1]["discovered_ports"], "current original post-Pause boot/port")
    check(group["source_sha"] == case["source_sha"] == row["source_sha"]
          and group["python"] == case["python"] == manifest["python"]
          and group["origin"] == origin and group["org"] == "alpha"
          and group["phase"] == "terminal-ui-and-refusals" and group["checkpoint_site"] == "18"
          and group["path"] == "/api/v1/orgs/alpha/tasks/roots" and group["document"] == "/orgs/alpha/tasks"
          and group["source_url"] == listing["url"] == destination
          and group["mode"] == "new-document" and group["tree"] is False
          and group["capture_json"] is True, "exact source/cell/origin/document/phase")
    steps = group["steps"]
    check(type(steps) is list and steps and steps[0]["event"] == "arm", "original arm")
    end = group["deadline"]
    for step in steps:
        check(type(step["sequence"]) is int and step["sequence"] >= 0
              and type(step["at"]) in (int, float) and steps[0]["at"] <= step["at"] < end,
              "all trace work inside original bound")
    check(all(a["sequence"] <= b["sequence"] and a["at"] <= b["at"] for a,b in zip(steps,steps[1:])),
          "ordered native sequence and synchronous step positions")
    def positions(event: str) -> list[int]:
        return [i for i,step in enumerate(steps) if step["event"] == event]
    def only(event: str) -> int:
        found = positions(event)
        check(len(found) == 1, "one "+event)
        return found[0]
    arm,nav,commit,frozen,guarded,cleanup,sealed = (only(name) for name in
        ("arm", "navigation-request", "commit", "checkpoint", "final-guard", "local-cleanup", "seal"))
    check(arm == 0 and arm < nav < commit < frozen < guarded < cleanup < sealed == len(steps)-1
          and steps[nav]["expected"] is True and steps[nav]["main_frame"] is True
          and steps[nav]["method"] == "GET" and steps[nav]["unredirected"] is True
          and steps[nav]["url"] == steps[commit]["url"] == destination
          and steps[commit]["expected"] is True and steps[nav]["sequence"] < steps[commit]["sequence"]
          and steps[commit]["document_sequence"] == steps[nav]["sequence"], "actual unredirected navigation Request/commit")
    source_sequence = group["source_document_sequence"]
    check(type(source_sequence) is int and 0 < source_sequence < steps[arm]["sequence"]
          and group["source_document_url"] == group["source_url"] == destination
          and group["source_navigation_pending"] is False and group["source_unredirected"] is True,
          "armed exact original source document attribution")
    for i, step in enumerate(steps):
        if step["event"] != "same-document":
            continue
        check(arm < i and steps[arm]["sequence"] < step["sequence"]
              and step["expected"] is True and step["url"] == destination,
              "same-document exact nondeparting URL")
        if i < commit:
            check(step["document_sequence"] == source_sequence
                  and step["sequence"] < steps[commit]["sequence"]
                  and (step["sequence"] > steps[nav]["sequence"] if nav < i
                       else step["sequence"] < steps[nav]["sequence"])
                  and step["pending_navigation_sequence"] == (steps[nav]["sequence"] if nav < i else None),
                  "precommit remains old source with only selected pending Request")
        else:
            check(step["document_sequence"] == steps[nav]["sequence"]
                  and step["sequence"] > steps[commit]["sequence"]
                  and step["pending_navigation_sequence"] is None,
                  "postcommit retains new Request document lineage")
    check(steps[guarded]["document_sequence"] == steps[nav]["sequence"]
          and steps[guarded]["boot_index"] == 1 and steps[guarded]["failure"] is False
          and steps[guarded]["poisoned"] is False, "final non-yielding current-document/boot/error guard")
    check(not any(step["event"] in {"request-failed", "ineligible-response", "observation-error"} for step in steps),
          "no member failure or refused ownership")
    terminal_phase = case["phases"][2]
    check(boots[1]["entered"] < terminal_phase["entered"] <= steps[arm]["at"]
          and second["finished"] <= steps[arm]["at"]
          and steps[arm]["at"] <= listing["at"] <= steps[frozen]["at"]
          and steps[sealed]["at"] <= ref["accepted_at"] < end
          and end <= min(steps[arm]["at"]+4, terminal_phase["end"],case["end"],case["scenario_deadline"])
          and ref["accepted_at"] <= case["phases"][3]["entered"], "original4s/phase/arm/DOM/freeze/seal/accept join")
    required = ("pending", "in_progress", "escalated", "completed", "failed", "cancelled", "superseded")
    def query(url: str) -> dict | None:
        parsed = urlsplit(url)
        check((parsed.scheme,parsed.netloc,parsed.path) == ("http",urlsplit(origin).netloc,
              "/api/v1/orgs/alpha/tasks/roots") and not parsed.fragment, "literal roots origin/path/no fragment")
        value = parse_qs(parsed.query, keep_blank_values=True, strict_parsing=True, errors="strict")
        return value if value in [{"limit":["50"],"status":[status]} for status in required] else None
    members = {}
    for i,step in enumerate(steps):
        if step["event"] != "request-start":
            continue
        decoded = query(step["url"]) if step["url"] is not None else None
        eligible = (decoded is not None and step["main_frame"] is True and step["method"] == "GET"
                    and step["unredirected"] is True and i > commit
                    and step["commit"] == steps[commit]["sequence"]
                    and step["document_sequence"] == steps[nav]["sequence"])
        check(step["eligible"] is eligible, "independently reconstructed request eligibility")
        if eligible:
            seq = step["request_sequence"]
            check(type(seq) is int and seq == step["sequence"] and seq not in members and i < frozen
                  and image(decoded) == image(step["query"]), "unique original OPEN member/query, no late start")
            members[seq] = (i,step,decoded)
    check({item[2]["status"][0] for item in members.values()} == set(required), "all seven literal queries")
    frozen_members = steps[frozen]["members"]
    check(steps[frozen]["site"] == "18" and frozen_members == list(members)
          and steps[sealed]["members"] == frozen_members, "complete frozen/sealed member equality")
    bodies = group["bodies"]
    check(type(bodies) is list and len(bodies) == len(members)
          and {body["request_sequence"] for body in bodies} == set(members), "every original full body exactly once")
    member_events = {"selected", "body-begin", "body-settled", "body-end", "request-finished"}
    check(all(step["request_sequence"] in members for step in steps if step["event"] in member_events),
          "no unmatched response/body/finish or cross-group stitching")
    images = {}
    def stamp(value: object) -> None:
        check(type(value) is str and "T" in value, "UTC observation stamp shape")
        parsed = datetime.fromisoformat(value)
        check(parsed.tzinfo is not None and parsed.utcoffset() == timedelta(0), "UTC observation stamp")
    def fields(value: object, strings: str = "", nullable: str = "", integers: str = "", booleans: str = "") -> None:
        check(type(value) is dict, "complete object shape")
        for key in strings.split():
            check(key in value and type(value[key]) is str, "string "+key)
        for key in nullable.split():
            check(key in value and (value[key] is None or type(value[key]) is str), "nullable "+key)
        for key in integers.split():
            check(key in value and type(value[key]) is int, "integer "+key)
        for key in booleans.split():
            check(key in value and type(value[key]) is bool, "boolean "+key)
    for seq,(started,request,decoded) in members.items():
        joins = {}
        for event in member_events:
            found = [i for i,step in enumerate(steps) if step["event"] == event and step["request_sequence"] == seq]
            check(len(found) == 1, "one original "+event)
            joins[event] = found[0]
        response = steps[joins["selected"]]
        check(started < joins["selected"] < joins["body-begin"] < joins["body-settled"] < joins["body-end"] < guarded
              and joins["selected"] < joins["request-finished"] < guarded
              and response["status"] == 200 and type(response["status"]) is int
              and response["method"] == "GET" and response["main_frame"] is True and response["unredirected"] is True
              and response["request_url"] == request["url"] == response["response_url"]
              and response["document_sequence"] == steps[nav]["sequence"]
              and image(query(response["response_url"])) == image(decoded)
              and steps[joins["body-settled"]]["outcome"] == "success"
              and steps[joins["body-settled"]]["error"] is None, "own original response/body AND finish")
        raw_body = next(body for body in bodies if body["request_sequence"] == seq)
        body = raw_body["body"]
        check("[REDACTED]" not in image(body) and type(body) is dict
              and type(body.get("tasks")) is list and "next_cursor" in body and body["next_cursor"] is None,
              "complete unredacted roots including unknown content")
        compared = copy.deepcopy(body)
        seen = set()
        status = decoded["status"][0]
        for index,task in enumerate(body["tasks"]):
            fields(task, "task_id status team task_type brief created_at updated_at severity_rollup",
                   "assigned_agent parent_task_id revisit_of_task_id dispatched_from_thread_id block_kind "
                   "blocked_on_job_ids active_chain active_fanout note final_output_dir completed_at cancelled_at "
                   "last_heartbeat current_session_id zombie_flagged_at", "orchestration_step_count revision_count")
            check(task["task_id"] not in seen and task["task_id"] != W and task["parent_task_id"] is None
                  and task["status"] == status and "session_timeout_seconds" in task
                  and (task["session_timeout_seconds"] is None or type(task["session_timeout_seconds"]) is int)
                  and type(task.get("direct_revisits")) is list, "unique null-parent requested-status full root")
            seen.add(task["task_id"])
            # ID18 is terminal: an undeclared delegated task cannot borrow a
            # stamp exclusion or a phase from another case/group.
            check("child_wait" in task and task["child_wait"] is None
                  and not (task["status"] == "in_progress" and task["block_kind"] == "delegated"), "terminal/undeclared child-wait refusal")
            hold = task["pause"]
            fields(hold, "org_slug root_task_id lifecycle_status control_state observed_at", "paused_at resumed_at",
                   "generation", "held effective_hold evidence_complete")
            stamp(hold["observed_at"])
            check(hold["org_slug"] == "alpha" and hold["root_task_id"] == task["task_id"]
                  and hold["lifecycle_status"] == task["status"] and type(hold.get("blockers")) is list, "root pause identity")
            for blocker in compared["tasks"][index]["pause"]["blockers"]:
                check(type(blocker) is dict and blocker.get("observed_at") == hold["observed_at"], "exact-slot blocker stamp")
                del blocker["observed_at"]
            del compared["tasks"][index]["pause"]["observed_at"]
            if task["task_id"] == P:
                want = dict(task_id=P, brief="E07_CANCEL_PARENT", team="engineering", status="cancelled",
                            assigned_agent="case_manager", parent_task_id=None, block_kind=None,
                            current_session_id=parent["session"], note="cancelled by founder: E07_CANCEL_TREE",
                            severity_rollup="cancelled")
                check(all(image(task[key]) == image(value) for key,value in want.items())
                      and hold["held"] is False and hold["effective_hold"] is False
                      and hold["control_state"] == "unheld" and hold["generation"] == 0
                      and hold["paused_at"] is None and hold["resumed_at"] is None,
                      "authored cancelled P bound to genuine allocation/session/DB/audit")
        check((P in seen) == (status == "cancelled"), "P exactly once only in cancelled partition; W never root")
        full_image = image(compared)
        check(status not in images or images[status] == full_image, "every same-query full type-sensitive image")
        images[status] = full_image
    for ready_at in positions("ready"):
        ready_members = steps[ready_at]["members"]
        check(ready_at < frozen and len(ready_members) == len(set(ready_members))
              and set(ready_members) <= set(members)
              and {members[seq][2]["status"][0] for seq in ready_members} == set(required)
              and all(any(i < ready_at and step["event"] == "body-end" and step["request_sequence"] == seq
                          for i,step in enumerate(steps)) for seq in ready_members), "OPEN all-query original-body readiness")
    check(positions("ready"), "readiness before DOM/checkpoint/freeze")
    check(steps[positions("ready")[0]]["at"] <= listing["at"], "all-query readiness before DOM snapshot")
    representatives = [dict(query={"limit":["50"],"status":[status]}, request_sequence=min(
        seq for seq,member in members.items() if member[2]["status"] == [status])) for status in required]
    check(image(steps[sealed]["representatives"]) == image(representatives)
          and steps[sealed]["body_tasks_settled"] is True and steps[sealed]["wakes_detached"] is True
          and steps[sealed]["disposals_complete"] is True and steps[cleanup]["aborted"] is False
          and steps[cleanup]["tasks"] == [], "whole frozen group settled/disposed without outstanding owner")
    selected = next(item["request_sequence"] for item in representatives if item["query"]["status"] == ["cancelled"])
    selected_body = next(body["body"] for body in bodies if body["request_sequence"] == selected)
    check(ref["selected_request_sequence"] == selected and type(ref["selected_request_sequence"]) is int
          and image(ref["query"]) == image({"status":["cancelled"],"limit":["50"]})
          and listing["roots_url"] == members[selected][1]["url"]
          and image(query(listing["roots_url"])) == image(ref["query"])
          and image(listing["roots"]) == image(selected_body)
          and image(dict(event="list-reload",**listing)) == image(events[-1])
          and image(case) == image(observations["e07"]) == image(row["e07"]),
          "earliest cancelled original, full selected body and identical public references/copies")


def validate_groups(result: dict, observations: dict, selected: str | None = None) -> None:
    groups = result['groups']
    if selected is None and (groups != observations['groups'] or set(groups) != {'E05','E07'}):
        raise ValueError('group export equality/identity mismatch')
    for name,start,end in (('E05',48,53),('E07',53,56)):
        if selected is not None and name != selected:
            continue
        group = groups[name]
        if group != observations['groups'][name]:
            raise ValueError('selected group export equality mismatch')
        if (set(group) != {'state','begin','end','first_error_ref','variants','checkpoint_ref','admission_ref'}
                or group['state'] not in {'not_started','running','reported_pass','failed','refused','unknown'}
                or group['variants'] != MANIFEST['variants'][start:end]):
            raise ValueError('closed group state/variant grammar')
        for key in ('begin','end'):
            value = group[key]
            if value is not None and (type(value) not in (int,float) or not math.isfinite(value)):
                raise ValueError('group original time unavailable')
        if group['end'] is not None and (group['begin'] is None or group['end'] < group['begin']):
            raise ValueError('group original interval conflict')
        ref = group['first_error_ref']
        if ref is not None and (type(ref) is not int or not 0 <= ref < len(observations['failures'])):
            raise ValueError('group original error reference unavailable')
        if group['state'] in {'failed','refused','unknown'} and ref is None:
            raise ValueError('group first original error unavailable')
        if group['state'] == 'reported_pass' and (ref is not None or group['begin'] is None or group['end'] is None):
            raise ValueError('group pass conflicts with original error/interval')


def validate_j1(observations: dict, prefix: dict, source: Path, variant: str) -> None:
    """Read J1's actual suffix independently of scenario/fixture expectations."""
    from collections import Counter

    def check(ok: bool, label: str) -> None:
        if not ok:
            raise ValueError("J1 content: " + label)

    case = observations["j1"]
    start = case["start"]
    check(prefix and observations["starts"] == prefix["starts"] + [start]
          and observations["commands"] == prefix["commands"]
          and observations["thread_commands"] == prefix["thread_commands"]
          and observations["e07_commands"] == prefix["e07_commands"], "exact original streams plus one J1 provider")
    check(start["org"] == "alpha" and start["agent"] == "case_manager" and start["pid_start"] is not None,
          "genuine alpha task binding")
    commands = observations["provider_commands"][len(prefix["provider_commands"]):]
    check(observations["provider_commands"][:len(prefix["provider_commands"])] == prefix["provider_commands"]
          and [c["action"] for c in commands] == ["j1-kb-add", "j1-artifacts-put", "j1-final"], "closed three-CLI suffix")
    attempts = observations["provider_attempts"][len(prefix["provider_attempts"]):]
    check(observations["provider_attempts"][:len(prefix["provider_attempts"])] == prefix["provider_attempts"]
          and len(attempts) == 3 and all(a["provider"] == start and a["command_index"] == len(prefix["provider_commands"]) + i
              and a["instruction"]["action"] == command["action"] for i, (a, command) in enumerate(zip(attempts, commands))),
          "all suffix command attempts accounted")
    manifest = next(d["executable_manifest"] for d in observations["durable"] if "executable_manifest" in d)
    expected_argv = [
        [manifest["callback"], "kb", "add", "--from-file", str(source / "e2e/fixtures/j1-entry.md"), "--org", "alpha", "--agent", "case_manager"],
        [manifest["callback"], "artifacts", "put", str(source / "e2e/fixtures/j1-artifact.txt"), "--name", "j1-artifact.txt",
         "--task", start["task"], "--purpose", "J1 reusable artifact", "--retention", "default", "--org", "alpha", "--agent", "case_manager"],
    ]
    raw = observations["witness_data"].encode()
    old_raw = prefix["witness_data"].encode()
    check(raw.startswith(old_raw) and raw.endswith(b"\n") and len(raw) == observations["witness_bytes"]
          and hashlib.sha256(raw).hexdigest() == observations["witness_sha256"]
          and observations["witness_incomplete_line"] is False, "complete unchanged witness prefix")
    suffix = [json.loads(line) for line in raw[len(old_raw):].splitlines()]
    check(Counter(w["kind"] for w in suffix) == {"stub": 1, "callback": 3}
          and all(w["source_sha"] == manifest["revision"] for w in suffix), "every J1 suffix executable accounted")
    stub, = [w for w in suffix if w["kind"] == "stub"]
    check(stub["provider"] == "claude" and stub["stub_sha256"] == manifest["stubs"]["claude"]["sha256"], "real registered provider stub")
    for index, command in enumerate(commands):
        check(command["exit"] == 0 and command["timed_out"] is False
              and command["child_parent"] == start["pid"] and command["child_start"] is not None
              and command["provider"] == {k: start[k] for k in ("task", "session", "agent", "org", "pid")}
              and command["python"] == manifest["python"] and command["source_sha"] == manifest["revision"]
              and command["callback_sha256"] == manifest["callback_sha256"]
              and case["entered"] <= command["entered"] <= command["finished"] < command["execution_deadline"], "actual child/source/exit/deadline")
        if index < 2:
            check(command["argv"] == expected_argv[index], "shipping write argv")
        matches = [w for w in suffix if w["kind"] == "callback" and w["pid"] == command["child_pid"]
                   and w["ppid"] == start["pid"] and w["argv_sha256"] == hashlib.sha256(json.dumps(command["argv"][1:]).encode()).hexdigest()
                   and w["cli_sha256"] == hashlib.sha256((source / "cli/main.py").read_bytes()).hexdigest()]
        check(len(matches) == 1, "independent real child CLI witness")
    completion = case["completion"]
    task, = completion["tasks"]
    result, = completion["results"]
    final_payload = dict(task_id=start["task"], session_id=start["session"], agent="case_manager", status="completed", confidence=90,
                        summary="J1 knowledge and artifact published", decision=dict(action="done", summary="J1 knowledge and artifact published"))
    final_raw = json.dumps(final_payload, sort_keys=True).encode()
    final_path = str(Path(manifest["root"]) / "coord" / (hashlib.sha256(final_raw).hexdigest() + ".json"))
    check(commands[2]["argv"] == [manifest["callback"], "report-completion", "--org", "alpha", "--from-file", final_path]
          and commands[2]["payload"] == final_payload, "actual final CLI and original-SID payload")
    check(task["id"] == start["task"] and task["status"] == "completed" and task["current_session_id"] == start["session"]
          and result["task_id"] == start["task"] and result["session_id"] == start["session"]
          and result["agent"] == "case_manager" and result["status"] == "completed"
          and result["output_summary"] == "J1 knowledge and artifact published", "actual original-SID final result/task")
    slug, name = "j1-agent-knowledge", "j1-artifact.txt"
    content = "J1 artifact from the real agent CLI.\nExact bytes: alpha → founder; 中文 café.\n".encode()
    if variant == "J1.agent-cli-publish":
        info, = [a for a in case["api"]["artifacts"]["artifacts"] if a["name"] == name]
        check(commands[0]["stdout"] == "ok: added j1-agent-knowledge\n"
              and info["generation"] == 1 and info["expires_at"]
              and commands[1]["stdout"] == f"uploaded {name} ({len(content)}B) generation=1 expires={info['expires_at']}\n", "actual write CLI outputs")
        for command, path in zip(commands[:2], ("/kb", "/artifacts")):
            wire = [r for r in command["wire"] if r["method"] == "POST" and r["path"].split("?", 1)[0] == "/api/v1/orgs/alpha" + path]
            check(len(wire) == 1 and wire[0]["status"] == 200 and wire[0]["dropped"] is False, "real successful write HTTP")
    elif variant == "J1.api-content":
        api = case["api"]
        check({k: api["kb"][k] for k in ("slug", "title", "body", "authored_by")} == dict(
            slug=slug, title="J1 agent knowledge", authored_by="case_manager",
            body="J1 knowledge from the real agent CLI.\n\nExact content: alpha → founder; 中文 café.\n"), "exact public KB identity/content")
        info, = [a for a in api["artifacts"]["artifacts"] if a["name"] == name]
        check(info["size_bytes"] == len(content) and bool(info["modified_at"])
              and info["generation"] == 1 and info["owner"] == info["owner_agent_id"] == "case_manager"
              and info["origin_task_id"] == start["task"] and info["origin_thread_id"] is None
              and info["purpose"] == "J1 reusable artifact" and info["retention_class"] == "default"
              and info["expires_at"] and info["state"] == "active"
              and api["artifact"]["status"] == 200 and api["artifact"]["bytes"] == len(content)
              and bytes.fromhex(api["artifact"]["body_hex"]) == content, "exact public artifact metadata/bytes")
    elif variant == "J1.browser-kb":
        check(case["browser_kb"] == dict(slug=slug, title="J1 agent knowledge", paragraphs=[
            "J1 knowledge from the real agent CLI.", "Exact content: alpha → founder; 中文 café."]), "real rendered KB paragraphs")
    elif variant == "J1.browser-artifact-download":
        browser = case["browser_artifact"]
        thread = case["artifact_thread"]
        message, = case["artifact_thread_messages"]["messages"]
        attachment, = message["attachments"]
        check(thread["pending_replies"] == [] and message["speaker"] == "founder"
              and attachment["artifact_name"] == attachment["display_name"] == name
              and attachment["size_bytes"] == len(content), "public thread carries shared artifact attachment")
        check(browser["name"] == browser["filename"] == name and browser["size"] == f"{len(content)} B"
              and browser["thread"] == thread["thread_id"]
              and browser["redirected"] is True and browser["artifact_nav_count"] == 0
              and bytes.fromhex(browser["body_hex"]) == content
              and (Path(manifest["root"]) / "raw/j1-download.txt").read_bytes() == content,
              "actual thread attachment Download bytes and retired page navigation")
    elif variant in {"J1.bearer-absent", "J1.bearer-wrong"}:
        label = variant.rsplit("-", 1)[1]
        reads = case["denials"][label]
        check([r["path"] for r in reads] == ["/api/v1/orgs/alpha/kb", "/api/v1/orgs/alpha/kb/" + slug,
              "/api/v1/orgs/alpha/artifacts", "/api/v1/orgs/alpha/artifacts/" + name], "all positive-existing targets reached")
        detail = "missing bearer token" if label == "absent" else "bad token"
        check(all(r["status"] == 401 and json.loads(bytes.fromhex(r["body_hex"])) == {"detail": detail} for r in reads)
              and case["denial_state"][label]["before"] == case["denial_state"][label]["after"], "exact denials/unchanged protected content")
    elif variant == "J1.cross-org-isolation":
        beta = case["beta"]
        check(all(e["slug"] != slug for e in beta["kb"]["entries"])
              and all(a["name"] != name for a in beta["artifacts"]["artifacts"])
              and beta["entry"]["status"] == beta["artifact"]["status"] == 404
              and json.loads(bytes.fromhex(beta["entry"]["body_hex"])) == {"detail": dict(code="not_found", slug=slug)}
              and json.loads(bytes.fromhex(beta["artifact"]["body_hex"])) == {"detail": dict(code="artifact_not_found", name=name)}
              and case["ownership_state"]["before"] == case["ownership_state"]["after"], "no cross-org content or read effects")
    else:
        raise ValueError("unknown J1 variant")


def validate_j2(observations: dict, prefix: dict, source: Path, variant: str) -> None:
    """Independently own the full post-J1 skill lifecycle and executable suffix."""
    from collections import Counter

    def check(ok: bool, label: str) -> None:
        if not ok:
            raise ValueError("J2 content: " + label)

    case = observations["j2"]
    creator, reader = case["creator"], case["reader"]
    check(prefix and observations["starts"] == prefix["starts"] + [creator, reader]
          and observations["commands"] == prefix["commands"]
          and observations["thread_commands"] == prefix["thread_commands"]
          and observations["e07_commands"] == prefix["e07_commands"], "exact J1 prefix plus two J2 sessions")
    check(creator["org"] == reader["org"] == "alpha" and creator["agent"] == reader["agent"] == "case_manager"
          and creator["session"] != reader["session"] and creator["task"] != reader["task"], "fresh genuine task/session")
    commands = observations["provider_commands"][len(prefix["provider_commands"]):]
    check(observations["provider_commands"][:len(prefix["provider_commands"])] == prefix["provider_commands"]
          and [r["action"] for r in commands] == ["j2-create", "j2-final", "j2-read-final"], "closed three CLI suffix")
    attempts = observations["provider_attempts"][len(prefix["provider_attempts"]):]
    check(observations["provider_attempts"][:len(prefix["provider_attempts"])] == prefix["provider_attempts"]
          and len(attempts) == 3 and all(a["provider"] == start
              and a["command_index"] == len(prefix["provider_commands"]) + i
              and a["instruction"]["action"] == command["action"]
              for i, (a, command, start) in enumerate(zip(attempts, commands, (creator, creator, reader)))),
          "every J2 attempt accounted")
    manifest = next(d["executable_manifest"] for d in observations["durable"] if "executable_manifest" in d)
    raw, old_raw = observations["witness_data"].encode(), prefix["witness_data"].encode()
    check(raw.startswith(old_raw) and raw.endswith(b"\n") and len(raw) == observations["witness_bytes"]
          and hashlib.sha256(raw).hexdigest() == observations["witness_sha256"]
          and observations["witness_incomplete_line"] is False, "complete unchanged witness prefix")
    suffix = [json.loads(line) for line in raw[len(old_raw):].splitlines()]
    check(Counter(w["kind"] for w in suffix) == {"stub": 2, "callback": 3}
          and all(w["source_sha"] == manifest["revision"] for w in suffix), "entire executable suffix accounted")
    check(all(w["provider"] == "claude" and w["stub_sha256"] == manifest["stubs"]["claude"]["sha256"]
              for w in suffix if w["kind"] == "stub"), "real registered providers")
    for command, start in zip(commands, (creator, creator, reader)):
        check(command["exit"] == 0 and command["timed_out"] is False
              and command["child_parent"] == start["pid"] and command["child_start"] is not None
              and command["provider"] == {k: start[k] for k in ("task", "session", "agent", "org", "pid")}
              and command["python"] == manifest["python"] and command["source_sha"] == manifest["revision"]
              and command["callback_sha256"] == manifest["callback_sha256"]
              and case["entered"] <= command["entered"] <= command["finished"] < command["execution_deadline"],
              "real provider child/source/exit/deadline")
        check(len([w for w in suffix if w["kind"] == "callback" and w["pid"] == command["child_pid"]
                   and w["ppid"] == start["pid"] and w["argv_sha256"] == hashlib.sha256(json.dumps(command["argv"][1:]).encode()).hexdigest()
                   and w["cli_sha256"] == hashlib.sha256((source / "cli/main.py").read_bytes()).hexdigest()]) == 1,
              "independent actual CLI witness")
    slug = "e2e-j2-marker"
    marker = "E2E-J2-SKILL-MARKER-alpha-2026"
    text = "---\nname: e2e-j2-marker\ndescription: Read the journey marker when asked about this custom guidance.\n---\n\nE2E-J2-SKILL-MARKER-alpha-2026\n"
    skill = case["skill"]
    for command, start, key, summary in ((commands[1], creator, "creator_completion", "J2 custom skill created"),
                                        (commands[2], reader, "reader_completion", "J2 skill marker: " + marker)):
        payload = dict(task_id=start["task"], session_id=start["session"], agent="case_manager", status="completed",
            confidence=90, summary=summary, decision=dict(action="done", summary=summary))
        payload_raw = json.dumps(payload, sort_keys=True).encode()
        path = str(Path(manifest["root"]) / "coord" / (hashlib.sha256(payload_raw).hexdigest() + ".json"))
        task, = case[key]["tasks"]
        result, = case[key]["results"]
        check(command["payload"] == payload and command["argv"] == [manifest["callback"], "report-completion", "--org", "alpha", "--from-file", path]
              and task["status"] == "completed" and task["id"] == result["task_id"] == start["task"]
              and task["current_session_id"] == result["session_id"] == start["session"]
              and result["agent"] == "case_manager" and result["output_summary"] == summary,
              "original SID actual callback and persisted outcome")
    if variant == "J2.agent-cli-create":
        check(commands[0]["argv"] == [manifest["callback"], "skills", "create", "--from-file",
              str(source / "e2e/fixtures/j2-skill.json"), "--session-id", creator["session"], "--org", "alpha"], "supported B2 create argv")
        wire, = [r for r in commands[0]["wire"] if r["method"] == "POST"]
        check(wire["path"] == f"/api/v1/orgs/alpha/skills/agent?session_id={creator['session']}"
              and wire["status"] == 201 and wire["dropped"] is False, "real session create HTTP201")
        response = wire["response"]
        check(response["provenance"]["task_id"] == creator["task"]
              and response["provenance"]["session_id"] == creator["session"]
              and response["provenance"]["agent_name"] == "case_manager"
              and response["provenance"]["verified_org"] == "alpha"
              and response["provenance"]["task_brief_digest"]
              and response["version"]["validation_state"] == "valid"
              and response["skill"]["id"] == skill["id"] and skill["slug"] == skill["name"] == slug
              and "validation_state: valid\n" in commands[0]["stdout"], "server-verified B2 identity/provenance/validation")
    elif variant == "J2.hidden-before-eligibility":
        check(case["hidden"]["visible"] is False and case["hidden"]["hidden_reason"] == "no_eligibility_policy"
              and all(not f["exists"] and f["text"] is None for f in commands[0]["workspace_skill"] + commands[1]["workspace_skill"] + case["hidden_files"])
              and case["initial_policy"]["rules"] == [], "default hidden and absent in agent workspace")
    elif variant == "J2.nonfounder-eligibility":
        check(len(case["denials"]) == 2 and all(d["response"]["status"] == 401
              and d["response"]["body"] == {"detail": detail} and d["before"] == d["after"]
              for d, detail in zip(case["denials"], ("missing bearer token", "bad token"))), "exact unauthorized PUTs leave both orgs unchanged")
    elif variant == "J2.founder-eligibility":
        rule = dict(scope_type="agent", scope_target="case_manager", effect="allow")
        check(case["put"]["status"] == 200 and case["put"]["if_match"] == str(case["initial_policy"]["revision"])
              and case["put"]["rules"] == [rule] and case["put"]["body"]["newly_visible"] == ["case_manager"]
              and [{k:r[k] for k in rule} for r in case["policy"]["rules"]] == [rule]
              and case["visible"] == dict(visible=True, hidden_reason="agent_allow", winning_rule=rule)
              and case["other_agent"]["visible"] is False and case["detail"]["id"] == skill["id"]
              and case["detail"]["slug"] == case["detail"]["name"] == slug
              and case["detail"]["origin_kind"] == "agent" and case["detail"]["origin_agent"] == "case_manager", "founder policy/current public detail/explain")
    elif variant == "J2.next-session-marker":
        files = commands[2]["workspace_skill"]
        check(files == case["materialized_files"] and len(files) == 2
              and all(f["exists"] and f["text"] == text for f in files)
              and [f["path"] for f in files] == [str(Path(manifest["root"]) / "runtime/orgs/alpha/workspaces/case_manager" / root / "skills" / slug / "SKILL.md") for root in (".agents", ".claude")]
              and files[0]["target"] == files[1]["target"]
              and Path(files[0]["target"]).read_text() == text
              and commands[2]["payload"]["summary"] == "J2 skill marker: " + marker,
              "fresh agent reads both canonical skill links and persists exact marker")
    elif variant == "J2.browser-skill":
        check(case["browser"] == dict(name=slug, skill_id=skill["id"]), "actual founder Skills card exact name/identity")
    else:
        raise ValueError("unknown J2 variant")
