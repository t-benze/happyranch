"""Real job terminal Pause checks in a synthetic org; Linux process venue."""
from __future__ import annotations

import asyncio
from contextlib import ExitStack, asynccontextmanager, nullcontext, redirect_stderr, redirect_stdout
from io import StringIO
import ctypes
import json
import os
from pathlib import Path
import signal
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx

from scripts.test_agent_retirement import PREFIX, fixture
from runtime.daemon import jobs_runner
from runtime.daemon.routes import jobs
from runtime.models import BlockKind, JobInterpreter, JobRecord, TaskRecord, TaskStatus


@unittest.skipUnless(sys.platform == "linux", "Executed Linux /proc and subreaper cleanup venue")
class JobPauseTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        # Test-only adoption allows finally to reap EVERY orphaned descendant.
        self.libc = ctypes.CDLL(None, use_errno=True)
        current = ctypes.c_int()
        self.assertEqual(self.libc.prctl(37, ctypes.byref(current), 0, 0, 0), 0)
        self.old_subreaper = current.value
        self.assertEqual(self.libc.prctl(36, 1, 0, 0, 0), 0)
        self.addCleanup(self.libc.prctl, 36, self.old_subreaper, 0, 0, 0)

    async def check_job(self, mode: str, *, failure: str | None = None, historical: bool = False,
                        darwin: str | None = None) -> None:
        child_pid = None
        runner_task = None
        release = asyncio.Event()
        observed = asyncio.Event()
        results = []
        original_spawn = jobs._spawn_job

        async def spawn_and_hold_terminal(**kwargs):
            try:
                result = await original_spawn(**kwargs)  # REAL run_job, wait, streams and registration
            except BaseException:
                observed.set()  # Surface runner failure immediately, without a timeout wait.
                raise
            results.append(result)
            observed.set()
            await release.wait()  # Pause wins before the REAL terminal writer.
            return result

        child_code = (
            "import os,json,time; "
            + ("os.setpgid(0,0); " if mode == "setpgid" else "")
            + "info=json.dumps(dict(pid=os.getpid(),pgid=os.getpgrp(),sid=os.getsid(0))); "
            + "open('pause-job-child.json','w').write(info); print(info,flush=True); time.sleep(60)"
        )
        script = "import subprocess,sys; subprocess.run([sys.executable,'-c','pass'],check=True); print('{}')\n" if mode == "empty" else (
            "import subprocess,sys\n"
            f"child=subprocess.Popen([sys.executable,'-c',{child_code!r}], stdin=subprocess.DEVNULL, "
            f"stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, start_new_session={mode == 'setsid'!r})\n"
            "print(child.stdout.readline().decode(),end='',flush=True)\n"
            "child.stdout.close()\n"
        )
        # These cases own OPTION A's pgid/sid observation, including Darwin.
        # Healthy Linux whole-scope closure is exercised by JobScopeTests.
        with tempfile.TemporaryDirectory() as temp, patch(
                'runtime.daemon.job_scope.prepare_job_scope', return_value=None):
            async with fixture(Path(temp) / "org") as (org, client):
                root_id, job_id = "TASK-901", "JOB-901"
                # Parked ordinary root; no task executor or provider is launched.
                org.db.insert_task(TaskRecord(id=root_id, brief="Synthetic job root",
                    assigned_agent="worker", team="retiring", status=TaskStatus.IN_PROGRESS,
                    block_kind=BlockKind.DELEGATED, current_session_id="sess-synthetic-job"))
                org.db.insert_job(JobRecord(id=job_id, task_id=root_id, agent_name="worker",
                    title="Synthetic process observation", rationale="Focused test", script_text=script,
                    interpreter=JobInterpreter.PYTHON3, created_at="2026-11-14T00:00:00+00:00"))
                registration = None
                try:
                    with patch.object(jobs, "_spawn_job", side_effect=spawn_and_hold_terminal):
                        launched = await jobs._run_job_core(org, job_id=job_id, cwd_override=None, timeout_override=None)
                        self.assertEqual(launched["status"], "running", launched)
                        registration = jobs_runner._RUNNER_TASKS[(org.db, job_id)]
                        runner_task = registration.task
                        await asyncio.wait_for(observed.wait(), timeout=10)
                        self.assertTrue(results, org.db.get_job(job_id))
                        descendant = json.loads(results[0].stdout_head)
                        child_pid = descendant.get("pid")
                        self.assertEqual(results[0].exit_code, 0, results[0].stderr_head)
                        self.assertIsNotNone(registration.process.returncode, "Leader must already be reaped")
                        original_pid = registration.process.pid
                        if child_pid is not None:
                            self.assertEqual(os.getpgid(child_pid), descendant["pgid"])
                            self.assertEqual(os.getsid(child_pid), descendant["sid"])
                            self.assertEqual(descendant["sid"] == original_pid, mode != "setsid")
                            self.assertEqual(descendant["pgid"] == original_pid, mode == "group")
                        paused = await client.post(f"{PREFIX}/tasks/{root_id}/pause", json={"expected_generation": 0})
                        self.assertEqual(paused.status_code, 200, paused.text)
                        self.assertEqual(org.db._task_pause_store.projection(root_id)["control_state"], "pausing")
                        if historical:
                            with org.db._task_pause_store.writer(root_id) as (_, row):
                                row["journal"]["entries"][0]["phase"] = "unknown"
                                org.db._task_pause_store.save_journal_uncommitted(row)
                        if failure == "missing_handle":
                            registration.original_group_session = None
                        fault = nullcontext()
                        if failure == "enumeration":
                            fault = patch.object(Path, "iterdir", side_effect=PermissionError("synthetic /proc refusal"))
                        elif failure == "eperm":
                            fault = patch.object(jobs_runner.os, "killpg", side_effect=PermissionError("synthetic EPERM"))
                        elif failure == "probe_exception":
                            fault = patch.object(jobs, "confirm_job_processes_empty", side_effect=RuntimeError("synthetic probe error"))
                        with fault, ExitStack() as native:
                            if darwin is not None:
                                def listpids(kind: int, typeinfo: int, pids: ctypes.Array, capacity: int) -> int:
                                    values = [os.getpid(), 1, 0]
                                    if darwin == "negative_pid":
                                        values.append(-1)
                                    elif darwin == "duplicate_zero":
                                        values.append(0)
                                    elif darwin == "missing_own_pid":
                                        values = [1, 0]
                                    for index, pid in enumerate(values):
                                        pids[index] = pid
                                    ctypes.set_errno(5 if darwin == "errno" else 0)
                                    return {
                                        "empty": 0, "negative_size": -1,
                                        "full_buffer": capacity, "truncated_buffer": capacity + 4,
                                        "unaligned_size": 11,
                                    }.get(darwin, len(values) * ctypes.sizeof(ctypes.c_int))

                                native.enter_context(patch.object(jobs_runner, "sys", SimpleNamespace(platform="darwin")))
                                native.enter_context(patch.object(ctypes, "CDLL",
                                    return_value=SimpleNamespace(proc_listpids=listpids)))
                                getsid = native.enter_context(patch.object(jobs_runner.os, "getsid", wraps=os.getsid))
                            release.set()
                            await asyncio.wait_for(asyncio.shield(runner_task), timeout=10)
                        terminal = org.db.get_job(job_id)
                        self.assertEqual(terminal.status.value, "completed")
                        self.assertEqual(terminal.exit_code, 0)
                        # Independent persisted control read drives the REAL pausing -> paused decision.
                        projection = org.db._task_pause_store.projection(root_id)
                        with org.db.coherent_read_view():
                            row = org.db._task_pause_store.row_uncommitted(root_id)
                        entries = [e for e in row["journal"]["entries"] if e["owner_identity"].get("job_id") == job_id]
                        closes = mode in {"empty", "setsid"} and failure is None and not historical
                        self.assertEqual(projection["control_state"], "paused" if closes else "pausing", projection)
                        self.assertEqual(projection["evidence_complete"], closes)
                        self.assertEqual([e["phase"] for e in entries], [] if closes else ["unknown"])
                        if darwin is not None:
                            self.assertNotIn(call(0), getsid.call_args_list)
                            if failure is None:
                                self.assertEqual(getsid.call_args_list, [call(os.getpid()), call(1)])
                        audits = org.db.execute("SELECT action,payload FROM audit_log WHERE task_id=? AND action IN "
                            "('job_run_completed','job_run_failed')", (root_id,)).fetchall()
                        self.assertEqual(len(audits), 1)
                        self.assertEqual(audits[0]["action"], "job_run_completed")
                        self.assertEqual(set(json.loads(audits[0]["payload"])), {"script_request_id", "exit_code", "duration_ms",
                            "stdout_bytes", "stderr_bytes", "truncated_stdout", "truncated_stderr"})
                finally:
                    release.set()
                    info_path = org.root / "workspaces" / "worker" / "pause-job-child.json"
                    if child_pid is None and info_path.exists():
                        child_pid = json.loads(info_path.read_text())["pid"]
                    if registration is not None and registration.process is not None:
                        proc = registration.process
                        if proc.returncode is None:
                            try:
                                os.killpg(proc.pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                            await proc.wait()
                    if child_pid is not None:
                        try:
                            os.kill(child_pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        os.waitpid(child_pid, 0)  # Adopted by this test, including setsid escapes.
                    if runner_task is not None:
                        if not runner_task.done():
                            runner_task.cancel()
                        await asyncio.gather(runner_task, return_exceptions=True)
                    await asyncio.sleep(0)  # Join registry done callback before fixture shutdown.

    async def test_all_exited_closes_entry_and_root_is_paused(self) -> None:
        await self.check_job("empty")

    async def test_darwin_kernel_pid_zero_closes_entry_and_root_is_paused(self) -> None:
        await self.check_job("empty", darwin="kernel_pid_zero")

    async def test_darwin_malformed_enumeration_stays_unknown(self) -> None:
        for response in ("negative_pid", "duplicate_zero", "full_buffer", "truncated_buffer",
                         "unaligned_size", "empty", "negative_size", "errno", "missing_own_pid"):
            with self.subTest(response=response):
                await self.check_job("empty", darwin=response, failure="darwin_response")

    async def test_live_descendant_in_original_group_stays_unknown(self) -> None:
        await self.check_job("group")

    async def test_setpgid_descendant_in_original_session_stays_unknown(self) -> None:
        await self.check_job("setpgid")

    async def test_unconfirmable_probe_stays_unknown(self) -> None:
        for failure in ("enumeration", "eperm", "probe_exception", "missing_handle"):
            with self.subTest(failure=failure):
                await self.check_job("empty", failure=failure)

    async def test_fallback_setsid_descendant_documents_option_a_blind_spot(self) -> None:
        await self.check_job("setsid")

    async def test_historical_unknown_is_not_retroactively_closed(self) -> None:
        await self.check_job("empty", historical=True)

    def bind(self, org, agent, number):
        task, sid = f"TASK-{number}", f"sess-test-{org.slug}-{number}"
        org.db.insert_task(TaskRecord(id=task, assigned_agent=agent, team=org.teams.team_for_agent(agent),
            brief="Stop caller", status=TaskStatus.IN_PROGRESS, current_session_id=sid))
        org.sessions.set_active(task, agent, sid, org_slug=org.slug)
        return dict(task_id=task, session_id=sid)

    async def stop(self, job, binding, expected, *, cli=None, bearer=False, code=None):
        """Count actual ASGI requests, including the CLI's own bearer and query."""
        from cli.main import main
        from runtime.runtime import port_file
        from scripts.test_agent_retirement import HEADERS

        path = f"{PREFIX}/jobs/{job}/stop"
        seen = []

        async def capture(response):
            request = response.request
            if request.method == "POST":
                seen.append(response)
                self.assertEqual(request.url.path, path)
                self.assertTrue(request.url.params.multi_items() == list(binding.items()))
                self.assertTrue(request.headers.get("authorization") ==
                                (HEADERS["Authorization"] if cli or bearer else None))

        loop = asyncio.get_running_loop()

        def forward(request):
            response = asyncio.run_coroutine_threadsafe(self.http.request(
                request.method, request.url.raw_path.decode(), headers=request.headers,
                content=request.content), loop).result(timeout=5)
            return httpx.Response(response.status_code, content=response.content, headers=response.headers)

        def invoke():
            args = ["happyranch", cli, "stop", job, "--org", "alpha"]
            for key, value in binding.items():
                args.extend(["--" + key.replace("_", "-"), value])
            output = StringIO()
            with (patch.object(sys, "argv", args), redirect_stdout(output), redirect_stderr(output),
                  patch.object(httpx.Client, "_transport_for_url", return_value=httpx.MockTransport(forward))):
                try:
                    main()
                except SystemExit as exc:
                    return exc.code, output.getvalue()
            return 0, output.getvalue()

        self.http.event_hooks["response"].append(capture)
        try:
            if cli:
                port_file().write_text("12345")
                status, text = await asyncio.to_thread(invoke)
                self.assertEqual(status, 2 if expected is None else int(expected != 200))
                self.assertEqual("Stop requested" in text, expected == 200)
                if expected == 200:
                    self.assertIn(job, text)
                if expected == 503:
                    self.assertIn("inspect", text)
            else:
                await self.http.post(path, params=binding, headers=HEADERS if bearer else {})
        finally:
            self.http.event_hooks["response"].remove(capture)
        self.assertEqual(len(seen), int(expected is not None))
        if seen:
            self.assertEqual(seen[0].status_code, expected)
            body = seen[0].json()
            if expected == 200:
                self.assertEqual(body, {"ok": True, "id": job})
            else:
                self.assertEqual(body["detail"]["code"], code or "session_mismatch")
                return body["detail"]

    async def heartbeat(self, marker):
        initial = marker.stat().st_size if marker.exists() else 0
        async with asyncio.timeout(5):
            while not marker.exists() or marker.stat().st_size <= initial:
                await asyncio.sleep(.01)

    async def launch(self, org, client, binding, label, *, founder=False, job_id=None):
        # Independent gates, installed TERM handler and bounded natural exit even on test failure.
        script = f"""import os, signal, time
from pathlib import Path
base = Path({label!r})
def stopped(*args):
    base.with_suffix('.term').touch()
    print('TERM', flush=True)
    raise SystemExit(17)
signal.signal(signal.SIGTERM, stopped)
base.with_suffix('.pid').write_text(str(os.getpid()))
print({label!r}, flush=True)
deadline = time.monotonic() + 45
with base.open('ab', buffering=0) as pulse:
    while not base.with_suffix('.exit').exists():
        if time.monotonic() >= deadline:
            raise SystemExit(99)
        pulse.write(b'.')
        time.sleep(.02)
"""
        if founder:
            org.db.insert_job(JobRecord(id=job_id, task_id=binding["task_id"], agent_name="worker",
                title=label, script_text=script, rationale="Legacy start", interpreter=JobInterpreter.PYTHON3,
                created_at="2026-01-01T00:00:00Z", max_runtime_seconds=50))
            result = await jobs._run_job_core(org, job_id=job_id, cwd_override=None, timeout_override=None)
        else:
            response = await client.post(f"/api/v1/orgs/{org.slug}/jobs/submit", json=dict(
                **binding, title=label, script=script, interpreter="python3", max_runtime_seconds=50))
            self.assertEqual(response.status_code, 201)
            result = response.json()
        job = result["id"]
        registration = jobs_runner._RUNNER_TASKS[org.db, job]
        marker = org.root / "workspaces" / org.db.get_job(job).agent_name / label
        self.running.append((registration, marker))
        self.assertEqual(result["status"], "running")
        await self.heartbeat(marker)
        pid = int(marker.with_suffix(".pid").read_text())
        leader = registration.process.pid
        self.assertEqual((os.getpgid(pid), os.getsid(pid)), (leader, leader))
        row = org.db.get_job(job)
        self.assertEqual(row.status, "running")
        self.assertEqual(row.reviewed_by, "founder" if founder else row.agent_name)
        starts = self.audits(org, "job_run_started" if founder else "job_auto_started", job)
        self.assertEqual([(task, actor) for task, actor, _ in starts], [(row.task_id, row.reviewed_by)])
        return row

    def audits(self, org, action, job=None):
        rows = org.db.execute("SELECT task_id,agent,payload FROM audit_log WHERE action=? ORDER BY id",
                              (action,)).fetchall()
        return [(t, a, json.loads(p)) for t, a, p in rows
                if job is None or json.loads(p).get("script_request_id") == job]

    async def join_job(self, registration, marker):
        await asyncio.wait_for(asyncio.shield(registration.task), 10)
        self.assertIsNotNone(registration.process.returncode)
        self.assertIsNone(registration.org_fence_fd)
        self.assertNotIn(registration.key, jobs_runner._RUNNER_TASKS)
        self.assertNotIn(registration.key, jobs_runner._INFLIGHT)
        self.assertFalse(Path("/proc", marker.with_suffix(".pid").read_text()).exists())

    async def check_stopped(self, org, original, actor, *, audit_lost=False, reason=None):
        registration, marker = next(pair for pair in self.running if pair[0].key == (org.db, original.id))
        await self.join_job(registration, marker)
        self.assertTrue(marker.with_suffix(".term").exists())
        row = org.db.get_job(original.id)
        for field in ("agent_name", "task_id", "started_at", "reviewed_at", "reviewed_by"):
            self.assertEqual(getattr(row, field), getattr(original, field))
        category = "founder" if actor == "founder" else "agent"
        self.assertEqual((row.status, row.reason, row.exit_code), ("failed", reason or category + "_stop", 17))
        self.assertIsNotNone(row.finished_at)
        self.assertGreaterEqual(row.duration_ms, 0)
        self.assertEqual(Path(row.stdout_path).read_text(), f"{marker.name}\nTERM\n")
        self.assertEqual(self.audits(org, "job_stopped"), [] if audit_lost else [
            (original.task_id, actor, dict(script_request_id=row.id, stopped_by=category))])
        self.assertEqual(self.audits(org, "job_run_failed"), [
            (original.task_id, original.reviewed_by, dict(script_request_id=row.id, reason=row.reason,
                                                         exit_code=row.exit_code, duration_ms=row.duration_ms))])
        if not audit_lost:
            actions = org.db.execute("SELECT action FROM audit_log WHERE action IN "
                                     "('job_stopped','job_run_failed') ORDER BY id").fetchall()
            self.assertEqual([r[0] for r in actions], ["job_stopped", "job_run_failed"])

    @asynccontextmanager
    async def stop_fixture(self, *, collision=False):
        from runtime.platform.passthrough_backend import PassthroughBackend
        with ExitStack() as stack:
            temp = Path(stack.enter_context(tempfile.TemporaryDirectory()))
            stack.enter_context(patch.dict(os.environ, HOME=str(temp)))
            backend = PassthroughBackend()
            backend.name = "synthetic-passthrough"
            stack.enter_context(patch("runtime.platform.backend_factory.select_session_backend", return_value=backend))
            stack.enter_context(patch("runtime.daemon.job_scope.prepare_job_scope", return_value=None))
            for registry in (jobs_runner._RUNNER_TASKS, jobs_runner._INFLIGHT, jobs_runner._KILL_REASON_OVERRIDE):
                self.assertFalse(registry)
                stack.enter_context(patch.dict(registry, clear=True))
            for name, value in (("_ORCH_RESOLVER", None), ("_RESUME_MAIN_LOOP", None), ("_JOBS_SHUTTING_DOWN", False)):
                stack.enter_context(patch.object(jobs_runner, name, value))
            self.running = []
            async with fixture(temp / "org", workers=("worker", "peer"),
                               second_slug="beta" if collision else None) as (org, client), httpx.AsyncClient(
                    transport=client._transport, base_url=client.base_url) as self.http:
                try:
                    yield org, client, client._transport.app.state.daemon
                finally:
                    await self.release_jobs()

    async def release_jobs(self):
        for _, marker in self.running:
            marker.with_suffix(".exit").touch()
        if self.running:
            await asyncio.wait_for(asyncio.gather(*(asyncio.shield(r.task) for r, _ in self.running),
                                                 return_exceptions=True), 55)
            for registration, marker in self.running:
                await self.join_job(registration, marker)

    async def test_manager_stop_delivery(self):
        for case, cli in (("parked", "jobs"), ("parked", None), ("active", "jobs"), ("active", None),
                          ("both", None), ("early", None), ("lost", None), ("audit loss", "scripts")):
            with self.subTest(case=case, cli=cli):
                await self.delivery(case, cli)

    async def delivery(self, case, cli):
        from runtime.daemon.__main__ import _initialize_runnable_startup
        from runtime.daemon.app import _attach_org_runtime_wiring, _attach_thread_queue_wiring
        from runtime.daemon.dispatcher import Dispatcher
        from runtime.daemon.job_recovery import JobRecovery
        from runtime.orchestrator.executors import ExecutorResult
        from runtime.platform.session_backend import LaunchSpec

        active = case == "active"
        parent = None if active and not cli else "TASK-810"
        task = "TASK-811"
        async with self.stop_fixture() as (org, client, state):
            db, queue, loop = org.db, state.queue, asyncio.get_running_loop()
            workspace = org.root / "workspaces/worker"
            (workspace / "AGENTS.md").write_text("Synthetic worker.\n")
            (workspace / "CLAUDE.md").symlink_to("AGENTS.md")
            marker = org.orchestrator._readiness_marker(workspace, "claude")
            _initialize_runnable_startup(state)
            if state.host_cleanup_recovery is not None:
                await asyncio.to_thread(state.host_cleanup_recovery.turn)
            self.assertIs(state.orgs["alpha"], org)
            _attach_org_runtime_wiring(state)
            queue.bind_loop(loop)
            await _attach_thread_queue_wiring(state, loop)
            jobs_runner.attach_jobs_resume_main_loop(loop, lambda slug: state.orgs[slug].orchestrator)
            dispatcher = Dispatcher(state)
            manager = self.bind(org, "manager", 812)
            if parent:
                db.insert_task(TaskRecord(id=parent, assigned_agent="manager", team="retiring",
                    status=TaskStatus.IN_PROGRESS, block_kind=BlockKind.DELEGATED, brief="Delegated parent"))
            db.insert_task(TaskRecord(id=task, assigned_agent="worker", team="retiring", brief="Job waiter",
                task_type="subtask" if parent else "task", parent_task_id=parent))
            prompts, pair, waits, receipts, notifications, drains, errors = [], [], [], [], [], [], []
            ready, proceed, progressed, finish = (asyncio.Event() for _ in range(4))

            async def turn(sid, prompt):
                try:
                    self.assertTrue(marker.is_file())  # Materialized by the ordinary pre-launch path.
                    self.assertTrue(org.sessions.get_active(task, "worker") == sid)
                    binding = dict(task_id=task, session_id=sid)
                    prompts.append((sid, prompt))
                    if len(prompts) == 1:
                        for label in ("selected", "sibling"):
                            pair.append(await self.launch(org, client, binding, label))
                        waits.extend(sorted(row.id for row in (pair if case == "both" else pair[:1])))
                        if not active:
                            response = await client.post(f"{PREFIX}/tasks/{task}/completion", json=dict(
                                agent="worker", session_id=sid, status="blocked", confidence=0,
                                output_summary="Waiting for job", waiting_on_job_ids=waits))
                            self.assertEqual(response.status_code, 200)
                            self.assertIsNone(org.sessions.get_active(task, "worker"))
                            self.assertEqual(db.get_task_results(task)[-1]["waiting_on_job_ids"], waits)
                        ready.set()
                        if active or case == "early":
                            await asyncio.wait_for(proceed.wait(), 25)
                        if not active:
                            return
                        response = await self.http.post(f"{PREFIX}/jobs/{waits[0]}/wait", params=binding)
                        self.assertEqual(response.status_code, 200)
                        self.assertFalse(response.json()["timed_out"])
                        self.assertEqual(response.json()["id"], waits[0])
                    self.assertEqual(prompt.count("=== BLOCKED-JOBS-RESULTS (system) ==="), int(not active))
                    if not active:
                        self.assertIn(f"You self-blocked on {', '.join(waits)}.", prompt)
                        if case != "both":
                            self.assertNotIn(pair[1].id, prompt.split("=== BLOCKED-JOBS-RESULTS")[1].split("======")[0])
                    for jid in waits:
                        response = await self.http.get(f"{PREFIX}/jobs/{jid}/receipt", params=binding)
                        self.assertEqual(response.status_code, 200)
                        receipt = response.json()
                        self.assertTrue(receipt["authentication"] == binding)
                        row = db.get_job(jid)
                        for field in ("id", "task_id", "agent_name", "status", "reason", "exit_code",
                                      "duration_ms", "finished_at"):
                            self.assertEqual(receipt["job"][field], getattr(row, field))
                        self.assertEqual(receipt["output"]["stdout"], Path(row.stdout_path).read_text())
                        self.assertEqual(receipt["output"]["stderr"], Path(row.stderr_path).read_text())
                        if not active:
                            details = f"{row.reason}, " if row.reason else ""
                            self.assertIn(f"  {jid}  {row.status.value} ({details}exit {row.exit_code})", prompt)
                        receipts.append(f"{jid} {receipt['job']['status']}")
                    response = await client.post(f"{PREFIX}/tasks/{task}/progress", json=dict(
                        agent="worker", session_id=sid, message=", ".join(receipts)))
                    self.assertEqual(response.status_code, 200)
                    progressed.set()
                    await asyncio.wait_for(finish.wait(), 25)
                    final = dict(agent="worker", session_id=sid, status="completed",
                                 output_summary="Observed results", confidence=90)
                    if not parent:
                        final["decision"] = dict(action="done", summary="Observed results")
                    self.assertEqual((await client.post(f"{PREFIX}/tasks/{task}/completion", json=final)).status_code, 200)
                except BaseException as exc:
                    errors.append(exc)
                    ready.set()
                    progressed.set()
                    raise

            def run(**kwargs):
                validator = kwargs.get("pre_launch_validator")
                if validator:
                    validator()
                sid = kwargs["session_id"]
                asyncio.run_coroutine_threadsafe(turn(sid, kwargs["prompt"]), loop).result(timeout=65)
                return ExecutorResult(success=True, duration_seconds=0, session_id=sid, returncode=0)

            def drain():
                drains.append(asyncio.create_task(queue.drain_sync(dispatcher)))

            def parked():
                current = db.get_task(task)
                self.assertEqual((current.status, current.block_kind), ("in_progress", "blocked_on_job"))
                self.assertEqual(json.loads(current.blocked_on_job_ids), waits)
                self.assertIsNone(org.sessions.get_active(task, "worker"))
                self.assertEqual(len(self.audits(org, "task_blocked_on_jobs")), 1)
                self.assertFalse(self.audits(org, "task_resumed_from_jobs"))
                self.assertFalse(self.audits(org, "progress"))
                self.assertEqual(len(prompts), 1)

            def notify(owner, jid):
                notifications.append((jid, owner.db.get_job_status(jid)))
                if case != "lost" or len(notifications) != 1:
                    jobs_runner.fire_resume_check_for_job(owner, jid)

            adapter = SimpleNamespace(run=run, build_launch_spec=lambda **kw: LaunchSpec(
                argv=("/never-launch-synthetic-provider",), cwd=str(workspace)))
            with patch.object(org.orchestrator, "_build_executor", return_value=adapter):
                try:
                    queue.enqueue("alpha", task)
                    drain()
                    await asyncio.wait_for(ready.wait(), 20)
                    if errors:
                        raise errors[0]
                    if not active and case != "early":
                        await asyncio.wait_for(asyncio.shield(drains[0]), 10)
                        parked()
                    a, b = pair
                    first, sibling = self.running
                    self.assertNotEqual(first[0].process.pid, sibling[0].process.pid)
                    step = db.get_task(task).orchestration_step_count
                    with (patch.object(jobs, "fire_resume_check_for_job", side_effect=notify),
                          patch("os.killpg", wraps=os.killpg) as signal_group):
                        if case == "audit loss":
                            original_insert = db.insert_audit_log

                            def fail_request(*args, **kwargs):
                                if kwargs.get("action") == "job_stopped":
                                    raise OSError("synthetic request audit loss")
                                return original_insert(*args, **kwargs)

                            with patch.object(db, "insert_audit_log", side_effect=fail_request):
                                detail = await self.stop(a.id, manager, 503, cli=cli, code="job_stop_unavailable")
                            self.assertEqual((detail["job_id"], detail["unavailable_code"], detail["request_issued"]),
                                             (a.id, "request_audit_failed", True))
                        else:
                            await self.stop(a.id, manager, 200, cli=cli)
                        await self.check_stopped(org, a, "manager", audit_lost=case == "audit loss")
                        # A separate zero-signal group probe verifies closure after reap.
                        self.assertEqual([c for c in signal_group.call_args_list if c.args[1]],
                                         [call(first[0].process.pid, signal.SIGTERM)])
                        self.assertEqual(notifications, [(a.id, "failed")])
                        await self.heartbeat(sibling[1])
                        self.assertIs(jobs_runner._INFLIGHT[org.db, b.id], sibling[0])
                        self.assertEqual(db.get_job(b.id), b)
                        self.assertIsNone(sibling[0].cause)
                        self.assertFalse(sibling[1].with_suffix(".term").exists())
                        self.assertFalse(self.audits(org, "job_run_completed"))
                    trigger, closing = "job_terminal", a.id
                    if case in ("both", "early", "lost") or active:
                        self.assertTrue(queue._queue.empty())
                        await asyncio.wait_for(queue.drain_sync(dispatcher), 5)
                        self.assertFalse(self.audits(org, "task_resumed_from_jobs"))
                        self.assertFalse(receipts)
                        if case in ("both", "lost"):
                            parked()
                        if case == "both":
                            sibling[1].with_suffix(".exit").touch()
                            await self.join_job(*sibling)
                            self.assertEqual((db.get_job_status(b.id), db.get_job(b.id).exit_code), ("completed", 0))
                            closing = b.id
                        elif case == "lost":
                            await asyncio.wait_for(JobRecovery().run_pass(state), 5)
                            trigger, closing = "startup_recovery", None
                        else:
                            proceed.set()
                            trigger, closing = "block_submit", None
                    if not active and case != "early":
                        drain()
                    await asyncio.wait_for(progressed.wait(), 15)
                    if errors:
                        raise errors[0]
                    jobs_runner.fire_resume_check_for_job(org, closing or a.id)
                    await asyncio.wait_for(queue.drain_sync(dispatcher), 5)
                    current = db.get_task(task)
                    self.assertEqual((current.status, current.block_kind, current.cancelled_at, current.parent_task_id),
                                     ("in_progress", None, None, parent))
                    self.assertEqual(current.orchestration_step_count, step + int(not active))
                    self.assertEqual(len(prompts), 1 if active else 2)
                    self.assertEqual(prompts[0][0] == prompts[-1][0], active)
                    self.assertTrue(queue._queue.empty())
                    self.assertTrue(current.current_session_id == org.sessions.get_active(task, "worker") == prompts[-1][0])
                    outcomes = {a.id: "failed"}
                    if case == "both":
                        outcomes[b.id] = "completed"
                    self.assertEqual(receipts, [f"{jid} {outcomes[jid]}" for jid in waits])
                    self.assertEqual(self.audits(org, "progress"), [(task, "worker", {"message": ", ".join(receipts)})])
                    self.assertEqual(self.audits(org, "task_resumed_from_jobs"), [] if active else [
                        (task, "orchestrator", dict(blocking_job_ids=waits, trigger=trigger,
                                                    triggering_job_id=closing, job_outcomes=outcomes))])
                    self.assertEqual(len(self.audits(org, "task_blocked_on_jobs")), int(not active))
                    self.assertIsNone(current.blocked_on_job_ids)
                    self.assertEqual(db.execute(
                        "SELECT block_kind IS NULL AND blocked_on_job_ids IS NULL FROM tasks WHERE id=?",
                        (task,)).fetchone()[0], 1)
                    if parent:
                        p = db.get_task(parent)
                        self.assertEqual((p.status, p.block_kind, p.orchestration_step_count, p.cancelled_at),
                                         ("in_progress", "delegated", 0, None))
                    if case != "both":
                        await self.heartbeat(sibling[1])
                finally:
                    try:
                        await self.release_jobs()
                    finally:
                        queue.close_admission()
                        proceed.set()
                        finish.set()
                        await asyncio.wait_for(asyncio.gather(*map(asyncio.shield, drains)), 20)
                        await queue.stop(timeout=10)
                        self.assertFalse(queue._native_work)
                if errors:
                    raise errors[0]

    async def test_stop_binding_and_team_denials(self):
        import yaml
        from runtime.orchestrator.teams import TeamsRegistry
        async with self.stop_fixture(collision=True) as (org, client, state):
            db = org.db
            worker = self.bind(org, "worker", 801)
            manager = self.bind(org, "manager", 802)
            outside = self.bind(org, "keeper", 803)
            peer = self.bind(org, "peer", 804)
            a = await self.launch(org, client, worker, "selected")
            others = [await self.launch(org, client, binding, label) for binding, label in (
                (outside, "outside-manager"), (self.bind(org, "other", 805), "outside-worker"))]
            beta = state.orgs["beta"]
            b = await self.launch(beta, client, self.bind(beta, "worker", 801), "collision")
            self.assertEqual(a.id, b.id)
            c, sid = manager.values()

            def snapshot():
                return [(owner.db.get_job(r.job_id), owner.db.get_task(r.task_id),
                         owner.db.get_task(c), owner.db.execute("SELECT count(*) FROM audit_log").fetchone()[0],
                         jobs_runner._RUNNER_TASKS.get(r.key) is r, jobs_runner._INFLIGHT.get(r.key) is r,
                         r.cause, r.process.pid, r.process.returncode, state.queue._queue.qsize())
                        for r, _ in self.running for owner in [state.orgs[r.org_slug]]]

            async def deny(binding, job=a.id, *, recovery=False):
                before = snapshot()
                with patch("os.killpg", wraps=os.killpg) as signals:
                    for bearer in (False, True):
                        await self.stop(job, binding, 403 if recovery else 409, bearer=bearer,
                                        code="recovery_purpose_forbidden" if recovery else None)
                    await self.heartbeat(self.running[0][1])
                    signals.assert_not_called()
                self.assertTrue(snapshot() == before)

            for alias in ("jobs", "scripts"):
                for binding in (dict(task_id=c), dict(session_id=sid), dict(manager, task_id=""),
                                dict(manager, session_id=" ")):
                    await self.stop(a.id, binding, None, cli=alias)
                    await deny(binding)
                for binding in (outside, dict(manager, session_id="expired")):
                    await self.stop(a.id, binding, 409, cli=alias)
            await self.stop(a.id, {}, 409)
            bad = await self.http.post(f"{PREFIX}/jobs/{a.id}/stop", headers={"Authorization": "Bearer invalid"})
            self.assertEqual(bad.status_code, 409)
            for binding in (outside, peer, dict(outside, actor="manager", team="retiring"),
                            dict(manager, task_id="TASK-999"), dict(manager, session_id=peer["session_id"])):
                await deny(binding)
            for row in others:
                await deny(manager, row.id)
            denied = await self.http.post(f"/api/v1/orgs/beta/jobs/{a.id}/stop", params=manager)
            self.assertEqual(denied.status_code, 409)
            for key, value in (("current_session_id", "old"), ("assigned_agent", "peer"),
                               ("status", TaskStatus.COMPLETED), ("cancelled_at", "2026-02-01T00:00:00Z")):
                original = getattr(db.get_task(c), key)
                db.update_task(c, **{key: value})
                try:
                    await deny(manager)
                finally:
                    db.update_task(c, **{key: original})
            org.sessions.clear(c, "manager")
            await deny(manager)
            org.sessions.set_active(c, "manager", "replacement", org_slug="alpha")
            await deny(manager)
            org.sessions.set_active(c, "manager", sid, org_slug="beta")
            await deny(manager)
            for agent, binding in (("manager", manager), ("worker", worker)):
                tid, current = binding.values()
                org.sessions.register_recovery_session(tid, agent, current, org_slug=org.slug)
                await deny(binding, recovery=True)
                org.sessions.clear(tid, agent)
                org.sessions.set_active(tid, agent, current, org_slug=org.slug)

            teams = org.root / "org/teams.yaml"
            saved = teams.read_bytes()
            for change in ("duplicate", "removed", "unpublished"):
                data = yaml.safe_load(saved)
                if change == "duplicate":
                    data["teams"]["another"] = {"manager": "manager", "workers": []}
                else:
                    data["teams"]["retiring"]["workers"].remove("worker")
                teams.write_text(yaml.safe_dump(data))
                try:
                    if change != "unpublished":
                        org.teams.adopt_canonical(TeamsRegistry.load(org.root))
                    await deny(manager)
                finally:
                    teams.write_bytes(saved)
                    org.teams.adopt_canonical(TeamsRegistry.load(org.root))
            for actor, field, value in (("manager", "role: manager", "role: worker"),
                                        ("worker", "role: worker", "role: manager"),
                                        ("worker", "team: retiring", "team: engineering"),
                                        ("worker", None, None), ("manager", None, None)):
                path = org.root / "org/agents" / f"{actor}.md"
                before = path.read_bytes()
                if field:
                    path.write_text(before.decode().replace(field, value))
                else:
                    path.unlink()
                try:
                    await deny(manager)
                finally:
                    path.write_bytes(before)
            db.update_task(a.task_id, assigned_agent="peer")
            try:
                await deny(manager)
            finally:
                db.update_task(a.task_id, assigned_agent="worker")
            get_task = db.get_task
            with patch.object(db, "get_task", side_effect=lambda t: None if t == a.task_id else get_task(t)):
                await deny(manager)
            # Even an otherwise coherent peer start cannot replace the job's task owner.
            get_job = db.get_job
            changed = a.model_copy(update={"agent_name": "peer", "reviewed_by": "peer"})
            with patch.object(db, "get_job", side_effect=lambda j: changed if j == a.id else get_job(j)):
                await deny(manager)
            with patch("os.killpg", wraps=os.killpg) as signals:
                await self.stop(a.id, manager, 200, cli="jobs")
                self.assertEqual([c for c in signals.call_args_list if c.args[1]],
                                 [call(self.running[0][0].process.pid, signal.SIGTERM)])
            await self.check_stopped(org, a, "manager")
            for registration, marker in self.running[1:]:
                await self.heartbeat(marker)
                self.assertIsNone(registration.cause)
                self.assertIs(jobs_runner._INFLIGHT[registration.key], registration)
            self.assertEqual(beta.db.get_job(b.id), b)
            self.assertFalse(self.audits(beta, "job_stopped"))

    async def test_owner_and_founder_stop(self):
        for caller, cli in (("founder", "jobs"), ("owner", None), ("owner", "scripts"),
                            ("other task", None), ("other task", "jobs"), ("legacy", None)):
            with self.subTest(caller=caller, cli=cli):
                async with self.stop_fixture() as (org, client, state):
                    owner = self.bind(org, "worker", 801)
                    a = await self.launch(org, client, owner, "selected", founder=caller == "legacy", job_id="JOB-901")
                    if caller == "legacy":
                        manager = self.bind(org, "manager", 802)
                        for bearer in (False, True):
                            await self.stop(a.id, manager, 409, bearer=bearer)
                        await self.heartbeat(self.running[0][1])
                        self.assertEqual(org.db.get_job(a.id), a)
                        self.assertIsNone(self.running[0][0].cause)
                    binding = self.bind(org, "worker", 803) if caller == "other task" else owner
                    await self.stop(a.id, {} if caller == "founder" else binding, 200, cli=cli)
                    await self.check_stopped(org, a, "founder" if caller == "founder" else "worker")
                    detail = await self.stop(a.id, dict(task_id="missing"), 409, code="not_running")
                    self.assertEqual(detail["status"], "failed")

    async def test_manager_has_no_other_job_access(self):
        async with self.stop_fixture() as (org, client, state):
            worker = self.bind(org, "worker", 801)
            manager = self.bind(org, "manager", 802)
            other = self.bind(org, "worker", 803)
            a = await self.launch(org, client, worker, "natural")
            self.running[0][1].with_suffix(".exit").touch()
            await self.join_job(*self.running[0])
            db = org.db
            self.assertEqual(db.get_job_status(a.id), "completed")
            path = f"{PREFIX}/jobs/{a.id}"
            for method, suffix in (("GET", ""), ("GET", "/tail"), ("POST", "/wait"), ("GET", "/receipt"),
                                   ("GET", "/output"), ("GET", "/events"), ("GET", "/")):
                url = path + suffix if suffix != "/" else f"{PREFIX}/jobs/"
                denied = await self.http.request(method, url, params=manager)
                if suffix in ("/output", "/events", "/"):
                    self.assertEqual(denied.status_code, 401)
                else:
                    self.assertEqual((denied.status_code, denied.json()["detail"]["code"]), (409, "session_mismatch"))
                control = await client.request(method, url, params=manager)
                self.assertEqual(control.status_code, 409 if suffix == "/receipt" else 200)
            self.assertEqual((await client.get(path + "/receipt", params=other)).status_code, 409)
            self.assertEqual((await client.get(path + "/receipt", params=worker)).status_code, 200)
            for number, operation, body in ((901, "reject", {"reason": "legacy"}), (902, "run", {})):
                job = f"JOB-{number}"
                db.insert_job(JobRecord(id=job, task_id=a.task_id, agent_name="worker", review_required=True,
                    title="Legacy", script_text="exit 0", rationale="", interpreter="bash", created_at=a.created_at))
                url = f"{PREFIX}/jobs/{job}/{operation}"
                self.assertEqual((await self.http.post(url, params=manager, json=body)).status_code, 401)
                self.assertEqual(db.get_job_status(job), "pending")
                detail = await self.stop(job, {"session_id": "missing"}, 409, code="not_running")
                self.assertEqual(detail["status"], "pending")
                result = await client.post(url, json=body)
                if operation == "reject":
                    self.assertEqual((result.status_code, db.get_job_status(job)), (200, "rejected"))
                else:
                    self.assertEqual((result.status_code, result.json()["detail"]["code"], db.get_job_status(job)),
                                     (410, "job_manual_run_removed", "pending"))
            await self.stop("JOB-999", {"session_id": "missing"}, 404, code="unknown_job")
            with (patch.object(db, "next_job_id", wraps=db.next_job_id) as allocate,
                  patch.object(jobs, "_run_job_core", wraps=jobs._run_job_core) as launch):
                count = db.count_jobs_db()
                audits = db.execute("SELECT count(*) FROM audit_log").fetchone()[0]
                for transport, status in ((self.http, 401), (client, 409)):
                    response = await transport.post(f"{PREFIX}/jobs/submit", json=dict(task_id=a.task_id,
                        session_id=manager["session_id"], title="Denied", script="exit 0", interpreter="bash"))
                    self.assertEqual(response.status_code, status)
                allocate.assert_not_called()
                launch.assert_not_called()
                self.assertEqual((db.count_jobs_db(), db.execute("SELECT count(*) FROM audit_log").fetchone()[0]),
                                 (count, audits))
            for binding in (worker, other):
                self.assertTrue(org.sessions.mark_recovery_session(binding["task_id"], "worker", binding["session_id"]))
                for method, suffix in (("GET", ""), ("GET", "/tail"), ("POST", "/wait")):
                    result = await self.http.request(method, path + suffix, params=binding)
                    self.assertEqual(result.status_code, 200 if binding == worker else 403)

    async def test_manager_signal_failures_and_pause(self):
        async with self.stop_fixture() as (org, client, state):
            worker = self.bind(org, "worker", 801)
            manager = self.bind(org, "manager", 802)
            a = await self.launch(org, client, worker, "selected")
            registration, marker = self.running[0]
            for error, issued in ((ProcessLookupError(), False), (PermissionError(), False), (RuntimeError(), None)):
                with patch("os.killpg", side_effect=error) as signal_group:
                    if isinstance(error, ProcessLookupError):
                        await self.stop(a.id, manager, 409, code="job_liveness_unknown")
                    else:
                        detail = await self.stop(a.id, manager, 503, cli="jobs", code="job_stop_unavailable")
                        self.assertEqual((detail["job_id"], detail["unavailable_code"], detail["request_issued"]),
                                         (a.id, "signal_failed", issued))
                    signal_group.assert_called_once_with(registration.process.pid, signal.SIGTERM)
                await self.heartbeat(marker)
                self.assertIsNone(registration.cause)
                self.assertNotIn(registration.key, jobs_runner._KILL_REASON_OVERRIDE)
                self.assertFalse(self.audits(org, "job_stopped"))
            paused = await client.post(f"{PREFIX}/tasks/{a.task_id}/pause", json={"expected_generation": 0})
            self.assertEqual(paused.status_code, 200)
            with patch.object(jobs_runner, "timeout_observed", return_value=True):
                await self.stop(a.id, manager, 200)
            await self.check_stopped(org, a, "manager", reason="timeout")
            self.assertTrue(org.db._task_pause_store.projection(a.task_id)["held"])
            self.assertTrue(state.queue._queue.empty())

    async def test_manager_runner_conflicts(self) -> None:
        from runtime.orchestrator.team_move import DeferredTeamMove
        async with self.stop_fixture() as (org, client, state):
            worker = self.bind(org, "worker", 801)
            manager = self.bind(org, "manager", 802)
            spawn = jobs._spawn_job
            conflicts = []
            failures = []

            async def gated(**kwargs: object) -> jobs_runner.JobRunResult:
                for phase in ("job_runner_pending", "job_runner_finalizing"):
                    # The runner converts spawn exceptions to job failures. Report
                    # the original route assertion in the test after the gate.
                    try:
                        detail = await self.stop(kwargs["job_id"], manager, 409, code=phase)
                        conflicts.append(detail["code"])
                    except AssertionError as exc:
                        failures.append(exc)
                    if phase == "job_runner_pending":
                        result = await spawn(**kwargs)
                return result

            with patch.object(jobs, "_spawn_job", side_effect=gated):
                a = await self.launch(org, client, worker, "selected")
                if failures:
                    raise failures[0]
                registration, marker = self.running[0]
                for cause, code in (("job_registration_unavailable", "job_owner_unavailable"),
                                    ("team_move_native_held", "team_move_native_held")):
                    with patch.object(jobs_runner, "_validate_registration", side_effect=DeferredTeamMove(cause, "move")):
                        detail = await self.stop(a.id, manager, 409, code=code)
                        if cause == "team_move_native_held":
                            self.assertEqual(detail["operation_id"], "move")
                marker.with_suffix(".exit").touch()
                await self.join_job(registration, marker)
                if failures:
                    raise failures[0]
            self.assertEqual(conflicts, ["job_runner_pending", "job_runner_finalizing"])
            self.assertEqual(org.db.get_job_status(a.id), "completed")
            self.assertFalse(self.audits(org, "job_stopped"))


if __name__ == "__main__":
    unittest.main()
