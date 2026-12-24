"""One private, serial directed turn. No dispatcher or durable producer."""
from __future__ import annotations

import asyncio
import hashlib
import os
import subprocess
import threading
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from pathlib import Path
from time import monotonic
from typing import Any, Callable
from uuid import uuid4

from runtime.daemon.subthread_exchange import Evidence, Outcome, Prepared
from runtime.daemon.subthread_input import Admission, SubthreadAttempt
from runtime.infrastructure.async_work import joined_thread
from runtime.infrastructure.host_cleanup_store import HostCleanupRecord
from runtime.infrastructure.subthread_history import SubthreadHistory, Unavailable, require
from runtime.orchestrator._paths import OrgPaths
from runtime.orchestrator.context_builder import refresh_session_instructions
from runtime.orchestrator.executors import _resolve_binary
from runtime.orchestrator.host_supervisor import AdmissionRequest, CancellationToken, LaunchResult
from runtime.orchestrator.prompt_loader import load_agent_with_revision
from runtime.orchestrator.subthread_launch import ChildLaunch, build_child_launch
from runtime.orchestrator.team_move import PermanentAgentIdentity
from runtime.orchestrator.throttle import get_throttle
from runtime.orchestrator.workspace_adapters import (
    materialize_workspace_skills, refresh_workspace_repos, validate_workspace_skills_integrity,
)
from runtime.org_secrets.diagnostics import SessionEnvironment, session_diagnostics
from runtime.org_secrets.session import refresh_session_spec
from runtime.platform.linux_systemd import LinuxSystemdBackend
from runtime.platform.session_backend import CleanupStatus, RunningHandle, TerminalReason


@dataclass(frozen=True)
class _Preparation:
    org_slug: str
    agent_id: str
    session_id: str
    preparation_id: str
    attempts: tuple[DirectedTurn]


class _Reservation:
    """Original cleanup owner. Never synthesize a thread invocation or task."""

    def __init__(self, org: Any, turn: DirectedTurn) -> None:
        self.admission = org
        self.state = _Preparation(org.slug, turn.grant.speaker, "sess-" + uuid4().hex,
                                  uuid4().hex, (turn,))
        self.record: HostCleanupRecord | None = None

    def note_cleanup_record(self, record: HostCleanupRecord) -> None:
        state, owner = self.state, record.owner
        require((owner.org, owner.agent_id, owner.session_id, owner.preparation_id, owner.attempt_id)
                == (state.org_slug, state.agent_id, state.session_id, state.preparation_id,
                    state.attempts[0].attempt_id))
        require(owner.thread_id is None and owner.database == str(self.admission.db.db_path))
        if self.record is None:
            require(record.phase == "armed")
        else:
            require(record.phase == "bound" and record.record_id == self.record.record_id
                    and record.owner == self.record.owner and record.generation == self.record.generation + 1)
            turn, = state.attempts
            handle = turn.context.running()
            require(handle is not None and turn.handle is None)
            turn.handle = handle
        self.record = record


class Window:
    """Exclusive sealed admission. Seed with parent identities and retain across failures."""

    def __init__(self, org: Any, identities: set[str]) -> None:
        self.org, self.ids = org, set(identities)
        self.lock = threading.Lock()
        self.active: DirectedTurn | None = None


class DirectedTurn:
    """The trusted caller serializes all changes and fresh policy observations on window.lock."""

    def __init__(self, window: Window, history: SubthreadHistory, grant: Admission,
                 review: Callable[[ChildLaunch], tuple[Admission, Evidence]]) -> None:
        self.window, self.lock = window, window.lock
        self.history, self.grant, self.review = history, grant, review
        self.attempt_id = grant.attempt
        self.reservation = _Reservation(window.org, self)
        self.stop = CancellationToken()
        self.handle: RunningHandle | None = None
        self.context = self.terminal = self.runner = None
        # Retain only accounting if cleanup or final revalidation later fails.
        self.rejected = Outcome(None, None, False)

    def reserve(self, identity: str) -> bool:
        if identity in self.window.ids:
            return False
        self.window.ids.add(identity)
        return True

    def cancel(self) -> None:
        """Dispatch off-loop, never hold the disclosure gate through native teardown."""
        with self.lock:
            self.stop.signal()
        self.stop.cancel()

    def admission(self) -> Admission:
        return self.grant

    def current(self, process: object | None) -> Evidence:
        state, spec = self.reservation.state, self.launch.spec
        require(self.window.active is self and not self.stop.cancelled and not self.runner.cancelling())
        org = self.window.org
        require(not org._runner_admission_closed and self.history._org is org
                and self.daemon.orgs.get(state.org_slug) is org and self in org._native_task_users)
        require(self.grant.speaker == state.agent_id == self.assignment[0].name
                and self.launch.identity == PermanentAgentIdentity(state.org_slug, state.agent_id)
                and load_agent_with_revision(self.paths, state.agent_id) == self.assignment)
        workspace = self.paths.workspaces_dir / state.agent_id
        require(workspace.resolve(strict=True) == workspace and spec.cwd == str(workspace)
                and spec.env.org_root == org.root and spec.env["PWD"] == spec.cwd
                and spec.env["HAPPYRANCH_ORG_SLUG"] == state.org_slug
                and spec.env["HAPPYRANCH_RUNTIME_SESSION_ID"] == state.session_id)
        require(not os.path.lexists(Path(spec.cwd) / "repos"))
        grant, evidence = self.review(self.launch)
        require(type(grant) is Admission and type(grant.remaining) is int and grant == self.grant
                and evidence.generation == self.history.scope.generation
                and evidence.attempt == self.attempt_id and evidence.cwd == spec.cwd
                and evidence.model == self.launch.model and evidence.effort == self.launch.reasoning_effort)
        binary = Path(spec.argv[0])
        require(_resolve_binary(self.launch.profile) == str(binary) and binary.resolve(strict=True) == binary
                and hashlib.sha256(binary.read_bytes()).hexdigest() == evidence.build)
        if self.handle is None:
            require(process is None)
        else:
            if self.terminal is None:
                record = self.reservation.record
                require(self.context in self.daemon.host_supervisor._admission.ownerships_snapshot()
                        and self.context._cleanup_record == record and self.store.read(record.record_id) == record)
            require(process is self.handle.process and self.context.running() is self.handle
                    and self.context.terminal_reason() is (TerminalReason.SUCCESS if self.terminal else None))
            for name, stream, inode in self.streams:
                require(getattr(process, name) is stream and (not self.terminal or stream.closed))
                if not stream.closed:
                    require(os.fstat(stream.fileno()).st_ino == inode)
        return evidence

    async def run(self, daemon: Any) -> Outcome:
        org = self.window.org
        with org._runner_lifetime() as admitted:
            require(admitted and daemon.orgs.get(org.slug) is org and self.runner is None
                    and org._acquire_native_task(self))
            try:
                self.daemon = daemon
                self.runner = asyncio.current_task()
                return await joined_thread(self._run, daemon)
            finally:
                org._release_native_task(self)

    @session_diagnostics(new_session=True)
    def _run(self, daemon: Any) -> Outcome:
        org, state = self.window.org, self.reservation.state
        host, recovery = daemon.host_supervisor, daemon.host_cleanup_recovery
        require(type(host._backend) is LinuxSystemdBackend and host.probe().healthy
                and recovery is not None and host._cleanup_recovery is recovery
                and self.history._org is org)
        self.store = recovery.store
        with self.lock:
            require(self.window.active is None and self.grant.speaker == state.agent_id
                    and self.reserve(state.session_id) and self.reserve(state.preparation_id))
            self.window.active = self
        try:
            # Building the spec can prepare workspace caches. Validate the supplied
            # assignment first. Prepared checks it again under the disclosure gate.
            with self.lock:
                require(not self.stop.cancelled and self.grant.attempt == self.attempt_id
                        and self.attempt_id not in self.window.ids)
                SubthreadAttempt(self.history, self.admission).render()
            require(not host.team_move_census(org.slug, (state.agent_id,)))
            self.paths = OrgPaths(root=org.root)
            self.assignment = load_agent_with_revision(self.paths, state.agent_id)
            require(self.assignment and self.assignment[0].name == state.agent_id and not self.assignment[0].repos
                    and not os.path.lexists(self.paths.workspaces_dir / state.agent_id / "repos"))
            self.launch = build_child_launch(paths=self.paths, identity=PermanentAgentIdentity(
                org.slug, state.agent_id), session_id=state.session_id)
            prepared = Prepared(self.history, self)
        except BaseException:
            with self.lock:
                self.window.ids.add(self.attempt_id)
                self.window.active = None
            raise

        settings, agent = daemon.settings, self.assignment[0]
        spec, profile = self.launch.spec, self.launch.profile
        workspace = Path(spec.cwd)
        refresh_session_instructions(workspace, settings, self.paths, agent, slug=org.slug, provider=profile)
        skills = materialize_workspace_skills(workspace, settings, slug=org.slug, context="thread",
            provider=profile, agent_name=agent.name, team=agent.team, skills_root=settings.project_root / "runtime/skills",
            org_root=org.root, db=org.db, session_id=state.session_id)

        def validate() -> None:
            validate_workspace_skills_integrity(workspace, skills, settings=settings, db=org.db,
                                                agent_name=agent.name, task_id=None)
            with prepared._gate():
                prepared._verify()

        validate()
        require(not refresh_workspace_repos(workspace, preparation=self.reservation,
                    host_supervisor=host, materialization=(settings, skills)))

        admission = host._admission
        released = admission.released_total()
        require(admission.admitted_total() == released)

        def final() -> None:
            # Hold the exact grant even if a terminal winner prevents body entry.
            context, = admission.ownerships_snapshot()
            require(context._move_identity == (org.slug, state.agent_id, state.session_id)
                    and context.terminal_reason() is None and context.running() is None)
            self.context = context
            # The ordinary validator has no replacement return channel. This spec owns
            # its mutable environment exclusively until the supervisor commits it.
            fresh = refresh_session_spec(spec, self.reservation)
            require(type(fresh) is type(spec) and isinstance(fresh.env, SessionEnvironment)
                    and isinstance(spec.env, SessionEnvironment) and fresh.env is not spec.env)
            spec.env.clear()
            spec.env.update(fresh.env)
            spec.env.secret_values, spec.env.org_root = fresh.env.secret_values, fresh.env.org_root
            validate()

        result = Outcome(None, None, False)

        def close_pipes(process: subprocess.Popen) -> None:
            with ExitStack() as stack:
                for stream in (process.stdin, process.stdout, process.stderr):
                    if stream is not None and not stream.closed:
                        stack.callback(stream.close)

        def verify_binding(handle: RunningHandle) -> None:
            record = self.reservation.record
            require(handle is self.handle and self.context.running() is handle and handle.process is not None
                    and self.context._move_identity == (org.slug, state.agent_id, state.session_id)
                    and record and record.phase == "bound" and self.context._cleanup_record == record
                    and record.target.unit == handle.token and record.target.invocation_id
                    and handle.request_id == state.session_id and handle.executor_profile == profile
                    and handle.backend == host._backend.name and handle.invocation_kind == ""
                    and handle.root_pid == handle.process.pid and handle.start_identity
                    and any(p.pid == handle.root_pid and p.start_identity == handle.start_identity
                            for p in record.target.original_processes))

        def body(handle: RunningHandle) -> LaunchResult:
            nonlocal result
            start = monotonic()
            process = handle.process
            require(process is not None)
            try:
                verify_binding(handle)
                record = self.reservation.record
                require(recovery.store.read(record.record_id) == record and process.poll() is None)
                self.streams = []
                for name in ("stdin", "stdout", "stderr"):
                    stream = getattr(process, name)
                    if stream is None or stream.closed:
                        break
                    self.streams.append((name, stream, os.fstat(stream.fileno()).st_ino))
                else:
                    result = prepared.exchange(process)
                    self.rejected = Outcome(None, result.usage, result.uncertain or result.candidate is not None)
            finally:
                close_pipes(process)
            try:
                code = process.wait(timeout=max(0, min(5, prepared.deadline - monotonic())))
            except subprocess.TimeoutExpired:
                return LaunchResult(False, monotonic() - start, timed_out=True)
            return LaunchResult(code == 0 and result.candidate is not None, monotonic() - start, code)

        # Empty attribution uses the existing light envelope. No producer, retry or move commitment.
        request = AdmissionRequest(org=org.slug, agent_id=agent.name, invocation_kind="",
            logical_id=state.session_id, executor_profile=profile, cancellation=self.stop,
            cleanup_owner=self.reservation)
        try:
            outcome = self.terminal = host.run(request, launch_spec=spec, launch_body=body,
                pre_launch_validator=validate, final_prelaunch_validator=final, allow_retries=False,
                timeout=max(0, prepared.deadline - monotonic()),
                prelaunch_wrapper=lambda launch: get_throttle().run_contained(profile, launch))
        finally:
            # Cancellation during binding can skip body entirely. The supervisor
            # owns containment. Only join its original process after it returns.
            running = self.context.running() if self.context is not None else None
            if running is not None and running.process is not None:
                try:
                    close_pipes(running.process)
                finally:
                    running.process.wait(timeout=5)

        receipt = outcome.receipt
        # A missing or uncertain tail keeps the reservation held. Never clear a native cause.
        record = self.reservation.record
        require(running is not None)
        verify_binding(running)
        require(all(stream is None or stream.closed for stream in
                    (running.process.stdin, running.process.stdout, running.process.stderr))
                and outcome.request is request and outcome.attempt == 0
                and receipt and receipt is self.context.receipt() and receipt.backend == host._backend.name
                and receipt.executor_profile == profile and receipt.invocation_kind == ""
                and receipt.terminal_reason == outcome.terminal_reason == self.context.terminal_reason()
                and receipt.quiescent and not receipt.survivors and not outcome.cleanup_error
                and receipt.cleanup_status != CleanupStatus.INCOMPLETE and self.handle
                and self.handle.process.returncode is not None and not host.team_move_census(org.slug, (agent.name,))
                and not host.active_count() and admission.admitted_total() == admission.released_total() == released + 1)
        observation = receipt.cleanup_observation
        require(observation and observation.unit == record.target.unit and observation.quiescent
                and observation.boot_id == record.target.boot_id
                and (not observation.invocation_id or observation.invocation_id == record.target.invocation_id)
                and tuple(check.original for check in observation.original_checks) == record.target.original_processes)
        with recovery._lock:
            require(all(record.record_id not in pending for pending in
                        (recovery._live, recovery._producers, recovery._records, recovery._unpublished)))
        scan = self.store.discover()
        page = next(scan)
        require(page.complete and not page.records and not page.pending)
        try:
            next(scan)
        except StopIteration as end:
            require(end.value is True)
        else:
            require(False)
        with self.lock:
            require(self.window.active is self)
            try:
                if (outcome.terminal_reason is TerminalReason.SUCCESS and receipt.cleanup_status == CleanupStatus.CLEAN
                        and self.handle.process.returncode == 0 and not self.stop.cancelled
                        and outcome.payload and outcome.payload.returncode == 0 and result.candidate is not None):
                    try:
                        prepared._verify(asdict(result.candidate))
                    except Unavailable:
                        return self.rejected
                    return result
                return self.rejected
            finally:
                self.window.active = None
