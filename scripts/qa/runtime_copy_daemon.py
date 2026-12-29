#!/usr/bin/env python3
"""Private-only QA producer gates and an observation-only startup/smoke probe.

No product module is edited. These wrappers deliberately make this a controlled
smoke of a quarantined copy, not untouched-LIVE-session recovery evidence.
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib
import json
import os
from pathlib import Path
import re
import sys
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from runtime_copy import QaRefusal, install_cgroup_diagnostics, redacted_scope_blocks, require, write_json
from runtime_copy_companion import attest
from runtime_copy_integrity import Boot
from runtime_copy_recorder import LIMITS, Startup, Publication, native_sample

RUN = Path("/run/hr-qa")
STATE = None
STARTUP = Startup()
CGROUP_DIAGNOSTICS = []
ORG_STARTUP_DIAGNOSTICS = []
OBSERVATIONS = {"boot_seconds": None, "admission_open_seconds": None, "orgs_loaded": None,
                "orgs_held": None, "max_loop_gap_seconds": None,
                "thread_reply": "NOT RUN", "task_launch": "NOT RUN", "task_completion": "NOT EXERCISED"}
START = time.monotonic()


def loop_freeze_stacks(loop_thread: int) -> list[dict]:
    """Bounded source locations for the loop and possible native lock owners.

    Retain no thread IDs/names, locals, source lines or external file paths.
    The private runtime/logs can then stay private even after a failed check.
    """
    source = Path(__file__).resolve().parents[2]
    stacks = []
    frames = sys._current_frames()
    ordered = sorted(frames, key=lambda identity: identity != loop_thread)
    for identity in ordered[:32]:
        frame = frames[identity]
        locations = []
        for _ in range(64):
            if frame is None:
                break
            try:
                path = Path(frame.f_code.co_filename).relative_to(source).as_posix()
            except ValueError:
                path = ''
            if path.startswith('runtime/'):
                locations.append({'file': path, 'function': frame.f_code.co_name, 'line': frame.f_lineno})
            frame = frame.f_back
        if locations:
            stacks.append({'event_loop': identity == loop_thread, 'stack': locations})
    return stacks


def startup_failure_site(error: Exception) -> dict:
    """Original code locations only; never serialize exception text or cells.

    Org identity comes only from the known startup owners' slug binding. Other
    frame locals, SQL arguments and copied paths never enter the evidence.
    """
    source = Path(__file__).resolve().parents[2]
    record = {"org": None, "startup_step": "unavailable", "startup_site": None, "startup_stack": []}
    trace = error.__traceback__
    for _ in range(64):
        if trace is None:
            break
        frame = trace.tb_frame
        try:
            path = Path(frame.f_code.co_filename).relative_to(source).as_posix()
        except ValueError:
            path = ""
        function = frame.f_code.co_name
        if path.startswith("runtime/"):
            site = {"file": path, "function": function, "line": trace.tb_lineno}
            record["startup_stack"].append(site)
            record["startup_step"] = function
            record["startup_site"] = f"{path}:{trace.tb_lineno}"
            slug = None
            if (path, function) in {
                ("runtime/daemon/state.py", "from_runtime"),
                ("runtime/daemon/org_state.py", "load"),
                ("runtime/daemon/org_state.py", "_load_fenced"),
            }:
                slug = frame.f_locals.get("slug")
            elif (path, function) in {
                ("runtime/daemon/__main__.py", "_initialize_runnable_startup"),
                ("runtime/daemon/coding_startup_validation.py", "run"),
            }:
                org = frame.f_locals.get("org")
                if type(org).__module__ == "runtime.daemon.org_state" and type(org).__name__ == "OrgState":
                    slug = vars(org).get("slug")
            if type(slug) is str and re.fullmatch(r"[a-z0-9-]{1,40}", slug):
                record["org"] = slug
        trace = trace.tb_next
    return record


def qualified() -> dict:
    require(Path("/proc/1/comm").read_text().strip() == "bwrap", "qa_requires_bwrap")
    manifest = json.loads((RUN / "qualified.json").read_text())
    require(all(os.readlink("/proc/self/ns/" + key) != value for key, value in manifest["namespaces"].items()),
            "qa_requires_private_namespaces")
    require(not Path(f"/proc/{manifest['host_pid']}").exists(), "qa_host_pid_visible")
    require(os.environ.get("DBUS_SESSION_BUS_ADDRESS") == f"unix:path=/run/user/{os.getuid()}/bus",
            "qa_requires_private_bus")
    require(not os.environ.get("GH_TOKEN") and not os.environ.get("GITHUB_TOKEN"), "qa_host_credentials")
    manifest['binding'] = attest(manifest['challenge'], 'copy', manifest['scenario_phase'])
    return manifest


async def parked(*args: object, **kwargs: object) -> None:
    await asyncio.Event().wait()


async def jobs_disabled(*args: object, **kwargs: object) -> None:
    raise QaRefusal("runtime_copy_jobs_disabled")


def task_allowed(slug: str, task_id: str, manifest: dict) -> bool:
    if STATE is None or slug != manifest["org"]:
        return False
    org = STATE.orgs_snapshot().get(slug)
    task = org.db.get_task(task_id) if org is not None else None
    return task is not None and task.brief == manifest["nonce"] and task.assigned_agent == manifest["agent"]


def install_gates(manifest: dict) -> None:
    # Config knobs cover dreaming.enabled, working_hours.enabled and
    # workspace_cleanup.enabled only. There are no equivalent global switches
    # for these independently started loops or inherited startup publication.
    loops = {
        "dream_scheduler": ["dream_scheduler_loop"], "dream_queue": ["dream_worker_loop"],
        "work_hours_scheduler": ["work_hours_scheduler_loop"], "wake_queue": ["wake_worker_loop"],
        "schedule_scheduler": ["schedule_scheduler_loop"], "schedule_queue": ["schedule_worker_loop"],
        "workspace_cleanup_scheduler": ["workspace_cleanup_scheduler_loop"],
        "disk_sweeper": ["disk_sweeper_loop"], "job_recovery": ["job_recovery_loop"],
        "zombie_reaper": ["zombie_reaper_loop"], "exchange_reaper": ["exchange_reaper_loop"],
        "thread_breaker_scheduler": ["thread_breaker_scheduler_loop"],
        "shared_artifacts_scheduler": ["shared_artifacts_scheduler_loop"],
        "direct_connect_projection_sweep": ["direct_connect_projection_sweep_loop"],
    }
    for name, functions in loops.items():
        module = importlib.import_module("runtime.daemon." + name)
        for function in functions:
            require(callable(getattr(module, function)), "producer_interface_changed")
            setattr(module, function, parked)
    from runtime.daemon import jobs_runner
    jobs_runner.run_job = jobs_disabled
    jobs_runner.start_registered_job = jobs_disabled
    from runtime.daemon.routes import jobs
    jobs._spawn_job = jobs_disabled
    install_consumers(manifest)
    from runtime.daemon import thread_runner
    run_invocation = thread_runner.run_invocation

    async def filtered_thread(*, org_state, invocation_token: str, **kwargs: object) -> None:
        invocation = org_state.db.get_invocation_any_status(invocation_token)
        thread = org_state.db.get_thread(invocation.thread_id) if invocation is not None else None
        if (org_state.slug == manifest["org"] and invocation is not None and thread is not None
                and invocation.agent_name == manifest["agent"] and thread.subject == manifest["nonce"]):
            await run_invocation(org_state=org_state, invocation_token=invocation_token, **kwargs)

    thread_runner.run_invocation = filtered_thread


def install_consumers(manifest: dict) -> None:
    from runtime.daemon.org_integrity_monitor import OrgIntegrityMonitor
    OrgIntegrityMonitor.launch = lambda *args, **kwargs: None
    OrgIntegrityMonitor.run_pass = parked

    # Retain genuine queue publication/acknowledgement. Gate consumers before
    # preparation/launch rather than falsely acknowledging a dropped publish.
    from runtime.daemon.dispatcher import Dispatcher
    admission = Dispatcher.task_admission_allowed

    def filtered_admission(self, slug: str, task_id: str, metadata: dict | None = None, **kwargs: object) -> bool:
        return task_allowed(slug, task_id, manifest) and admission(self, slug, task_id, metadata, **kwargs)

    filtered_admission.original_code = admission.__code__
    Dispatcher.task_admission_allowed = filtered_admission
    from runtime.orchestrator.orchestrator import Orchestrator
    run_step = Orchestrator.run_step

    def filtered_run(self, task_id: str, metadata: dict | None = None, **kwargs: object) -> object:
        if task_allowed(self._slug, task_id, manifest):
            return run_step(self, task_id, metadata, **kwargs)
        return None

    filtered_run.original_code = run_step.__code__
    Orchestrator.run_step = filtered_run

def http(manifest: dict, route: str, body: dict | None = None) -> tuple[int, dict]:
    home = Path(manifest["live"])
    port = int((home / "daemon.port").read_text())
    token = (home / "daemon.token").read_text().strip()
    request = Request(f"http://127.0.0.1:{port}/api/v1/{route}",
                      data=json.dumps(body).encode() if body is not None else None,
                      headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=15) as response:
            return response.status, json.load(response)
    except HTTPError as error:
        return error.code, {}  # Never emit copied user data or credential context.


def observe_unfinished(manifest: dict, publication: Publication, db: object, task_id: str, deadline: float) -> None:
    path = RUN / (task_id + ".json")
    while True:
        candidate = publication.completed_pair
        now = time.monotonic()
        if now < deadline:
            publication.witness = candidate
        present = path.is_file()
        if present or now >= deadline:
            trace, claimed, handle = publication.snapshot(task_id)
            marker = {}
            if present:
                try:
                    value = json.loads(path.read_text())
                    if isinstance(value, dict):
                        marker = value
                except (OSError, ValueError):
                    pass
            task = db.get_task(task_id)
            sid = task.current_session_id if task is not None else None
            pid = marker.get('stub_pid')
            digest = marker.get('session_sha256')
            scope = marker.get('native_scope')
            valid = (type(pid) is int and 1 < pid <= 2**31 - 1 and type(scope) is bool and isinstance(digest, str)
                     and re.fullmatch('[a-f0-9]{64}', digest) is not None
                     and isinstance(marker.get('stub_start'), str) and marker['stub_start'].isdigit())
            task_match = marker.get('task_id') == task_id if present else None
            matched = hashlib.sha256(sid.encode()).hexdigest() == digest if sid and valid else None
            status = task.status.value if task is not None else None
            sample = OBSERVATIONS['unfinished_observation'] = dict(trace=trace, status=status,
                session_present=bool(sid) if task is not None else None, marker_present=present,
                marker_valid=valid if present else None, task_match=task_match, digest_match=matched, scope_flag=scope if valid else None,
                claim_match=claimed == sid if claimed and sid else None, timely=False)
            # A cutoff observation is diagnostic only, even if it completes with all facts.
            facts = native_sample(handle, marker if valid else {}, manifest,
                                  deadline if now < deadline else now + 1)
            sample.update(facts)
            ready = (trace['missing'] is None and trace['refusal'] is None and trace['joined']
                     and trace['steps'].get('receipt') and trace['steps'].get('publisher')
                     and task_match and sid and sid == claimed and status == "in_progress" and scope is True and matched)
            if ready and facts['live'] is False:
                raise ProcessLookupError()
            if (ready and facts.get('identity') and facts.get('live') and facts.get('membership')
                    and facts.get('generation') and all(facts.get(key) is True for key in LIMITS)
                    and time.monotonic() < deadline):
                # Preserve the original signal-zero check, only on the independently
                # bound member. A slow check cannot extend the response window.
                os.kill(pid, 0)
                require(time.monotonic() < deadline, "unfinished_session_not_observed")
                sample['timely'] = True
                OBSERVATIONS["unfinished_session"] = dict(task_id=task_id, stub_pid=pid,
                    session_sha256=digest, native_scope=True, status_before_crash="in_progress", started_in_copy=True)
                return
            if now >= deadline or time.monotonic() >= deadline:
                raise QaRefusal("unfinished_session_not_observed")
        time.sleep(min(.1, max(0, deadline - time.monotonic())))


def observe(manifest: dict) -> None:
    try:
        deadline = START + 150
        while OBSERVATIONS["boot_seconds"] is None and time.monotonic() < deadline:
            time.sleep(0.05)
        require(OBSERVATIONS["boot_seconds"] is not None and STATE is not None, "daemon_not_serving")
        orgs = STATE.orgs_snapshot()
        OBSERVATIONS["orgs_loaded"] = len(orgs)
        facts = STATE.admission_health_snapshot()
        require(facts is not None, "org_admission_observation_unavailable")
        OBSERVATIONS["orgs_held"] = len({key for key in (facts or {}).get("blocks", {}) if key.startswith("org_admission:")})
        allowed_causes = {"org_database_busy", "org_database_corrupt", "org_database_full", "org_database_interrupted",
            "org_database_io", "org_database_unavailable", "org_filesystem_unavailable", "org_load_refused",
            "org_startup_unavailable", "runtime_attachment_unavailable", "profile_org_unavailable",
            "profile_startup_unavailable", "startup_attachment_held", "runner_admission_closed",
            "profile_consumer_changed", "profile_consumer_unloaded", "profile_dependency_incoherent",
            "profile_operation_missing", "profile_operation_incoherent", "profile_operation_members_unknown",
            "profile_org_database_unavailable", "profile_org_filesystem_unavailable", "profile_org_refused"}
        causes = [block.get("cause") if block.get("cause") in allowed_causes else "unclassified_inherited_hold"
                  for key, block in facts["blocks"].items() if key.startswith("org_admission:")]
        OBSERVATIONS["held_org_reason"] = "; ".join(sorted(set(causes))) if causes else "none"
        OBSERVATIONS["startup_reads"] = list(STARTUP.records.values())
        OBSERVATIONS["startup_observer_incomplete"] = STARTUP.incomplete

        def held_sample(blocks: dict) -> list[dict]:
            # Snapshot each reader now, before a later refusal or audit update.
            holds = []
            for key, block in sorted(blocks.items()):
                if not key.startswith("org_admission:"):
                    continue
                slug = key.removeprefix("org_admission:")
                cause = block.get("cause")
                hold = {"org": slug,
                        "reason": cause if cause in allowed_causes else "unclassified_inherited_hold",
                        "startup_diagnostics": [record for record in ORG_STARTUP_DIAGNOSTICS
                                                if record["org"] == slug]}
                if reader := STARTUP.records.get(slug):
                    hold["reader"] = reader.copy()
                holds.append(hold)
            return holds

        OBSERVATIONS["held_orgs"] = held_sample(facts["blocks"])
        if STARTUP.boot:
            STARTUP.boot.sample(orgs, OBSERVATIONS["held_orgs"])
        OBSERVATIONS["held_org_startup_diagnostics"] = ORG_STARTUP_DIAGNOSTICS
        print(json.dumps({"private_held_org_observation": {"count": OBSERVATIONS["orgs_held"],
              "reason": OBSERVATIONS["held_org_reason"], "startup": ORG_STARTUP_DIAGNOSTICS}}), flush=True)
        OBSERVATIONS["smoke_org_nonheld"] = (manifest["org"] in orgs and
            "org_admission:" + manifest["org"] not in facts["blocks"])
        require(OBSERVATIONS["smoke_org_nonheld"], "smoke_org_held_or_unloaded")
        deadline = START + 60
        while time.monotonic() < deadline:
            facts = STATE.admission_health_snapshot()
            if facts is not None and not facts["host_blocked"]:
                OBSERVATIONS["admission_open_seconds"] = round(time.monotonic() - START, 6)
                break
            time.sleep(0.1)
        OBSERVATIONS["scope_blocks"] = {"admission_wait": redacted_scope_blocks(facts),
            "wait_timed_out": OBSERVATIONS["admission_open_seconds"] is None}
        require(any(item.get("phase") == "native_probe_before_smoke" and "levels" in item
                    for item in CGROUP_DIAGNOSTICS), "pre_smoke_cgroup_diagnostic_unavailable")
        OBSERVATIONS["cgroup_diagnostics_before_smoke"] = len(CGROUP_DIAGNOSTICS)
        validations = {slug: owner for slug, org in orgs.items()
                       if (owner := getattr(org.db, '_coding_startup_validation', None)) is not None}
        deadline = time.monotonic() + 65
        while (any(owner.task is None or not owner.task.done() for owner in validations.values())
               and time.monotonic() < deadline):
            time.sleep(.1)
        OBSERVATIONS["coding_startup_validation"] = [
            {"org": slug, "started_degraded": True, "reason": owner.reason,
             "validation_seconds": owner.seconds,
             "background_finished": owner.task is not None and owner.task.done()}
            for slug, owner in sorted(validations.items())]
        # A later invalid-data hold must not disappear behind the initial count.
        facts = STATE.admission_health_snapshot()
        require(facts is not None, "org_admission_observation_unavailable")
        after = STATE.orgs_snapshot()
        OBSERVATIONS["orgs_loaded_after_validation"] = len(after)
        OBSERVATIONS["orgs_held_after_validation"] = len(
            [key for key in facts["blocks"] if key.startswith("org_admission:")])
        OBSERVATIONS["held_orgs_after_validation"] = held_sample(facts["blocks"])
        if STARTUP.boot:
            STARTUP.boot.sample(after, OBSERVATIONS["held_orgs_after_validation"])
        prefix = "orgs/" + manifest["org"] + "/"
        if manifest.get("scenario_phase") == "unfinished":
            selected = orgs[manifest["org"]]
            publication = Publication(manifest, selected, STATE.queue)
            with publication.watch(task_allowed):
                status, task = http(manifest, prefix + "tasks", {"owner": manifest["agent"],
                    "brief": manifest["nonce"]})
                publication.witness = publication.completed_pair
                deadline = time.monotonic() + 40
                require(status == 200 and task.get("task_id"), "unfinished_task_create_failed")
                observe_unfinished(manifest, publication, selected.db, task["task_id"], deadline)
            return
        if manifest.get("scenario_phase") == "recovery":
            original = manifest["unfinished_session"]
            database = orgs[manifest["org"]].db
            deadline = time.monotonic() + 20
            while time.monotonic() < deadline:
                task = database.get_task(original["task_id"])
                audits = database.execute("SELECT count(*) FROM audit_log "
                    "WHERE task_id=? AND action='daemon_restart_failure'", (original["task_id"],)).fetchone()[0]
                session = task.current_session_id if task is not None else None
                if (task is not None and task.status.value == "failed" and session and audits == 1
                        and hashlib.sha256(session.encode()).hexdigest() == original["session_sha256"]):
                    OBSERVATIONS["unfinished_session_recovery"] = {"outcome": "PASS", "task_id": original["task_id"],
                        "same_session": True, "status_after_restart": "failed", "restart_failure_audits": audits,
                        "seconds": round(time.monotonic() - START, 6)}
                    break
                time.sleep(0.1)
            require("unfinished_session_recovery" in OBSERVATIONS, "unfinished_session_recovery_unobserved")
        status, thread = http(manifest, prefix + "threads", {"subject": manifest["nonce"],
            "recipients": [manifest["agent"]], "body_markdown": "Private synthetic reply smoke."})
        OBSERVATIONS["thread_submit_http"] = status
        thread_id = thread.get("thread_id")
        status, task = http(manifest, prefix + "tasks", {"owner": manifest["agent"], "brief": manifest["nonce"]})
        OBSERVATIONS["task_submit_http"] = status
        task_id = task.get("task_id")
        OBSERVATIONS["thread_reply"] = "FAIL"
        OBSERVATIONS["task_launch"] = "FAIL"
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline:
            if thread_id:
                status, detail = http(manifest, prefix + "threads/" + thread_id)
                messages = detail.get("messages", [])
                if any(item.get("body_markdown") == "Private synthetic QA reply." and
                       item.get("speaker") == manifest["agent"] for item in messages):
                    OBSERVATIONS["thread_reply"] = "PASS"
            if task_id and (RUN / (task_id + ".json")).exists():
                marker = json.loads((RUN / (task_id + ".json")).read_text())
                persisted = orgs[manifest["org"]].db.get_task(task_id)
                session = persisted.current_session_id if persisted is not None else None
                if (session and marker["session_sha256"] == hashlib.sha256(session.encode()).hexdigest()
                        and marker["native_scope"] and marker["stub_pid"] > 1):
                    OBSERVATIONS["task_launch"] = "PASS"
            if OBSERVATIONS["thread_reply"] == "PASS" and OBSERVATIONS["task_launch"] == "PASS":
                break
            time.sleep(0.2)
        OBSERVATIONS["historical_owner_fields_manually_rewritten"] = False
    except Exception as error:
        OBSERVATIONS["failure"] = str(error) if isinstance(error, QaRefusal) else type(error).__name__
    finally:
        OBSERVATIONS.setdefault("scope_blocks", {})["after_smoke"] = redacted_scope_blocks(
            STATE.admission_health_snapshot() if STATE is not None else None)
        OBSERVATIONS["cgroup_diagnostics"] = CGROUP_DIAGNOSTICS
        for phase, key in (("task", "task_launch_diagnostic"), ("light", "thread_reply_diagnostic")):
            matches = [item for item in CGROUP_DIAGNOSTICS if item.get("phase") == phase]
            if matches:
                OBSERVATIONS[key] = matches[-1]
        if STARTUP.boot:
            try:
                OBSERVATIONS['integrity_private'] = dict(identity=manifest['binding'], **STARTUP.boot.freeze())
            except Exception:
                OBSERVATIONS['integrity_private'] = None
        pending = RUN / "observations.pending"
        write_json(pending, OBSERVATIONS)
        pending.replace(RUN / "observations.json")


def main() -> int:
    global START
    manifest = qualified()
    manifest["producer_daemon_pid"] = os.getpid()
    write_json(RUN / "qualified.json", manifest)
    START = manifest["daemon_start_monotonic"]
    install_cgroup_diagnostics(CGROUP_DIAGNOSTICS)
    install_gates(manifest)
    from runtime.daemon import __main__ as daemon
    from runtime.daemon import state
    startup_reason = state._startup_failure_reason

    def observed_startup_reason(error: Exception) -> str:
        reason = startup_reason(error)
        record = {"category": reason, "exception_class": "other", **startup_failure_site(error)}
        for kind in ("OSError", "ValueError", "OrgConsistencyError", "ProfileCoordinatorError", "OperationalError"):
            if type(error).__name__ == kind:
                record["exception_class"] = kind
        allowed = {"profile_consumer_changed", "profile_consumer_unloaded", "profile_coordinator_unavailable",
                   "profile_dependency_incoherent", "profile_generation_stale", "profile_operation_missing",
                   "profile_operation_incoherent", "profile_operation_members_unknown"}
        record["detail_code"] = error.args[0] if error.args and isinstance(error.args[0], str) and error.args[0] in allowed else "unavailable"
        ORG_STARTUP_DIAGNOSTICS.append(record)
        # Fixed classifications only, even when normal logging must redact.
        print(json.dumps({"private_org_startup_hold": record}), flush=True)
        return reason

    state._startup_failure_reason = observed_startup_reason
    daemon._startup_failure_reason = observed_startup_reason
    build = daemon._build_state

    def capture_state(*args: object, **kwargs: object):
        global STATE
        STATE = build(*args, **kwargs)
        orgs = STATE.orgs_snapshot()
        pending = sum(bool(getattr(org, '_workflow_light_audit_pending', False)) for org in orgs.values())
        STARTUP.boot.built(STATE, manifest, orgs)
        print(f'private_integrity_org_load_complete pending={pending}', flush=True)
        return STATE

    daemon._build_state = capture_state
    from runtime.daemon.runtime_health import RuntimeHealthMonitor
    watch = RuntimeHealthMonitor.watch_loop
    serving = RuntimeHealthMonitor.serving
    sample = RuntimeHealthMonitor.sample

    def record_freeze(self) -> None:
        heartbeat = self._heartbeat_at
        stale = time.monotonic() - heartbeat if heartbeat is not None else 0
        # Capture before the acceptance boundary: the production heartbeat
        # and watchdog have different phases from the 50ms QA gap clock.
        # Waiting for a two-second-stale heartbeat can miss a borderline gap.
        if stale > 1:
            records = OBSERVATIONS.setdefault('loop_freeze_diagnostics', [])
            records.append({'stale_seconds': round(stale, 6),
                            'stacks': loop_freeze_stacks(self._loop_thread)})
            records.sort(key=lambda record: record['stale_seconds'], reverse=True)
            del records[8:]
        sample(self)

    def watch_loop(self, loop) -> None:
        watch(self, loop)
        last = time.monotonic()

        def beat() -> None:
            nonlocal last
            now = time.monotonic()
            OBSERVATIONS["max_loop_gap_seconds"] = round(max(OBSERVATIONS["max_loop_gap_seconds"] or 0, now - last), 6)
            last = now
            if not self._stop.is_set():
                loop.call_later(0.05, beat)

        loop.call_later(0.05, beat)

    def record_serving(self) -> None:
        serving(self)
        OBSERVATIONS["boot_seconds"] = round(time.monotonic() - START, 6)

    RuntimeHealthMonitor.watch_loop = watch_loop
    RuntimeHealthMonitor.serving = record_serving
    RuntimeHealthMonitor.sample = record_freeze
    threading.Thread(target=observe, args=(manifest,), daemon=True, name="private-qa-observer").start()
    STARTUP.boot = Boot(STARTUP)
    with STARTUP.watch():
        try:
            return daemon.main([])
        finally:
            if manifest.get('scenario_phase') == 'recovery':
                try:
                    sys.stdout.flush()
                    sys.stderr.flush()
                    write_json(RUN / 'shutdown.json', dict(identity=manifest['binding'], **STARTUP.boot.final()))
                except Exception:
                    pass  # Absent evidence refuses qualification. Preserve the original exit.


if __name__ == "__main__":
    raise SystemExit(main())
