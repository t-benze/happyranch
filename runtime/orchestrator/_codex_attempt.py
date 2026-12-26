"""Attempt-local coordination for built-in Codex under Linux containment."""

from __future__ import annotations

from dataclasses import replace
import math
import os
import subprocess
import threading
import time

from runtime.orchestrator.host_supervisor import AdmissionRequest, CancellationToken
from runtime.platform._codex_gate import _current, _TaskOwner
from runtime.platform.session_backend import BackendLaunchError, BackendPrepareError


class _Stop:
    """One original opaque control. Earlier deliveries may still be waking."""

    def __init__(self):
        self.condition = threading.Condition()
        self.active = set()
        self.closed = self.complete = self.failed = False
        self.deadline = None

    def drained(self, deadline):
        with self.condition:
            return self.condition.wait_for(
                lambda: not self.active, timeout=max(0, deadline - time.monotonic())
            ) and not self.failed

    def deliver(self, control, *, owner=False):
        thread = threading.get_ident()
        with self.condition:
            if thread in self.active:
                return
            if self.closed and not owner:
                if not self.condition.wait_for(lambda: self.complete, timeout=max(0, self.deadline - time.monotonic())):
                    raise TimeoutError("Codex cancellation delivery unresolved")
                if self.failed:
                    raise RuntimeError("Codex cancellation delivery failed")
                return
            self.active.add(thread)
        try:
            control.invoke()
        except BaseException:
            with self.condition:
                self.failed = True
            raise
        finally:
            with self.condition:
                self.active.remove(thread)
                self.condition.notify_all()


class TaskCancellation(CancellationToken, _TaskOwner):
    """Keep the original signal and original control, including across 429s."""

    def __init__(self, dispatch):
        super().__init__()
        self.dispatch = dispatch
        self.attempt = None
        self._stops = {}
        self.primary = None
        self.retry_granted = False

    def register(self, control):
        with self._lock:
            attempt = self.attempt
            if attempt is None or attempt.control is not None or attempt.closed:
                raise BackendLaunchError("Codex control registration mismatch")
            attempt.control = control
            self._stops[control] = _Stop()
            self._control = control
            fired = self._cancelled.is_set()
        if fired:
            self._stops[control].deliver(control)
        return fired

    def cancel(self):
        return self._deliver()

    def _deliver(self, owner=None):
        if owner is not None:
            with self._lock:
                if self._control is not owner:
                    raise RuntimeError("Codex cancellation owner changed")
        won = self.signal()
        with self._lock:
            control, wake = self._control, self._waker
            if owner is not None and control is not owner:
                raise RuntimeError("Codex cancellation owner changed")
        primary = None
        try:
            if wake is not None:
                wake()
        except BaseException as exc:
            primary = exc
        try:
            if control is not None:
                self._stops[control].deliver(control, owner=owner is not None)
        except BaseException as exc:
            if primary is None:
                raise
            primary.add_note("Codex control failure: " + type(exc).__name__)
        if primary is not None:
            raise primary
        return won

    def interrupted(self, control, handle, deadline):
        stop = self._stops[control]
        with stop.condition:
            if stop.closed:
                raise RuntimeError("Codex cancellation already closing")
            stop.deadline = deadline
            stop.closed = True
        try:
            if not stop.drained(deadline):
                raise RuntimeError("Codex cancellation unresolved")
            ctx = control._ctx
            with ctx._lock:
                if ctx._running is not handle:
                    raise RuntimeError("Codex binding changed")
                owed = not ctx._finalized
            if owed:
                self._deliver(control)
        except BaseException:
            with stop.condition:
                stop.failed = True
            raise
        finally:
            with stop.condition:
                stop.complete = True
                stop.condition.notify_all()

    def _owns_request(self, request: AdmissionRequest) -> bool:
        """Accept a supervisor copy only at a fresh post-admission boundary."""
        if _current.get() is not self or request.cancellation is not self:
            return False
        previous = self.attempt
        if request is self.request:
            return previous is None and not self.retry_granted
        if not self.retry_granted:
            return False
        from runtime.orchestrator.task_pause import current_invocation

        inv = self.dispatch.invocation
        reservation = request.move_reservation
        if (inv is None or inv is not current_invocation() or not inv.admitted
                or inv.owner not in {"ordinary", "v2"} or self.dispatch.origin_sid
                or self.dispatch.token is not self or self.dispatch.worker != threading.get_ident()
                or inv.attempt_committed or inv.unsettled or inv.commit_unknown
                or reservation is None or reservation is not inv.move_reservation
                or request.logical_id != inv.task.id or request.agent_id != inv.agent
                or request.org != inv.store.org_slug or request.invocation_kind != "task"
                or type(request.retry_attempt) is not int or request.retry_attempt <= 0):
            return False
        with inv.store.db._lock:
            row = inv.store.row_uncommitted(inv.store.root_uncommitted(inv.task.id)["id"])
            entry = inv._entry(row)
            retry = entry["retry"]
            current = inv.store.db.get_task(inv.task.id)
            if (current is None or current.current_session_id != inv.session_id
                    or current.assigned_agent != inv.agent or current.cancelled_at is not None
                    or current.status != "in_progress" or current.block_kind is not None
                    or current.orchestration_step_count != entry["fingerprint"]["count"] + 1
                    or inv.store._live.get(inv.identity) is not inv
                    or inv.orch._team_moves._reservations.get(inv.identity) is not reservation
                    or not reservation.owner_live or reservation.cleanup_failed
                    or (reservation.possible_launch and not reservation.quiescent)
                    or reservation.task_id != inv.task.id or reservation.owner_id != inv.identity
                    or reservation.session_id != inv.session_id or entry["session_id"] != inv.session_id
                    or entry["agent"] != inv.agent or entry["owner"] != inv.owner
                    or entry["phase"] not in {"prepared", "retry_deferred"}
                    or entry["context"].get("execution_unknown")
                    or retry.get("boundary") != "host" or retry["ordinal"] != request.retry_attempt):
                return False
        expected = self.request.with_retry_attempt(request.retry_attempt)
        if previous is None:
            # Rediscovery reconstructs monotonic age from the saved UTC stamp.
            saved = getattr(inv, "deferred_entry", None)
            if (not saved or saved["phase"] != "retry_deferred" or saved["retry"] != retry
                    or request.enqueued_at is None or not math.isfinite(request.enqueued_at)):
                return False
            expected = replace(expected, enqueued_at=request.enqueued_at)
        elif (not previous.closed or previous.control is None or not previous.control._ctx.retry_worthy()
              or self.request.retry_attempt + 1 != request.retry_attempt):
            return False
        return request == replace(expected, move_reservation=reservation)

    def prepare(self, backend, request, pending):
        if not self._owns_request(request):
            raise BackendPrepareError("Codex scope owner unavailable")
        if self.attempt is not None and not self.attempt.closed:
            raise BackendLaunchError("Previous Codex attempt unresolved")
        self.retry_granted = False
        self.request = request
        self.attempt = ScopeAttempt(backend, request, pending)

    def supervise(self, run, request, **kwargs):
        if _current.get() is not None:
            raise RuntimeError("nested Codex task scope")
        self.request = request
        marker = _current.set(self)
        try:
            return run(request, **kwargs)
        except BaseException as exc:
            if self.primary is not None and self.primary is not exc:
                self.primary.add_note("Codex terminal failure: " + type(exc).__name__)
                raise self.primary from None
            raise
        finally:
            _current.reset(marker)


class ScopeAttempt:
    def __init__(self, backend, request, pending):
        self.backend, self.pending = backend, pending
        self.token = request.cancellation
        self.dispatch = self.token.dispatch
        self.process = self.running = self.state = self.gate = None
        self.control = self.window = self.target = None
        self.entered = self.closed = self.closing = False
        self.cleanup_deadline = None
        self.streams = ()
        self.registered = False
        self.dispatch.submitted = False
        self.dispatch.creation_unknown = False
        self.worker = threading.get_ident()

    def admitted(self, launch):
        with self.token._lock:
            if self.control is not self.token._control:
                raise BackendLaunchError("Codex control changed")
        if self.control is None or self.entered or _current.get() is not self.token:
            raise RuntimeError("Codex attempt ownership unavailable")
        self.entered = True
        primary = None
        try:
            return launch()
        except BaseException as exc:
            self.token.primary = primary = exc
            if self.running is not None and self.control._ctx.running() is self.running:
                try:
                    self.token.interrupted(self.control, self.running, self._cleanup_limit())
                except BaseException as error:
                    exc.add_note("Codex interruption unresolved: " + type(error).__name__)
            raise
        finally:
            try:
                self.close()
            except BaseException as error:
                if primary is None:
                    raise
                primary.add_note("Codex closure unresolved: " + type(error).__name__)

    def _check(self, *, bound=False, final=False):
        if self.dispatch.refusal:
            return False
        try:
            self.dispatch.check_scope(self, bound, final)
            return True
        except Exception:
            self.dispatch.refusal = self.dispatch.refusal or "prepared launch changed"
            return False

    def create(self, cmd, options, argv):
        from runtime.platform._codex_gate import WaitingImage
        from runtime.platform.enforcement_policy import enforcement_policy_for
        d = self.dispatch
        if (not self.entered or self.process is not None or self.worker != threading.get_ident()
                or _current.get() is not self.token or self.control is not self.token._control
                or self.token.attempt is not self or self.control._ctx.running() is not None
                or options["cwd"] != str(d.workspace) or not options["text"]
                or any(options[name] != subprocess.PIPE for name in ("stdin", "stdout", "stderr"))):
            raise BackendLaunchError("Codex scope ownership unavailable")
        self.deadline = time.monotonic() + 5
        if d.origin_sid:
            expiry = d.invocation.recovery_deadline if d.invocation else d.deadline
            if expiry is not None:
                self.deadline = min(self.deadline, expiry)
        policy = enforcement_policy_for(self.pending.invocation_kind)
        def scope(arguments):
            return self.backend.scope_argv(self.pending.token, self.backend._slice_name,
                                           arguments, properties=policy.systemd_properties())
        if cmd != scope(argv) or tuple(argv) != d.argv:
            raise BackendLaunchError("Codex launch command changed")
        self.gate = WaitingImage(argv, options["cwd"], options["env"], self.deadline)
        inert = scope(self.gate.command)
        window = d.orch._team_moves.selection_window(d.selection.agent, self.deadline, dispatch=d)
        try:
            window.__enter__()
            self.window = window
        except Exception:
            d.refusal = "agent selection unavailable"
        self._check()
        d.creation_unknown = True
        self.process = subprocess.Popen(inert, **options)
        self.streams = self.process.stdin, self.process.stdout, self.process.stderr
        return self.process

    def capture(self, running, state):
        if running.process is not self.process or not running.start_identity:
            raise BackendLaunchError("Codex process binding unavailable")
        self.state, self.running = state, running
        self.target = self.backend._capture_cleanup_target(running, state)
        state.cleanup_processes = self.target.original_processes

    def verify(self):
        self.gate.deadline = min(self.deadline, time.monotonic() + 1)
        self.gate.attach(self.process, self.state.invocation_id)
        self.verify_generation()
        self._check()

    def owns_unit(self, deadline):
        target = self.target
        if (target is None or not target.boot_id or self.backend._boot_id() != target.boot_id
                or os.path.realpath(self.backend._cgroup_root) != target.cgroup_root):
            return False
        root = os.stat(self.backend._cgroup_root, follow_symlinks=False)
        if (root.st_dev, root.st_ino) != (target.root_device, target.root_inode):
            return False
        for path, device, inode in (
            (target.parent_cgroup, target.parent_device, target.parent_inode),
            (target.expected_cgroup, target.cgroup_device, target.cgroup_inode),
        ):
            fd = self.backend._open_cgroup(path)
            try:
                info = os.fstat(fd)
                if (info.st_dev, info.st_ino) != (device, inode):
                    return False
            finally:
                os.close(fd)
        unit = self.backend._cleanup_unit(target.unit, deadline)
        return (unit.result == "ok" and unit.invocation == target.invocation_id
                and unit.cgroup == target.expected_cgroup)

    def verify_generation(self) -> None:
        cutoff = self.gate.deadline
        if (self.process.poll() is not None or not self.owns_unit(cutoff)
                or self.target != self.backend._capture_cleanup_target(self.running, self.state, cutoff=cutoff)
                or time.monotonic() >= cutoff
                or not self.target.boot_id or self.target.invocation_id != self.state.invocation_id):
            raise BackendLaunchError("Codex task scope changed")

    def _verify_transferred_root(self) -> None:
        """After exec, helpers can appear and exit during a membership scan."""
        target, running, state = self.target, self.running, self.state
        cutoff = self.gate.deadline
        if (not self.gate.sent or not self.dispatch.submitted
                or running.process is not self.process or running.root_pid != self.process.pid
                or running.root_pid != state.root_pid or running.token != target.unit
                or state.unit != target.unit or state.cgroup != target.expected_cgroup
                or state.invocation_id != target.invocation_id):
            raise BackendLaunchError("Codex task binding changed")
        # Only the single waiting process may make this transition. Keep the
        # original exact check for any other launch snapshot.
        if len(target.original_processes) != 1:
            self.verify_generation()
            return
        root = target.original_processes[0]
        # Bracket the live PID/start and membership probes with the original
        # unit generation and cgroup inode checks. Cleanup still owns the
        # original target and independently observes the whole hierarchy.
        if (root.pid != running.root_pid or root.start_identity != running.start_identity
                or self.process.poll() is not None or not self.owns_unit(cutoff)
                or self.backend._check_cleanup_process(root, cutoff).result != "live"
                or self.backend._proc_cgroup(root.pid) != target.expected_cgroup
                or not self.owns_unit(cutoff) or self.process.poll() is not None
                or time.monotonic() >= cutoff):
            raise BackendLaunchError("Codex task scope changed")

    def revalidate(self):
        self.verify_generation()
        if not self._check(bound=True) or self.token.cancelled:
            raise BackendLaunchError("Codex staging refused")

    def authorize(self):
        if not self._check(bound=True, final=True) or self.token.cancelled:
            raise BackendLaunchError("Codex launch refused")

    def handoff(self, running):
        try:
            if self.running is not running or not self._check(bound=True):
                return False
            self.gate.stage(self.revalidate)
            self.verify_generation()
            self.gate.transfer(self.authorize)
            self._verify_transferred_root()
            self.release()
            return True
        except Exception:
            self.dispatch.refusal = self.dispatch.refusal or "prepared launch changed"
            return False

    def release(self):
        if self.window is not None:
            self.dispatch.creation_unknown = False
            self.window.__exit__(None, None, None)
            self.window = None

    def _cleanup_limit(self):
        if self.cleanup_deadline is None:
            self.cleanup_deadline = time.monotonic() + 5
        return self.cleanup_deadline

    def close(self):
        # Both host abandon and admitted-finally run on this worker. Even a
        # lost stop return must leave a sticky disposition for the second call.
        if self.closed:
            return
        if self.closing or self.worker != threading.get_ident():
            raise BackendLaunchError("Codex withdrawal unresolved")
        self.closing = True
        deadline = self._cleanup_limit()
        failures = []

        def discharge(operation, *args):
            try:
                operation(*args)
            except BaseException as exc:
                failures.append(exc)

        if self.gate is not None:
            discharge(self.gate.close)
        proc = self.process
        if proc is None:
            if self.dispatch.creation_unknown:
                raise BackendLaunchError("Codex scope creation unresolved")
        else:
            # The only communicator is synchronous inside launch_body. It
            # has unwound here. No caller of cancel owns any of these loans.
            streams = self.streams or (proc.stdin, proc.stdout, proc.stderr)
            discharge(streams[0].close)
            if proc.returncode is None:
                discharge(proc.wait, max(0, deadline - time.monotonic()))
            for stream in streams[1:]:
                discharge(stream.close)
            watcher = self.state.watcher if self.state is not None else None
            if watcher is not None:
                discharge(watcher.join, max(0, deadline - time.monotonic()))
            if (proc.returncode is None or not all(stream.closed for stream in streams)
                    or watcher is not None and watcher.is_alive()):
                raise BackendLaunchError("Codex local cleanup incomplete")
        if self.control is not None and not self.token._stops[self.control].drained(deadline):
            raise BackendLaunchError("Codex cancellation still unresolved")
        if failures or time.monotonic() >= deadline:
            raise BackendLaunchError("Codex local cleanup failed") from (failures[0] if failures else None)
        if proc is not None:
            ctx = self.control._ctx
            bound = ctx.running()
            if bound is None:
                self.backend._withdraw_task(self, deadline)
            else:
                with ctx._lock:
                    receipt, settled = ctx._receipt, ctx._finalize_settled
                if (bound is not self.running or receipt is None or not receipt.quiescent
                        or not settled):
                    raise BackendLaunchError("Codex bound scope closure unresolved")
        self.release()
        self.closed = True
