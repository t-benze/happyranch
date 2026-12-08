"""Synthetic B03 launch venue. See docs/operations/qa-venues/isolated-runtime-copy.md.

No live-copy option. Runtime imports happen only after private environment setup.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
from contextlib import contextmanager
import functools
import hashlib
import http.client
import json
import os
from pathlib import Path
import shlex
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import time
from uuid import uuid4

SOURCE = Path(__file__).resolve().parents[2]
SCRIPT = Path(__file__).resolve()
MARKER = "happyranch-b03-synthetic@1"
BASE_ENV = {key: os.environ[key] for key in ("PATH", "LANG", "LC_ALL") if key in os.environ}
SCRATCH = Path(os.environ.get("B03_TASK_TMP", os.environ.get("TMPDIR", "/tmp"))).resolve()
SOCKET_DIR = os.environ.get("B03_SOCKET_DIR", "")


def emit(root: Path, event: str, **facts) -> None:
    row = json.dumps(dict(event=event, monotonic=time.monotonic(), **facts)) + "\n"
    fd = os.open(root / "events.jsonl", os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.write(fd, row.encode())
    finally:
        os.close(fd)


def private_environment(root: Path) -> dict[str, str]:
    # Allowlist, never inherit org secrets, provider credentials, live registries
    # or live keyring transport. No shell or network operation in the executor.
    return dict(BASE_ENV, HOME=str(root / "user"), TMPDIR=str(root / "tmp"),
                TMP=str(root / "tmp"), TEMP=str(root / "tmp"),
                HAPPYRANCH_DAEMON_HOME=str(root / "daemon"),
                HAPPYRANCH_DAEMON_BIND_HOST="127.0.0.1", HAPPYRANCH_DAEMON_PORT="0",
                DBUS_SESSION_BUS_ADDRESS="unix:path=" + str(root / "absent-keyring"),
                B03_ROOT=str(root), B03_TASK_TMP=str(SCRATCH), B03_SOCKET_DIR=SOCKET_DIR)


def confined(raw: str, *, existing: bool = True) -> Path:
    path = Path(raw).absolute()
    # Reject symlink ancestors as well as an aliased final component.
    if path != path.resolve() or path == SCRATCH or not path.is_relative_to(SCRATCH):
        raise ValueError("venue must be a new canonical child of task TMPDIR")
    if existing and (path / "venue.json").read_text().strip() != MARKER:
        raise ValueError("not this harness's synthetic venue")
    return path


def isolated_imports(root: Path) -> None:
    os.environ.clear()
    os.environ.update(private_environment(root))
    sys.path.insert(0, str(SOURCE))


def initialize(root: Path, *, hold_native: bool = False) -> None:
    root.mkdir(mode=0o700)  # exclusive; never adopt a caller's existing tree
    os.umask(0o077)
    for name in ("user", "tmp", "daemon", "bin"):
        (root / name).mkdir(mode=0o700)
    (root / "venue.json").write_text(MARKER + "\n")
    if hold_native:
        (root / "hold-native").touch()
    isolated_imports(root)
    import yaml
    from runtime.runtime import RuntimeDir
    from runtime.daemon.routes.orgs import _seed_skeleton
    from runtime.infrastructure.workflow_schema import initialize_fresh_org_database
    from runtime.orchestrator._paths import OrgPaths
    from runtime.orchestrator.org_config import initialize_fresh_reviewer_agents
    from runtime.infrastructure.audit_logger import AuditLogger
    from runtime.models import TaskRecord, TaskStatus

    runtime = RuntimeDir.init(root / "runtime")
    org = runtime.orgs_dir / "alpha"
    _seed_skeleton(org, from_example=SOURCE / "e2e/template")
    config = {"reviewer_agents": [], "large_thread_uploads_enabled": True,
              "private_thread_storage": {"limit_bytes": 20_000_000_000,
                  "warning_bytes": 19_000_000_000, "over_limit_policy": "refuse_all_new_files"},
              "private_thread_free_disk_floor_bytes": 10_000_000_000}
    (org / "org/config.yaml").write_text(yaml.safe_dump(config))
    db = initialize_fresh_org_database(org / "happyranch.db", expected_org_slug="alpha")
    try:
        initialize_fresh_reviewer_agents(OrgPaths(org), db)
        db.insert_task(TaskRecord(id="TASK-900000", brief="Synthetic unfinished audit fixture; no native owner",
                                  assigned_agent="case_worker", status=TaskStatus.IN_PROGRESS))
        db.update_task("TASK-900000", current_session_id="synthetic-unfinished")
        AuditLogger(db).log_session_start("TASK-900000", "case_worker", str(org / "workspaces/case_worker"),
                                         session_id="synthetic-unfinished", executor="claude")
    finally:
        db.close()
    from runtime.config import Settings
    from runtime.orchestrator.context_builder import ContextBuilder
    from runtime.orchestrator.prompt_loader import load_agent
    builder = ContextBuilder(Settings(), OrgPaths(org), slug="alpha")
    for agent in ("case_manager", "case_worker", "code_reviewer"):
        workspace = org / "workspaces" / agent
        workspace.mkdir(exist_ok=True)
        definition = load_agent(OrgPaths(org), agent)
        builder.ensure_workspace_ready(workspace, agent, definition.system_prompt)
        builder.create_agent_dirs(workspace, agent)
    wrapper = root / "bin/claude"
    wrapper.write_text("#!/bin/sh\nexec " + shlex.quote(sys.executable) + " " + shlex.quote(str(SCRIPT))
                       + " provider " + shlex.quote(str(root)) + ' "$@"\n')
    wrapper.chmod(0o700)
    (root / "daemon/executors.json").write_text(json.dumps({"claude": str(wrapper)}))
    (root / "daemon/runtimes.yaml").write_text(yaml.safe_dump(
        {"active": str(runtime.root), "registered": [str(runtime.root)]}))
    emit(root, "initialized", source_sha=subprocess.check_output(
        ["git", "rev-parse", "HEAD"], cwd=SOURCE, text=True).strip(),
         harness_sha256=hashlib.sha256(SCRIPT.read_bytes()).hexdigest(),
         unfinished="synthetic-unfinished", history_kind="audit-only; no original native journal")
    print("INITIALIZED synthetic-only", flush=True)


def observe(root: Path) -> None:
    """Wrap observations only: never replace return values, exceptions or gates."""
    from runtime.daemon.runtime_health import RuntimeHealthMonitor
    from runtime.daemon.state import DaemonState
    from runtime.daemon.queue import TaskQueue
    import runtime.daemon.__main__ as entry

    original_watch = RuntimeHealthMonitor.watch_loop
    def watch(monitor, loop):
        original_watch(monitor, loop)
        previous = loop.time()
        maximum = 0.0
        monitor._b03_gap = lambda: max(maximum, loop.time() - previous)
        def beat():
            nonlocal previous, maximum
            if monitor._stop.is_set():
                return
            now = loop.time()
            maximum = max(maximum, now - previous)
            previous = now
            if not monitor._stop.is_set():
                loop.call_later(0.05, beat)
            else:
                emit(root, "loop_gap", max_seconds=maximum, interval_seconds=0.05)
        loop.call_soon(beat)
    RuntimeHealthMonitor.watch_loop = watch

    def sync_wrapper(cls, name, label):
        original = getattr(cls, name)
        @functools.wraps(original)
        def wrapped(self, *args, **kwargs):
            if label == "health_stop" and hasattr(self, "_b03_gap") and not self._stop.is_set():
                emit(root, "loop_gap", max_seconds=self._b03_gap(), interval_seconds=0.05)
            emit(root, label + "_enter")
            value = original(self, *args, **kwargs)
            emit(root, label + "_return")
            return value
        setattr(cls, name, wrapped)

    def async_wrapper(cls, name, label):
        original = getattr(cls, name)
        @functools.wraps(original)
        async def wrapped(self, *args, **kwargs):
            emit(root, label + "_enter")
            value = await original(self, *args, **kwargs)
            emit(root, label + "_return")
            return value
        setattr(cls, name, wrapped)

    sync_wrapper(RuntimeHealthMonitor, "stop", "health_stop")
    sync_wrapper(DaemonState, "_stop_runner_admission", "admission_fence")
    for name, label in (("_drain_attachments", "attachment_drain"),
                        ("_drain_thread_releases", "thread_release_drain"), ("close_all", "close_all")):
        async_wrapper(DaemonState, name, label)
    async_wrapper(TaskQueue, "stop", "task_native_drain")
    build = entry._build_state
    def built(*args, **kwargs):
        state = build(*args, **kwargs)
        emit(root, "orgs_loaded", loaded=sorted(state.orgs_snapshot()), broken=state.broken_orgs,
             admission=state.admission_health_snapshot(), host=state.host_supervisor.health_snapshot())
        return state
    entry._build_state = built
    startup = entry._DiagnosticServer.startup
    async def started(server, *args, **kwargs):
        value = await startup(server, *args, **kwargs)
        emit(root, "server_startup_return", started=server.started)
        return value
    entry._DiagnosticServer.startup = started
    from runtime.infrastructure.thread_file_upload_service import ThreadFileUploads
    admission = ThreadFileUploads.admit_body
    @contextmanager
    def body_admitted(service, operation_id, *args, **kwargs):
        with admission(service, operation_id, *args, **kwargs) as body:
            emit(root, "upload_body_admitted", operation_id=operation_id, phase=kwargs["phase"])
            try:
                yield body
            finally:
                emit(root, "upload_body_leaving", operation_id=operation_id)
    ThreadFileUploads.admit_body = body_admitted

    # Content-free diagnosis of capacity refusals in this private venue. Keep
    # the original exception and observe the cursor while its caller holds the
    # DB lock; a later census can miss an incomplete inventory slice entirely.
    from runtime.infrastructure.thread_file_capacity import ThreadFileCapacity, UploadError
    begin_context = threading.local()
    totals = ThreadFileCapacity._idle_totals
    def idle_totals(capacity, conn, writers):
        try:
            return totals(capacity, conn, writers)
        except UploadError:
            facts = {}
            try:
                row = conn.execute("SELECT complete,cursor_json FROM thread_file_usage_v1 "
                                   "WHERE usage_id='@inventory'").fetchone()
                if row is not None:
                    cursor = json.loads(row[1])
                    facts = dict(complete=bool(row[0]), phase=cursor.get("phase"),
                                 epoch=cursor.get("epoch"), writers_match=cursor.get("writers") == writers)
            except Exception as exc:
                facts = dict(observation_error=type(exc).__name__)
            begin_context.usage_refusal = facts
            emit(root, "upload_usage_refused", operation_id=getattr(begin_context, "operation_id", None), **facts)
            raise
    ThreadFileCapacity._idle_totals = idle_totals
    preflight = ThreadFileCapacity.preflight
    def before_allocation(capacity, *args, **kwargs):
        try:
            return preflight(capacity, *args, **kwargs)
        except UploadError as exc:
            emit(root, "upload_begin_preflight_refused", operation_id=getattr(begin_context, "operation_id", None),
                 code=str(exc.code), usage=getattr(begin_context, "usage_refusal", None))
            raise
    ThreadFileCapacity.preflight = before_allocation
    begin = ThreadFileUploads.begin
    def begin_observed(service, operation_id, *args, **kwargs):
        begin_context.operation_id = operation_id
        begin_context.usage_refusal = None
        try:
            return begin(service, operation_id, *args, **kwargs)
        finally:
            begin_context.operation_id = None
            begin_context.usage_refusal = None
    ThreadFileUploads.begin = begin_observed


def serve(root: Path) -> int:
    isolated_imports(root)
    os.umask(0o077)
    observe(root)
    # The normal entrypoint retains lifetime locks, org fences, all recovery,
    # workers, native containment and normal bearer/proof checks.
    from runtime.daemon.__main__ import main
    emit(root, "daemon_enter", pid=os.getpid())
    try:
        code = main([])
    except SystemExit as exc:
        emit(root, "daemon_return", exit_code=exc.code)
        raise
    emit(root, "daemon_return", exit_code=code)
    return code


def provider(root: Path) -> int:
    if "--version" in sys.argv:
        print("b03-fixture 1.0")
        return 0
    # Fixed executable: ignores prompts, cannot execute commands/callbacks or
    # reach any network/provider. Real native supervision owns its termination.
    emit(root, "safe_executor_started", pid=os.getpid())
    if (root / "hold-native").exists():
        while True:
            signal.pause()
    time.sleep(0.2)
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False,
                      "result": "Synthetic launch fixture; no completion callback",
                      "session_id": "synthetic-" + str(uuid4())}), flush=True)
    emit(root, "safe_executor_returned", pid=os.getpid())
    return 0


def request(root: Path, method: str, path: str, body=None, *, authenticated: bool = True):
    port = int((root / "daemon/daemon.port").read_text())
    headers = {"Content-Type": "application/json"}
    if authenticated:
        headers["Authorization"] = "Bearer " + (root / "daemon/daemon.token").read_text().strip()
    if "/thread-file-operations/" in path:
        control = {"version": 1, "proof": {"kind": "founder"}}
        headers["X-HappyRanch-File-Proof"] = base64.urlsafe_b64encode(
            json.dumps(control).encode()).decode().rstrip("=")
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=3)
    try:
        conn.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
        response = conn.getresponse()
        raw = response.read(1_048_577)
        if len(raw) > 1_048_576:
            raise RuntimeError("control response exceeds capture bound")
        return response.status, json.loads(raw) if raw else None
    finally:
        conn.close()


def wait_for(root: Path, operation, seconds: float = 60):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            value = operation()
            if value:
                return value
        except (ConnectionError, OSError, ValueError):
            pass
        time.sleep(0.05)
    raise TimeoutError("venue observation deadline")


def census(root: Path) -> dict:
    db = root / "runtime/orgs/alpha/happyranch.db"
    with sqlite3.connect(db.as_uri() + "?mode=ro", uri=True, timeout=1) as conn:
        operations = conn.execute("SELECT operation_id,state,check_bytes,store_bytes,cleanup_state,"
                                  "reserved_bytes,create_intent FROM thread_file_operations_v1").fetchall()
        unfinished = conn.execute("SELECT id,status,current_session_id FROM tasks "
                                  "WHERE status IN ('pending','in_progress')").fetchall()
    # No-follow census; never follow a fixture symlink into another tree.
    names = []
    threads = root / "runtime/orgs/alpha/threads"
    for parent, directories, files in os.walk(threads, followlinks=False):
        directories[:] = [name for name in directories if not (Path(parent) / name).is_symlink()]
        for name in files:
            path = Path(parent) / name
            info = path.lstat()
            names.append(dict(path=str(path.relative_to(threads)), bytes=info.st_size,
                              device=info.st_dev, inode=info.st_ino, mode=info.st_mode))
    value = dict(operations=operations, unfinished_tasks=unfinished, thread_files=names)
    emit(root, "census", **value)
    return value


def exercise(root: Path, *, upload: bool = False) -> None:
    start = time.monotonic()
    wait_for(root, lambda: request(root, "GET", "/api/v1/health")[0] == 200)
    _, health = request(root, "GET", "/api/v1/health")
    emit(root, "health_observed", health=health)
    status, orgs = request(root, "GET", "/api/v1/orgs")
    if status != 200 or [row["slug"] for row in orgs["orgs"]] != ["alpha"] or orgs["broken"]:
        raise RuntimeError("synthetic org did not load")
    denied, _ = request(root, "GET", "/api/v1/orgs", authenticated=False)
    if denied != 401:
        raise RuntimeError("unauthenticated org request was not refused")
    status, task = request(root, "POST", "/api/v1/orgs/alpha/tasks",
                           {"owner": "case_manager", "brief": "B03 safe fixture; wait for shutdown"})
    emit(root, "producer_response", status=status, elapsed_seconds=time.monotonic() - start)
    if status not in (200, 201, 202):
        raise RuntimeError("safe task producer refused")
    # No product oracle/threshold assertion: record admission acceptance and real
    # executor launch separately. A task POST alone does not prove a launch.
    wait_for(root, lambda: any(json.loads(line)["event"] == "safe_executor_started"
                              for line in (root / "events.jsonl").read_text().splitlines()))
    status, thread = request(root, "POST", "/api/v1/orgs/alpha/threads",
                             {"subject": "B03 synthetic thread", "body_markdown": "Safe reply fixture",
                              "recipients": ["case_worker"]})
    if status not in (200, 201):
        raise RuntimeError("safe thread producer refused")
    thread_id = thread["thread_id"]
    # Read only our private fixture token; submit it through unchanged HTTP auth.
    with sqlite3.connect((root / "runtime/orgs/alpha/happyranch.db").as_uri() + "?mode=ro", uri=True) as db:
        token, speaker = db.execute("SELECT invocation_token,agent_name FROM thread_invocations "
                                   "WHERE thread_id=? AND status IN ('pending','running') ORDER BY id LIMIT 1",
                                   (thread_id,)).fetchone()
    status, _ = request(root, "POST", f"/api/v1/orgs/alpha/threads/{thread_id}/reply",
                         {"thread_id": thread_id, "speaker": speaker, "invocation_token": token,
                          "body_markdown": "Synthetic safe reply", "in_response_to_seq": 1})
    emit(root, "reply_response", status=status)
    if status != 200:
        raise RuntimeError("safe reply refused")
    if not (root / "hold-native").exists():
        wait_for(root, lambda: request(root, "GET", "/api/v1/health")[1]["host_sessions"]["admission"]["active"] == 0)
        emit(root, "finite_native_idle")
    if upload:
        inflight_upload(root)
    census(root)
    print("PRODUCER_ACCEPTED safe_executor_started reply_accepted", flush=True)


def inflight_upload(root: Path) -> None:
    """A partially transmitted authenticated chunk, not a successful upload."""
    op = str(uuid4())
    control = {"version": 1, "proof": {"kind": "founder"}}
    base = "/api/v1/orgs/alpha/thread-file-operations/" + op
    payload = dict(control, destination={"kind": "compose", "draft_id": str(uuid4()), "recipients": ["founder"]},
                   display_name="synthetic.bin", content_type="application/octet-stream", size_bytes=2_097_152)
    # Inventory is allowed to become naturally ready. Never clear a hold/prime it.
    status, _ = wait_for(root, lambda: (value if (value := request(root, "PUT", base, payload))[0] != 503 else None))
    emit(root, "upload_begin_response", status=status)
    if status not in (200, 201):
        raise RuntimeError("upload Begin refused")
    port = int((root / "daemon/daemon.port").read_text())
    proof = base64.urlsafe_b64encode(json.dumps(control).encode()).decode().rstrip("=")
    token = (root / "daemon/daemon.token").read_text().strip()
    with socket.create_connection(("127.0.0.1", port), timeout=10) as sock:
        head = (f"PUT {base}/check/0 HTTP/1.1\r\nHost: localhost\r\nAuthorization: Bearer {token}\r\n"
                f"X-HappyRanch-File-Proof: {proof}\r\nContent-Type: application/octet-stream\r\n"
                "Content-Length: 2097152\r\n\r\n")
        sock.sendall(head.encode() + b"x" * 65536)
        emit(root, "partial_check_body_sent", operation_id=op, sent_bytes=65536, declared_bytes=2097152)
        wait_for(root, lambda: any(row.get("event") == "upload_body_admitted" and row.get("operation_id") == op
                                  for line in (root / "events.jsonl").read_text().splitlines()
                                  for row in [json.loads(line)]), seconds=10)
        census(root)
        # Retain the original socket during TERM and Uvicorn's five-second HTTP
        # drain; this is a check-phase body, not a staged store/native write.
        stop(root)
        try:
            reply = sock.recv(4096)
            emit(root, "partial_check_socket_return", received_bytes=len(reply))
        except OSError:
            emit(root, "partial_check_socket_closed")


def stop(root: Path) -> None:
    # Use the private control socket, never trust/reuse a PID from a text file.
    with socket.socket(socket.AF_UNIX) as sock:
        sock.connect((root / "control-address").read_text())
        sock.sendall(b"TERM\n")
        if sock.recv(16) != b"OK\n":
            raise RuntimeError("shutdown controller refused")


def launch(root: Path, *, smoke: bool, upload: bool) -> int:
    control_dir = Path(SOCKET_DIR)
    if (not SOCKET_DIR or control_dir != control_dir.resolve() or not control_dir.is_dir()
            or control_dir.stat().st_mode & 0o077 or not str(control_dir).startswith("/tmp/hr-")):
        raise ValueError("control directory must be a short private /tmp/hr-* socket-only directory")
    address = control_dir / "control.sock"
    listener = socket.socket(socket.AF_UNIX)
    listener.bind(str(address))
    listener.listen(1)
    listener.settimeout(0.2)
    log = (root / "daemon.log").open("w")
    emit(root, "daemon_process_spawn")
    child = subprocess.Popen([sys.executable, str(SCRIPT), "serve", str(root)], cwd=SOURCE,
                             env=private_environment(root), stdout=log, stderr=subprocess.STDOUT)
    # Locator is synthetic metadata; requests resolve it without a long socket.
    (root / "control-address").write_text(str(address))
    done = threading.Event()
    def control():
        while not done.is_set():
            try:
                conn, _ = listener.accept()
            except socket.timeout:
                continue
            with conn:
                conn.settimeout(1)
                if conn.recv(16) == b"TERM\n" and child.poll() is None:
                    child.terminate()  # retained Popen is the exact original owner
                    conn.sendall(b"OK\n")
    thread = threading.Thread(target=control)
    thread.start()
    entered = time.monotonic()
    try:
        if smoke:
            exercise(root, upload=upload)
            if not upload:
                stop(root)
        code = child.wait(timeout=65 if smoke else None)
        emit(root, "supervisor_exit", exit_code=code, elapsed_seconds=time.monotonic() - entered)
        census(root)
        print(f"GRACEFUL_EXIT {code} elapsed_seconds={time.monotonic() - entered:.3f}", flush=True)
        return code
    finally:
        if child.poll() is None:
            child.terminate()
            child.wait(timeout=65)
        done.set()
        thread.join(timeout=2)
        listener.close()
        address.unlink()
        log.close()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("init", "serve", "provider", "launch", "exercise", "stop", "census", "smoke", "teardown"))
    parser.add_argument("directory")
    parser.add_argument("--upload-in-flight", action="store_true")
    parser.add_argument("--hold-native", action="store_true", help="Keep safe native executor unfinished; separate diagnostic")
    args, extra = parser.parse_known_args()  # provider gets adapter-owned argv
    if extra and args.command != "provider":
        parser.error("unexpected arguments")
    root = confined(args.directory, existing=args.command not in ("init", "smoke"))
    if args.command in ("init", "smoke"):
        initialize(root, hold_native=args.hold_native)
    if args.command == "init":
        return 0
    if args.command == "serve":
        return serve(root)
    if args.command == "provider":
        return provider(root)
    if args.command in ("launch", "smoke"):
        return launch(root, smoke=args.command == "smoke", upload=args.upload_in_flight)
    if args.command == "exercise":
        exercise(root, upload=args.upload_in_flight)
    elif args.command == "stop":
        stop(root)
    elif args.command == "census":
        print(json.dumps(census(root), indent=2))
    elif args.command == "teardown":
        # Teardown only after positive supervisor exit and private socket removal.
        events = [json.loads(line) for line in (root / "events.jsonl").read_text().splitlines()]
        if not any(row["event"] == "supervisor_exit" and row["exit_code"] == 0 for row in events):
            raise RuntimeError("no supervisor exit; preserve venue")
        if Path((root / "control-address").read_text()).exists():
            raise RuntimeError("control socket still present; preserve venue")
        shutil.rmtree(root)
        print("REMOVED synthetic venue")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
