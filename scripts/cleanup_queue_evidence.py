"""Private child of the HostCleanupRecoveryTests discovery cases only."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, closing, contextmanager, ExitStack
import logging
import os
from pathlib import Path
import sqlite3
import stat
import sys
import subprocess
from types import SimpleNamespace
import time
import traceback
from unittest.mock import patch

from runtime.daemon import thread_runner
from runtime.daemon.app import _attach_thread_queue_wiring
from runtime.daemon.dispatcher import Dispatcher
from runtime.infrastructure.host_cleanup_store import HostCleanupError
from runtime.platform.enforcement_policy import enforcement_policy_for
from runtime.platform.process_census import ProcessObservation
from runtime.orchestrator.executors import ExecutorResult
from runtime.orchestrator.host_supervisor import AdmissionRequest
from runtime.orchestrator.task_scratch import observe_task_scratch_manifest
from runtime.orchestrator.workspace_adapters import write_canonical_instruction_pair
from runtime.org_secrets.keyring import OSKeyring
from runtime.platform.macos_process_group import MacOSProcessGroupBackend
from runtime.platform.session_backend import CapabilityReport, LaunchSpec
from scripts.test_agent_retirement import fixture, PREFIX


def trace(*facts):
    print(round(time.monotonic(), 3), *facts, flush=True)


async def until(predicate, workers=()):
    async with asyncio.timeout(10):
        while not predicate():
            assert not any(worker.done() for worker in workers)
            await asyncio.sleep(.02)


async def post(client, path, **payload):
    response = await client.post(PREFIX + path, json=payload)
    if response.status_code != 200:
        trace("POST refused", path.split("/")[1], response.status_code)
        raise AssertionError
    return response.json()


class Pair:
    """One real submission and conversation, never resubmitted."""

    def __init__(self, org, client, cycle):
        self.org, self.client = org, client
        self.loop = asyncio.get_running_loop()
        self.futures = []
        self.db = Path(org.db.db_path).resolve()
        assert self.db.is_relative_to(Path.cwd())
        self.brief = f"Private task {cycle}"
        self.summary = f"Completed private task {cycle}"
        self.input = f"Private question {cycle}"
        self.reply = f"Private response {cycle}"
        self.sids = {}
        self.sent = []
        self.failures = []
        self.leases = {}

    @contextmanager
    def committed(self):
        with closing(sqlite3.connect(self.db.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            yield db

    async def submit(self, state):
        task = await post(self.client, "/tasks", owner="other", brief=self.brief)
        assert task["assigned_agent"] == "other"
        self.task = task["task_id"]
        self.item = state.queue._queue.get_nowait()  # tracked _get records dequeue
        assert self.item[:2] == ("alpha", self.task)
        await self.compose()

    async def compose(self):
        thread = await post(self.client, "/threads", subject=self.input, body_markdown=self.input,
                            recipients=["worker"])
        assert thread["pending_replies"] == ["worker"]
        self.thread = thread["thread_id"]
        assert self.org.thread_queue.size == 1
        self.job = await self.org.thread_queue.get()
        assert self.job.org_slug == "alpha"
        with self.committed() as db:
            [(self.seq,)] = db.execute("SELECT seq FROM thread_messages WHERE thread_id=? "
                "AND speaker='founder' AND body_markdown=?", (self.thread, self.input))
            [(self.row,)] = db.execute("SELECT id FROM thread_invocations WHERE thread_id=?", (self.thread,))
        self.pending()

    def pending(self, sid=None):
        # Read the same committed row and both slots together. A successful
        # reply route alone does not prove a claim ever took place.
        with self.committed() as db:
            [(row, agent, token, trigger, purpose, status, started, session)] = db.execute(
                "SELECT id,agent_name,invocation_token,triggering_seq,purpose,status,started_at,session_id "
                "FROM thread_invocations WHERE thread_id=?", (self.thread,))
            assert (row, agent, token, trigger, purpose, status) == (
                self.row, "worker", self.job.invocation_token, self.seq, "reply", "pending")
            [(ack, required, queued, running, low, high)] = db.execute(
                "SELECT acknowledged_through_seq,required_through_seq,queued_invocation_token,"
                "running_invocation_token,running_from_seq,running_through_seq "
                "FROM thread_reply_delivery_state WHERE thread_id=? AND agent_name='worker'", (self.thread,))
            assert ack + 1 == required == trigger
            if sid is None:
                assert started is None and queued == token and running is low is high is None
                assert not db.execute("SELECT 1 FROM task_results WHERE task_id=?", (self.task,)).fetchall()
                assert db.execute("SELECT seq FROM thread_messages WHERE thread_id=?",
                                  (self.thread,)).fetchall() == [(trigger,)]
            else:
                assert started and session == sid and queued is None
                if running != token or low != trigger or high != trigger:
                    trace("committed range mismatch before reply", self.sent.count("thread"))
                    raise AssertionError

    async def consume_thread(self, state):
        queue = self.org.thread_queue
        try:
            await thread_runner.run_invocation(org_state=self.org, invocation_token=self.job.invocation_token,
                settings=state.settings, host_supervisor=state.host_supervisor)
        except BaseException:
            queue.release_once(self.job)
            raise
        queue.acknowledge_once(self.job)

    def executor(self, provider, *args):
        assert provider == "claude"
        return self

    def build_launch_spec(self, *, workspace, **kwargs):
        assert Path(workspace).resolve().parent == self.org.root / "workspaces"
        return LaunchSpec((os.environ["HAPPYRANCH_CLAUDE_CLI_PATH"],), cwd=str(workspace))

    def run(self, **kwargs):
        try:
            return self.provider(**kwargs)
        except BaseException as exc:
            self.failures.append(exc)
            raise

    def provider(self, *, running, session_id, prompt, workspace, **kwargs):
        kind = running.invocation_kind
        assert kind in ("task", "thread") and kind not in self.sids and session_id
        request, lease = self.leases[kind]
        assert lease.ctx.running() is running and running.request_id == request.logical_id
        assert running.root_pid > 0 and running.start_identity and running.process.poll() is None
        if self.linux:
            bound = lease.ctx._cleanup_record
            assert bound.phase == "bound" and self.store.read(bound.record_id) == bound
            assert bound.unit == running.token and bound.target.original_processes[0].pid == running.root_pid
            assert bound.target.original_processes[0].start_identity == running.start_identity
            assert bound.owner.session_id == session_id and bound.owner.database == str(self.db)
            assert (bound.owner.org, bound.owner.agent_id) == ("alpha", request.agent_id)
            if kind == "thread":
                assert (bound.owner.thread_id, bound.owner.invocation_id) == (self.thread, self.row)
            else:
                assert bound.owner.thread_id is None
        else:
            assert os.getpgid(running.root_pid) == running.root_pid
        assert self.backend._census.start_identity(running.root_pid) == running.start_identity
        if kind == "thread":
            attempt = request.move_reservation.state.attempts[-1]
            assert attempt.launched
            if self.linux:
                assert bound.owner.attempt_id == attempt.attempt_id
        self.sids[kind] = session_id
        if kind == "task":
            from runtime.orchestrator.task_pause import current_invocation
            invocation = current_invocation()
            assert invocation.launch_observed
            if self.linux:
                assert bound.owner.attempt_id == invocation.refusal_attempt_id
            assert self.task in prompt and self.brief in prompt and session_id in prompt
            assert self.org.sessions.get_active(self.task, "other") == session_id
            assert self.org.sessions.get_pid(self.task, "other") == running.root_pid
            assert (Path(workspace)/".happyranch"/"task-tmp"/self.task).is_dir()
            assert observe_task_scratch_manifest(workspace=workspace, task_id=self.task)["status"] == "ok"
            with self.committed() as db:
                assert db.execute("SELECT status,current_session_id FROM tasks WHERE id=?",
                    (self.task,)).fetchall() == [("in_progress", session_id)]
            action = post(self.client, f"/tasks/{self.task}/completion", session_id=session_id,
                agent="other", status="completed", confidence=80, output_summary=self.summary,
                decision={"action": "done", "summary": self.summary})
        else:
            assert self.job.invocation_token in prompt and self.input in prompt
            self.pending(session_id)
            action = post(self.client, f"/threads/{self.thread}/reply", thread_id=self.thread,
                invocation_token=self.job.invocation_token, speaker="worker", body_markdown=self.reply,
                in_response_to_seq=self.seq)
        trace(kind, "bound start and committed claim", lease._lease_id)
        self.sent.append(kind)
        future = asyncio.run_coroutine_threadsafe(action, self.loop)
        self.futures.append(future)
        result = future.result(timeout=8)
        if kind == "thread":
            self.returned = result["thread_id"], result["seq"]
        return ExecutorResult(success=True, session_id=session_id, duration_seconds=0.0, returncode=0)

    def settled(self):
        assert sorted(self.sent) == ["task", "thread"]
        assert self.returned[0] == self.thread and self.returned[1] > self.seq
        with self.committed() as db:
            assert db.execute("SELECT t.status,r.session_id,r.agent,r.status,r.output_summary FROM tasks t "
                "JOIN task_results r ON t.id=r.task_id WHERE t.id=?", (self.task,)).fetchall() == [
                    ("completed", self.sids["task"], "other", "completed", self.summary)]
            assert db.execute("SELECT i.id,i.triggering_seq,i.status,i.session_id,m.thread_id,m.seq,"
                "m.speaker,m.body_markdown FROM thread_invocations i LEFT JOIN thread_messages m "
                "ON m.thread_id=i.thread_id AND m.seq=i.reply_message_seq WHERE i.thread_id=?",
                (self.thread,)).fetchall() == [(self.row, self.seq, "consumed", self.sids["thread"],
                                               *self.returned, "worker", self.reply)]
            assert db.execute("SELECT thread_id,seq,speaker,body_markdown FROM thread_messages "
                "WHERE thread_id=? ORDER BY seq", (self.thread,)).fetchall() == [
                    (self.thread, self.seq, "founder", self.input), (*self.returned, "worker", self.reply)]
            assert db.execute("SELECT acknowledged_through_seq,queued_invocation_token,running_invocation_token,"
                "running_from_seq,running_through_seq FROM thread_reply_delivery_state "
                "WHERE thread_id=? AND agent_name='worker'", (self.thread,)).fetchall() == [
                    (self.seq, None, None, None, None)]

    async def refusal(self, state, recovery):
        # Retain the failed write throughout the observation window. Do not
        # mistake absence of a provider result for proof of no launch.
        self.task = None
        store = recovery.store
        publish, refused = store.publish, []

        def fail_armed(record, **kwargs):
            if record.phase == "armed":
                refused.append(record)
                raise HostCleanupError("synthetic publication unavailable")
            publish(record, **kwargs)

        with patch.object(store, "publish", fail_armed), patch.object(
            thread_runner, "_build_executor_for_provider", self.executor), patch.object(
            recovery.backend, "launch", wraps=recovery.backend.launch) as launch:
            await self.compose()
            await self.consume_thread(state)
            assert refused and not launch.called and not self.sent and not self.sids
            record = refused[0]
            assert (record.owner.thread_id, record.owner.invocation_id) == (self.thread, self.row)
            assert store.read(record.record_id).phase == "preparing"
            assert not recovery.accountant.evaluate().admit
            assert recovery.accountant.cause_snapshot(record.record_id) is not None
            with self.committed() as db:
                assert db.execute("SELECT status,reply_message_seq FROM thread_invocations WHERE id=?",
                    (self.row,)).fetchall() == [("failed", None)]
            trace("arm refused, no launch, durable preparation and gate retained")

    @asynccontextmanager
    async def consumers(self, state, workers):
        workers.extend((asyncio.create_task(state.queue._consume(Dispatcher(state), self.item)),
                        asyncio.create_task(self.consume_thread(state))))
        try:
            yield
        finally:
            # Keep the private executor and all instrumentation installed
            # until both originals return, even after a failed assertion.
            if any(not worker.done() for worker in workers):
                await asyncio.to_thread(state.host_supervisor.shutdown)
            await asyncio.gather(*workers, return_exceptions=True)
            await asyncio.gather(*(asyncio.wrap_future(f) for f in self.futures), return_exceptions=True)
            workers.clear()

    async def exercise(self, state, recovery, workers, turns):
        controller = state.host_supervisor._admission
        self.backend, self.store = recovery.backend, recovery.store
        self.linux = self.backend.name == "linux-systemd-cgroup-v2"
        acquire = controller.acquire

        def grant(request, **kwargs):
            lease = acquire(request, **kwargs)
            if lease:
                self.leases[request.invocation_kind] = request, lease
            return lease

        baseline = controller.admitted_total()
        with patch.object(controller, "acquire", grant), patch.object(
            recovery, "arm", wraps=recovery.arm) as arm, patch.object(
            self.backend, "prepare", wraps=self.backend.prepare) as prepare, patch.object(
            self.backend, "launch", wraps=self.backend.launch) as launch, patch.object(
            self.org.orchestrator, "_build_executor", self.executor), patch.object(
            thread_runner, "_build_executor_for_provider", self.executor):
            await self.submit(state)
            async with self.consumers(state, workers):
                await until(lambda: controller.queue_depth() == 2, workers)
                entries = denied(controller, recovery, 2)
                assert {(e.request.org, e.request.invocation_kind, e.request.agent_id, e.request.logical_id)
                        for e in entries} == {("alpha", "task", "other", self.task),
                                              ("alpha", "thread", "worker", self.thread)}
                for _ in range(3):
                    sample = len(turns)
                    assert denied(controller, recovery, 2) == entries
                    self.pending()
                    assert not (arm.called or prepare.called or launch.called or self.sent or self.sids or self.leases)
                    assert controller.admitted_total() == baseline
                    await until(lambda: len(turns) > sample, workers)
                trace("both denied", [e.ticket for e in entries])
                recovery.store.home.chmod(0o755)
                done, pending = await asyncio.wait(workers, timeout=20)
                assert not pending
                for worker in done:
                    worker.result()
            if self.failures:
                raise self.failures[0]
            assert prepare.call_count == launch.call_count == 2
            assert arm.call_count == (2 if self.linux else 0)
            for index, entry in enumerate(entries, 1):
                request, lease = self.leases[entry.request.invocation_kind]
                assert request is entry.request and lease._lease_id == baseline + index
                assert lease._released and lease.ctx.receipt().quiescent
                assert lease.ctx.receipt().terminal_reason == "success"
                handle = lease.ctx.running()
                assert handle.process.poll() is not None
                if self.linux:
                    assert not recovery._live and not recovery._records and not recovery._unpublished
                    assert lease.ctx.receipt().cleanup_observation.quiescent
                else:
                    for stream in (handle.process.stdin, handle.process.stdout, handle.process.stderr):
                        stream.close()
                    assert not self.backend._group_members_alive(handle.root_pid)
            assert controller.released_total() == controller.admitted_total() == baseline + 2
            assert not controller.ownerships_snapshot() and not controller.queue_depth()
            assert not self.org.sessions.count_active() and not self.org.thread_queue.size
            assert not self.org._runner_tasks and not state.queue._queue.qsize()
            assert not list((recovery.store.home/"host-cleanup").iterdir())
            assert state.host_session_store.snapshot()["published_total"] == baseline + 2
            assert not self.org.thread_queue._published_once_tokens
            assert recovery.discovery_reason is None and recovery.accountant.evaluate().admit
            assert stat.S_IMODE((recovery.store.home/"host-cleanup").stat().st_mode) == 0o700


def denied(controller, recovery, count):
    with controller._cv:
        entries = tuple(controller._queue)
        assert len(entries) == len({e.ticket for e in entries}) == count and not controller._active
        for entry in entries:
            assert not entry.request.cancellation.cancelled
            assert entry.deadline is None or entry.deadline > time.monotonic()
            assert entry.stall_reason == "cleanup_discovery"
            assert recovery.accountant.evaluate(entry.request).reason == "cleanup_discovery"
        return entries


async def breadth(state, recovery, workers):
    controller = state.host_supervisor._admission

    def run(request):
        with controller.acquire(request, timeout=10) as lease:
            return lease._lease_id

    for i, kind in enumerate(("task", "thread") * 3):
        request = AdmissionRequest(org="alpha" if i < 3 else "beta",
            agent_id=("other", "worker", "keeper")[i % 3], logical_id=f"private-{i}",
            executor_profile="claude", invocation_kind=kind)
        workers.append(asyncio.create_task(asyncio.to_thread(run, request)))
        await until(lambda: controller.queue_depth() == i + 1, workers)
        assert denied(controller, recovery, i + 1)[-1].request is request
    entries = denied(controller, recovery, 6)
    await asyncio.sleep(.25)
    assert entries == denied(controller, recovery, 6)
    assert controller.admitted_total() == 0
    recovery.store.home.chmod(0o755)
    assert await asyncio.gather(*workers) == [1, 2, 3, 4, 5, 6]
    assert controller.released_total() == controller.admitted_total() == 6
    assert not controller.queue_depth() and not controller.ownerships_snapshot()
    assert recovery.accountant.evaluate().admit and recovery.discovery_reason is None
    trace("two orgs six original tickets granted in order and released")


@contextmanager
def linux_backend():
    """Drive native arming and finish, with only private scope and census I/O."""
    from scripts.test_thread_startup_release import HostCleanupObservationTests

    real_run = subprocess.run
    with HostCleanupObservationTests().native() as native, ExitStack() as stack:
        backend = native.backend
        backend._launched.clear()  # discard the observation helper's unstarted example
        scopes = {}
        groups = {}
        records = {}
        history = {}
        stack.enter_context(patch.object(backend, "probe", return_value=CapabilityReport(backend.name, "test")))
        stack.enter_context(patch.object(backend, "_start_exit_capture"))
        stack.enter_context(patch.object(backend, "_proc_cgroup", side_effect=groups.get))
        stack.enter_context(patch.object(backend._census, "start_identity",
            side_effect=lambda pid: native.processes[pid].start_identity))

        def command(argv, **kwargs):
            if argv[0] != backend._systemctl_bin:
                return real_run(argv, **kwargs)
            unit = argv[-1]
            if unit == backend._slice_name:
                load, active, sub, generation, group = "loaded", "active", "active", "b"*32, "/slice"
            elif unit in scopes:
                pid = scopes[unit]
                if "stop" in argv:
                    native.processes.pop(pid, None)
                load, generation, group = "loaded", f"{pid:032x}", groups[pid]
                active, sub = ("active", "running") if pid in native.processes else ("inactive", "dead")
            else:
                load, active, sub, generation, group = "not-found", "inactive", "dead", "", ""
            return SimpleNamespace(returncode=0, stderr="", stdout=(
                f"LoadState={load}\nActiveState={active}\nSubState={sub}\n"
                f"InvocationID={generation}\nControlGroup={group}\n"))

        def scope(unit, parent, argv, **kwargs):
            assert parent == backend._slice_name and unit not in scopes
            assert argv == (os.environ["HAPPYRANCH_CLAUDE_CLI_PATH"],)
            record = records[unit]
            assert record.phase == "armed" and native.store.read(record.record_id) == record
            assert history[unit] == ["preparing", "armed"]
            policy = enforcement_policy_for("thread" if record.owner.thread_id else "task")
            cg = native.root / "slice" / unit
            cg.mkdir()
            for name, value in (("memory.high", policy.memory_high_bytes), ("memory.max", policy.memory_max_bytes),
                                ("pids.max", policy.tasks_max), ("cgroup.procs", ""), ("cgroup.events", "populated 0")):
                (cg/name).write_text(str(value))
            pid = len(scopes) + 501
            scopes[unit] = pid
            groups[pid] = "/slice/" + unit
            native.processes[pid] = ProcessObservation(pid, 1, pid, str(pid), state="S")
            return SimpleNamespace(pid=pid, poll=lambda: None if pid in native.processes else 0)

        stack.enter_context(patch.object(subprocess, "run", command))
        stack.enter_context(patch.object(backend, "_systemd_run_scope", scope))

        def observe(store):
            native.store = store
            publish = store.publish

            def record(item, **kwargs):
                publish(item, **kwargs)
                assert store.read(item.record_id) == item
                records[item.reserved_unit] = item
                history.setdefault(item.reserved_unit, []).append(item.phase)

            stack.enter_context(patch.object(store, "publish", record))

        yield backend, observe
        assert not backend._launched and not native.processes
        assert len(scopes) == 4 and all(history[u] == ["preparing", "armed", "bound", "retiring"] for u in scopes)
        trace("four Linux arms, bindings, terminal publications and retirements")


async def scenario(root, backend, observe=None, *, six=False):
    with patch("runtime.platform.backend_factory.select_session_backend", return_value=backend), patch.object(
            OSKeyring, "read", return_value=b"x"*32):
        async with fixture(root, second_slug="beta" if six else None) as (org, client):
            state = client._transport.app.state.daemon
            recovery = state.host_cleanup_recovery
            supervisor = state.host_supervisor
            workers, pairs = [], []
            try:
                assert supervisor._backend is recovery.backend is backend and supervisor.probe().healthy
                assert org.orchestrator._host_supervisor is supervisor and org.orchestrator._org_secrets.ready()
                assert list(state.orgs) == (["alpha", "beta"] if six else ["alpha"])
                assert not state.broken_orgs
                for loaded in state.orgs.values():
                    loaded.workflow_authority.verify_admission_ready()
                    assert loaded.orchestrator._host_supervisor is supervisor
                if observe:
                    observe(recovery.store)
                assert supervisor._admission._cap > 0
                state.queue.bind_loop(asyncio.get_running_loop())
                await _attach_thread_queue_wiring(state, asyncio.get_running_loop())
                for agent in ("worker", "other"):
                    workspace = org.root / "workspaces" / agent
                    write_canonical_instruction_pair(workspace, "Private instructions.\n")
                turns = []
                turn = recovery.turn

                def observe_turn():
                    turn()
                    turns.append(time.monotonic())

                recovery.turn = observe_turn
                for cycle in range(2):
                    previous = len(turns)
                    recovery.store.home.chmod(0o775 if not cycle else 0o777)
                    if not cycle:
                        recovery.start()
                    await until(lambda: len(turns) >= previous + 2 and recovery._capture_task_boundaries is None)
                    view = supervisor.health_snapshot()["residue"]["cleanup_recovery"]
                    trace("empty queue", backend.name, cycle, view.get("discovery_reason"))
                    assert view["cause_count"] == 1 and view.get("discovery_reason") == "home_mode"
                    if not cycle:
                        assert not (recovery.store.home/"host-cleanup").exists()
                    assert supervisor._admission.queue_depth() == 0
                    if six:
                        await breadth(state, recovery, workers)
                        return
                    pair = Pair(org, client, cycle)
                    start = len(turns)
                    await pair.exercise(state, recovery, workers, turns)
                    assert len(turns) > start
                    pairs.append(pair)
                    for original in pairs:
                        original.settled()
                    trace("settled once, quiescent", len(pairs))
                if observe:
                    await Pair(org, client, "refusal").refusal(state, recovery)
            finally:
                state.queue.close_admission()
                await asyncio.to_thread(supervisor.shutdown)
                await asyncio.gather(*workers, return_exceptions=True)
                await state.queue.stop()
                await recovery.close()
                state.queue.assert_native_idle()
                assert recovery._task is None or recovery._task.done()
                assert not supervisor._admission.ownerships_snapshot()


def check():
    assert sys.flags.isolated and Path.home() == Path.cwd() and __debug__

    # Fail closed before spawning. Only the test guardian, capability probe,
    # and exact private finite sleep plan may execute.
    plans = []

    def audit(event, args):
        if event in {"socket.connect", "socket.bind", "socket.getaddrinfo", "os.system", "os.posix_spawn"}:
            plans.append("unexpected")
            raise AssertionError
        if event == "subprocess.Popen":
            executable, argv = args[:2]
            if list(argv) == ["/bin/sleep", "0.2"] and executable == argv[0]:
                plans.append("probe")
            elif list(argv) == [os.environ["HAPPYRANCH_CLAUDE_CLI_PATH"]] and executable == argv[0]:
                plans.append("provider")
            elif (executable == sys.executable and argv[1] == str(Path(__file__).with_name("org_fence_test_support.py"))
                  and argv[2] == "--watch"):
                plans.append("guardian")
            else:
                plans.append("unexpected")
                raise AssertionError
    sys.addaudithook(audit)

    warnings = []

    class Capture(logging.Handler):
        def emit(self, record):
            if record.name == "runtime.daemon.host_cleanup_recovery" and record.levelno == logging.WARNING:
                if "New tasks and replies" in record.getMessage():
                    warnings.append(time.monotonic())
                    trace("discovery warning", len(warnings))
    logging.getLogger().handlers[:] = [Capture()]
    try:
        case = sys.argv[2]
        root = Path.cwd() / case
        if case == "linux":
            with linux_backend() as (backend, observe):
                asyncio.run(scenario(root, backend, observe))
        else:
            assert case in ("posix", "breadth")
            asyncio.run(scenario(root, MacOSProcessGroupBackend(), six=case == "breadth"))
        assert "unexpected" not in plans
        assert plans.count("probe") == int(case != "linux")
        assert plans.count("provider") == (4 if case == "posix" else 0)
        assert len(warnings) == (1 if case == "breadth" else 2)
        trace("probe, provider and guardian counts", *(plans.count(k) for k in ("probe","provider","guardian")))
    except BaseException as exc:
        for frame in traceback.extract_tb(exc.__traceback__):
            trace(Path(frame.filename).name, frame.name, frame.lineno)
        trace(type(exc).__name__)
        sys.exit(1)
